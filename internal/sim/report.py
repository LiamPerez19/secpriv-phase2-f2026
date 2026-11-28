"""
Create report of one sim run. Happens both for instant simulations and paced simulations.
"""

import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from config import REPORT_DIR
from internal.alerts import HIGH, LOW, Alert
from internal.database.log_writer import log_time

@dataclass(frozen=True)
class Reading:
    at: datetime
    value: float

# detail : bolus or basal dose, given by who
@dataclass(frozen=True)
class Dose:
    at: datetime
    units: float
    detail: str
    kind: str = ""  # "bolus" or "basal"

@dataclass
class RunReport:
    profile: str
    mode: str  # "paced" or "instant"
    start: datetime
    step: timedelta
    thresholds: tuple[float, float] | None = None
    rejected: int = 0  # input lines that were skipped/rejected
    readings: list = field(default_factory=list)
    alerts: list = field(default_factory=list)
    doses: list = field(default_factory=list)

    # build report from log rows from this sim run only
    @classmethod
    def from_logs(cls, profile, mode, start, step, thresholds, logs, rejected=0) -> "RunReport":

        report = cls(profile, mode, start, step, thresholds, rejected=rejected)

        # sorted in chrono order
        for log in sorted(logs, key=lambda row: row.logNumber):
            at = log_time(log)

            # glucose reading
            if log.logType == "GR":
                report.readings.append(Reading(at, float(log.glucoseReading)))

            # alert
            elif log.logType in (HIGH, LOW):
                report.alerts.append(Alert(log.logType, float(log.glucoseReading), at))

            # dose
            elif log.logType in ("BOID", "BAID"):
                kind = "bolus" if log.logType == "BOID" else "basal"
                role = log.initiatingUserRole or "unknown"
                who = "automatically" if log.initiatingClinicianUserName == "SYSTEM" else f"by {role}"
                report.doses.append(Dose(at, float(log.insulinAmount), f"{kind} (given {who})", kind))
                
        return report

    # calculate percentage of time that glucose was in safe range
    def time_in_range(self) -> float | None:
        values = [r.value for r in self.readings]

        # no readings, exit!
        if not values:
            return None

        low, high = self.thresholds
        times_in_range = sum(low <= v <= high for v in values)
        return 100.0 * times_in_range / len(values)

    # summary of report
    def summary_lines(self) -> list[str]:
        values = [r.value for r in self.readings]

        # number of readings recorded
        lines = [f"readings recorded: {len(values)}"]
        
        # number of lines rejected
        if self.rejected:
            lines.append(f"lines rejected:    {self.rejected}")

        # number of alerts (all, high, low)
        lines.append(f"alerts:            {len(self.alerts)} "
                     f"({sum(a.label == 'HIGH' for a in self.alerts)} high, "
                     f"{sum(a.label == 'LOW' for a in self.alerts)} low)")

        # number of doses (all, bolus, basal)
        lines.append(f"doses:             {len(self.doses)}"
                     f"({sum(d.detail.startswith('bolus') for d in self.doses)} bolus, "
                     f"{sum(d.detail.startswith('basal') for d in self.doses)} basal)")

        # glucose min/mean/max
        if values:
            lines.append(f"glucose min/mean/max: {min(values):g} / "
                         f"{sum(values) / len(values):.0f} / {max(values):g} mg/dL")

        # percentage in range
        tir = self.time_in_range()
        if tir is not None:
            lines.append(f"percentage of readings that were in glucose range:     {tir:.1f}% "
                         f"({self.thresholds[0]:g}-{self.thresholds[1]:g} mg/dL)")
        return lines

    # render report
    def render(self) -> str:
        out = [
            "Simulation report",
            f"profile:    {self.profile}",
            f"mode:       {self.mode}",
            f"start:      {self.start.isoformat()}",
            f"step:       {self.step.total_seconds():g} s per reading",
        ]

        # add thresholds
        out.append(f"thresholds: low {self.thresholds[0]:g}, high {self.thresholds[1]:g} mg/dL")

        # add summary
        out += ["", "Summary", *self.summary_lines(), "", "Timeline"]

        # add time to alerts which are connected to readings
        alert_at = {a.at: a for a in self.alerts}

        # add readings and doses in chrono order
        timeline = [(r.at, 0, r) for r in self.readings] + [(d.at, 1, d) for d in self.doses]

        # render timeline
        for at, _, item in sorted(timeline, key=lambda entry: entry[:2]):
            stamp = f"{at:%Y-%m-%d %H:%M}"

            # reading; ex) 2026-11-13 10:00 100 mg/dL ** HIGH ALERT **
            if isinstance(item, Reading):
                alert = alert_at.get(at)
                flag = f"  ** {alert.label} ALERT **" if alert else ""
                out.append(f"{stamp}  {item.value:g} mg/dL{flag}")

            # dose; ex) 2026-11-13 10:00 10 units bolus (given by clinician)
            else:
                out.append(f"{stamp}  DOSE {item.units:g} units  {item.detail}")

        return "\n".join(out) + "\n"

    # write to file
    def write(self, directory=REPORT_DIR) -> Path:
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = directory / f"{self.profile}_{self.mode}_{stamp}.txt"
        # reports contain a patient's glucose and doses: private to the owner
        try:
            os.chmod(directory, 0o700)
        except OSError:  # e.g. Windows
            pass
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as report:
            report.write(self.render())
        return path
