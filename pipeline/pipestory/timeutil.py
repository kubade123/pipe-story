"""Time helpers. Storage is naive UTC; `story_date` is the local day under the
configured day start (default 04:00). Mirrors collector/src/timeutil.rs."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

WEBKIT_EPOCH = datetime(1601, 1, 1)


def webkit_to_utc(us: int) -> datetime:
    """Chrome `visit_time`: microseconds since 1601-01-01 UTC -> naive UTC."""
    return WEBKIT_EPOCH + timedelta(microseconds=int(us))


def utc_to_webkit(dt: datetime) -> int:
    d = dt - WEBKIT_EPOCH
    return (d.days * 86_400 + d.seconds) * 1_000_000 + d.microseconds


def parse_utc(s: str) -> datetime:
    """'2026-11-27T02:00:00Z' -> naive UTC datetime."""
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def fmt_utc(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


_OFFSET = re.compile(r"^([+-])(\d{2}):(\d{2})$")


@dataclass(frozen=True)
class Tz:
    """'system' (OS local time), 'UTC', or a fixed offset '+07:00'."""

    offset: timedelta | None  # None = system

    @staticmethod
    def parse(s: str) -> "Tz":
        t = (s or "").strip()
        if t == "" or t.lower() == "system":
            return Tz(None)
        if t.lower() in ("utc", "z"):
            return Tz(timedelta(0))
        m = _OFFSET.match(t)
        if not m or int(m.group(2)) > 23 or int(m.group(3)) > 59:
            raise ValueError(f'timezone must be "system", "UTC" or "+HH:MM", got {s!r}')
        sign = 1 if m.group(1) == "+" else -1
        return Tz(sign * timedelta(hours=int(m.group(2)), minutes=int(m.group(3))))

    def to_local(self, utc: datetime) -> datetime:
        if self.offset is None:
            return utc.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
        return utc + self.offset

    def from_local(self, local: datetime) -> datetime:
        if self.offset is None:
            return local.astimezone(timezone.utc).replace(tzinfo=None)
        return local - self.offset

    def label(self) -> str:
        if self.offset is None:
            return "system"
        total = int(self.offset.total_seconds()) // 60
        sign = "+" if total >= 0 else "-"
        return f"{sign}{abs(total) // 60:02d}:{abs(total) % 60:02d}"


def parse_day_start(s: str) -> time:
    m = re.match(r"^(\d{2}):(\d{2})$", (s or "").strip())
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError(f'day_start must be "HH:MM", got {s!r}')
    return time(int(m.group(1)), int(m.group(2)))


@dataclass(frozen=True)
class Clock:
    tz: Tz
    day_start: time

    def story_date(self, utc: datetime) -> date:
        ds = timedelta(hours=self.day_start.hour, minutes=self.day_start.minute)
        return (self.tz.to_local(utc) - ds).date()

    def bounds(self, d: date) -> tuple[datetime, datetime]:
        """UTC [start, end) of story day d."""
        start = self.tz.from_local(datetime.combine(d, self.day_start))
        end = self.tz.from_local(datetime.combine(d + timedelta(days=1), self.day_start))
        return start, end

    def today(self, now_utc: datetime | None = None) -> date:
        now = now_utc or datetime.now(timezone.utc).replace(tzinfo=None)
        return self.story_date(now)
