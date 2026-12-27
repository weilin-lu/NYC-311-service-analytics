"""Monthly Ask AI comparisons. No model-generated filters or arithmetic."""
import calendar
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import product
import re

from nyc311.analytics import analysis311 as a
from nyc311.data import api
from nyc311.analytics import changes as c

EXAMPLE = "比较过去 6 个完整月 Brooklyn、Queens 和 Manhattan 的住宅噪音、街道噪音和非法停车请求。哪个月变化最大？主要集中在哪些区和类别？"
REL = (r"(?:last|past|previous)\s+(\d+|three|four|five|six|twelve)\s+(?:(?:full|complete|calendar)\s+)*months"
       r"|(?:过去|最近|近)\s*(\d+|十二|[二两三四五六七八九十])\s*个?(?:完整的?)?(?:自然)?月")
WORDS = dict(zip("二三四五六七八九十", range(2,11)), 两=2, 十二=12,
             three=3, four=4, five=5, six=6, twelve=12)
MONTHS = {calendar.month_name[i].lower():i for i in range(1,13)}
MONTH = re.compile(r"(?:(20\d\d)\s*(?:年|-)\s*)?(?<!\d)(\d{1,2})\s*月(?!\s*\d+\s*日)"
                   r"|\b("+"|".join(MONTHS)+r")\b(?:\s+(20\d\d))?|\b(20\d\d)-(\d\d)\b(?!-)")


@dataclass(frozen=True)
class Request:
    areas: tuple
    names: tuple
    months: tuple
    pair: tuple = ()


def categories(text):
    # Match full official names before shorter overlapping aliases.
    t = text.lower()
    matches = []
    for label in (*a.CATALOG, *a.LABELS):
        if label == "Noise" or len(label)<3:
            continue
        pattern = r"(?<![a-z])"+re.escape(label.lower())+r"(?![a-z])"
        for hit in re.finditer(pattern,t):
            if label in a.HEAT_NAMES and text[hit.start():hit.end()] != label:
                continue
            matches.append((hit.start(),hit.end(),a.category_names(a.LABELS.get(label,label))))
    for hit in re.finditer(r"(?<![a-z])heat/hot water(?![a-z])",t):
        if text[hit.start():hit.end()] not in a.HEAT_NAMES:
            matches.append((hit.start(),hit.end(),a.HEAT_NAMES))
    for hit in re.finditer(a.HEAT_PATTERN,t):
        matches.append((hit.start(),hit.end(),a.HEAT_NAMES))
    for hit in re.finditer(r"噪[音声]类?|\bnoise\b",t):
        matches.append((hit.start(),hit.end(),a.NOISE))
    end = 0
    names = []
    for start,stop,labels in sorted(matches,key=lambda x:(x[0],-x[1])):
        if start>=end:
            names.extend(labels)
            end=stop
    return tuple(dict.fromkeys(names))


