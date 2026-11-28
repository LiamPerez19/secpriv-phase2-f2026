"""
Replay a day of CGM readings into the engine, paced or instantly.
"""

import io
import re
import sys
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from config import DEFAULT_SPEED, DEFAULT_STEP_SECONDS, DEFAULT_THRESHOLDS, HIGH_LIMIT, LOW_LIMIT, REPORT_DIR
from harness.feed_readings import DemoClock, feed

from .report import RunReport

# simulated time between readings
STEP = timedelta(seconds=DEFAULT_STEP_SECONDS)

# to get current status of run
@dataclass
class RunStatus:
    state: str = "idle"  # idle, running, finished, stopped, error
    profile: str = ""
    fed: int = 0
    total: int = 0
    sim_time: datetime | None = None
    speed: float = DEFAULT_SPEED
    report_path: Path | None = None
    summary_lines: tuple = ()
    error: str = ""
    file: str = ""  # name of the data file being used
    start: datetime | None = None  # simulated time of the first reading
    first_log: int = 0  # every log row this run writes is numbered >= this
    basal_note: str = ""  # what happened when the daily basal dose was scheduled for this run

# get the name and time from file name
def describe_file(path) -> tuple[str, datetime]:
    stem = Path(path).stem
    # <profile>_<count>_<hhmm>
    match = re.match(r"^(?P<profile>.+?)_\d+_(?P<hhmm>\d{4})$", stem)

    # given file name doesnt match form
    if match is None:
        raise ValueError(
            f"can't read the file name '{stem}': expected <profile>_<count>_<hhmm>, "
            "e.g. hyper_prone_1440_0500")
    today = datetime.now(timezone.utc)
    hhmm = match["hhmm"]

    # start is always today with the given start time
    start = today.replace(hour=int(hhmm[:2]), minute=int(hhmm[2:]), second=0, microsecond=0)
    return match["profile"], start


class SimulationRunner:
    def __init__(self, engine, clock, report_dir=REPORT_DIR, tick=0.05):
        self.engine = engine
        self.clock = clock
        self.report_dir = report_dir

        # latency
        self.tick = tick

        # no read and write status at same time
        self._lock = threading.Lock()

        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._speed = DEFAULT_SPEED
        self._status = RunStatus()

    # CONTROLS

    # returns status
    def status(self) -> RunStatus:
        with self._lock:
            return RunStatus(**vars(self._status))

    # check if a run is active
    def is_active(self) -> bool:
        return self._status.state == "running"

    # set the speed of the run in fake mins per real second
    def set_speed(self, sim_minutes_per_second: float) -> None:
        if not sim_minutes_per_second > 0:
            raise ValueError("speed must be positive")
        with self._lock:
            self._speed = float(sim_minutes_per_second)
            self._status.speed = self._speed

    def stop(self) -> None:
        self._stop.set()

    # wait for the sim thread to finish (for paced sim, for instant thread is none)
    def wait(self, timeout=None) -> None:
        thread = self._thread
        if thread is not None:
            thread.join(timeout)

    # RUN SIMULATION FUNCTIONS

    def _prepare(self, path):
        # read the file into lines
        with open(path) as source:
            lines = source.read().splitlines()

        # get the profile and start time from the file name
        profile, start = describe_file(path)
        
        return lines, profile, start

    # shared setup for both kinds of run: check, read the file, reset the stop flag, set status
    def _begin(self, path, speed=None):
        # cant start if already running
        if self.is_active():
            raise RuntimeError("a simulation is already running")

        lines, profile, start = self._prepare(path)
        if speed is not None:
            self.set_speed(speed)

        self._stop.clear()
        self._status = RunStatus("running", profile, 0, len(lines), start, self._speed,
                                 file=Path(path).name, start=start)
        return lines, profile, start

    # paced run
    def run_paced(self, path, speed=None) -> None:
        lines, profile, start = self._begin(path, speed)

        # thread for simulation
        self._thread = threading.Thread(
            target=self._execute, args=(lines, profile, start, "paced"), daemon=True)
        self._thread.start()

    # instant run
    def run_instant(self, path) -> RunStatus:
        lines, profile, start = self._begin(path)
        self._execute(lines, profile, start, "instant")
        return self.status()

    # execute for both paced and instant !
    def _execute(self, lines, profile, start, mode) -> None:
        store = self.engine.alerts
        thresholds = store.thresholds() or DEFAULT_THRESHOLDS

        self.engine.reset_previous()
        
        # first log number
        first = store.next_log_number()
        with self._lock:
            self._status.first_log = first

        # for bad line reporting
        sink = io.StringIO()
        try:
            # the run's first reading is stamped `start`, so basal is scheduled on that timeline
            self.clock.now = start
            note = self._schedule_basal()
            with self._lock:
                self._status.basal_note = note

            # feed lines into engine
            summary = feed(lines, self.engine, start, STEP, clock=self.clock, out=sink,
                           before_line=lambda n, at: self._before_line(n, at, mode == "paced"),
                           after_line=self._after_line)

            # get logs between first and last
            rows = store.logs_between(first, store.next_log_number() - 1)

            # generate report
            rejected = sum(summary.rejected.values())
            report = RunReport.from_logs(profile, mode, start, STEP, thresholds, rows,
                                         rejected=rejected)

            # write report to file
            path = report.write(self.report_dir)

            # update status
            with self._lock:
                self._status.state = "stopped" if self._stop.is_set() else "finished"
                self._status.report_path = path
                self._status.summary_lines = tuple(report.summary_lines())
        # error in sim run! ; cli stays alive
        except Exception as err:
            with self._lock:
                self._status.state = "error"
                self._status.error = f"{type(err).__name__}: {err}"

    # schedule the patient's daily basal dose at their basal time, on the simulated timeline
    def _schedule_basal(self) -> str:
        try:
            due = self.engine.schedule_patient_basal()
        except ValueError as err:  # e.g. a dose was already given within the last 24 hours
            return f"not scheduled ({err})"
        return "" if due is None else f"daily dose scheduled for {due:%Y-%m-%d %H:%M}"

    # after each reading: give the basal dose if it is due (refusals are retried next reading)
    def _after_line(self, n, at) -> None:
        try:
            self.engine.run_due()
        except ValueError:  # glucose stale or out of range, basal suspended, too soon after the last
            pass

    # before each line;
    # n = line to process ( 0 is first)
    # at = simulated time
    # paced = True if running paced
    # returns False to stop the run
    def _before_line(self, n, at, paced) -> bool:
        if paced and n:
            self._wait_interval()

        if self._stop.is_set():
            return False

        with self._lock:
            self._status.fed = n + 1
            self._status.sim_time = at
        return True

    # wait until one reading interval passed
    def _wait_interval(self) -> None:
        # need is number of simulated minutes to wait
        need = STEP.total_seconds() / 60.0
        elapsed = 0.0

        # repeat until interval done
        while need - elapsed > 1e-9:
            if self._stop.is_set():
                return
            speed = self._speed
            wait_time = min(self.tick, (need - elapsed) / speed)
            self._stop.wait(wait_time)
            elapsed += wait_time * speed
