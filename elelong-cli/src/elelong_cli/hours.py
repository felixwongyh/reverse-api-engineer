"""The portal closes nightly, 20:00-06:00 Malaysian time ("Dari 8.00 malam hingga 6.00 pagi")."""

from __future__ import annotations

from datetime import datetime, timedelta

CLOSE_HOUR = 20
OPEN_HOUR = 6
MALAYSIA_OFFSET = timedelta(hours=8)


def now() -> datetime:
    """Current Malaysian time as a naive datetime, matching what the portal returns."""
    return datetime.utcnow() + MALAYSIA_OFFSET


def is_closed(moment: datetime | None = None) -> bool:
    moment = moment or now()
    return moment.hour >= CLOSE_HOUR or moment.hour < OPEN_HOUR


def next_open(moment: datetime | None = None) -> datetime:
    moment = moment or now()
    if moment.hour < OPEN_HOUR:
        return moment.replace(hour=OPEN_HOUR, minute=5, second=0, microsecond=0)
    tomorrow = moment + timedelta(days=1)
    return tomorrow.replace(hour=OPEN_HOUR, minute=5, second=0, microsecond=0)


def seconds_until_open(moment: datetime | None = None) -> float:
    moment = moment or now()
    if not is_closed(moment):
        return 0.0
    return max(0.0, (next_open(moment) - moment).total_seconds())
