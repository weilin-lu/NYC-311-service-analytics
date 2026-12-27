"""Service Performance: local floating timestamps and aggregate NYC Open Data queries."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from nyc311.data import api
from nyc311.data import case_times

OPEN = ("OPEN", "IN PROGRESS", "ASSIGNED", "PENDING", "STARTED")
FLAGS = ("All flags", "Long-open requests", "Timestamp issues")
THRESHOLDS = (30, 60, 90)


def default_range(now):
    today = now.astimezone(api.NY).date()
    return today - timedelta(days=90), today - timedelta(days=1)


def counts_by_status(rows):
    closed = active = unknown = 0
    for row in rows:
        status = (row.get("status") or "").upper()
        n = int(row["n"])
        if status == "CLOSED":
            closed += n
        elif status in OPEN:
            active += n
        else:
            unknown += n
    return closed, active, unknown


def status_counts(start, end, area, names=()):
    return counts_by_status(api.groups("status,count(*) as n", "status", api.where(start,end,area) + api.category_clause(names)))


def agencies(start, end, area):
    group = "agency,complaint_type"
    totals = Counter()
    categories = defaultdict(Counter)
    for row in api.groups(group + ",count(*) as n",group,api.where(start,end,area)):
        agency = row.get("agency") or "Unspecified"
        totals[agency] += int(row["n"])
        if row.get("complaint_type"):
            categories[agency][row["complaint_type"]] += int(row["n"])
    return [(name, totals[name], sorted(categories[name], key=lambda c:(-categories[name][c],c)))
            for name in sorted(totals,key=lambda a:(-totals[a],a))]


def open_condition(days, as_of, *, inclusive=False):
    cutoff = (as_of - timedelta(days=days)).isoformat(timespec="milliseconds")
    values = ",".join(f"'{s}'" for s in OPEN)
    op = "<=" if inclusive else "<"
    return f"(upper(status) IN ({values}) AND created_date {op} '{cutoff}')"


def flag_filter(start, end, area, kind, days, as_of, names=()):
    if kind not in FLAGS or days not in THRESHOLDS:
        raise ValueError("Invalid flag filter")
    overdue = open_condition(days, as_of)
    issues = case_times.INVALID
    condition = {FLAGS[0]: f"({overdue} OR {issues})", FLAGS[1]: overdue, FLAGS[2]: issues}
    return api.where(start,end,area) + api.category_clause(names) + " AND " + condition[kind]


def flag_count(clause):
    rows = api._get(select="count(*) as n", where=clause)
    if len(rows)!=1 or not str(rows[0].get("n")).isdigit():
        raise api.APIError("Invalid flagged request count.")
    return int(rows[0]["n"])


def flagged(clause, page):
    if page < 1:
        raise ValueError("Invalid page")
    return api._get(select=",".join((*api.FIELDS,"closed_date")), where=clause,
                    order="created_date,unique_key",limit=api.PAGE_SIZE,
                    offset=(page-1)*api.PAGE_SIZE)


def classify(row, days, as_of):
    status = (row.get("status") or "").upper()
    timing = case_times.check(row)
    elapsed = as_of - timing.created if status in OPEN and timing.created is not None else None
    labels = []
    if elapsed is not None and elapsed > timedelta(days=days):
        labels.append(f"Open {days}+ days")
    if timing.issue:
        labels.append(timing.issue)
    return elapsed.days if elapsed is not None else None, labels
