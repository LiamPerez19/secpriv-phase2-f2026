"""UTC normalization shared by the dosing engine and database adapter."""
from datetime import datetime, timedelta, timezone


# next moment after now whose time is time_of_day
def next_time_of_day(now: datetime, time_of_day: str) -> datetime:
    parts = [int(part) for part in time_of_day.split(":")]
    hour, minute, second = parts[0], parts[1], parts[2] if len(parts) > 2 else 0
    due = now.replace(hour=hour, minute=minute, second=second, microsecond=0) # time of day
    return due if due >= now else due + timedelta(days=1) # next day


def as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
