"""Grounded Ask AI tasks. Only Python constructs NYC Open Data filters."""
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
import json
import re

from nyc311.analytics import analysis311 as a
from nyc311.data import api
from nyc311.analytics import cases
from nyc311.data import case_times
from nyc311.analytics import changes
from nyc311.analytics import multi

EXAMPLES = (
    "列出 Brooklyn 过去 90 天创建、目前仍未结案且已超过 30 天的住宅噪音请求，先给我最久的 10 条。",
    "Queens 最近哪些请求类别值得先核查？找出请求量比上个月增加、同时还有长期未结案请求的类别。",
    "给我一份 Brooklyn 上个月的英文社区会议简报，写三条重点和两个值得跟进的问题。",
)
ENGLISH = (
    "List the 10 oldest residential noise requests created in Brooklyn in the past 90 days and still open for over 30 days.",
    "Which categories should Queens review first? Show increases since last month with long-open requests.",
    "Write a community brief in English for Brooklyn last month with three findings and two follow-up questions.",
)
TITLES = {"follow":"Follow-up List","review":"Review Priorities","brief":"Community Brief"}
SOURCE="https://data.cityofnewyork.us/d/erm2-nwe9"


@dataclass(frozen=True)
class Task:
    kind: str
    area: str | None
    current: tuple
    baseline: tuple | None
    names: tuple = ()
    days: int = 30
    limit: int = 10
    zh: bool = True
    strict: bool = False


def intent(t):
    if re.search(r"简报|社区会议|\bbrief(?:ing)?\b|community (?:meeting|report)",t):
        return "brief"
    if re.search(r"核查|优先|排查|prioriti[ez]|review first|priority review|should (?:we|i) review|prioritize|review priorities|categories.*(?:review|long.open)|类别.*未结案",t):
        return "review"
    if re.search(r"跟进|未结案|未关闭|未办结|未解决|未处理|未结单|没结案|未办完|follow[ -]?up|still open|long.open|oldest|unresolved|not (?:yet )?closed|open (?:311 )?requests",t):
        return "follow"


def periods(t,today,kind):
    last=a.shift(today,-1)
    rolling=re.search(r"(?:过去|最近|近|past|last|previous)\s*(\d+)\s*(?:天|days?)",t)
    full_dates=re.findall(r"20\d\d\s*[-/年]\s*\d{1,2}\s*[-/月]\s*\d{1,2}",t)
    if re.search(r"最近两个完整自然月|last two (?:complete )?months",t) and kind!="follow":
        return multi.period(last),multi.period(a.shift(last,-1))
    if full_dates:
        spans=sorted(a.periods("compare "+t,today))
    elif rolling:
        spans=[(today-timedelta(days=int(rolling[1])),today-timedelta(days=1))]
    elif multi.MONTH.search(t):
        spans=list(changes.month_dates(t,today))
        # A range of full months is one creation window for a list, two points for a review.
        if kind!="follow" and len(spans)==1 and spans[0][0].month!=spans[0][1].month:
            spans=[multi.period(d.replace(day=1)) for d in spans[0]]
    elif re.search(r"本月|这个月|this month",t):
        spans=[(a.shift(today,0),today)]
    elif re.search(r"上个月|上月|last month|previous month|最近两个完整自然月|last two (?:complete )?months",t):
        spans=[multi.period(last)]
    elif re.search(r"20\d\d|今年|去年|上周|last week|yesterday|昨天|过去\s*\d+\s*个月",t):
        raise a.QueryError(a.WHEN)
    else:
        spans=[cases.default_range(datetime.combine(today,datetime.min.time(),api.NY)) if kind=="follow" else multi.period(last)]
    if not all(date(2020,1,1)<=s<=e<=today for s,e in spans):
        raise a.QueryError(a.WHEN)
    if kind=="follow":
        return (spans[0][0],spans[-1][1]),None
    current=spans[-1]
    base=spans[0] if len(spans)>1 else multi.period(a.shift(current[0],-1))
    if base[1]>=current[0] or base[0].year<2020:
        raise a.QueryError(a.WHEN)
    return current,base


