"""Monthly change analysis. All grouping keys and query expressions are fixed here."""
from collections import Counter
from datetime import date, timedelta
import calendar
import re

from nyc311.analytics import analysis311 as a
from nyc311.data import api

WHY = r"为什么|为何|怎么回事|原因|缘故|何故|\bwhy\b|\b(?:reasons?|causes?|caused|drove|driving|explain)\b"
DIMENSIONS = {
    "time": "date_extract_dow(created_date),date_extract_hh(created_date)",
    "zip": "incident_zip",
    "detail": "descriptor",
}
DAYS = ("Sunday","Monday","Tuesday","Wednesday","Thursday","Friday","Saturday")
SLOTS = ("00:00–05:59","06:00–11:59","12:00–17:59","18:00–23:59")
UNKNOWN = "Unknown"


def why(question):
    return bool(re.search(WHY, question.lower()))


def full_month(period):
    start,end = period
    return start.day==1 and end==a.shift(start,1)-timedelta(days=1)


def supported(plan, today):
    return (plan.kind=="compare_dates" and len(plan.areas)==1 and plan.areas[0] in api.BOROUGHS
            and (plan.names==a.HEAT_NAMES or (len(plan.names)==1 and plan.names[0] in a.CATALOG))
            and len(plan.periods)==2
            and all(full_month(p) and date(2020,1,1)<=p[0]<=p[1]<today for p in plan.periods)
            and plan.periods[0][0]<plan.periods[1][0])


def month_dates(text,today):
    # Unqualified months refer to the most recent completed occurrence.
    t = text.lower()
    if re.search(r"\d\s*月\s*\d{1,2}\s*[日号]|\b(?:last|past)\s+\d+\s+days|过去\s*\d+\s*天",t):
        raise a.QueryError(a.WHEN)
    if not re.search(r"20\d{2}",t):
        months = [int(m) for m in re.findall(r"(?<!\d)(\d{1,2})\s*月",t)]
        if not months:
            names = {calendar.month_name[i].lower():i for i in range(1,13)}
            months = [names[m] for m in re.findall(r"\b("+"|".join(names)+r")\b",t)]
        if months:
            if len(months)>2 or len(set(months))!=len(months) or not all(1<=m<=12 for m in months):
                raise a.QueryError(a.WHEN)
            dates=[]
            for m in months:
                start=date(today.year-(m>=today.month),m,1)
                dates.append((start,a.shift(start,1)-timedelta(days=1)))
            return tuple(sorted(dates))
    return tuple(sorted(a.periods("compare "+t,today)))


def parse(question,today,applied,selected=None):
    """Return None for existing flows. Never need model access to recover a known month pair."""
    t=question.lower()
    direct=why(question)
    if not direct and not re.search(a.COMPARE,t):
        return None
    if re.search(a.CLOSE+r"|首次响应|中位数|结案率|response time|median|处理效率",t):
        if direct:
            raise a.QueryError("仅支持分析请求数量变化。 Only request volume changes are supported.")
        return None
    zh=bool(re.search("[一-鿿]",question))
    areas=a.locations(t)
    city=re.search(r"\b(?:citywide|nyc|new york city)\b|全市|纽约市",t)
    area=areas[0] if len(areas)==1 else (applied if not areas and not city else None)
    try:
        label=selected or a.category(t,question)
    except a.QueryError:
        label=None
    try:
        dates=month_dates(t,today)
    except a.QueryError:
        dates=()
    if not direct and (len(dates)!=2 or not all(map(full_month,dates)) or
                       (len(areas)>1 or label not in a.SINGLE_LABELS) and re.search(r"20\d\d",t)):
        return None
    if direct and len(dates)==1 and full_month(dates[0]):
        first=dates[0][0]
        dates=((a.shift(first,-1),first-timedelta(days=1)),dates[0])
    missing=[]
    if area not in api.BOROUGHS:
        missing.append("一个行政区" if zh else "one borough")
    if label not in a.SINGLE_LABELS:
        missing.append("一个官方请求类别（如住宅噪音）" if zh else "one official category (e.g. Noise - Residential)")
    if (len(dates)!=2 or dates[0]==dates[1] or not all(full_month(p) and
            date(2020,1,1)<=p[0]<=p[1]<today for p in dates)):
        missing.append(("一个或两个已结束的自然月" if direct else "两个已结束的自然月") if zh else
                       ("one or two completed calendar months" if direct else "two completed calendar months"))
    if missing:
        if not direct and re.search(r"20\d\d",t):
            return None
        raise a.QueryError("请补充"+"、".join(missing)+"。" if zh else "Please specify "+", ".join(missing)+".")
    return a.Plan("compare_dates",(area,),dates,a.category_names(label),not areas)


def measures(periods,totals):
    base,new=totals
    delta=new-base
    days=[(end-start).days+1 for start,end in periods]
    return dict(base=base,new=new,delta=delta,pct=100*delta/base if base else None,
                days=days,daily=[x/d for x,d in zip(totals,days)])


def grouped(query,period,dimension):
    group=DIMENSIONS[dimension]
    fields=("date_extract_dow(created_date) as weekday,date_extract_hh(created_date) as hour"
            if dimension=="time" else group)
    where=api.where(*period,query.areas[0])+api.category_clause(query.names)
    counts=Counter()
    for row in api.groups(fields+",count(*) as n",group,where):
        try:
            if dimension=="time":
                key=UNKNOWN
                if row.get("weekday") is not None and row.get("hour") is not None:
                    day,hour=int(row["weekday"]),int(row["hour"])
                    if not 0<=day<=6 or not 0<=hour<=23:
                        raise ValueError
                    key=DAYS[day]+" "+SLOTS[hour//6]
            else:
                key=str(row.get(group) or "").strip() or UNKNOWN
                if dimension=="detail" and query.names==a.HEAT_NAMES and key!=UNKNOWN:
                    key=key.upper()
            if not str(row["n"]).isdigit():
                raise ValueError
            counts[key]+=int(row["n"])
        except (KeyError,TypeError,ValueError) as exc:
            raise api.APIError("Invalid grouped result") from exc
    return dict(counts)


def differences(base,new,direction):
    rows=[]
    for key in base.keys() | new.keys():
        x,y=base.get(key,0),new.get(key,0)
        rows.append(dict(group=key,base=x,new=y,delta=y-x))
    return sorted(rows,key=lambda r: (r["delta"] if direction<0 else
                  -r["delta"] if direction>0 else -abs(r["delta"]),r["group"]))


def collect(query,totals,fetch=grouped,progress=None):
    data,errors={},{}
    for i,dim in enumerate(DIMENSIONS):
        if progress:
            progress(i,dim)
        try:
            pair=[fetch(query,p,dim) for p in query.periods]
            if tuple(sum(group.values()) for group in pair)!=tuple(totals):
                errors[dim]="mismatch"
                continue
            data[dim]=differences(*pair,totals[1]-totals[0])
            if data[dim] and all(r["group"]==UNKNOWN for r in data[dim]):
                errors[dim]="missing"
        except api.APIError as exc:
            errors[dim]="invalid" if "Invalid" in str(exc) else "api"
    return data,errors


