"""One closure policy for Socrata floating timestamps and raw 311 rows."""
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
# Socrata's date columns are typed. A non-null timestamp is comparable on
# the server, so metrics can use the same boundary without fetching all rows.
CLOSED = "upper(status) = 'CLOSED'"
VALID = "closed_date IS NOT NULL AND closed_date >= created_date"
INVALID = f"(closed_date < created_date OR ({CLOSED} AND closed_date IS NULL))"


def parse(value):
    if isinstance(value, datetime):
        stamp = value
    else:
        text = str(value).strip()
        try:
            stamp = datetime.fromisoformat(text)
        except ValueError:
            for fmt in ("%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %H:%M:%S"):
                try:
                    return datetime.strptime(text, fmt)
                except ValueError:
                    continue
            raise
    if stamp.tzinfo is not None:
        stamp = stamp.astimezone(NY).replace(tzinfo=None)
    return stamp


@dataclass(frozen=True)
class Timing:
    created: datetime | None
    issue: str | None
    hours: float | None


def check(row):
    is_closed = (row.get("status") or "").upper() == "CLOSED"
    created = None
    try:
        created = parse(row.get("created_date"))
        raw = row.get("closed_date")
        if raw is None or not str(raw).strip():
            return Timing(created, "Missing closed date" if is_closed else None, None)
        closed = parse(raw)
    except (ValueError, OverflowError):
        return Timing(created, "Unparseable timestamp", None)
    if closed < created:
        return Timing(created, "Closed before created", None)
    hours = (closed-created).total_seconds()/3600 if is_closed else None
    return Timing(created, None, hours)
