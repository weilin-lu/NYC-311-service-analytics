"""Independent, monthly 311 cohorts. No model text is used to construct SoQL."""
from dataclasses import dataclass, replace
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from collections import defaultdict
from fractions import Fraction
from itertools import product
import json
import re

from nyc311.analytics import analysis311 as a
from nyc311.data import api
from nyc311.analytics import cases
from nyc311.data import case_times
from nyc311.analytics import multi
from nyc311.ai import nyc311_qwen as ai

CARDS = {
    "Is handling keeping up?": "比较 Brooklyn 和 Queens 过去 6 个完整月的住宅噪音和非法停车请求。如果请求变多了，处理进度有没有跟上？最后只告诉我最值得追问的一件事。",
    "Low volume, long waits": "看 Brooklyn、Queens 和 Staten Island 最近 6 个完整月。找出请求量不多、但容易拖很久的类别。样本太少的排除，每个区给我两个。",
}
ENGLISH = (
    "Are closures keeping up with rising residential noise and illegal parking requests in Brooklyn and Queens over the last six complete months? Give me one question for the agency.",
    "In Brooklyn, Queens and Staten Island over the last six months, find low-volume categories with long waits. Exclude small samples and show two per borough.",
)
DAY=timedelta(days=1)


@dataclass(frozen=True)
class Plan:
    kind: str
    areas: tuple
    names: tuple
    periods: tuple
    days: int = 30
    minimum: int = 30
    limit: int = 2
    zh: bool = True
    questions: int = 1


@dataclass(frozen=True)
class Counts:
    total: int = 0
    sample: int = 0
    hits: int = 0

    @property
    def rate(self):
        return Fraction(self.hits,self.sample) if self.sample else None

    @property
    def excluded(self):
        return self.total-self.sample

    def __add__(self,other):
        return Counts(self.total+other.total,self.sample+other.sample,self.hits+other.hits)


def fetch(q,now):
    # Bound scan size on Socrata. Each batch includes all categories and boroughs.
    width=2 if q.names else 1
    batches=[replace(q,periods=q.periods[i:i+width]) for i in range(0,len(q.periods),width)]
    if len(batches)==1:
        return batch(q,now)
    with ThreadPoolExecutor(max_workers=3) as pool:
        results=pool.map(lambda part:batch(part,now),batches)
        return {key:value for cells in results for key,value in cells.items()}


def batch(q,now):
    if (not q.areas or not set(q.areas)<=set(api.BOROUGHS) or not set(q.names)<=set(a.CATALOG)
            or type(q.days)!=int or not 1<=q.days<=3650 or q.kind not in ("pace","wait")):
        raise ValueError("Invalid analysis parameters")
    # A nonconsecutive selection must not add the intervening months.
    windows=[(q.periods[0][0],q.periods[-1][1])] if all(
        x[1]+DAY==y[0] for x,y in zip(q.periods,q.periods[1:])) else q.periods
    where="("+" OR ".join("("+api.where(*p)+")" for p in windows)+")"
    where+=" AND borough IN ("+",".join("'"+b.upper()+"'" for b in q.areas)+")"+api.category_clause(q.names)
    where+=" AND complaint_type IS NOT NULL"
    cutoff=(now-timedelta(days=q.days)).isoformat(timespec="milliseconds")
    old=f"created_date <= '{cutoff}'"
    active="upper(status) IN ("+",".join("'"+v+"'" for v in cases.OPEN)+")"
    if q.kind=="pace":
        valid=f"({case_times.CLOSED} AND {case_times.VALID} AND closed_date <= '{now.isoformat(timespec='milliseconds')}')"
        eligible=f"{old} AND ({valid} OR ({active} AND closed_date IS NULL))"
        event=f"{old} AND {valid} AND closed_date <= created_date + 'P{q.days}D'"
    else:
        eligible=f"{old} AND ({active} OR {case_times.CLOSED})"
        event=f"{old} AND {active}"
    group="borough,complaint_type,date_trunc_ym(created_date)"
    fields=(group+" as month_start,count(*) as n,"
            f"sum(case({eligible},1,true,0)) as eligible_n,"
            f"sum(case({event},1,true,0)) as event_n")
    months={s.replace(day=1):s for s,_ in q.periods}
    cells={}
    try:
        for row in api.groups(fields,group,where):
            d=months[date.fromisoformat(row["month_start"][:10])]
            b,k=row["borough"].title(),row["complaint_type"]
            counts=Counts(*(int(row[f]) for f in ("n","eligible_n","event_n")))
            if (b not in q.areas or not k or q.names and k not in q.names or
                    (b,k,d) in cells or not 0<=counts.hits<=counts.sample<=counts.total):
                raise ValueError
            cells[b,k,d]=counts
    except (ValueError,KeyError,TypeError,AttributeError) as exc:
        raise api.APIError("Invalid monthly analysis result") from exc
    return cells


