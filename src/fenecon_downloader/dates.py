from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class ZonedSchedule:
    timezone: str
    run_time: str

    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    def parse_run_time(self) -> time:
        hour_text, minute_text = self.run_time.split(":", 1)
        return time(hour=int(hour_text), minute=int(minute_text))

    def target_date(self, now: datetime | None = None) -> date:
        current = now.astimezone(self.zone()) if now else datetime.now(self.zone())
        return (current.date() - timedelta(days=1))

    def next_run_after(self, now: datetime | None = None) -> datetime:
        current = now.astimezone(self.zone()) if now else datetime.now(self.zone())
        run_clock = self.parse_run_time()
        candidate = datetime.combine(current.date(), run_clock, tzinfo=self.zone())
        if candidate <= current:
            candidate += timedelta(days=1)
        return candidate


def target_date_strings(target: date) -> list[str]:
    return [
        target.isoformat(),
        target.strftime("%d.%m.%Y"),
        target.strftime("%d/%m/%Y"),
    ]


def date_range(start: date, end: date) -> list[date]:
    if start > end:
        return []
    days = (end - start).days
    return [start + timedelta(days=offset) for offset in range(days + 1)]
