"""Validated analytics plans and arithmetic, independent of Streamlit."""
import calendar
from dataclasses import dataclass
from datetime import date, timedelta
import json
from pathlib import Path
import re

from nyc311.data import api
from nyc311.ai import nyc311_qwen as ai
from nyc311.ai.nyc311_qwen import QueryError

EXAMPLES = (
    "Compare noise complaints in Brooklyn and Queens over the past 6 months. Which borough has more complaints, and what is the trend?",
    "对比过去 6 个月 Brooklyn 和 Queens 的噪音类 311 请求。哪个区更多？每月趋势怎样？",
    "比较 Brooklyn 在 2026 年 10 月和 11 月的住宅噪音请求量",
    "What was the average time to close Noise - Residential requests in Queens last month?",
)
CATALOG = tuple(json.loads((Path(__file__).resolve().parents[1] / "data" / "categories.json").read_text(encoding="utf8")))
NOISE = tuple(c for c in CATALOG if "noise" in c.lower())
HEAT_LABEL = "Heat and hot water"
HEAT_NAMES = tuple(c for c in CATALOG if c.casefold()=="heat/hot water")
SINGLE_LABELS = (*CATALOG, HEAT_LABEL)


def category_names(label):
    # Keep exact official selections distinct, but include both spellings for the common name.
    return HEAT_NAMES if label == HEAT_LABEL else (label,)


HEAT_PATTERN = r"(?:供暖|供热|暖气|采暖)\s*(?:和|及|与|或|、|/|／|&)?\s*热水|热水\s*(?:和|及|与|或|、|/|／|&)\s*(?:供暖|供热|暖气|采暖)|(?<![a-z])heat(?:ing)?\s*(?:and|or|&)\s*hot water(?![a-z])"
LABELS = {"住宅噪音": "Noise - Residential", "住宅噪声": "Noise - Residential",
          "residential noise": "Noise - Residential", "商业噪音": "Noise - Commercial",
          "车辆噪音": "Noise - Vehicle", "公园噪音": "Noise - Park",
          "街道噪音": "Noise - Street/Sidewalk", "街道噪声": "Noise - Street/Sidewalk",
          "人行道噪音": "Noise - Street/Sidewalk", "street noise": "Noise - Street/Sidewalk",
          "非法停车": "Illegal Parking", "违规停车": "Illegal Parking",
          "违章停车": "Illegal Parking", "违法停车": "Illegal Parking",
          "违停": "Illegal Parking", "堵塞车道": "Blocked Driveway"}
UNSUPPORTED = ("Try comparing two boroughs or two periods, or ask for average time to close. "
               "请比较两个区、同一区的两个时间段，或查询平均结案耗时。")
CLARIFY = "Please specify an official request category. 请明确类别，例如 Noise - Residential，或选择下方类别。"
WHEN = "Use a clear date range or two calendar months. 请注明明确的日期范围，或要比较的两个自然月。"
SIX = r"(?:past|last|previous)\s+(?:6|six)\s+(?:(?:full|complete|calendar)\s+)*months|(?:过去|最近|近)\s*[六6]\s*个?(?:完整的?)?(?:自然)?月"
CLOSE = r"time to close|closure time|time to resolution|how long.*(?:close|resolve)|resolution time|processing time|结案|处理时长|处理耗时|多久.*办结"
COMPARE = r"compare|comparison|versus|\bvs\b|对比|比较|哪个区"
TREND = r"trends?|monthly|by month|趋势|每月|按月|逐月"
ALL = "All categories"
GROUP = "Noise group"


@dataclass(frozen=True)
class Plan:
    kind: str
    areas: tuple
    periods: tuple
    names: tuple
    inherited: bool = False
    grain: str = "Monthly"


def shift(d, n):
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return date(y, m + 1, 1)


def months(start, end):
    d = start.replace(day=1)
    while d <= end:
        yield d
        d = shift(d, 1)


