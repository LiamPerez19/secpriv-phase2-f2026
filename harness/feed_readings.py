"""
Feed CGM readings into the dosing engine.

  Readings are stamped on a simulated clock. Normally its one reading per minute, but can be
  changed with --step-seconds.
  python -m harness.feed_readings --user USERNAME --file harness/data/normal_1440_0500.txt [--step-seconds 60]

Feeding readings changes what the dosing engine decides, so this needs a clinician login: give the
clinician username with --user and type the password when asked. The run is recorded in the audit
log under that clinician's name.

Each line is one integer reading. Bad lines are reported and skipped.
"""
import argparse
import re
import sys
from pathlib import Path
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from config import MAX_AGE_MIN, READING_MAX, READING_MIN
from dosing import (
    COMMAND_RECORD_GLUCOSE, CommandInput, DatabaseStore, Engine,
)
from dosing.engine import system_actor
from dosing.interface import execute

INTEGER = re.compile(r"[0-9]+")



class DemoClock:
    def __init__(self, now=None):
        self.now: datetime | None = now

    def __call__(self) -> datetime:
        return self.now if self.now is not None else datetime.now(timezone.utc)

    def release(self) -> None:
        self.now = None


@dataclass
class Summary:
    lines: int = 0
    recorded: int = 0
    rejected: Counter = field(default_factory=Counter)
    engine_errors: Counter = field(default_factory=Counter)
    first: datetime | None = None
    last: datetime | None = None


# returns (value, None) for a good line or (None, reason) for a bad one.
def parse_reading(text):
    text = text.strip()
    # empty line
    if not text:
        return None, "empty"

    # not integer
    if not INTEGER.fullmatch(text):
        return None, "not integer"

    # ignore leading zeros so padded values like 0100 still parse
    digits = text.lstrip("0") or "0"

    # too long
    if len(digits) > 10:
        return None, "too long"

    value = int(digits)

    # outside range of valid readings
    if not READING_MIN <= value <= READING_MAX:
        return None, f"outside {READING_MIN}-{READING_MAX} mg/dL"

    return value, None


# feed lines to engine
# clock is the DemoClock the engine reads; it is set to each line's simulated time.
# before_line(n, at) is called before each line; wait happens here
# after_line(n, at) is called once the line has been handled (recorded, rejected or refused),
# with the clock still at that line's time
def feed(lines, engine, start, step, clock, out=sys.stderr, before_line=None, after_line=None):
    summary = Summary()
    actor = system_actor()

    # for each line
    for n, raw in enumerate(lines):

        # next time
        planned = start + n * step

        # exit!
        if before_line is not None and before_line(n, planned) is False:
            break

        # continue on ( we didnt stop )
        summary.lines += 1

        # move the simulated clock to this line's time
        at = planned
        clock.now = at
        _handle_line(engine, actor, summary, n, raw, at, out)

        if after_line is not None:
            after_line(n, at)

    return summary


# parse one line and give it to the engine, counting what happened
def _handle_line(engine, actor, summary, n, raw, at, out) -> None:
    value, reason = parse_reading(raw)

    # rejected
    if reason:
        summary.rejected[reason] += 1
        print(f"line {n + 1}: rejected {raw.strip()!r} ({reason})", file=out)
        return

    # line is ok
    try:
        execute(engine, actor, COMMAND_RECORD_GLUCOSE, CommandInput(glucose=value, at=at))
    except (ValueError, NotImplementedError) as err:
        summary.engine_errors[str(err)] += 1
        print(f"line {n + 1}; engine refused {value}; error: {err})", file=out)
        return

    summary.recorded += 1
    summary.first = summary.first or at
    summary.last = at

# print summary
def print_summary(summary, out=sys.stdout):
    print(f"lines read:    {summary.lines}", file=out)
    print(f"recorded:      {summary.recorded}", file=out)

    print(f"rejected:      {sum(summary.rejected.values())}", file=out)
    for reason, count in summary.rejected.items():
        print(f"  {count} x {reason}", file=out)

    print(f"engine errors: {sum(summary.engine_errors.values())}", file=out)
    for reason, count in summary.engine_errors.items():
        print(f"  {count} x {reason}", file=out)

    if summary.first:
        print(f"time range:    {summary.first.isoformat()} .. {summary.last.isoformat()}", file=out)

def main(argv=None, secret_fn=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--user", required=True, help="clinician username (the password is asked for)")
    ap.add_argument("--file", required=True)
    ap.add_argument("--step-seconds", type=float, default=60.0)

    args = ap.parse_args(argv)

    if args.step_seconds <= 0:
        ap.error("--step-seconds must be positive")

    # imported here: the app imports this module, so a top-level import could go in a circle
    import sqlite3
    from dosing.models import Role
    from internal.auth import AuthError, AuthService
    from internal.cli.ui import masked_input

    auth = AuthService()
    try:
        session = auth.login(Role.CLINICIAN, args.user, (secret_fn or masked_input)(f"Password for {args.user}: "))
    except AuthError as err:
        print(err, file=sys.stderr)
        return 2
    except sqlite3.Error:
        print("No AID database was found here. Run the app (main.py) from this folder first.", file=sys.stderr)
        return 2
    try:
        return _feed_file(args, session)
    finally:
        auth.logout(session)


def _feed_file(args, session):
    step = timedelta(seconds=args.step_seconds)
    store = DatabaseStore(reading_max_age=timedelta(minutes=MAX_AGE_MIN))

    start = datetime.now(timezone.utc).replace(second=0, microsecond=0)

    clock = DemoClock(start)
    engine = Engine(store=store, clock=clock)

    print(f"Reading from {args.file}")
    profile = Path(args.file).stem
    engine.log_simulation(session.actor, True, "file", profile)
    try:
        with open(args.file) as source:
            summary = feed(source, engine, start, step, clock)
    finally:
        engine.log_simulation(session.actor, False, "stop", profile)
    print_summary(summary)
    return 0 if summary.recorded else 1

if __name__ == "__main__":
    sys.exit(main())
