import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from dosing.models import Role
from internal._testing import make_stack
from internal.auth import Session
from internal.cli.menus import build_menus, run_menu
from internal.context import AppContext
from internal.sim import SimulationRunner
from internal.sim.cli import format_status, sim_menu


class Script:
    """input() stand-in that replays answers and records what was printed."""

    def __init__(self, *answers):
        self.answers, self.lines = list(answers), []

    def input(self, prompt=""):
        self.lines.append(prompt)
        return self.answers.pop(0)

    def out(self, text=""):
        self.lines.append(text)

    @property
    def text(self):
        return "\n".join(self.lines)


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        (self.dir / "demo_5_0500.txt").write_text("100\n200\n210\n100\n50\n")
        engine, self.logs, clock = make_stack()
        self.ctx = AppContext(engine, SimulationRunner(engine, clock, report_dir=self.dir / "out"),
                              clock, data_dir=self.dir)


class MenuTests(Base):
    def test_every_role_can_view_alerts(self):
        for role in Role:
            menus = build_menus(Session("u1", role), self.ctx)
            self.assertIn("View alerts", menus[role])

    def choice(self, session, label):
        return str(list(build_menus(session, self.ctx)[session.role]).index(label) + 1)

    def test_clinician_instant_run_then_patient_sees_alerts(self):
        clinician = Session("dr", Role.CLINICIAN)
        s = Script(self.choice(clinician, "Feed glucose readings"), "2", "1", "b", "l")
        run_menu(clinician, self.ctx, s.input, s.out)
        self.assertIn("Simulation finished.", s.text)
        self.assertIn("Report:", s.text)

        patient = Session("pat", Role.PATIENT)
        s = Script(self.choice(patient, "View alerts"), "1", "l")
        run_menu(patient, self.ctx, s.input, s.out)
        self.assertRegex(s.text, r"▲ HIGH  .*  200 mg/dL  \(\+20 over limit\)")
        self.assertRegex(s.text, r"▼ LOW   .*  50 mg/dL  \(20 under limit\)")
        self.assertNotIn("new alert", s.text)   # all of these predate the login

    def test_banner_announces_alerts_that_arrive_while_logged_in(self):
        from datetime import timedelta
        from harness.feed_readings import feed
        patient = Session("pat", Role.PATIENT)
        start = datetime(2026, 1, 1, 5, 0, tzinfo=timezone.utc)
        s = Script()
        answers = iter(["9", "9", "l"])  # 9 = unknown command, just forces a redraw

        def scripted_input(prompt=""):
            answer = next(answers)
            if answer == "9" and not s.lines.count("injected"):
                s.lines.append("injected")
                feed(["200"], self.ctx.engine, start, timedelta(minutes=1), clock=self.ctx.runner.clock)
            return answer

        run_menu(patient, self.ctx, scripted_input, s.out)
        banners = [line for line in s.lines if line.startswith("! ")]
        self.assertEqual(banners, ["! 1 new alert(s) - choose 'View alerts'"])  # announced once, not nagged

    def test_unknown_choice(self):
        s = Script("99", "l")
        run_menu(Session("pat", Role.PATIENT), self.ctx, s.input, s.out)
        self.assertIn("Unknown command.", s.text)


class SimMenuTests(Base):
    def test_no_patient_errors_and_explains_how_to_create_one(self):
        engine, logs, clock = make_stack(patient=False)
        ctx = AppContext(engine, SimulationRunner(engine, clock, report_dir=self.dir / "out"),
                         clock, data_dir=self.dir)
        s = Script("2", "1", "b")
        sim_menu(ctx, s.input, s.out, role=Role.CLINICIAN)
        self.assertIn("no patient record", s.text)
        self.assertIn("Create patient account", s.text)
        self.assertEqual(ctx.runner.status().state, "idle")    # nothing was run
        self.assertNotIn("Running the whole day instantly", s.text)

    def test_the_no_patient_message_tells_a_clinician_to_go_back_and_create_one(self):
        engine, logs, clock = make_stack(patient=False)
        ctx = AppContext(engine, SimulationRunner(engine, clock, report_dir=self.dir / "out"),
                         clock, data_dir=self.dir)
        s = Script("2", "1", "b")
        sim_menu(ctx, s.input, s.out, role=Role.CLINICIAN)
        self.assertIn("Go back to the main menu", s.text)
        self.assertNotIn("log in with a clinician account", s.text)

    def test_paced_start_stop(self):
        s = Script("1", "1", "100", "4", "b")
        sim_menu(self.ctx, s.input, s.out, role=Role.CLINICIAN)
        self.assertIn("Started.", s.text)
        self.assertIn("Simulation stopped.", s.text)

    def test_invalid_speed_and_idle_controls(self):
        s = Script("3", "fast", "3", "-5", "4", "5", "b")
        sim_menu(self.ctx, s.input, s.out, role=Role.CLINICIAN)
        self.assertEqual(s.text.count("Enter a positive number."), 2)
        self.assertIn("No active simulation.", s.text)
        self.assertIn("No finished simulation yet.", s.text)

    def test_format_status_idle(self):
        self.assertEqual(format_status(self.ctx.runner.status()), "Simulation: idle")


if __name__ == "__main__":
    unittest.main()