def periods(text, today):
    t = text.lower()
    relative = [(SIX, 6), (r"last month|previous month|上个?月", 1),
                (r"(?:last|past) 30 days|(?:过去|最近|近)\s*(?:30|三十)\s*天", 0)]
    found = [n for pattern,n in relative if re.search(pattern,t)]
    years = re.findall(r"(?<!\d)20\d\d(?!\d)", t)
    if found:
        if len(found) != 1 or years:
            raise QueryError(WHEN)
        n = found[0]
        if not n:
            return ((today - timedelta(days=30), today - timedelta(days=1)),)
        return ((shift(today,-n), shift(today,0) - timedelta(days=1)),)
    if not years:
        raise QueryError(WHEN)
    try:
        days = [date(int(y),int(m),int(d)) for y,m,d in re.findall(
            r"(20\d\d)\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*(\d{1,2})(?:日|号)?",t)]
        if days:
            if len(days) == 4 and re.search(COMPARE,t):
                return ((days[0],days[1]),(days[2],days[3]))
            if len(days) in (1,2) and len(years)==len(days):
                return ((days[0],days[-1]),)
            raise QueryError(WHEN)
        parts = re.findall(r"(?:(20\d\d)\s*年\s*)?(\d{1,2})\s*月",t)
        if not parts:
            parts = re.findall(r"(20\d\d)-(\d\d)\b",t)
        if not parts:
            names = {calendar.month_name[i].lower():i for i in range(1,13)}
            parts = [(y,names[m]) for m,y in re.findall(r"\b("+"|".join(names)+r")\b\s*(20\d\d)?",t)]
        if not 1 <= len(parts) <= 2:
            raise QueryError(WHEN)
        firsts = [date(int(y or years[0]), int(m),1) for y,m in parts]
        if len(parts)==2 and re.search(r"\bthrough\b|\bto\s+(?!close)|至|到", t):
            return ((firsts[0],shift(firsts[1],1)-timedelta(days=1)),)
        if len(parts)==2 and not re.search(COMPARE,t):
            raise QueryError(WHEN)
        return tuple((d, shift(d,1)-timedelta(days=1)) for d in firsts)
    except ValueError as exc:
        raise QueryError(WHEN) from exc


def locations(t):
    hits = sorted((t.index(alias),area) for alias,area in ai.ALIASES.items()
                  if alias in t and area != ai.CITY)
    return tuple(dict.fromkeys(area for _,area in hits))


def category(t, original):
    mapped = {name for alias,name in LABELS.items() if alias in t}
    if re.search(HEAT_PATTERN, t):
        mapped.add(HEAT_LABEL)
    if len(mapped)>1:
        raise QueryError(CLARIFY)
    if re.search(r"\b(?:aircraft|airplane|traffic|construction|loud|subway|dog|industrial) noise|(?:飞机|交通|建筑|施工|工业)噪",t):
        raise QueryError(CLARIFY)
    if mapped:
        return mapped.pop()
    # Longest exact official name first. Preserve separate historical spellings.
    hits = [c for c in CATALOG if len(c)>2 and c != "Noise" and
            re.search(r"(?<![a-z])"+re.escape(c.lower())+r"(?![a-z])",t)]
    if hits:
        name = max(hits,key=len)
        if any(c.casefold() not in name.casefold() for c in hits):
            raise QueryError(CLARIFY)
        matches = [c for c in hits if c.casefold()==name.casefold()]
        if len(matches)>1:
            exact = [c for c in matches if c in original]
            if len(exact)!=1:
                raise QueryError(CLARIFY)
            return exact[0]
        return name
    if re.search(r"""["'“]noise["'”]""",t):
        return "Noise"
    if re.search(r"noise\s*[-–]",t):
        raise QueryError(CLARIFY)
    if re.search(r"\bnoise\b|噪[音声]",t):
        return GROUP
    return ALL


def advanced(question):
    t = question.lower()
    if re.search(r"\btop\b|类别排名|类别前|哪.{0,3}类最多|最常见的类别",t) and not re.search(SIX,t):
        return False
    return bool(re.search("|".join((SIX,CLOSE,TREND,COMPARE,r"噪|noise|供暖|供热|暖气|热水|hot water|complaints?|投诉|类请求|关于|有关|category of|requests for")),t)
                or any(alias in t for alias in LABELS)
                or any(len(c)>3 and c.lower() in t for c in CATALOG))


def schema(fields):
    return {"type":"object", "properties":fields, "required":list(fields), "additionalProperties":False}


def choose(values):
    return {"type":"string", "enum":list(dict.fromkeys(values))}


