"""
View alerts menu actions: print the alerts the engine has recorded.
"""

import os
import sys
from datetime import datetime, timedelta, timezone

from config import DEFAULT_THRESHOLDS, HIGH, RED, RESET, YELLOW
from dosing.models import Actor


# get patient thresholds from engine
def get_limits(engine) -> tuple[float, float]:
    return engine.alerts.thresholds() or DEFAULT_THRESHOLDS


# format ex) ▲ HIGH  2026-01-01 05:00    200 mg/dL  (+20 over limit)
def format_alert(alert, limits=None) -> str:
    is_high = alert.kind == HIGH
    line = (f"{'▲' if is_high else '▼'} {alert.label:<4}  {alert.at:%Y-%m-%d %H:%M}  "
            f"{alert.glucose:>5g} mg/dL")

    if limits is not None:
        low, high = limits
        line += (f"  (+{alert.glucose - high:g} over limit)" if is_high
                 else f"  ({low - alert.glucose:g} under limit)")

    return f"{YELLOW if is_high else RED}{line}{RESET}"


def _print_alerts(alerts, title, engine, out) -> int:
    limits = get_limits(engine)
    out(f"{title} ({len(alerts)})")
    out("")

    for alert in alerts:
        out(format_alert(alert, limits))
        
    return len(alerts)

# view all alerts
def view_alerts(actor: Actor, engine, out=print) -> int:
    alerts = engine.read_alerts(actor)

    if not alerts:
        out("No alerts.")
        return 0

    return _print_alerts(alerts, "All Alerts", engine, out)

# view last 24 hour of alerts (according to sim clock)
def view_latest_day_alerts(actor: Actor, engine, clock=None, out=print) -> int:
    now = clock() if clock is not None else datetime.now(timezone.utc)
    cutoff = now - timedelta(days=1)
    recent = [alert for alert in engine.read_alerts(actor) if alert.at > cutoff]

    if not recent:
        out("No alerts in the last 24 hours.")
        return 0

    return _print_alerts(recent, "Alerts, last 24 hours", engine, out)


def alerts_menu(actor: Actor, engine, clock=None, input_fn=input, out=print) -> int:
    """Ask whether to see all alerts or just the latest day, then print them.

    Returns how many alerts were shown (0 if cancelled or the choice was invalid).
    """
    out("1) All alerts")
    out("2) Latest day (last 24 hours)")
    choice = input_fn("Choose (blank to cancel) > ").strip()
    if choice == "1":
        return view_alerts(actor, engine, out)
    if choice == "2":
        return view_latest_day_alerts(actor, engine, clock, out)
    if choice:
        out("Unknown choice.")
    return 0