def parse(text,today,applied=None,model=False):
    t=text.lower()
    kind=intent(t)
    if not kind:
        return None
    areas=a.locations(t)
    if len(areas)>1:
        raise a.QueryError("请选择一个行政区。 Select one borough.")
    area=areas[0] if areas else None if re.search(r"全市|纽约市|citywide|\bnyc\b",t) else applied
    zh=bool(re.search("[一-鿿]|in chinese|mandarin",t)) and not re.search("英文|英语|in english",t)
    if kind=="brief":
        if re.search(r"中文|汉语|\b(?:chinese|mandarin)\b",t):
            zh=True
        elif re.search(r"英文|英语|\benglish\b",t):
            zh=False
    current,base=periods(t,today,kind)
    names=()
    if kind=="follow":
        label=a.category(t,text)
        names=a.NOISE if label==a.GROUP else () if label==a.ALL else a.category_names(label)
    stripped=re.sub(r"(?:过去|最近|近|past|last|previous)\s*\d+\s*(?:天|days?)","",t)
    age=re.search(r"(\d+)\s*(?:天|days?\b)",stripped)
    days=int(age[1]) if age else 30
    strict=bool(re.search(r"(?:超过|大于|over|more than|longer than|>)\s*\d+\s*(?:天|days?)",stripped))
    size=re.search(r"(?<!\d)(?!311\s*(?:requests|条))(\d+)\s*(?:条|个请求|件|(?:oldest|longest|requests|records)\b)|(?:top|first|oldest|limit|show|list)\s+(?!311\b)(\d+)\b",t)
    limit=int(size[1] or size[2]) if size and kind=="follow" else 10
    if not 1<=limit<=1000 or not 1<=days<=3650:
        raise a.QueryError("条数须为 1–1000，天数须为 1–3650。 Use 1–1000 rows and 1–3650 days.")
    task=Task(kind,area,current,base,names,days,limit,zh,strict)
    if model:
        return extract(text,task)
    return task


def extract(text,q):
    """Give Qwen grounded options. Prefer explicit user values over an inconsistent response."""
    fields={"task":a.choose(TITLES),"area":a.choose([q.area or "Citywide","inherit"]),
            "category":a.choose([" + ".join(q.names) or "All","unspecified"]),
            "language":a.choose(["zh","en"]),"threshold":a.choose([str(q.days),"default"]),
            "rows":a.choose([str(q.limit),"default"]),"dates":a.choose(["explicit","relative","default"])}
    raw=a.ai.structured("Identify task (follow for oldest open records, review for priority categories, brief for a meeting), filters and output language. Use only the provided options. No calculations.",text,a.schema(fields))
    if not isinstance(raw,dict) or any(raw.get(k) not in v["enum"] for k,v in fields.items()):
        raise a.QueryError("Invalid extraction")
    if raw["task"]!=q.kind:
        raise a.QueryError("Ambiguous task")
    # Map validated model slots back to their grounded values. An omitted slot
    # cannot broaden a filter given explicitly in the question.
    names={fields["category"]["enum"][0]:q.names,"unspecified":q.names}
    if raw["language"]!=("zh" if q.zh else "en"):
        raise a.QueryError("Conflicting output language")
    return Task(raw["task"],q.area if raw["area"] in ("inherit","Citywide") else raw["area"],
                q.current,q.baseline,names[raw["category"]],
                int(raw["threshold"]) if raw["threshold"]!="default" else q.days,
                int(raw["rows"]) if raw["rows"]!="default" else q.limit,
                raw["language"]=="zh",q.strict)


def clause(q,now):
    return (api.where(*q.current,q.area)+api.category_clause(q.names)+" AND "+
            cases.open_condition(q.days,now,inclusive=not q.strict))


def too_recent(q,now):
    earliest=datetime.combine(q.current[0],datetime.min.time())
    cutoff=now-timedelta(days=q.days)
    return earliest>=cutoff if q.strict else earliest>cutoff


def follow(q,now):
    if too_recent(q,now):
        return []
    rows=api._get(select=",".join(api.FIELDS),where=clause(q,now),
                  order="created_date ASC,unique_key ASC",limit=q.limit)
    result=[]
    for row in rows:
        age,_=cases.classify(row,q.days,now)
        if age is None or age<q.days or (q.strict and now-case_times.parse(row["created_date"])<=timedelta(days=q.days)):
            raise api.APIError("Unexpected open request data.")
        result.append(dict(row,age=age))
    return result


def long_counts(q,now):
    if too_recent(q,now):
        return {}
    result={}
    for r in api.groups("complaint_type,count(*) as n","complaint_type",clause(q,now)):
        if not str(r.get("n")).isdigit():
            raise api.APIError("Invalid open count.")
        result[r.get("complaint_type")]=int(r["n"])
    return result