def extract_plan(question, area_options, label, spans):
    """Qwen only sees grounded candidates. Never interpolate model output into SoQL."""
    fields = {"kind":choose(["compare_areas","compare_dates","trend","total","close","unsupported"]),
              "areas":{"type":"array","items":choose(area_options),"minItems":len(area_options),
                       "maxItems":len(area_options)},
              "category":choose([label,"unclear"]),
              "dates":choose([spans,"unclear"]), "grain":choose(["month","period"])}
    prompt = """Parse an English or Chinese NYC 311 question. Return structured fields only.
Use compare_areas for two boroughs including a monthly trend, compare_dates for two time windows,
close for average time to close, trend for a single series, total for a count.
Use the grounded candidate dates and areas below. Noise complaints or 噪音类 = Noise group.
If a category is mentioned but not covered by the candidate, use unclear.
Use month for trends and area comparisons. Do not calculate counts."""
    return ai.structured(prompt, json.dumps(dict(question=question,areas=area_options,
                         category=label,dates=spans),ensure_ascii=False),schema(fields))


def plan(question, today, applied, model=False, selected=None):
    t = question.lower()
    if re.search(r"\b(?:closed requests|open requests|median|response time|response rate)\b|首次响应|中位数|结案率|已关闭",t):
        raise QueryError(UNSUPPORTED)
    dates = periods(t,today)
    if any(not date(2020,1,1)<=a<=b<=date(2100,12,31) for a,b in dates) or len(set(dates))!=len(dates):
        raise QueryError(WHEN)
    explicit = locations(t)
    city = re.search(r"\b(nyc|citywide|new york city)\b|全市|纽约市",t)
    areas = explicit or (None if city else applied,)
    if len(areas)>2 or len(dates)*len(areas)>2 or any(x and x not in api.BOROUGHS for x in areas):
        raise QueryError(UNSUPPORTED)
    if re.search(CLOSE,t):
        if len(areas)*len(dates)>1:
            raise QueryError(UNSUPPORTED)
        kind = "close"
    elif len(dates)==2:
        kind = "compare_dates"
    elif len(areas)==2:
        kind = "compare_areas"
    elif re.search(COMPARE,t):
        raise QueryError("Specify two boroughs or two periods. 请明确两个区或两个时间段。")
    else:
        kind = "trend" if re.search(TREND+'|'+SIX,t) else "total"
    label = selected or category(t,question)
    if label not in (*SINGLE_LABELS,ALL,GROUP):
        raise QueryError(CLARIFY)
    if label==ALL and not selected:
        # Do not silently broaden an unknown complaint type to all requests.
        if re.search(r"complaints?|投诉|类请求|类的|有关|关于|\b(?:trash|potholes?|parking|rodents?|dogs?)\b",t):
            raise QueryError(CLARIFY)
    if model and not selected:
        area_names = [a or ai.CITY for a in areas]
        spans = " / ".join(f"{a} to {b}" for a,b in dates)
        raw = extract_plan(question, area_names, label, spans)
        if not isinstance(raw,dict) or raw.get("category")!=label:
            raise QueryError(CLARIFY)
        if raw.get("dates")!=spans:
            raise QueryError(WHEN)
        # The model often calls period comparisons trends. Explicit cardinality
        # disambiguates these operations after dates and areas have been checked.
        compatible = ("trend","compare_dates","compare_areas") if kind.startswith("compare") else (kind,)
        if (raw.get("kind") not in compatible
                or not isinstance(raw.get("areas"),list)
                or not all(isinstance(x,str) for x in raw["areas"])
                or sorted(raw["areas"])!=sorted(area_names)
                or raw.get("grain") not in ("month","period")):
            raise QueryError(UNSUPPORTED)
    names = NOISE if label==GROUP else () if label==ALL else category_names(label)
    return Plan(kind,areas,dates,names,not explicit and not city)


def intervals(start, end, grain):
    """Key and inclusive dates of each visible calendar bucket."""
    d = start
    while d <= end:
        if grain == "Daily":
            key, stop = d.isoformat(), d
        elif grain == "Weekly":
            key = (d - timedelta(days=d.weekday())).isoformat()
            stop = d + timedelta(days=6-d.weekday())
        elif grain == "Monthly":
            key = d.strftime("%Y-%m")
            stop = shift(d, 1) - timedelta(days=1)
        else:
            raise ValueError("Unknown interval")
        yield key, d, min(stop,end)
        d = stop + timedelta(days=1)


