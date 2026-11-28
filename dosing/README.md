# Dosing

Dosing validates commands from an authenticated application session. It does not
verify passwords, calculate clinical doses, or control devices.

```text
Authentication -> Actor -> Engine.execute -> interface -> engine checks
    -> DatabaseStore -> internal.database functions
```

## Setup

```python
from datetime import timedelta
from dosing import DatabaseStore, Engine

store = DatabaseStore(reading_max_age=timedelta(minutes=15))
engine = Engine(store=store)
```

The adapter imports users_interaction and logs_interaction from internal.database.
Tests may supply users= and logs= objects implementing those same APIs.

Patient BODL/BADL/LBSAT/HBSAT map to maximum bolus/basal and minimum/maximum
glucose. Settings updates call set_patient_safety_limits. Reading writes call
add_GR_log; delivery writes call add_BOID_log or add_BAID_log. History comes
from get_logs_by_type. Initial rates are not dose limits.

The engine checks permissions, dose limits, glucose freshness, and delivery
intervals before recording a dose. Invalid commands raise errors to the caller.
There is no separate command approval/rejection audit or state backend.
Configuration does not currently emit separate PSL events.

## Database notes

- Glucose freshness has no patient field; it is application configuration
  (`MAX_AGE_MIN`) by design.
- Settings updates call `set_patient_safety_limits`, which writes all four limits in
  one transaction, so a failure cannot leave them partially updated. The engine lock
  serializes commands within one engine; separate processes are not coordinated
  beyond the database's own write lock.
- Delivery logs lack patient/caretaker actor IDs; these are returned as empty
  strings. Clinician Actor.id must be the authenticated clinician username.
- get_logs_by_type must return Log objects with ISO UTC date/time strings retaining
  microseconds, and [] for no matches. A None result raises NotImplementedError.

Automated basal currently identifies itself as SYSTEM with clinician role; the
backend must support that convention or define a system representation.
Do not import database_creator at startup: it creates tables on import.

## Tests

The former SQL store is isolated in _test_store.py as an engine test fixture;
application code uses DatabaseStore. Tests cover adapter mappings, engine rules,
command dispatch, and unsupported scheduling, not live database integration.

```sh
python -m unittest discover -s dosing -p "test_*.py"
```
