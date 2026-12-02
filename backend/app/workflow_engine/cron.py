"""
workflow_engine/cron.py
=======================
Five-field cron expressions for the schedule trigger, in a named time zone.

    minute hour day-of-month month day-of-week      e.g. "0 9 * * mon-fri"

Each field takes *, numbers, ranges (1-5), steps (*/15, 0-30/10), lists (1,15)
and names (jan-dec, sun-sat). Day of week 0 and 7 are both Sunday. As in
classic cron, when both day fields are restricted a day matches either.
Aliases: @hourly, @daily, @weekly, @monthly, @yearly.

Times are wall-clock times in the zone: a time skipped by a daylight-saving
change doesn't fire that day, and a repeated time fires once.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import FrozenSet, List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MIN_INTERVAL_S = 5 * 60

ALIASES = {"@hourly": "0 * * * *", "@daily": "0 0 * * *", "@midnight": "0 0 * * *",
           "@weekly": "0 0 * * 0", "@monthly": "0 0 1 * *", "@yearly": "0 0 1 1 *", "@annually": "0 0 1 1 *"}
MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun",
                                          "jul", "aug", "sep", "oct", "nov", "dec"])}
DAYS = {d: i for i, d in enumerate(["sun", "mon", "tue", "wed", "thu", "fri", "sat"])}


class CronError(ValueError):
    pass


@dataclass(frozen=True)
class Cron:
    minutes: FrozenSet[int]
    hours: FrozenSet[int]
    days: FrozenSet[int]            # day of month
    months: FrozenSet[int]
    weekdays: FrozenSet[int]        # 0 = Sunday
    days_any: bool
    weekdays_any: bool

    def day_matches(self, d: date) -> bool:
        if d.month not in self.months:
            return False
        dom = d.day in self.days
        dow = (d.isoweekday() % 7) in self.weekdays
        if self.days_any and self.weekdays_any:
            return True
        if self.days_any:
            return dow
        if self.weekdays_any:
            return dom
        return dom or dow


def _field(text: str, lo: int, hi: int, names: Optional[dict], label: str) -> FrozenSet[int]:
    out = set()
    for part in text.lower().split(","):
        if not part:
            raise CronError(f"Empty value in the {label} field.")
        step = 1
        if "/" in part:
            part, step_s = part.split("/", 1)
            if not step_s.isdigit() or int(step_s) == 0:
                raise CronError(f"'{step_s}' isn't a valid step in the {label} field.")
            step = int(step_s)
        if part == "*":
            start, end = lo, hi
        elif "-" in part:
            a, b = part.split("-", 1)
            start, end = _value(a, names, label), _value(b, names, label)
        else:
            start = _value(part, names, label)
            end = hi if step > 1 else start
        if not (lo <= start <= hi and lo <= end <= hi) or start > end:
            raise CronError(f"The {label} field must be between {lo} and {hi}.")
        out.update(range(start, end + 1, step))
    return frozenset(out)


def _value(s: str, names: Optional[dict], label: str) -> int:
    if names and s in names:
        return names[s]
    if not s.isdigit():
        raise CronError(f"'{s}' isn't a valid value in the {label} field.")
    return int(s)


def parse(expr: str) -> Cron:
    expr = ALIASES.get(expr.strip().lower(), expr.strip())
    parts = expr.split()
    if len(parts) != 5:
        raise CronError("Use five fields: minute hour day-of-month month day-of-week, e.g. '0 9 * * mon-fri'.")
    minute, hour, dom, month, dow = parts
    weekdays = _field(dow, 0, 7, DAYS, "day-of-week")
    if 7 in weekdays:
        weekdays = (weekdays - {7}) | {0}
    return Cron(
        minutes=_field(minute, 0, 59, None, "minute"), hours=_field(hour, 0, 23, None, "hour"),
        days=_field(dom, 1, 31, None, "day-of-month"), months=_field(month, 1, 12, MONTHS, "month"),
        weekdays=frozenset(weekdays), days_any=dom == "*", weekdays_any=dow == "*",
    )


def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise CronError(f"'{name}' isn't a time zone. Use a name like Europe/London or Asia/Kolkata.")


def next_after(cron: Cron, tz_name: str, after: datetime) -> Optional[datetime]:
    """The first fire time strictly after `after` (aware), in UTC. None if none within 5 years."""
    tz = zone(tz_name)
    local = after.astimezone(tz)
    day = local.date()
    hours, minutes = sorted(cron.hours), sorted(cron.minutes)
    for _ in range(366 * 5):
        if cron.day_matches(day):
            for h in hours:
                for m in minutes:
                    wall = datetime(day.year, day.month, day.day, h, m, tzinfo=tz)
                    # Skip wall times that don't exist (spring forward): they don't survive a round trip
                    if wall.astimezone(timezone.utc).astimezone(tz).replace(tzinfo=None) != wall.replace(tzinfo=None):
                        continue
                    if wall > after:
                        return wall.astimezone(timezone.utc)
        day += timedelta(days=1)
    return None


def upcoming(cron: Cron, tz_name: str, after: datetime, n: int) -> List[datetime]:
    out, t = [], after
    for _ in range(n):
        nxt = next_after(cron, tz_name, t)
        if nxt is None:
            break
        out.append(nxt)
        t = nxt
    return out


def check(expr: str, tz_name: str, now: Optional[datetime] = None) -> Cron:
    """Parse and check the schedule can run: a real time zone, a future time, not too often."""
    cron = parse(expr)
    zone(tz_name)
    now = now or datetime.now(timezone.utc)
    times = upcoming(cron, tz_name, now, 6)
    if not times:
        raise CronError("This schedule never runs.")
    gaps = [(b - a).total_seconds() for a, b in zip(times, times[1:])]
    if gaps and min(gaps) < MIN_INTERVAL_S:
        raise CronError("Schedules can run at most every 5 minutes.")
    return cron