def priorities(base,current,aged):
    rows=[(name,base.get(name,0),n,n-base.get(name,0),aged[name])
          for name,n in current.items() if name and n>base.get(name,0) and aged.get(name,0)>0]
    return sorted(rows,key=lambda r:(-r[4],-r[3],r[0]))


def drill(q,name):
    return replace(q,kind="follow",baseline=None,names=(name,))


def span(pair):
    return " – ".join(map(str,pair))


def findings(q,base,current,aged,now):
    start,end=q.current
    scope=f"{q.area or 'Citywide'} · {span(q.current)}"
    total,prior=sum(current.values()),sum(base.values())
    facts={}
    if total or prior:
        facts["volume"]=(f"{scope} 创建 {total:,} 条请求，基期 {span(q.baseline)} 为 {prior:,} 条，净变化 {total-prior:+,} 条。" if q.zh else
            f"{scope} had {total:,} requests, compared with {prior:,} in {span(q.baseline)} (net change {total-prior:+,}).")
    top=max((k for k in current if k and current[k]),key=current.get,default=None)
    if top:
        facts["category"]=(f"{scope} 请求最多的类别为 {top}，共 {current[top]:,} 条。" if q.zh else
            f"{scope} recorded {current[top]:,} requests for {top}, the most reported category.")
    if total and aged is not None and not too_recent(q,now):
        n=sum(aged.values())
        op=("超过" if q.strict else "至少") if q.zh else ("more than" if q.strict else "at least")
        facts["open"]=(f"{scope} 创建的请求中，{n:,} 条截至查询时仍未结案，且已{op} {q.days} 天。" if q.zh else
            f"Of requests created in {scope}, {n:,} were still open for {op} {q.days} days at the time of this query.")
    return facts


def organize(facts,zh,model):
    if not facts:
        return [],[]
    checks={"open":"哪些部门可以更新长期未结案请求的进度？" if zh else "Which agencies can provide updates on long-open requests?",
            "category":"上报最多的类别集中在哪些街区？" if zh else "Which neighborhoods account for the most reports in the leading category?",
            "volume":"哪些类别对两期总量的变化影响最大？" if zh else "Which categories contributed most to the change between periods?"}
    keys=list(facts)
    questions=[checks[k] for k in reversed(keys)][:2]
    if model:
        schema=a.schema({"lead":a.choose(keys),"next":a.choose(keys+["none"]),
                         "questions":{"type":"array","minItems":len(questions),"maxItems":len(questions),"items":{"type":"string"}}})
        prompt=("Organize verified facts for a community meeting. Select the lead and next distinct fact IDs. "
                "Ask actionable next steps for the community. Do not ask for facts already given. Use fewer than twelve words per question, no dates or quantities. "
                "No numbers, causes, outside claims or preamble. End each question with a question mark. Write in "+("Chinese." if zh else "English."))
        raw=a.ai.structured(prompt,json.dumps(facts,ensure_ascii=False),schema)
        if not isinstance(raw,dict) or raw.get("lead") not in keys or raw.get("next") not in keys+["none"]:
            raise a.QueryError("Invalid brief")
        qs=raw.get("questions")
        if not isinstance(qs,list) or len(qs)!=len(questions):
            raise a.QueryError("Invalid questions")
        keys=list(dict.fromkeys(k for k in (raw["lead"],raw["next"],*keys) if k in facts))
        # Treat model output as untrusted. Keep safe questions and fill rejected
        # slots from reviewed prompts tied to the selected facts.
        accepted=[]
        for item in qs:
            if not isinstance(item,str):
                continue
            item=item.strip()
            if (item.endswith(("?","？")) and len(item)<=200 and
                not re.search(r"[\d%\n]|month.end|end of|月末|月底|截至|how many|多少",item,re.I) and bool(re.search("[一-鿿]",item))==zh
                and re.search(r"如何|哪些|哪个|应|能否|是否|怎样|哪里|跟进|\b(?:should|can|could|would|agencies|agency|neighborhoods|actions|steps|resources|locations|follow|support|address|improve|review)\b",item,re.I)
                and item not in accepted):
                accepted.append(item)
        questions=list(dict.fromkeys(accepted+[checks[k] for k in keys]))[:len(questions)]
    return [facts[k] for k in keys],questions