def parse(text,today,applied,previous=None):
    t=text.lower()
    if re.search(a.CLOSE+r"|中位数|结案率|response time|median|\btop\b|类别排名",t):
        return None
    areas=a.locations(t)
    rel=re.search(REL,t)
    explicit=list(MONTH.finditer(t))
    if not rel and not explicit and not re.search(r"上个月|last month",t):
        return None
    names=categories(text)
    # Resolve only a bare month follow-up. Never silently inherit an unrecognized topic.
    follow=False
    if previous and not areas and not names and len(explicit)==2 and c.why(text):
        rest=MONTH.sub("",t)
        if not re.sub(r"为什么|为何|相比|比|上升|上涨|增加|下降|减少|下跌|变化|了|请求量|why|did|requests?|rise|fall|increase|decrease|in|compared (?:to|with)|from|to|than|[\s,，?？。]", "",rest):
            areas,names=previous.areas,previous.names
            follow=True
    biggest=re.search(r"变化最大|最大变化|波动最大|largest|biggest|most change|changed (?:the )?most|最大增幅",t)
    multi=len(areas)>2 or (len(names)>1 and names not in (a.NOISE,a.HEAT_NAMES))
    if previous and biggest and rel and not areas and not names and not re.search(r"全市|citywide|纽约市",t):
        if re.fullmatch(r"[？?，, 。]*(哪个月变化最大|which month changed (?:the )?most)[？?，, 。]*",re.sub(REL,"",t)):
            areas,names=previous.areas,previous.names
    if not (follow or multi or biggest or len(explicit)>2 or
            (len(areas)>1 and c.why(text)) or
            (len(areas)==2 and rel and names and not re.search(r"哪个区|which borough|who had",t)) or
            (rel and (c.why(text) or not re.search(a.SIX,t))) or
            (len(explicit)==2 and (len(areas)>1 or re.search(r"月\s*比(?!较)|\bvs\b|than|compared (?:to|with)|through|至|到",t)))):
        return None
    if re.search(r"(?:飞机|交通|建筑|施工|工业)噪|\b(?:traffic|construction|aircraft|industrial) noise",t):
        raise a.QueryError(a.CLARIFY)
    if not names:
        if not multi and not biggest:
            return None
        raise a.QueryError(a.CLARIFY)
    if not areas and applied and not re.search(r"全市|citywide|\bnyc\b",t):
        areas=(applied,)
    if not areas:
        raise a.QueryError("请指定行政区。 Specify at least one borough.")
    start=a.shift(today,0)
    months=()
    if rel:
        token=rel[1] or rel[2]
        n=int(token) if token.isdigit() else WORDS[token]
        if not 2<=n<=(today.year-2020)*12+today.month-1:
            raise a.QueryError(a.WHEN)
        months=tuple(a.shift(start,i) for i in range(-n,0))
    dates=[]
    years=[int(h[1] or h[4] or h[5]) for h in explicit if h[1] or h[4] or h[5]]
    for hit in explicit:
        m=int(hit[2] or hit[6] or MONTHS[hit[3]])
        if not 1<=m<=12:
            raise a.QueryError(a.WHEN)
        y=hit[1] or hit[4] or hit[5]
        year=int(y) if y else years[0] if years else today.year-int(m>=today.month)
        d=date(year,m,1)
        if d>=start or year<2020:
            raise a.QueryError(a.WHEN)
        dates.append(d)
    if not dates and not rel and re.search(r"上个月|last month",t):
        dates=[a.shift(start,-1)]
    if len(dates)==1 and c.why(text):
        dates.insert(0,a.shift(dates[0],-1))
    if len(set(dates))!=len(dates) or (dates and min(dates).year<2020):
        raise a.QueryError(a.WHEN)
    if follow and set(dates)<=set(previous.months):
        months=previous.months
    if not months and dates:
        months=tuple(a.months(min(dates),max(dates)))
        if len(dates)>2 and len(set(dates))!=len(months):
            raise a.QueryError("请提供连续月份。 Please specify consecutive months.")
    if len(months)<2 or not set(dates)<=set(months):
        raise a.QueryError(a.WHEN)
    pair=()
    if len(dates)==2 and not biggest and not re.search(r"至|到|\bthrough\b|(?<!compared )\bto\b",t):
        pair=tuple(sorted(dates))
        if len(explicit)==2 and re.search(r"比(?!较)|\bthan\b|compared (?:to|with)",t[explicit[0].end():explicit[1].start()]):
            pair=tuple(reversed(dates))
    return Request(areas,names,months,pair)


def period(d):
    return d,a.shift(d,1)-timedelta(days=1)


def fetch(q):
    if not set(q.areas)<=set(api.BOROUGHS) or not set(q.names)<=set(a.CATALOG) or not q.areas or not q.names:
        raise ValueError("Invalid selection")
    where=api.where(q.months[0],period(q.months[-1])[1])
    where+=" AND borough IN ("+",".join("'"+b.upper()+"'" for b in q.areas)+")"+api.category_clause(q.names)
    group="borough,complaint_type,date_trunc_ym(created_date)"
    result={}
    for row in api.groups(group+" as month_start,count(*) as n",group,where):
        try:
            key=(date.fromisoformat(row["month_start"][:10]),row["borough"].title(),row["complaint_type"])
            if (key[0] not in q.months or key[1] not in q.areas or key[2] not in q.names
                    or key in result or not str(row["n"]).isdigit()):
                raise ValueError
            result[key]=int(row["n"])
        except (KeyError,AttributeError,TypeError,ValueError) as exc:
            raise api.APIError("Invalid monthly breakdown") from exc
    # Fill empty cells only after every API page succeeded.
    return {k:result.get(k,0) for k in product(q.months,q.areas,q.names)}


def aggregate(cells):
    borough,category,total=Counter(),Counter(),Counter()
    for (d,b,k),n in cells.items():
        borough[d,b]+=n
        category[d,k]+=n
        total[d]+=n
    return borough,category,total


def largest(total):
    dates=sorted(total)
    return max(zip(dates,dates[1:]),key=lambda p:abs(total[p[1]]-total[p[0]]))


def breakdown(cells,x,y):
    rows=[(b,k,v,cells[y,b,k],cells[y,b,k]-v) for (d,b,k),v in cells.items() if d==x]
    return sorted(rows,key=lambda r:-abs(r[-1]))
