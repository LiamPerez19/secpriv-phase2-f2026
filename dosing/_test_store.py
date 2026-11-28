"""Legacy SQLite fixture for engine tests only. not application storage. Do not use. For testing only"""
from datetime import datetime, timedelta, timezone
import sqlite3
from typing import Any

from .models import Actor, BasalSchedule, Delivery, GlucoseReading, Role, Settings

# These queries may need to be changed when we get the database.


# Open the SQLite database and create any missing simulator tables.
def open_database(path: str) -> sqlite3.Connection:
    connection = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    try:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                id INTEGER PRIMARY KEY CHECK(id=1),
                max_bolus REAL NOT NULL,
                max_basal REAL NOT NULL,
                min_glucose REAL NOT NULL,
                max_glucose REAL NOT NULL,
                freshness_us INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS readings (
                at INTEGER PRIMARY KEY,
                glucose REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS deliveries (
                id INTEGER PRIMARY KEY,
                actor TEXT NOT NULL,
                role TEXT NOT NULL,
                kind TEXT NOT NULL,
                units REAL NOT NULL,
                at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS schedule (
                id INTEGER PRIMARY KEY CHECK(id=1),
                units REAL NOT NULL,
                due INTEGER NOT NULL
            );
            """
        )
    except Exception:
        connection.close()
        raise
    return connection


# Convert a datetime to the integer timestamp used in SQLite.
def to_timestamp(value: datetime) -> int:
    value = as_utc(value)
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    delta = value - epoch
    return (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds


# Convert a stored timestamp to a UTC datetime.
def from_timestamp(value: int) -> datetime:
    return datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=value)


# Normalize a datetime to UTC.
def as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class Store:
    # Create a store for database operations.
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection
        self.refusals = []        # (kind, actor, units, reason)
        self.config_changes = []  # (actor, name, value)
        self.simulation_events = []  # (actor, event, mode, profile)

    # Remember that a person started or stopped a simulated feed, as the real store would log it.
    def insert_simulation_event(self, actor, event, mode, profile, at) -> None:
        self.simulation_events.append((actor, event, mode, profile))

    # Remember a refused dose request, as the real store would log it.
    def insert_refusal(self, actor, kind, units, reason, at) -> None:
        self.refusals.append((kind, actor, units, reason))

    # Remember a change to an insulin setting, as the real store would log it.
    def insert_config_change(self, actor, name, value, at) -> None:
        self.config_changes.append((actor, name, value))


    # Insert or update the configured dose and glucose limits.
    def save_settings(self, settings: Settings) -> None:
        self.connection.execute(
            """INSERT INTO settings VALUES (1, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
               max_bolus=excluded.max_bolus,
               max_basal=excluded.max_basal,
               min_glucose=excluded.min_glucose,
               max_glucose=excluded.max_glucose,
               freshness_us=excluded.freshness_us""",
            (
                settings.max_bolus,
                settings.max_basal,
                settings.min_glucose,
                settings.max_glucose,
                int(settings.reading_max_age.total_seconds() * 1_000_000),
            ),
        )

    # Load configured limits, or return None if they are missing.
    def load_settings(self) -> Settings | None:
        row = self.connection.execute(
            """SELECT max_bolus, max_basal, min_glucose, max_glucose, freshness_us
               FROM settings WHERE id=1"""
        ).fetchone()
        if row is None:
            return None
        return Settings(
            row["max_bolus"],
            row["max_basal"],
            row["min_glucose"],
            row["max_glucose"],
            timedelta(microseconds=row["freshness_us"]),
        )

    # Store a glucose reading.
    def insert_glucose(self, glucose: float, at: datetime) -> None:
        self.connection.execute(
            "INSERT INTO readings(at, glucose) VALUES (?, ?)",
            (to_timestamp(at), glucose),
        )



    # Return the newest glucose reading, if one exists.
    def latest_glucose(self) -> GlucoseReading | None:
        row = self.connection.execute(
            "SELECT glucose, at FROM readings ORDER BY at DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        return GlucoseReading(row["glucose"], from_timestamp(row["at"]))


    # Record a simulated dose delivery.
    def insert_delivery(self, actor: Actor, kind: str, units: float, at: datetime) -> None:
        self.connection.execute(
            "INSERT INTO deliveries(actor, role, kind, units, at) VALUES (?, ?, ?, ?, ?)",
            (actor.id, actor.role.value, kind, units, to_timestamp(at)),
        )


    # Return the latest delivery time matching the requested kind and role.
    def latest_delivery(self, kind: str, role: Role | None = None) -> datetime | None:
        query = "SELECT MAX(at) FROM deliveries WHERE kind=?"
        arguments: tuple[Any, ...] = (kind,)
        if role is not None:
            query += " AND role=?"
            arguments += (role.value,)
        stamp = self.connection.execute(query, arguments).fetchone()[0]
        return None if stamp is None else from_timestamp(stamp)


    # Insert or replace the pending basal schedule.
    def save_schedule(self, units: float, due: datetime) -> None:
        self.connection.execute(
            """INSERT INTO schedule VALUES (1, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
               units=excluded.units, due=excluded.due""",
            (units, to_timestamp(due)),
        )


    # Load the pending basal schedule, if one exists.
    def load_schedule(self) -> BasalSchedule | None:
        row = self.connection.execute(
            "SELECT units, due FROM schedule WHERE id=1"
        ).fetchone()
        if row is None:
            return None
        return BasalSchedule(row["units"], from_timestamp(row["due"]))


    # Update the schedule's next due time.
    def advance_schedule(self, due: datetime) -> None:
        self.connection.execute("UPDATE schedule SET due=? WHERE id=1", (to_timestamp(due),))


    # Load delivery history in newest-first order.
    def load_deliveries(self) -> list[Delivery]:
        rows = self.connection.execute(
            "SELECT actor, role, kind, units, at FROM deliveries ORDER BY at DESC, id DESC"
        ).fetchall()
        return [
            Delivery(
                row["actor"],
                Role(row["role"]),
                row["kind"],
                row["units"],
                from_timestamp(row["at"]),
            )
            for row in rows
        ]


