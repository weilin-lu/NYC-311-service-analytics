"""NYC 311 queries. All date parameters are New York calendar dates."""
from datetime import date, datetime, timedelta
from nyc311.data import case_times

import requests

URL = "https://data.cityofnewyork.us/resource/erm2-nwe9.json"
NY = case_times.NY
BOROUGHS = ("Bronx", "Brooklyn", "Manhattan", "Queens", "Staten Island")
PAGE_SIZE = 25
FIELDS = ("unique_key", "created_date", "complaint_type", "borough", "agency", "status")


class APIError(Exception):
    pass


def default_dates(now=None):
    today = (now or datetime.now(NY)).astimezone(NY).date()
    return today - timedelta(days=30), today - timedelta(days=1)


def where(start: date, end: date, borough: str | None = None):
    if start > end:
        raise ValueError("Start date must be on or before end date.")
    if borough is not None and borough not in BOROUGHS:
        raise ValueError("Unknown borough.")
    stop = end + timedelta(days=1)
    clause = f"created_date >= '{start}T00:00:00' AND created_date < '{stop}T00:00:00'"
    if borough:
        clause += f" AND borough = '{borough.upper()}'"
    return clause


def _get(**params):
    try:
        response = requests.get(URL, params={"$" + k: v for k, v in params.items()},
                                timeout=(7, 90))
        response.raise_for_status()
        rows = response.json()
    except requests.RequestException as exc:
        raise APIError("NYC Open Data could not be reached or returned an error.") from exc
    if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
        raise APIError("NYC Open Data returned an unexpected response.")
    return rows


def category_counts(start: date, end: date, borough: str | None = None):
    """All groups feed the dropdown, exact total (including nulls), and ranking."""
    clause = where(start, end, borough)
    counts = {}
    while True:
        rows = _get(select="complaint_type,count(*) as n", where=clause,
                    group="complaint_type", order="n DESC, complaint_type ASC",
                    limit=1000, offset=len(counts))
        for row in rows:
            name = row.get("complaint_type")
            if name in counts or not str(row.get("n")).isdigit():
                raise APIError("Invalid category counts from NYC Open Data.")
            counts[name] = int(row["n"])
        if len(rows) < 1000:
            return counts


def details(start: date, end: date, borough: str | None = None,
            category: str | None = None, page: int = 1, *, missing_category=False):
    if page < 1 or not isinstance(page, int):
        raise ValueError("Page must be a positive integer.")
    clause = where(start, end, borough)
    if missing_category:
        clause += " AND complaint_type IS NULL"
    elif category is not None:
        clause += " AND complaint_type = '" + category.replace("'", "''") + "'"
    rows = _get(select=",".join(FIELDS), where=clause,
                order="created_date DESC, unique_key DESC",
                limit=PAGE_SIZE, offset=(page - 1) * PAGE_SIZE)
    if any(not row.get("unique_key") or not row.get("created_date") for row in rows):
        raise APIError("Incomplete records from NYC Open Data.")
    return rows


def category_clause(names):
    if not names:
        return ""
    values = ", ".join("'" + name.replace("'", "''") + "'" for name in names)
    return f" AND complaint_type IN ({values})"


def groups(select, group, clause):
    """Page through aggregate rows in stable order. Failures never return partial data."""
    offset = 0
    while True:
        rows = _get(select=select, group=group, order=group, where=clause,
                    limit=1000, offset=offset)
        yield from rows
        if len(rows) < 1000:
            return
        offset += len(rows)


def monthly(start, end, areas, names):
    """Map (borough, first day of month) to counts. None represents the whole city."""
    return _time_counts(start, end, areas, names, daily=False)


def daily(start, end, areas, names):
    """Daily aggregates for calendar weeks, including clipped first/last weeks."""
    return _time_counts(start, end, areas, names, daily=True)


def _time_counts(start, end, areas, names, daily):
    clause = where(start, end)
    if not areas or any(a not in BOROUGHS for a in areas) and areas != (None,):
        raise ValueError("Unknown borough")
    city = areas == (None,)
    if not city:
        clause += " AND borough IN (" + ",".join(f"'{a.upper()}'" for a in areas) + ")"
    clause += category_clause(names)
    bucket = "date_trunc_ymd(created_date)" if daily else "date_trunc_ym(created_date)"
    group = ("" if city else "borough,") + bucket
    lower = start if daily else start.replace(day=1)
    result = {}
    for row in groups(group + " as month_start,count(*) as n", group, clause):
        try:
            key = (None if city else row["borough"].title(), date.fromisoformat(row["month_start"][:10]))
            if (key[0] not in areas or key in result or (not daily and key[1].day != 1)
                    or not lower <= key[1] <= end or not str(row["n"]).isdigit()):
                raise ValueError
            result[key] = int(row["n"])
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            raise APIError("Invalid trend data from NYC Open Data.") from exc
    return result


def close_stats(start, end, borough, names, *, closed_only=False):
    """Return valid count and mean local wall-clock hours, without fetching individual rows."""
    from decimal import Decimal, InvalidOperation

    clause = (where(start, end, borough) + category_clause(names) +
              (f" AND {case_times.CLOSED}" if closed_only else "") +
              f" AND {case_times.VALID}")
    # Floating timestamps cannot be subtracted in SoQL. Sum the within-month
    # components and restore the distance between month starts once per group.
    expr = "+".join(f"(date_extract_{f}(closed_date)-date_extract_{f}(created_date))*{scale}"
                    for f, scale in (("d", 86400), ("hh", 3600), ("mm", 60), ("ss", 1)))
    group = "date_trunc_ym(created_date),date_trunc_ym(closed_date)"
    select = ("date_trunc_ym(created_date) as a,date_trunc_ym(closed_date) as b,"
              f"sum({expr}) as seconds,count(*) as n")
    count, seconds = 0, Decimal(0)
    for row in groups(select, group, clause):
        try:
            a, b = (case_times.parse(row[k]).date() for k in ("a", "b"))
            n = int(row["n"])
            span = Decimal(row["seconds"]) + (b - a).days * 86400 * n
            if not span.is_finite() or span < 0 or n < 1:
                raise ValueError
            seconds += span
            count += n
        except (KeyError, ValueError, TypeError, InvalidOperation) as exc:
            raise APIError("Invalid closing times from NYC Open Data.") from exc
    return count, float(seconds / count / 3600) if count else None


def borough_categories(start, end):
    """All borough/category cells, including unassigned records for city rankings."""
    group = "borough,complaint_type"
    cells = {}
    for row in groups(group + ",count(*) as n", group, where(start,end)):
        key = (row.get("borough"), row.get("complaint_type"))
        if not all(k is None or isinstance(k,str) for k in key) or key in cells or not str(row.get("n")).isdigit():
            raise APIError("Invalid borough breakdown from NYC Open Data.")
        cells[key] = int(row["n"])
    return cells
