"""Auth + CLI tests against a real temporary SQLite database (no mocks)."""

import importlib
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from dosing import DatabaseStore
from dosing.models import Role
from internal.alerts import AlertingEngine
from internal.auth import (Action, AuthService, Forbidden, InvalidCredentials, LockedOut,
                           SessionExpired, accounts, authorize, hash_secret, verify_secret)
from internal.cli import actions
from internal.cli.menus import build_menus, run_menu
from internal.context import AppContext
from internal.database import logs_interaction, users_interaction
from internal.database.classes import Caretaker, Clinician, Patient

T0 = datetime(2026, 11, 13, 12, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now


class DbCase(unittest.TestCase):
    def setUp(self):
        self._cwd = os.getcwd()
        self._tmp = tempfile.TemporaryDirectory()
        os.chdir(self._tmp.name)
        # create the tables in the temporary current directory
        importlib.import_module("internal.database.database_creator").create_database()
        self.clock = Clock()
        self.auth = AuthService(self.clock)

    def tearDown(self):
        os.chdir(self._cwd)
        self._tmp.cleanup()

    def add_all(self):
        users_interaction.add_clinician(Clinician(1, "dr", hash_secret("doctor-pw")))
        users_interaction.add_caretaker(Caretaker(2, hash_secret("2468"), False))
        users_interaction.add_patient(Patient(3, "Pat", "", "Lee", "2000-01-01", 5, 3, 20, 10, 70, 180,
                                              "08:00:00", hash_secret("1357"), False, "", "", ""))


class HashingTests(unittest.TestCase):
    def test_roundtrip_and_salt(self):
        a, b = hash_secret("pw"), hash_secret("pw")
        self.assertNotEqual(a, b)
        self.assertTrue(verify_secret("pw", a))
        self.assertFalse(verify_secret("nope", a))
        self.assertFalse(verify_secret("pw", None))
        self.assertFalse(verify_secret("pw", "garbage"))

    def test_cost_settings_read_from_the_database_are_capped(self):
        import time
        good = hash_secret("pw")
        _, n, r, p, salt, digest = good.split("$")
        for bad in (f"scrypt${2**20}${r}${p}${salt}${digest}",       # far more memory than we ever use
                    f"scrypt${n}${64}${p}${salt}${digest}",
                    f"scrypt${n}${r}${16}${salt}${digest}",
                    f"scrypt$3${r}${p}${salt}${digest}",             # not a power of two
                    f"scrypt$0${r}${p}${salt}${digest}",
                    f"scrypt${n}${r}${p}${salt}$"):                   # empty hash
            start = time.monotonic()
            self.assertFalse(verify_secret("pw", bad))
            self.assertLess(time.monotonic() - start, 2)             # rejected at the normal cost, not a huge one
        self.assertTrue(verify_secret("pw", good))


class LoginTests(DbCase):
    def test_no_accounts_means_invalid_credentials_not_crash(self):
        for role, name in ((Role.PATIENT, None), (Role.CARETAKER, None), (Role.CLINICIAN, "dr")):
            with self.assertRaises(InvalidCredentials):
                self.auth.login(role, name, "x")

    def test_each_role_logs_in_and_out_and_events_are_logged(self):
        self.add_all()
        s1 = self.auth.login(Role.CLINICIAN, "dr", "doctor-pw")
        s2 = self.auth.login(Role.CARETAKER, None, "2468")
        s3 = self.auth.login(Role.PATIENT, None, "1357")
        self.assertEqual((s1.user_id, s3.user_id), ("dr", "3"))
        for s in (s1, s2, s3):
            self.auth.logout(s)
        logs = logs_interaction.get_logs_by_range("authentication", 1, 100)
        self.assertEqual([l.logType for l in logs], ["SLI"] * 3 + ["SLO"] * 3)
        self.assertEqual(logs[0].initiatingClinicianUserName, "dr")
        with self.assertRaises(SessionExpired):
            s1.check()

    def test_wrong_credentials(self):
        self.add_all()
        for args in ((Role.CLINICIAN, "dr", "bad"), (Role.CLINICIAN, "ghost", "doctor-pw"),
                     (Role.PATIENT, None, "0000"), (Role.CARETAKER, None, "1357")):
            with self.assertRaises(InvalidCredentials):
                self.auth.login(*args)

    def test_lockout_then_recovery(self):
        self.add_all()
        for _ in range(5):
            with self.assertRaises(InvalidCredentials):
                self.auth.login(Role.PATIENT, None, "bad")
        with self.assertRaises(LockedOut):
            self.auth.login(Role.PATIENT, None, "1357")   # even the right PIN is refused
        self.clock.now += timedelta(minutes=6)
        self.assertEqual(self.auth.login(Role.PATIENT, None, "1357").role, Role.PATIENT)


class FailedLoginLogTests(DbCase):
    def events(self, kind=None):
        logs = logs_interaction.get_logs_by_range("authentication", 1, 10**6)
        return [(l.logType, l.initiatingClinicianUserName, l.initiatingUserRole)
                for l in logs if kind is None or l.logType == kind]

    def test_a_failed_login_is_logged_with_the_role_and_the_clinician_name_tried(self):
        self.add_all()
        for args in ((Role.CLINICIAN, "dr", "bad"), (Role.CLINICIAN, "ghost", "x"),
                     (Role.PATIENT, None, "0000"), (Role.CARETAKER, None, "1357")):
            with self.assertRaises(InvalidCredentials):
                self.auth.login(*args)
        self.assertEqual(self.events("LFL"), [("LFL", "dr", "clinician"), ("LFL", "ghost", "clinician"),
                                              ("LFL", "", "patient"), ("LFL", "", "caretaker")])
        self.assertEqual(self.events("SLI"), [])                # nobody got in

    def test_a_successful_login_logs_no_failure(self):
        self.add_all()
        self.auth.login(Role.PATIENT, None, "1357")
        self.assertEqual(self.events("LFL"), [])

    def test_lockout_is_logged_for_every_blocked_attempt(self):
        self.add_all()
        for _ in range(5):
            with self.assertRaises(InvalidCredentials):
                self.auth.login(Role.PATIENT, None, "bad")
        for pin in ("bad", "1357"):                             # even the right PIN is blocked
            with self.assertRaises(LockedOut):
                self.auth.login(Role.PATIENT, None, pin)
        self.assertEqual(len(self.events("LFL")), 5)
        self.assertEqual(self.events("LLO"), [("LLO", "", "patient")] * 2)

    def test_the_tried_name_cannot_mangle_the_log(self):
        self.add_all()
        nasty = "dr\x1b[31m\nEVIL" + "x" * 60
        with self.assertRaises(InvalidCredentials):
            self.auth.login(Role.CLINICIAN, nasty, "bad")
        ((_, name, _),) = self.events("LFL")
        self.assertTrue(name.isprintable() and len(name) <= 24)
        self.assertTrue(name.startswith("dr"))


class LockoutTests(DbCase):
    """The lockout is rebuilt from the audit log: it survives a restart and gets longer with each round."""

    def setUp(self):
        super().setUp()
        self.add_all()

    def fail(self, times, role=Role.PATIENT, name=None, secret="bad"):
        for _ in range(times):
            with self.assertRaises(InvalidCredentials):
                self.auth.login(role, name, secret)

    def fail_patiently(self, times):
        """Fail one at a time, waiting out each lock first (every failure past the fifth re-locks)."""
        for _ in range(times):
            self.clock.now += timedelta(minutes=61)
            self.fail(1)

    def locked_message(self, role=Role.PATIENT, name=None, secret="1357"):
        with self.assertRaises(LockedOut) as raised:
            self.auth.login(role, name, secret)
        return str(raised.exception)

    def test_five_failures_lock_for_five_minutes_and_the_message_says_how_long(self):
        self.fail(5)
        self.assertEqual(self.locked_message(), "Too many failed attempts. Try again in 5 minutes.")
        self.clock.now += timedelta(minutes=4, seconds=30)
        self.assertEqual(self.locked_message(), "Too many failed attempts. Try again in 1 minute.")
        self.clock.now += timedelta(minutes=1)
        self.assertEqual(self.auth.login(Role.PATIENT, None, "1357").role, Role.PATIENT)

    def test_a_restart_does_not_give_the_attacker_fresh_guesses(self):
        self.fail(5)
        restarted = AuthService(self.clock)                     # a brand new process, same database
        with self.assertRaises(LockedOut):
            restarted.login(Role.PATIENT, None, "1357")         # even the right PIN is refused
        self.fail(0)
        self.clock.now += timedelta(minutes=6)
        self.assertEqual(restarted.login(Role.PATIENT, None, "1357").role, Role.PATIENT)

    def test_each_round_of_failures_locks_for_longer(self):
        self.fail(5)
        self.assertIn("5 minutes", self.locked_message())
        self.fail_patiently(3)                                   # 8 failures in a row now
        self.assertIn("15 minutes", self.locked_message())
        self.fail_patiently(4)                                   # 12 in a row
        self.assertIn("60 minutes", self.locked_message())
        self.fail_patiently(1)                                   # never longer than an hour
        self.assertIn("60 minutes", self.locked_message())

    def test_trying_during_a_lockout_does_not_extend_it(self):
        self.fail(5)
        for _ in range(4):
            self.clock.now += timedelta(minutes=1)
            self.locked_message(secret="still guessing")
        self.clock.now += timedelta(minutes=1, seconds=1)        # five minutes after the last real failure
        self.assertEqual(self.auth.login(Role.PATIENT, None, "1357").role, Role.PATIENT)

    def test_a_successful_login_starts_the_count_again(self):
        self.fail(4)
        self.auth.login(Role.PATIENT, None, "1357")
        self.fail(4)                                             # 4 + 4 would be locked if it hadn't reset
        self.assertEqual(self.auth.login(Role.PATIENT, None, "1357").role, Role.PATIENT)

    def test_old_failures_are_forgotten_after_a_day(self):
        self.fail(5)
        self.clock.now += timedelta(hours=25)
        self.fail(4)                                             # would be the 9th, but the old ones are gone
        self.assertEqual(self.auth.login(Role.PATIENT, None, "1357").role, Role.PATIENT)

    def test_accounts_are_locked_independently(self):
        self.fail(5)
        self.assertEqual(self.auth.login(Role.CARETAKER, None, "2468").role, Role.CARETAKER)
        self.assertEqual(self.auth.login(Role.CLINICIAN, "dr", "doctor-pw").role, Role.CLINICIAN)

    def test_a_clinician_name_is_locked_whatever_its_capitals(self):
        self.fail(3, Role.CLINICIAN, "dr")
        self.fail(2, Role.CLINICIAN, "DR")
        self.assertIn("5 minutes", self.locked_message(Role.CLINICIAN, "Dr", "doctor-pw"))

    def test_unknown_names_are_locked_too_so_the_lock_does_not_reveal_which_exist(self):
        self.fail(5, Role.CLINICIAN, "ghost")
        self.assertIn("5 minutes", self.locked_message(Role.CLINICIAN, "ghost"))

    def test_rechecking_your_own_secret_is_locked_out_like_a_login(self):
        session = self.auth.login(Role.PATIENT, None, "1357")
        self.auth.verify_current(session, "1357")                # right secret: fine
        for _ in range(5):
            with self.assertRaises(InvalidCredentials):
                self.auth.verify_current(session, "bad")
        with self.assertRaises(LockedOut):
            self.auth.verify_current(session, "1357")


class SessionAndPermissionTests(DbCase):
    def test_idle_timeout(self):
        self.add_all()
        s = self.auth.login(Role.PATIENT, None, "1357")
        self.clock.now += timedelta(minutes=19)
        s.check()                                          # activity resets the timer
        self.clock.now += timedelta(minutes=19)
        s.check()
        self.clock.now += timedelta(minutes=21)
        with self.assertRaises(SessionExpired):
            s.check()

    def test_permissions(self):
        self.add_all()
        patient = self.auth.login(Role.PATIENT, None, "1357")
        clinician = self.auth.login(Role.CLINICIAN, "dr", "doctor-pw")
        authorize(patient, Action.REQUEST_BOLUS)
        authorize(clinician, Action.SET_LIMITS)
        for action in (Action.SET_LIMITS, Action.CREATE_PATIENT, Action.VIEW_AUDIT_LOG, Action.FEED_READINGS):
            with self.assertRaises(Forbidden):
                authorize(patient, action)
        with self.assertRaises(Forbidden):
            authorize(clinician, Action.REQUEST_BOLUS)


class CliTests(DbCase):
    def setUp(self):
        super().setUp()
        self.add_all()
        engine = AlertingEngine(DatabaseStore(reading_max_age=timedelta(minutes=15)),
                                clock=self.clock)
        self.ctx = AppContext(engine=engine, runner=None, clock=self.clock)

    def run_script(self, session, inputs):
        out, it = [], iter(inputs)
        run_menu(session, self.ctx, lambda prompt="": next(it), out.append)
        return "\n".join(map(str, out))

    def labels(self, role, session):
        return list(build_menus(session, self.ctx)[role])

    def test_clinician_sets_limits_then_patient_requests_bolus(self):
        clin = self.auth.login(Role.CLINICIAN, "dr", "doctor-pw")
        pat = self.auth.login(Role.PATIENT, None, "1357")
        n = self.labels(Role.CLINICIAN, clin).index("Set dosage limits and alert thresholds") + 1
        out = self.run_script(clin, [str(n), "8", "15", "65", "200", "l"])
        self.assertIn("Limits updated.", out)
        patient = users_interaction.get_patient_record()
        self.assertEqual((patient.BODL, patient.BADL, patient.LBSAT, patient.HBSAT), (8, 15, 65, 200))
        psl = {l.safetyLimit: float(l.newLimitVal) for l in logs_interaction.get_logs_by_type("safety", "PSL")}
        self.assertEqual(psl, {"BODL": 8.0, "BADL": 15.0, "LBSAT": 65.0, "HBSAT": 200.0})

        b = self.labels(Role.PATIENT, pat).index("Request bolus dose") + 1
        out = self.run_script(pat, [str(b), "5", "l"])          # no recent glucose reading yet
        self.assertIn("Bolus refused", out)
        self.ctx.engine.record_glucose(clin.actor, 120, T0)
        out = self.run_script(pat, [str(b), "5", str(b), "50", "l"])
        self.assertIn("Bolus of 5 units delivered.", out)
        self.assertIn("Bolus refused", out)                     # 50 is over the limit
        out = self.run_script(pat, [str(self.labels(Role.PATIENT, pat).index("Review delivery history") + 1), "l"])
        self.assertIn("bolus", out)

    def test_set_basal_time_validates(self):
        pat = self.auth.login(Role.PATIENT, None, "1357")
        n = self.labels(Role.PATIENT, pat).index("Set basal dose time") + 1
        out = self.run_script(pat, [str(n), "25:99", "07:30", "l"])
        self.assertIn("Use 24-hour", out)
        self.assertEqual(users_interaction.get_patient_record().BAIDT, "07:30:00")

    def test_basal_time_change_is_logged_with_who_made_it(self):
        pat = self.auth.login(Role.PATIENT, None, "1357")
        n = self.labels(Role.PATIENT, pat).index("Set basal dose time") + 1
        self.run_script(pat, [str(n), "25:99", "07:30", "l"])      # the invalid time is not logged
        (row,) = logs_interaction.get_logs_by_type("safety", "PSL")
        self.assertEqual((row.safetyLimit, row.newLimitVal, row.initiatingUserRole),
                         ("BAIDT", "07:30:00", "patient"))
        clin = self.auth.login(Role.CLINICIAN, "dr", "doctor-pw")
        a = self.labels(Role.CLINICIAN, clin).index("View audit log") + 1
        self.assertIn("BAIDT=07:30:00", self.run_script(clin, [str(a), "l"]))

    def test_refused_bolus_is_logged_and_the_audit_screen_explains_it(self):
        pat = self.auth.login(Role.PATIENT, None, "1357")
        b = self.labels(Role.PATIENT, pat).index("Request bolus dose") + 1
        self.assertIn("Bolus refused", self.run_script(pat, [str(b), "5", "l"]))   # no reading yet
        (row,) = logs_interaction.get_logs_by_type("safety", "BOIR")
        self.assertEqual((row.insulinAmount, row.safetyLimit, row.initiatingUserRole),
                         (5, "NOGLU", "patient"))
        self.assertEqual(logs_interaction.get_logs_by_type("safety", "BOID"), [])   # nothing delivered
        clin = self.auth.login(Role.CLINICIAN, "dr", "doctor-pw")
        a = self.labels(Role.CLINICIAN, clin).index("View audit log") + 1
        out = self.run_script(clin, [str(a), "l"])
        self.assertIn("bolus REFUSED", out)
        self.assertIn("asked for 5 units - refused: no glucose reading yet", out)

    def test_failed_logins_show_up_in_the_audit_screen(self):
        with self.assertRaises(InvalidCredentials):
            self.auth.login(Role.PATIENT, None, "0000")
        clin = self.auth.login(Role.CLINICIAN, "dr", "doctor-pw")
        a = self.labels(Role.CLINICIAN, clin).index("View audit log") + 1
        self.assertIn("LFL  FAILED login  patient", self.run_script(clin, [str(a), "l"]))

    def test_ids_are_auto_assigned_and_never_collide(self):
        os.remove("Automated_Insulin_Delivery.db")
        importlib.import_module("internal.database.database_creator").create_database()
        users_interaction.add_clinician(Clinician(accounts.next_user_id(), "dr", hash_secret("doctor-pw")))
        clin = self.auth.login(Role.CLINICIAN, "dr", "doctor-pw")
        n = self.labels(Role.CLINICIAN, clin).index("Create patient account") + 1
        out = self.run_script(clin, [str(n), "Pat", "", "Lee", "2000-01-01",
                                     "1", "1", "5", "5", "4321", "4321", "l"])
        self.assertIn("Patient ID: 2", out)       # the clinician already holds ID 1
        self.assertIn("Daily basal insulin will be given at 08:00.", out)   # the clinician is told, not asked
        self.assertIn("Set basal dose time", out)
        self.assertEqual(users_interaction.get_patient_record().BAIDT, "08:00:00")
        self.assertEqual(users_interaction.get_patient_record().userID, 2)

    def test_create_patient_and_audit_log(self):
        clin = self.auth.login(Role.CLINICIAN, "dr", "doctor-pw")
        n = self.labels(Role.CLINICIAN, clin).index("Create patient account") + 1
        out = self.run_script(clin, [str(n), "l"])
        self.assertIn("already has a patient", out)             # add_all created one
        a = self.labels(Role.CLINICIAN, clin).index("View audit log") + 1
        out = self.run_script(clin, [str(a), "l"])
        self.assertIn("SLI", out)

    def test_patient_menu_has_no_clinician_items(self):
        pat = self.auth.login(Role.PATIENT, None, "1357")
        self.assertNotIn("View audit log", self.labels(Role.PATIENT, pat))
        self.assertNotIn("Set dosage limits and alert thresholds", self.labels(Role.PATIENT, pat))

    def test_expired_session_ends_menu(self):
        pat = self.auth.login(Role.PATIENT, None, "1357")
        self.clock.now += timedelta(minutes=30)
        self.assertIn("expired", self.run_script(pat, ["1"]).lower())


if __name__ == "__main__":
    unittest.main()
