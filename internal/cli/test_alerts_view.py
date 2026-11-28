import unittest
from datetime import datetime, timedelta, timezone

from dosing.models import Actor, Role
from harness.feed_readings import feed
from internal._testing import make_stack
from internal.alerts import HIGH, LOW, Alert
from internal.cli.alerts_view import RED, RESET, YELLOW, alerts_menu, format_alert, view_alerts, view_latest_day_alerts

START = datetime(2026, 1, 1, 5, 0, tzinfo=timezone.utc)
STEP = timedelta(minutes=1)

class ViewAlertsTests(unittest.TestCase):

    # feed [200] which should lead to a high alert
    # test view all alerts of 1
    def test_view_alerts_output(self):
        engine, _, clock = make_stack()
        lines = []
        self.assertEqual(view_alerts(Actor("p", Role.PATIENT), engine, lines.append), 0)
        self.assertEqual(lines, ["No alerts."])
        feed(["200"], engine, START, STEP, clock=clock)
        lines.clear()
        self.assertEqual(view_alerts(Actor("c", Role.CARETAKER), engine, lines.append), 1)
        self.assertEqual(lines, ["All Alerts (1)", "", f"{YELLOW}▲ HIGH  2026-01-01 05:00    200 mg/dL  (+20 over limit){RESET}"])

    # test that alert for log/high are formatted correctly
    def test_format_alert(self):
        low = Alert(LOW, 55.0, START)
        self.assertEqual(format_alert(low), f"{RED}▼ LOW   2026-01-01 05:00     55 mg/dL{RESET}")
        self.assertEqual(format_alert(low, (70, 180)),
                         f"{RED}▼ LOW   2026-01-01 05:00     55 mg/dL  (15 under limit){RESET}")
        high = Alert(HIGH, 200.0, START)
        self.assertTrue(format_alert(high).startswith(f"{YELLOW}▲ HIGH"))

    # feed [200, 100] + [100] * 1798 + [200, 100, 100] + [100] * 117 + [200] which should lead to 3 alerts
    # test that only the last 24 hours of alerts are shown
    # test that the list is empty after a day and a bit later with no new alerts
    def test_latest_day_only_shows_last_24_hours_of_the_clock(self):
        engine, _, clock = make_stack()
        lines = []
        actor = Actor("p", Role.PATIENT)
        self.assertEqual(view_latest_day_alerts(actor, engine, clock, lines.append), 0)
        self.assertEqual(lines, ["No alerts in the last 24 hours."])

        # feed initial readings
        # first alert at start
        # second alert 30 hours later
        # third alert 32 hours later
        feed(["200", "100"] + ["100"] * 1798 + ["200", "100", "100"] + ["100"] * 117 + ["200"],
             engine, START, STEP, clock=clock)
        # test that 3 alerts are shown for all alerts
        self.assertEqual(view_alerts(actor, engine, lambda _: None), 3)

        lines.clear()

        # test that only the last 24 hours of alerts are shown
        self.assertEqual(view_latest_day_alerts(actor, engine, clock, lines.append), 2)
        self.assertEqual(lines[0], "Alerts, last 24 hours (2)")
        self.assertEqual(len(lines), 4)  # title, blank line, 2 alerts

        # a day and a bit later; should have no latest day alerts
        later = lambda: clock() + timedelta(hours=25)
        lines.clear()
        self.assertEqual(view_latest_day_alerts(actor, engine, later, lines.append), 0)
        self.assertEqual(lines, ["No alerts in the last 24 hours."])
    def test_alerts_menu_asks_all_or_latest(self):
        engine, _, clock = make_stack()
        actor = Actor("p", Role.PATIENT)
        feed(["200", "100"] + ["100"] * 1798 + ["200"], engine, START, STEP, clock=clock)  # 2 alerts, 30h apart

        def ask(answer):
            lines = []
            shown = alerts_menu(actor, engine, clock, lambda prompt="": answer, lines.append)
            return shown, lines

        self.assertEqual(ask("1")[0], 2)
        shown, lines = ask("2")
        self.assertEqual(shown, 1)
        self.assertIn("Alerts, last 24 hours (1)", lines)
        shown, lines = ask("")
        self.assertEqual((shown, lines[2:]), (0, []))   # cancelled: only the two option lines
        shown, lines = ask("x")
        self.assertEqual((shown, lines[-1]), (0, "Unknown choice."))


if __name__ == "__main__":
    unittest.main()
