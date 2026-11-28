"""
Helpers for writing numbered log rows (HealthSafetyLog, and AuthenticationLog too).
"""

import sqlite3
from datetime import datetime, timezone
from threading import RLock

from . import log_chain, logs_interaction

LOG_LOCK = RLock()


# next free log number (max + 1)
def next_log_number() -> int:
    return logs_interaction.next_health_safety_log_number()


# write a log row, retrying if another writer took the number first
def write_safety_log(writer, make_log, next_number=next_log_number, attempts=5) -> None:
    with LOG_LOCK:
        for attempt in range(attempts):
            number = next_number()
            try:
                writer(make_log(number))
            except sqlite3.IntegrityError:
                if attempt == attempts - 1:
                    raise
                continue
            _extend_chain(writer, number)
            return


# Add the new row to the hash chain.
def _extend_chain(writer, number: int) -> None:
    if getattr(writer, "__module__", None) != logs_interaction.__name__:
        return
    table = "AuthenticationLog" if writer in logs_interaction.AUTH_LOG_WRITERS else "HealthSafetyLog"
    log_chain.record(table, number)


# combine date time together bc database stores them separately
def log_time(log) -> datetime:
    value = datetime.fromisoformat(f"{log.date}T{log.time}")
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
