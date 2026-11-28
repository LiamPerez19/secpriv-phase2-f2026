"""
Demo of the extra feature (emergency-contact notification + suspend-on-low).

Feeds a CGM file through SafetyEngine on a simulated clock (one reading per
minute) using an in-memory store, so it runs without the database file or the
full CLI. Every 5 simulated minutes it tries an automatic basal / a 2-unit
bolus to show they are refused while suspended.

  python -m harness.demo_extra                       # uses harness/data/extra_demo.txt
  python -m harness.demo_extra --file harness/data/hypo_prone_1440_0500.txt --quiet
"""

import argparse
from datetime import datetime, timedelta, timezone

from config import DATA_DIR, READING_MAX, READING_MIN
from dosing import DatabaseStore
from dosing._test_store import Store, open_database
from dosing.engine import system_actor
from dosing.models import Actor, Role, Settings
from internal.alerts.core import AlertService
from internal.clinician.fakes import FakeLogs, FakeUsers, make_patient
from internal.extra import BasalSuspended, EmergencyResponder, SafetyEngine, SimulatedNotifier
from internal.extra.status import banner_lines

START = datetime(2026, 11, 18, 6, 0, tzinfo=timezone.utc)


def read_values(path):
    for number, line in enumerate(open(path, encoding="utf-8"), start=1):
        text = line.strip()
        if text.isdigit() and READING_MIN <= int(text) <= READING_MAX:
            yield int(text)
        elif text:
            print(f"  line {number}: skipped invalid reading {text!r}")


def run(path, quiet=False):
    now = START
    clock = lambda: now
    patient = make_patient(emergencyContactName="Grace", emergencyContactPhone="+14105551234",
                           emergencyContactRelation="mother")
    users, logs = FakeUsers(patient), FakeLogs()
    alerts = AlertService(DatabaseStore(reading_max_age=timedelta(minutes=15), users=users, logs=logs))
    responder = EmergencyResponder(users, logs, SimulatedNotifier(),
                                   thresholds=alerts.thresholds,
                                   next_number=logs.next_safety_log_number, clock=clock)
    engine = SafetyEngine(Store(open_database(":memory:")), clock=clock,
                          alerts=alerts, responder=responder)
    engine.configure(Actor("dr_smith", Role.CLINICIAN),
                     Settings(10, 24, patient.LBSAT, patient.HBSAT, timedelta(minutes=15)))
    me = Actor("patient", Role.PATIENT)

    print(f"Thresholds {patient.LBSAT:g}/{patient.HBSAT:g} mg/dL; basal resumes at "
          f"{patient.LBSAT + 10:g}. Contact: Grace (mother).\n")
    for minute, value in enumerate(read_values(path)):
        now = START + timedelta(minutes=minute)
        before = responder.suspended
        engine.record_glucose(system_actor(), value, now)
        changed = before != responder.suspended
        if not quiet or changed:
            state = "SUSPENDED" if responder.suspended else "active"
            print(f"{now:%H:%M}  {value:>3} mg/dL  basal {state}"
                  + ("   <-- state change" if changed else ""))
        if minute % 5 == 0 and responder.suspended:
            try:
                engine.bolus(me, 2)
            except BasalSuspended as error:
                print(f"        patient bolus request -> {error}")

    print("\nBanner shown to patient/caretaker:")
    for line in banner_lines(responder.status()) or ["(none)"]:
        print("  " + line)
    counts = {kind: len(logs.of(kind)) for kind in ("LBSA", "HBSA", "BSUS", "BRES", "ECN")}
    print("\nLogged events:", ", ".join(f"{k}={v}" for k, v in counts.items()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--file", default=str(DATA_DIR / "extra_demo.txt"))
    parser.add_argument("--quiet", action="store_true", help="only print state changes")
    args = parser.parse_args()
    run(args.file, args.quiet)
