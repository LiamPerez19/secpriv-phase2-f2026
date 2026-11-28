"""The live simulation screen: progress, latest numbers and charts, refreshed every second.

The data comes from the same place the final report does: the log rows the run has written
so far, turned into a RunReport. So what you watch is what the report will say.
"""

from config import DEFAULT_THRESHOLDS
from internal.cli import ui
from internal.cli.graph import chart_size, charts
from internal.extra.status import banner_lines

from .report import RunReport
from .runner import STEP

BAR_WIDTH = 30


def _progress(fed: int, total: int) -> str:
    done = 0 if total <= 0 else int(BAR_WIDTH * fed / total)
    percent = 0 if total <= 0 else 100 * fed / total
    return f"[{'#' * done}{'-' * (BAR_WIDTH - done)}] {percent:3.0f}%   {fed} / {total} readings"


def frame_lines(ctx, status, width: int, glucose_height: int, dosing_height: int) -> list[str]:
    """Everything the live screen shows for this `status`, one string per line."""
    engine = ctx.engine
    thresholds = engine.alerts.thresholds() or DEFAULT_THRESHOLDS
    rows = engine.alerts.logs_between(status.first_log, engine.alerts.next_log_number() - 1)
    report = RunReport.from_logs(status.profile, "live", status.start, STEP, thresholds, rows)

    when = f"{status.sim_time:%Y-%m-%d %H:%M}" if status.sim_time else "-"
    lines = [
        f"Simulation - {status.state.upper()}",
        f"File: {status.file or status.profile}    Speed: {status.speed:g} sim-min/s",
        f"{_progress(status.fed, status.total)}   sim time {when}",
    ]

    if report.readings:
        in_range = report.time_in_range()
        high = sum(a.label == "HIGH" for a in report.alerts)
        lines.append(f"Latest glucose: {report.readings[-1].value:g} mg/dL    "
                     f"Alerts: {len(report.alerts)} ({high} high, {len(report.alerts) - high} low)    "
                     f"Time in range: {in_range:.1f}%")
    else:
        lines.append("Waiting for the first reading...")
    if status.basal_note:
        lines.append(f"Basal: {status.basal_note}")
    if status.error:
        lines.append(f"error: {status.error}")

    responder = getattr(engine, "responder", None)
    if responder is not None:
        lines.extend(banner_lines(responder.status()))

    # the full run is the time axis, so the charts fill in from the left as it goes
    end = status.start + max(status.total - 1, 1) * STEP
    lines.append("-" * ui.WIDTH)
    lines.extend(charts([(r.at, r.value) for r in report.readings],
                        [(d.at, d.units, d.kind) for d in report.doses],
                        status.start, end, *thresholds, width, glucose_height, dosing_height))
    return lines


def watch(ctx, out=print, redraw=ui.redraw, wait=ui.wait_for_enter, size=chart_size) -> None:
    """Show the live screen until Enter is pressed (the simulation keeps running).

    If the run ends while you watch, the final screen stays up until you press Enter.
    `redraw`, `wait` and `size` are parameters so tests can drive this without a terminal.
    """
    runner = ctx.runner
    status = runner.status()
    if status.state == "idle":
        out("No simulation has been run yet. A clinician can start one from the simulation screen (s).")
        return
    ui.clear_screen()
    try:
        while True:
            running = status.state == "running"
            footer = ("Press Enter to go back (the simulation keeps running)." if running
                      else f"Simulation {status.state}. Press Enter to go back.")
            redraw(frame_lines(ctx, status, *size()) + ["", footer])
            if not running:
                wait(None)
                break
            if wait(1.0):
                break
            status = runner.status()
    except KeyboardInterrupt:
        pass
    ui.clear_screen()