def totals(cells):
    out=defaultdict(Counts)
    for (area,name,_),cell in cells.items():
        out[area,name]+=cell
    return out


def rank(q,cells):
    combined=totals(cells)
    rows=[]
    sizes={}
    for b in q.areas:
        valid=[(k,v) for (area,k),v in combined.items() if area==b and v.sample>=q.minimum]
        valid.sort(key=lambda r:(r[1].total,r[0]))
        pool=valid[:len(valid)//2]
        sizes[b]=(len(valid),len(pool))
        ranked=sorted(((k,v) for k,v in pool if v.hits),key=lambda r:(-r[1].rate,-r[1].sample,r[0]))
        rows.extend((b,k,v) for k,v in ranked[:q.limit])
    return rows,sizes


@dataclass(frozen=True)
class Comparison:
    area: str
    name: str
    first: date
    second: date
    before: Counts
    after: Counts
    mature: bool

    @property
    def delta(self):
        return self.after.total-self.before.total

    @property
    def pp(self):
        if self.mature and self.before.sample and self.after.sample:
            return 100*(self.after.rate-self.before.rate)

    @property
    def slipped(self):
        return self.delta>0 and self.pp is not None and self.pp<0


def compare(q,cells,now):
    pairs=sorted({(b,k) for b,k,_ in cells})
    if q.names:
        pairs=list(product(q.areas,q.names))
    out=[]
    cutoff=now-timedelta(days=q.days)
    for b,k in pairs:
        for (x,_),(y,end) in zip(q.periods,q.periods[1:]):
            out.append(Comparison(b,k,x,y,cells.get((b,k,x),Counts()),cells.get((b,k,y),Counts()),
                                  end<cutoff.date()))
    # Among growth + decline pairs, prefer the largest percentage-point drop.
    return sorted(out,key=lambda r:(not r.slipped,r.pp is None,r.delta<=0,r.pp or 0,-r.delta,r.area,r.name,r.first))


PACE = re.compile(
    r"跟得上|跟上|跟不上|追得上|赶上|结案率|办结率|处理进度|处理速度|处理能力|是否落后|"
    r"keep(?:ing)? (?:up|pace)|fall(?:ing)? behind|kept (?:pace|up)|clos(?:ure|ing) rates?|"
    r"closed within|within \d+ days.*clos|timely clos", re.I)
WAIT = re.compile(
    r"请求量不多|量(?:不大|不多|少|小|很低|偏低)|小众|冷门|低量|拖很久|容易积压|low[- ](?:volume|demand)|"
    r"(?:few|fewer|rare|infrequent|uncommon|less common|small volume|low count).*?(?:open|wait|unresolved|delay)|"
    r"long waits", re.I)


def matches(text):
    return bool(PACE.search(text) or WAIT.search(text) or
                re.search(r"样本(?:太少|量|不足)|small samples|minimum sample",text,re.I))


def windows(text,today):
    t=text.lower()
    rolling=re.search(r"(?:过去|最近|近|past|last)\s*(\d+)\s*(?:天|days?)",t)
    rel=re.search(multi.REL,t)
    if re.search(r"20\d\d\s*[-/年]\s*\d{1,2}\s*[-/月]\s*\d{1,2}",t):
        span=a.periods("compare "+t,today)
        if len(span)!=1:
            raise a.QueryError(a.WHEN)
        start,end=span[0]
    elif rolling:
        start,end=today-DAY*int(rolling[1]),today-DAY
    elif rel:
        token=rel[1] or rel[2]
        n=int(token) if token.isdigit() else multi.WORDS[token]
        if not 1<=n<=120:
            raise a.QueryError(a.WHEN)
        start,end=a.shift(today,-n),a.shift(today,0)-DAY
    elif multi.MONTH.search(t):
        parts=[]
        for hit in multi.MONTH.finditer(t):
            month=int(hit[2] or hit[6] or multi.MONTHS[hit[3]])
            if not 1<=month<=12:
                raise a.QueryError(a.WHEN)
            parts.append((hit[1] or hit[4] or hit[5],month))
        if len(parts)>2:
            raise a.QueryError(a.WHEN)
        year=next((y for y,m in parts if y),None)
        dates=sorted(date(int(y or year or today.year-(m>=today.month)),m,1) for y,m in parts)
        if dates[0].year<2020 or dates[-1]>=a.shift(today,0) or len(set(dates))!=len(dates):
            raise a.QueryError(a.WHEN)
        if len(dates)==2 and not re.search(r"至|到|through|\bto\b|\bfrom\b.*?–",t):
            return tuple(multi.period(d) for d in dates)
        start,end=dates[0],multi.period(dates[-1])[1]
    elif re.search(r"上个月|上月|last month",t):
        start,end=multi.period(a.shift(today,-1))
    elif re.search(r"20\d\d|上周|今年|去年|本月|last year|this month|last week",t):
        raise a.QueryError(a.WHEN)
    else:
        start,end=a.shift(today,-6),a.shift(today,0)-DAY
    if not date(2020,1,1)<=start<=end<=today:
        raise a.QueryError(a.WHEN)
    return tuple((max(start,d),min(end,multi.period(d)[1])) for d in a.months(start,end))


def question_count(text):
    words=dict(zip("one two three four five six seven eight nine ten".split(),range(1,11)))
    words.update(zip("一二三四五六七八九十",range(1,11)))
    words["两"]=2
    match=re.search(
        r"(\d+|[一二两三四五六七八九十]+)\s*(?:件事|[条个项点]\s*(?:最值得追问的|跟进|追问的?)?(?:问题|事项|建议|追问|重点)|[条个项点](?=[。！？,.!?]|$))"
        r"|\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:(?:top|key|most important|priority)\s+)?(?:follow[- ]?up[s]?\s*)?(?:questions?|issues?|things?|items?|priorities|points?)\b",text,re.I)
    if not match:
        return 1
    token=(match[1] or match[2]).lower()
    n=int(token) if token.isdigit() else words.get(token,0)
    if not 1<=n<=10:
        raise a.QueryError("请指定 1 到 10 条追问。 Choose 1–10 follow-up questions.")
    return n


def priorities(rows,n):
    # Prefer distinct borough/category pairs, then other observed months.
    first,other,seen=[],[],set()
    for row in rows:
        if row.pp is None:
            continue
        key=row.area,row.name
        (other if key in seen else first).append(row)
        seen.add(key)
    return tuple((first+other)[:n])


def plan(text,today):
    """Ask the local model to classify and bind the grounded slots in this question only."""
    t=text.lower()
    areas=a.locations(t)
    if not areas:
        if not re.search(r"全市|纽约市|五个区|五区|citywide|all (?:five )?boroughs|\bnyc\b",t):
            raise a.QueryError("请写明行政区或全市。 Specify boroughs or citywide.")
        areas=api.BOROUGHS
    periods=windows(text,today)
    names=multi.categories(text)
    if "违停" in t and "Illegal Parking" not in names:
        names+=("Illegal Parking",)
    if re.search(r"(?:施工|飞机|工业|交通)噪|(?:construction|traffic|aircraft) noise",t):
        raise a.QueryError("请使用明确的官方类别名称。 Specify official category names.")
    zh=bool(re.search("[一-鿿]|in chinese",t)) and not re.search("英语|英文|in english",t)
    # Exclude creation-window numbers from the observation threshold.
    clean=re.sub(r"(?:过去|最近|近|past|last)\s*\d+\s*(?:天|days?)","",t)
    day=re.search(r"(\d+)\s*[- ]?(?:天|days?\b)",clean)
    sample=re.search(r"(?:样本(?:量|数)?|minimum sample(?: size)?|min(?:imum)?)[^0-9,，。]{0,12}(\d+)|(?:至少|少于|at least|fewer than)\s*(\d+)\s*(?:个|条)?\s*(?:有效)?(?:样本|samples?|requests?|cases?)",t)
    count=re.search(r"(?:每(?:个)?区|各区|各|前|top|show|return|give me)\s*(?:给我|选|取|列出|the)?\s*(\d+|[一二两三四五六七八九十]|one|two|three|four|five|six|ten)|(?:\b)(\d+|one|two|three|four|five|six|ten)\s+(?:categories )?(?:per|for each) borough",t)
    nums={**multi.WORDS,"一":1,"one":1,"two":2,"ten":10}
    n=(count[1] or count[2]) if count else "2"
    limit=int(n) if n.isdigit() else nums[n]
    if PACE.search(t):
        limit=2
    days=int(day[1]) if day else 30
    minimum=int(sample[1] or sample[2]) if sample else 30
    if not 1<=days<=3650 or not 1<=minimum<=10000000 or not 1<=limit<=100:
        raise a.QueryError("请检查天数、最小样本和每区数量。 Check days, sample size and result limit.")
    slot={"areas":list(areas),"categories":list(names),"range":[str(periods[0][0]),str(periods[-1][1])],
          "days":days,"minimum":minimum,"limit":limit,"lang":"zh" if zh else "en"}
    if PACE.search(t):
        slot["questions"]=question_count(t)
    # Each string encodes one validated list, so a small model cannot duplicate
    # or drop an area when constrained decoding does not enforce uniqueItems.
    encoded={k:(" | ".join(v) or "all") if isinstance(v,list) else str(v) for k,v in slot.items()}
    # A model cannot override an unambiguous intent, even on a typed question.
    kinds=[key for key,rx in (("wait",WAIT),("pace",PACE)) if rx.search(text)] or ["pace","wait"]
    fields={"kind":a.choose(kinds),**{k:a.choose([v]) for k,v in encoded.items()}}
    prompt=("Classify the analysis and extract filters. pace = 处理跟上了吗, are closures keeping up with rising requests? "
            "wait = 量少但拖很久, find low-volume categories with long waits. "
            "Use the grounded lists in order. all means no category filter. Return JSON.")
    raw=ai.structured(prompt,json.dumps([text,encoded],ensure_ascii=False),a.schema(fields))
    if not isinstance(raw,dict) or raw.get("kind") not in ("pace","wait") or any(raw.get(k)!=v for k,v in encoded.items()):
        raise a.QueryError("模型未能确认筛选条件。 Could not validate model filters.")
    kind=kinds[0] if len(kinds)==1 else raw["kind"]
    if kind=="pace" and len(periods)<2:
        raise a.QueryError("请提供至少两个月。 Choose at least two months.")
    return Plan(kind,tuple(raw["areas"].split(" | ")),
                () if raw["categories"]=="all" else tuple(raw["categories"].split(" | ")),
                periods,int(raw["days"]),int(raw["minimum"]),int(raw["limit"]),raw["lang"]=="zh",int(raw.get("questions",1)) if "questions" in encoded else 1)


def pct(v):
    if v is None:
        return "N/A"
    return f"{100*float(v):.4f}".rstrip("0").rstrip(".")+"%"


def points(v):
    if v is None:
        return "—"
    if 0<abs(v)<0.0001:
        return "<0.0001" if v>0 else "−<0.0001"
    return f"{float(v):+.4f}".rstrip("0").rstrip(".") if v else "0"


def message(q,records):
    """Qwen composes one line from verified statement options. It cannot author counts."""
    if q.kind=="pace":
        choices={}
        for i,r in enumerate(records,1):
            label=f"{r.area} · {r.name} · {r.first:%Y-%m} → {r.second:%Y-%m}"
            missed=r.after.sample-r.after.hits
            if q.zh:
                rate=f"变化 {points(r.pp)} 个百分点" if r.pp else "持平"
                fact=f"{label}，请求量变化 {r.delta:+,} 条，{q.days} 天内结案率{rate}。"
                options=[f"对未按期结案的 {missed:,} 条请求，哪个处理环节耗时最长？" if missed else "哪些处理措施有助于维持按期结案表现？",
                         "高峰周的结案表现与其他周有何差异？" if r.delta>0 else "不同街区的按期结案表现是否一致？"]
            else:
                fact=f"{label} · Requests {r.delta:+,}, {q.days}-day closure rate {points(r.pp)} pp. "
                options=[f"Which step took longest for the {missed:,} cases outside the window?" if missed else "Which practices helped sustain on-time closure?",
                         "How did peak weeks compare with other weeks?" if r.delta>0 else "How consistent were closure rates across neighborhoods?"]
            if i==2:
                options=(["不同街区的按期结案率相差多少？","两个月中，哪些处理环节的耗时变化最大？"] if q.zh else
                         ["How much did on-time closure vary across neighborhoods?","Which step changed most in duration between these months?"])
            elif i==3:
                options=(["能否按工作日和周末分别核查按期结案率？","两个月的结案耗时中位数分别是多少？"] if q.zh else
                         ["How did weekday and weekend closure rates compare?","What was the median time to close in each month?"])
            choices[f"q{i}"]={key:fact+value for key,value in zip(("A","B"),options)}
        raw=ai.structured("For each comparison choose the more useful agency question, A or B. Vary the questions when appropriate.",
                          json.dumps(choices,ensure_ascii=False),a.schema({key:a.choose(["A","B"]) for key in choices}))
        if not isinstance(raw,dict) or any(raw.get(key) not in ("A","B") for key in choices):
            raise a.QueryError("Model response could not be verified.")
        return [options[raw[key]] for key,options in choices.items()]
    else:
        b,k,v=records[0]
        facts=dict(area=b,category=k,eligible=v.sample,long_open=v.hits,days=q.days,groups=len(records))
        options=([f"{b} 的 {k} 有 {v.sample:,} 条符合条件的请求，其中 {v.hits:,} 条至今未结案，占 {pct(v.rate)}。",
                  f"{b} 的 {k} 在该区低量类别中长期未结案比例最高，达到 {pct(v.rate)}（{v.hits:,}/{v.sample:,}）。"] if q.zh else
                 [f"In {b}, {v.hits:,} of {v.sample:,} eligible {k} requests are still open ({pct(v.rate)}).",
                  f"{k} ranks first among the lower-volume categories in {b} at {pct(v.rate)} still open ({v.hits:,}/{v.sample:,})."])
    raw=ai.structured("Choose one precise agency follow-up question for pace or one concise takeaway for waits. Use only the verified formulations.",
                      json.dumps(facts,ensure_ascii=False),a.schema({"line":a.choose(options)}))
    if not isinstance(raw,dict) or raw.get("line") not in options:
        raise a.QueryError("Model response could not be verified.")
    return raw["line"]
