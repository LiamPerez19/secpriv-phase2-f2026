import io
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from dosing import DatabaseStore
from dosing.models import Actor, Role
from internal._testing import make_stack
from internal.alerts import AlertingEngine
from internal.auth import Session
from internal.cli import actions, ui
from internal.cli.menus import build_menus
from internal.context import AppContext
from internal.database.database_creator import create_database
from internal.sim import DemoClock, SimulationRunner
from internal.sim.cli import sim_menu
from internal.sim.runner import RunStatus
from internal.sim.watch import frame_lines, watch

SIZE = lambda: (40, 8, 4)


class Script:
    def __init__(self, *answers):
        self.answers = iter(answers)
        self.lines = []

    def input(self, prompt=""):
        return next(self.answers)

    def out(self, text=""):
        self.lines.append(str(text))

    @property
    def text(self):
        return "\n".join(self.lines)


class WatchBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def data_file(self, values, name="demo_5_0500.txt"):
        path = self.dir / name
        path.write_text("\n".join(map(str, values)) + "\n")
        return path

    def stack(self):
        engine, logs, clock = make_stack()
        runner = SimulationRunner(engine, clock, report_dir=self.dir / "out")
        return AppContext(engine, runner, clock), runner, logs


class FrameTests(WatchBase):
    def test_finished_run_shows_progress_numbers_and_both_charts(self):
        ctx, runner, _ = self.stack()
        status = runner.run_instant(self.data_file([100, 200, 210, 100, 50]))
        text = "\n".join(frame_lines(ctx, status, *SIZE()))
        self.assertIn("Simulation - FINISHED", text)
        self.assertIn("File: demo_5_0500.txt", text)
        self.assertIn("100%   5 / 5 readings", text)
        self.assertIn("Latest glucose: 50 mg/dL", text)
        self.assertIn("Alerts: 2 (1 high, 1 low)", text)
        self.assertIn("Glucose (mg/dL)", text)
        self.assertIn("Insulin delivered", text)
        self.assertIn("▲", text)
        self.assertIn("▼", text)

    def test_the_frame_only_covers_this_run(self):
        ctx, runner, _ = self.stack()
        runner.run_instant(self.data_file([200, 210, 220]))             # a high first run
        status = runner.run_instant(self.data_file([100, 100, 100]))   # then a calm one
        text = "\n".join(frame_lines(ctx, status, *SIZE()))
        self.assertIn("Alerts: 0 (0 high, 0 low)", text)
        self.assertNotIn("▲", text)

    def test_a_bolus_during_the_run_appears_on_the_dosing_chart(self):
        ctx, runner, _ = self.stack()
        status = runner.run_instant(self.data_file([100, 120]))
        ctx.engine.bolus(Actor("p", Role.PATIENT), 2)
        text = "\n".join(frame_lines(ctx, status, *SIZE()))
        self.assertIn("█", text)

    def test_before_the_first_reading(self):
        ctx, runner, _ = self.stack()
        start = datetime(2026, 1, 1, 5, 0, tzinfo=timezone.utc)
        status = RunStatus("running", "demo", 0, 10, start, 60.0, file="demo_5_0500.txt",
                           start=start, first_log=1)
        text = "\n".join(frame_lines(ctx, status, *SIZE()))
        self.assertIn("Waiting for the first reading", text)
        self.assertIn("0 / 10 readings", text)


class WatchLoopTests(WatchBase):
    def drive(self, ctx, waits):
        frames, calls = [], []

        def wait(timeout):
            calls.append(timeout)
            return next(waits)

        out = []
        watch(ctx, out.append, redraw=frames.append, wait=wait, size=SIZE)
        return frames, calls, out

    def test_nothing_to_watch_before_any_run(self):
        ctx, _, _ = self.stack()
        frames, calls, out = self.drive(ctx, iter([]))
        self.assertEqual((frames, calls), ([], []))
        self.assertIn("No simulation has been run yet", out[0])

    def test_running_refreshes_each_second_until_enter(self):
        ctx, runner, _ = self.stack()
        start = datetime(2026, 1, 1, 5, 0, tzinfo=timezone.utc)
        states = iter([RunStatus("running", "demo", 1, 5, start, 60.0, file="f", start=start, first_log=1),
                       RunStatus("running", "demo", 3, 5, start, 60.0, file="f", start=start, first_log=1)])
        runner.status = lambda: next(states)
        frames, calls, _ = self.drive(ctx, iter([False, True]))   # Enter on the second look
        self.assertEqual(calls, [1.0, 1.0])
        self.assertEqual(len(frames), 2)
        self.assertIn("1 / 5 readings", "\n".join(frames[0]))
        self.assertIn("3 / 5 readings", "\n".join(frames[1]))   # the screen moved on
        self.assertIn("Press Enter to go back (the simulation keeps running).", frames[0][-1])

    def test_a_finished_run_waits_for_enter_then_leaves(self):
        ctx, runner, _ = self.stack()
        runner.run_instant(self.data_file([100, 110]))
        frames, calls, _ = self.drive(ctx, iter([True]))
        self.assertEqual(calls, [None])            # waits as long as it takes
        self.assertEqual(len(frames), 1)
        self.assertIn("Simulation finished. Press Enter to go back.", frames[0][-1])

    def test_ctrl_c_just_leaves_the_screen(self):
        ctx, runner, _ = self.stack()
        runner.run_instant(self.data_file([100, 110]))

        def interrupted(timeout):
            raise KeyboardInterrupt

        watch(ctx, lambda _: None, redraw=lambda lines: None, wait=interrupted, size=SIZE)  # no crash