def trend(start, end, areas, names, grain):
    fetch = api.monthly if grain=="Monthly" else api.daily
    data = fetch(start, end, areas, names)
    periods = {k:0 for k,_,_ in intervals(start,end,grain)}
    result = {area or ai.CITY:periods.copy() for area in areas}
    for (area,day), count in data.items():
        if grain == "Weekly":
            day -= timedelta(days=day.weekday())
        key = day.strftime("%Y-%m") if grain=="Monthly" else day.isoformat()
        result[area or ai.CITY][key] += count
    return result


def compute(query):
    if query.kind=="close":
        return api.close_stats(*query.periods[0],query.areas[0],query.names)
    series = {}
    for start,end in query.periods:
        current = trend(start,end,query.areas,query.names,query.grain)
        if len(query.periods)>1:
            series[f"{start} – {end}"] = next(iter(current.values()))
        else:
            series.update(current)
    return series


def comparison(series):
    totals = {key:sum(row.values()) for key,row in series.items()}
    first, second = totals
    delta = totals[first] - totals[second]
    winner = first if delta>0 else second if delta<0 else None
    return totals, winner, abs(delta)


def summary_options(series, zh):
    """Give the model only fact-checked clauses, including tie/zero cases."""
    totals, winner, gap = comparison(series)
    other = next(k for k in totals if k!=winner)
    if not winner:
        leads = [f"两区各有 {totals[other]:,} 条请求，数量相同。" if zh else
                 f"Both boroughs had {totals[other]:,} requests each, a tie."]
    elif zh:
        leads = [f"{winner} 比 {other} 多 {gap:,} 条请求。",
                 f"{winner} 的请求更多，两区相差 {gap:,} 条。"]
    else:
        leads = [f"{winner} had {gap:,} more requests than {other}.",
                 f"{winner} recorded more requests, leading {other} by {gap:,}."]
    clauses = {"lead":leads}
    for i,(area,row) in enumerate(series.items()):
        first, last = next(iter(row)), next(reversed(row))
        peak = max(row,key=row.get)
        if len(row)==1:
            options = [f"{area} 在 {first} 有 {row[first]:,} 条请求。" if zh else
                       f"{area} recorded {row[first]:,} requests in {first}."]
        elif len(set(row.values()))==1:
            options = [f"{area} 每月均为 {row[first]:,} 条。" if zh else
                       f"{area} stayed at {row[first]:,} requests each month."]
        else:
            delta = row[last]-row[first]
            direction = ("增加" if delta>0 else "减少") if zh else ("up" if delta>0 else "down")
            change = (f"{direction} {abs(delta):,} 条" if zh else f"{direction} {abs(delta):,}") if delta else ("持平" if zh else "unchanged")
            if zh:
                options = [f"{area} 在 {peak} 达到峰值 {row[peak]:,} 条，{last} 较 {first} {change}。",
                           f"{area} 从 {first} 的 {row[first]:,} 条变为 {last} 的 {row[last]:,} 条，峰值出现在 {peak}。"]
            else:
                options = [f"{area} peaked at {row[peak]:,} in {peak} and ended {change} compared with {first}.",
                           f"{area} went from {row[first]:,} in {first} to {row[last]:,} in {last}, peaking in {peak}."]
        clauses[f"area{i}"] = options
    return clauses


def narrative(series, zh, model):
    options = summary_options(series,zh)
    if not model:
        return " ".join(v[0] for v in options.values())
    # Constrain generation to precomputed wording, so no extra numbers or causes
    # can enter the answer even if the local model disregards instructions.
    fields = {k:choose([str(i) for i in range(len(v))]) for k,v in options.items()}
    draft = ai.structured("Compose a three-sentence recap by choosing a zero-based sentence index "
                          "per field. Prefer concrete peaks and net changes without repetition.",
                          json.dumps(options,ensure_ascii=False), schema(fields))
    if not isinstance(draft,dict) or any(draft.get(k) not in fields[k]["enum"] for k in fields):
        raise QueryError("Invalid summary")
    return " ".join(v[int(draft[k])] for k,v in options.items())


def heat_matrix(counts):
    """Rank citywide, then use each borough's full volume as denominator."""
    from collections import Counter
    city = Counter()
    totals = Counter()
    for (area, category), count in counts.items():
        totals[area] += count
        if category:
            city[category] += count
    top = sorted(city, key=lambda name: (-city[name],name))[:10]
    matrix = {}
    for name in top:
        cells = {}
        for area in api.BOROUGHS:
            n = counts.get((area.upper(),name),0)
            total = totals[area.upper()]
            cells[area] = (n,n/total if total else None)
        matrix[name] = cells
    return matrix
