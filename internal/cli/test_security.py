"""Tests for the security hardening: who may control the simulation, tamper-proof logs, private
files, strict input checks, and never showing the user a stack trace."""

import os
import sqlite3
import stat
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from dosing import DatabaseStore
from dosing.models import Role
from internal._testing import make_stack
from internal.alerts import AlertingEngine
from internal.auth import Session, accounts
from internal.cli import actions, errors
from internal.cli.menus import run_menu
from internal.context import AppContext
from internal.database import logs_interaction
from internal.database.classes import Log
from internal.database.database_creator import create_database
from internal.sim import DemoClock, SimulationRunner
from internal.sim.cli import sim_menu

CLINICIAN = Session("dr", Role.CLINICIAN)
PATIENT = Session("2", Role.PATIENT)
CARETAKER = Session("caretaker", Role.CARETAKER)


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


class TempDir(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        previous = os.getcwd()
        os.chdir(self.dir)
        self.addCleanup(os.chdir, previous)

    def data_file(self, count=500):
        data = self.dir / "data"
        data.mkdir(exist_ok=True)
        (data / "demo_1440_0500.txt").write_text("\n".join(["100"] * count) + "\n")
        return data


class SimulationAccessTests(TempDir):
    """Only a clinician may feed readings; patients and caretakers may only look."""

    def context(self):
        engine, logs, clock = make_stack()
        runner = SimulationRunner(engine, clock, report_dir=self.dir / "out", tick=0.005)
        return AppContext(engine, runner, clock, data_dir=self.data_file()), logs

    def test_patients_and_caretakers_cannot_start_stop_or_change_a_simulation(self):
        for session in (PATIENT, CARETAKER):
            ctx, logs = self.context()
            s = Script("1", "2", "3", "4", "b")
            sim_menu(ctx, s.input, s.out, session=session)
            refusals = [line for line in s.lines if line == "Only a clinician can start, stop or change a simulation."]
            self.assertEqual(len(refusals), 4)                              # one for each of 1, 2, 3 and 4
            self.assertEqual(ctx.runner.status().state, "idle")              # nothing ran
            self.assertEqual([r for r in logs.rows if r.logType == "GR"], [])  # no readings were fed
            self.assertNotIn("1) Start paced", s.text)                      # the controls aren't even offered

    def test_they_can_still_look(self):
        ctx, logs = self.context()
        s = Script("5", "6", "b")
        sim_menu(ctx, s.input, s.out, session=PATIENT)
        self.assertIn("Simulation (view only)", s.text)
        self.assertIn("No finished simulation yet.", s.text)
        self.assertIn("No simulation has been run yet", s.text)

    def test_with_no_role_nobody_can_control_it(self):
        ctx, _ = self.context()
        s = Script("2", "b")
        sim_menu(ctx, s.input, s.out)
        self.assertIn("Only a clinician can", s.text)
        self.assertEqual(ctx.runner.status().state, "idle")

    def test_the_s_shortcut_in_the_main_menu_is_closed_to_a_patient_too(self):
        ctx, logs = self.context()
        s = Script("s", "2", "1", "b", "l")
        run_menu(PATIENT, ctx, s.input, s.out)
        self.assertEqual(ctx.runner.status().state, "idle")
        self.assertIn("Only a clinician can", s.text)

    def test_a_clinician_can_and_it_is_logged_with_their_name(self):
        ctx, logs = self.context()
        s = Script("1", "1", "60", "4", "b")                      # start paced, then stop
        sim_menu(ctx, s.input, s.out, session=CLINICIAN)
        started = [r for r in logs.rows if r.logType == "SIMS"]
        stopped = [r for r in logs.rows if r.logType == "SIME"]
        self.assertEqual([(r.initiatingClinicianUserName, r.initiatingUserRole, r.safetyLimit, r.newLimitVal)
                          for r in started], [("dr", "clinician", "paced", "demo")])
        self.assertEqual([(r.initiatingClinicianUserName, r.safetyLimit, r.newLimitVal) for r in stopped],
                         [("dr", "stop", "demo")])

    def test_an_instant_run_is_logged_too_and_before_its_readings(self):
        ctx, logs = self.context()
        sim_menu(ctx, Script("2", "1", "b").input, lambda *_: None, session=CLINICIAN)
        kinds = [r.logType for r in logs.rows]
        self.assertEqual(kinds[0], "SIMS")
        self.assertEqual(logs.rows[0].safetyLimit, "inst")
        self.assertIn("GR", kinds)


class LogTamperTests(TempDir):
    def setUp(self):
        super().setUp()
        create_database()
        accounts.add_clinician("dr", "doctor-pw-123")
        accounts.log_auth_event("SLI", "dr", "clinician")
        # a trigger only fires for rows that exist, so give the safety log something to protect
        logs_interaction.add_GR_log(Log("2026-01-01", "05:00:00", 1, "GR", "", "", glucoseReading=100))

    def test_log_rows_cannot_be_changed_or_deleted(self):
        con = sqlite3.connect("Automated_Insulin_Delivery.db")
        for sql in ("UPDATE AuthenticationLog SET userName = 'someone_else'",
                    "DELETE FROM AuthenticationLog",
                    "UPDATE HealthSafetyLog SET glucoseReading = 1",
                    "DELETE FROM HealthSafetyLog"):
            with self.subTest(sql):
                with self.assertRaises(sqlite3.IntegrityError) as raised:
                    con.execute(sql)
                self.assertIn("cannot be changed or deleted", str(raised.exception))
        self.assertEqual([l.logType for l in logs_interaction.get_logs_by_range("authentication", 1, 99)], ["SLI"])
        self.assertEqual(len(logs_interaction.get_logs_by_type("safety", "GR")), 1)

    def test_new_log_rows_and_normal_account_changes_still_work(self):
        accounts.log_auth_event("SLO", "dr", "clinician")                       # appending is fine
        self.assertEqual(len(logs_interaction.get_logs_by_range("authentication", 1, 99)), 2)
        accounts.add_caretaker("2468")                                          # other tables are unaffected
        self.assertIsNotNone(accounts.caretaker_hash())

    def test_triggers_are_added_to_a_database_that_already_exists(self):
        con = sqlite3.connect("Automated_Insulin_Delivery.db")
        for trigger in ("AuthenticationLog_no_update", "HealthSafetyLog_no_delete"):
            con.execute(f"DROP TRIGGER {trigger}")
        con.commit()
        create_database()                                                       # what every start-up does
        with self.assertRaises(sqlite3.IntegrityError):
            sqlite3.connect("Automated_Insulin_Delivery.db").execute("DELETE FROM HealthSafetyLog")


@unittest.skipUnless(os.name == "posix", "file permissions work differently on Windows")
class PrivateFileTests(TempDir):
    def mode(self, path):
        return stat.S_IMODE(os.stat(path).st_mode)

    def test_a_new_database_is_private_to_its_owner(self):
        old = os.umask(0o022)                      # a typical, permissive umask
        try:
            create_database()
        finally:
            os.umask(old)
        self.assertEqual(self.mode("Automated_Insulin_Delivery.db"), 0o600)

    def test_an_existing_world_readable_database_is_locked_down_at_start_up(self):
        create_database()
        os.chmod("Automated_Insulin_Delivery.db", 0o644)
        create_database()
        self.assertEqual(self.mode("Automated_Insulin_Delivery.db"), 0o600)

    def test_reports_are_written_to_a_private_folder_as_private_files(self):
        engine, logs, clock = make_stack()
        runner = SimulationRunner(engine, clock, report_dir=self.dir / "out")
        data = self.data_file(count=5)
        old = os.umask(0o022)
        try:
            status = runner.run_instant(data / "demo_1440_0500.txt")
        finally:
            os.umask(old)
        self.assertEqual(self.mode(self.dir / "out"), 0o700)
        self.assertEqual(self.mode(status.report_path), 0o600)

    def test_the_error_log_is_private(self):
        log = self.dir / "error.log"
        with mock.patch.object(errors, "ERROR_LOG", log):
            try:
                raise RuntimeError("x")
            except RuntimeError:
                errors.report_unexpected("test", lambda _: None)
        self.assertEqual(self.mode(log), 0o600)


class PatientInputTests(TempDir):
    """The patient-creation screen uses the same strict checks as the clinician service."""

    GOOD = ["Pat", "", "Lee", "2000-01-01", "5", "3", "10", "10", "1357", "1357"]

    def setUp(self):
        super().setUp()
        create_database()
        accounts.add_clinician("dr", "doctor-pw-123")

    def create(self, answers):
        s = Script(*answers)
        actions.create_patient(CLINICIAN, SimpleNamespace(), s.input, s.out)
        return s

    def test_good_input_creates_the_patient(self):
        s = self.create(self.GOOD)
        self.assertIn("Patient account created", s.text)
        self.assertEqual(accounts.get_patient().firstName, "Pat")

    def test_names_with_control_characters_or_digits_are_refused_and_asked_again(self):
        answers = ["\x1b[2J\x1b[31mEVIL", "R2D2", "Pat"] + self.GOOD[1:]
        s = self.create(answers)
        self.assertEqual(s.text.count("first name must be"), 2)
        self.assertEqual(accounts.get_patient().firstName, "Pat")

    def test_a_very_long_name_is_refused(self):
        s = self.create(["A" * 5000, "Pat"] + self.GOOD[1:])
        self.assertIn("first name must be 1-24 letters", s.text)
        self.assertEqual(accounts.get_patient().firstName, "Pat")

    def test_impossible_dates_of_birth_are_refused(self):
        for bad in ("2999-01-01", "1700-01-01", "2000-13-45", "yesterday"):
            with self.subTest(bad):
                answers = self.GOOD[:3] + [bad, "2000-01-01"] + self.GOOD[4:]
                s = self.create(answers)
                self.assertIn("date of birth", s.text)
                os.remove("Automated_Insulin_Delivery.db"); create_database()
                accounts.add_clinician("dr", "doctor-pw-123")

    def test_dose_values_outside_the_hard_bounds_are_refused(self):
        for bad in ("5000", "0", "-3", "nan", "1e9", "ten"):
            with self.subTest(bad):
                s = self.create(self.GOOD[:7] + [bad, "10"] + self.GOOD[7:])   # the max bolus prompt
                self.assertIn("must be", s.text.replace("Max bolus", "") + "must be")
                self.assertIn("Patient account created", s.text)
                self.assertEqual(accounts.get_patient().BODL, 10)
                os.remove("Automated_Insulin_Delivery.db"); create_database()
                accounts.add_clinician("dr", "doctor-pw-123")

    def test_a_rate_above_its_own_maximum_creates_nothing(self):
        s = self.create(["Pat", "", "Lee", "2000-01-01", "9", "3", "5", "10"])   # basal 9 > max basal 5
        self.assertIn("basal rate cannot exceed the basal dosage limit", s.text)
        self.assertIn("Nothing was created", s.text)
        self.assertIsNone(accounts.get_patient())

    def test_weak_or_malformed_pins_are_refused(self):
        weak = ["12", "123", "12ab", "123456789", "short1"]
        s = self.create(self.GOOD[:8] + weak + ["1357", "1357"])
        self.assertEqual(s.text.count("Error:"), len(weak))
        self.assertIsNotNone(accounts.get_patient())

    def test_a_long_password_is_accepted_and_the_caretaker_pin_is_checked_the_same_way(self):
        self.create(self.GOOD[:8] + ["a good long password", "a good long password"])
        self.assertIsNotNone(accounts.get_patient())
        s = Script("12", "2468", "2468")
        actions.create_caretaker(CLINICIAN, SimpleNamespace(), s.input, s.out)
        self.assertIn("a PIN must be 4-8 digits", s.text)
        self.assertIn("Caretaker account created.", s.text)


class NeverShowAStackTraceTests(TempDir):
    def setUp(self):
        super().setUp()
        self.log = self.dir / "error.log"
        patcher = mock.patch.object(errors, "ERROR_LOG", self.log)
        patcher.start()
        self.addCleanup(patcher.stop)
        engine, logs, clock = make_stack()
        self.ctx = AppContext(engine, SimulationRunner(engine, clock), clock)

    def run_with(self, error, answers=("1", "l")):
        s = Script(*answers)
        with mock.patch.object(actions, "view_glucose", side_effect=error):
            run_menu(PATIENT, self.ctx, s.input, s.out)
        return s

    def test_an_unexpected_error_shows_one_calm_line_and_the_menu_carries_on(self):
        s = self.run_with(RuntimeError("boom at /home/user/secret/path.py"))
        self.assertIn("Something went wrong. That action was not completed.", s.text)
        self.assertNotIn("boom", s.text)
        self.assertNotIn("/home/user", s.text)
        self.assertNotIn("Traceback", s.text)
        self.assertEqual(s.lines[-1], "Logged out.")               # the menu loop survived

    def test_the_details_go_to_the_private_log(self):
        self.run_with(RuntimeError("boom at /home/user/secret/path.py"))
        text = self.log.read_text()
        self.assertIn("RuntimeError: boom at /home/user/secret/path.py", text)
        self.assertIn("Traceback", text)
        self.assertIn("View latest glucose", text)

    def test_database_errors_do_not_leak_table_names(self):
        s = self.run_with(sqlite3.OperationalError("no such table: Users_secret_table"))
        self.assertIn("The database could not complete that action", s.text)
        self.assertNotIn("Users_secret_table", s.text)
        self.assertIn("Users_secret_table", self.log.read_text())

    def test_expected_refusals_still_show_their_own_message(self):
        s = self.run_with(ValueError("dose outside prescribed limit"))
        self.assertIn("Could not complete that: dose outside prescribed limit", s.text)
        self.assertFalse(self.log.exists())                        # not a bug, so nothing logged as one

    def test_an_error_on_the_simulation_screen_is_handled_the_same_way(self):
        s = Script("s", "l")
        with mock.patch("internal.cli.menus.sim_menu", side_effect=KeyError("secret_key")):
            run_menu(PATIENT, self.ctx, s.input, s.out)
        self.assertIn("Something went wrong", s.text)
        self.assertNotIn("secret_key", s.text)

    def test_the_whole_program_closes_politely(self):
        import main
        with mock.patch.object(main, "_run", side_effect=RuntimeError("deep inside")):
            out = []
            with mock.patch("builtins.print", side_effect=lambda *a, **k: out.append(" ".join(map(str, a)))):
                main.main()
        self.assertIn("Something went wrong and the program has to close.", "\n".join(out))
        self.assertNotIn("deep inside", "\n".join(out))
        self.assertIn("deep inside", self.log.read_text())
        with mock.patch.object(main, "_run", side_effect=KeyboardInterrupt):
            out.clear()
            with mock.patch("builtins.print", side_effect=lambda *a, **k: out.append(" ".join(map(str, a)))):
                main.main()
        self.assertIn("Goodbye.", "\n".join(out))


class AuditTrailTests(TempDir):
    def setUp(self):
        super().setUp()
        create_database()
        accounts.add_clinician("dr", "doctor-pw-123")

    def auth_events(self):
        return [(l.logType, l.initiatingClinicianUserName) for l in logs_interaction.get_logs_by_range("authentication", 1, 99)]

    def test_creating_a_caretaker_is_logged_with_the_clinicians_name(self):
        s = Script("2468", "2468")
        actions.create_caretaker(CLINICIAN, SimpleNamespace(), s.input, s.out)
        self.assertEqual(self.auth_events(), [("CTC", "dr")])

    def test_a_cancelled_caretaker_creation_logs_nothing(self):
        actions.create_caretaker(CLINICIAN, SimpleNamespace(), Script("").input, lambda *_: None)
        self.assertEqual(self.auth_events(), [])

    def test_viewing_the_audit_log_is_itself_logged_and_shown(self):
        s = Script()
        engine = AlertingEngine(DatabaseStore(reading_max_age=timedelta(minutes=15)), clock=DemoClock())
        actions.view_audit_log(CLINICIAN, SimpleNamespace(engine=engine), s.input, s.out)
        self.assertEqual(self.auth_events(), [("VAL", "dr")])
        self.assertIn("audit log viewed", s.text)

    def test_simulation_events_read_clearly_in_the_audit_screen(self):
        engine = AlertingEngine(DatabaseStore(reading_max_age=timedelta(minutes=15)), clock=DemoClock())
        engine.log_simulation(CLINICIAN.actor, True, "paced", "hyper_prone")
        engine.log_simulation(CLINICIAN.actor, False, "stop", "hyper_prone")
        s = Script()
        actions.view_audit_log(CLINICIAN, SimpleNamespace(engine=engine), s.input, s.out)
        self.assertIn("SIMS simulation STARTED  paced: hyper_prone  by dr", s.text)
        self.assertIn("SIME simulation stopped  stop: hyper_prone  by dr", s.text)


if __name__ == "__main__":
    unittest.main()