class SimMenuTests(WatchBase):
    def test_option_6_shows_the_live_screen(self):
        ctx, runner, _ = self.stack()
        runner.run_instant(self.data_file([100, 200, 100]))
        s = Script("6", "b")
        with mock.patch("sys.stdout", new_callable=io.StringIO) as shown:   # not a terminal: prints once
            sim_menu(ctx, s.input, s.out, role=Role.CLINICIAN)
        self.assertIn("Simulation - FINISHED", shown.getvalue())
        self.assertIn("Available actions - type a number from 1 to 6", s.text)
        self.assertIn("6) Watch live", s.text)


class TerminalHelperTests(unittest.TestCase):
    def test_redraw_prints_when_there_is_no_terminal(self):
        with mock.patch("sys.stdout", new_callable=io.StringIO) as shown:
            ui.redraw(["one", "two"])
        self.assertEqual(shown.getvalue(), "one\ntwo\n")

    def test_redraw_repaints_in_place_on_a_terminal(self):
        fake = io.StringIO()
        fake.isatty = lambda: True
        with mock.patch("sys.stdout", fake):
            ui.redraw(["one", "two"])
        self.assertEqual(fake.getvalue(), "\033[Hone\033[K\ntwo\033[K\n\033[J")

    def test_wait_for_enter_returns_at_once_without_a_terminal(self):
        with mock.patch("sys.stdin", io.StringIO("")):
            self.assertTrue(ui.wait_for_enter(5))
            self.assertTrue(ui.wait_for_enter(None))


class GraphActionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        previous = os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(os.chdir, previous)
        self.dir = Path(tmp.name)
        create_database()

    def context(self):
        from internal.auth import accounts
        accounts.add_patient("Pat", "", "Lee", "2000-01-01", 5.0, 3.0, 20.0, 10.0, "1357")
        clock = DemoClock()
        engine = AlertingEngine(DatabaseStore(reading_max_age=timedelta(minutes=15)), clock=clock)
        return AppContext(engine, SimulationRunner(engine, clock, report_dir=self.dir / "out"), clock)

    def test_nothing_stored_yet(self):
        ctx = self.context()
        s = Script()
        actions.view_graph(Session("1", Role.PATIENT), ctx, s.input, s.out)
        self.assertEqual(s.lines, ["No glucose readings or insulin doses yet."])

    def test_graphs_stored_readings_and_doses(self):
        ctx = self.context()
        path = self.dir / "demo_5_0500.txt"
        path.write_text("\n".join(map(str, [100, 220, 230, 90, 50, 60, 100])) + "\n")
        ctx.runner.run_instant(path)
        ctx.engine.bolus(Actor("2", Role.PATIENT), 2)
        s = Script()
        actions.view_graph(Session("2", Role.PATIENT), ctx, s.input, s.out)
        self.assertIn("Glucose and insulin doses, 2", s.lines[0])
        self.assertIn("Glucose (mg/dL)", s.text)
        self.assertIn("Insulin delivered", s.text)
        for mark in ("▲", "▼", "●", "█"):
            self.assertIn(mark, s.text)

    def test_every_role_has_the_graph_in_its_menu(self):
        ctx = self.context()
        for role in Role:
            menu = build_menus(Session("1", role), ctx)[role]
            self.assertIn("View glucose and dosing graph", menu)


if __name__ == "__main__":
    unittest.main()
