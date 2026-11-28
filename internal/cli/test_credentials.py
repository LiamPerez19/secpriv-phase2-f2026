"""Changing PINs and passwords, resetting them, and removing accounts."""

import os
import tempfile
import unittest
from types import SimpleNamespace

from dosing.models import Role
from internal.auth import (
    Action, AuthService, Forbidden, InvalidCredentials, LockedOut, Session, accounts, authorize,
)
from internal.cli.credentials import change_my_secret, manage_accounts
from internal.cli.menus import build_menus, run_menu
from internal.context import AppContext
from internal.database import logs_interaction, users_interaction
from internal.database.database_creator import create_database
from internal._testing import make_stack
from internal.sim import SimulationRunner

DR = Session("dr", Role.CLINICIAN)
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


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        previous = os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(os.chdir, previous)
        create_database()
        accounts.add_clinician("dr", "doctor-pw-1")
        accounts.add_clinician("dr_two", "second-pw-2")
        accounts.add_patient("Pat", "", "Lee", "2000-01-01", 5.0, 3.0, 20.0, 10.0, "1357")
        accounts.add_caretaker("2468")
        self.auth = AuthService()
        self.ctx = SimpleNamespace(auth=self.auth)

    def change(self, session, *answers):
        s = Script(*answers)
        change_my_secret(session, self.ctx, s.input, s.out)
        return s

    def manage(self, *answers, session=DR):
        s = Script(*answers)
        manage_accounts(session, self.ctx, s.input, s.out)
        return s

    def can_log_in(self, role, name, secret):
        try:
            self.auth.login(role, name, secret)
            return True
        except (InvalidCredentials, LockedOut):
            return False

    def events(self, kind):
        return [(l.initiatingClinicianUserName, l.initiatingUserRole)
                for l in logs_interaction.get_logs_by_type("authentication", kind)]


class ChangeOwnSecretTests(Base):
    def test_a_patient_changes_their_pin(self):
        s = self.change(PATIENT, "1357", "4321", "4321")
        self.assertIn("Your PIN/password was changed", s.text)
        self.assertTrue(self.can_log_in(Role.PATIENT, None, "4321"))
        self.assertFalse(self.can_log_in(Role.PATIENT, None, "1357"))
        self.assertEqual(self.events("PWC"), [("", "patient")])

    def test_the_caretaker_and_a_clinician_can_too(self):
        self.change(CARETAKER, "2468", "8642", "8642")
        self.assertTrue(self.can_log_in(Role.CARETAKER, None, "8642"))
        self.assertFalse(self.can_log_in(Role.CARETAKER, None, "2468"))
        self.change(DR, "doctor-pw-1", "brand-new-pw", "brand-new-pw")
        self.assertTrue(self.can_log_in(Role.CLINICIAN, "dr", "brand-new-pw"))
        self.assertFalse(self.can_log_in(Role.CLINICIAN, "dr", "doctor-pw-1"))
        self.assertEqual(self.events("PWC"), [("", "caretaker"), ("dr", "clinician")])

    def test_the_current_secret_must_be_right_and_wrong_guesses_are_logged(self):
        with self.assertRaises(InvalidCredentials):
            self.change(PATIENT, "0000")
        self.assertTrue(self.can_log_in(Role.PATIENT, None, "1357"))       # nothing changed
        self.assertEqual(self.events("PWC"), [])
        self.assertEqual(self.events("LFL"), [("", "patient")])

    def test_guessing_the_current_secret_over_and_over_locks_the_account(self):
        for _ in range(5):
            with self.assertRaises(InvalidCredentials):
                self.change(PATIENT, "0000")
        with self.assertRaises(LockedOut):
            self.change(PATIENT, "1357")                                   # even the right one now

    def test_weak_new_secrets_are_asked_again(self):
        s = self.change(PATIENT, "1357", "12", "abcd", "123456789", "4321", "4321")
        self.assertEqual(s.text.count("Error:"), 3)
        self.assertTrue(self.can_log_in(Role.PATIENT, None, "4321"))

    def test_a_clinician_needs_a_real_password_not_a_pin(self):
        s = self.change(DR, "doctor-pw-1", "1234", "short", "long-enough-1", "long-enough-1")
        self.assertEqual(s.text.count("a password must be at least 8 characters"), 2)
        self.assertTrue(self.can_log_in(Role.CLINICIAN, "dr", "long-enough-1"))

    def test_the_new_one_must_differ_and_be_typed_the_same_twice(self):
        s = self.change(PATIENT, "1357", "1357", "4321", "9999", "4321", "4321")
        self.assertIn("must be different", s.text)
        self.assertIn("Entries did not match.", s.text)
        self.assertTrue(self.can_log_in(Role.PATIENT, None, "4321"))

    def test_blank_answers_cancel_without_changing_anything(self):
        self.assertIn("Cancelled.", self.change(PATIENT, "").text)
        self.assertIn("Cancelled.", self.change(PATIENT, "1357", "").text)
        self.assertTrue(self.can_log_in(Role.PATIENT, None, "1357"))
        self.assertEqual(self.events("PWC"), [])

    def test_switching_between_a_pin_and_a_password_leaves_no_old_secret_behind(self):
        self.change(PATIENT, "1357", "a good long password", "a good long password")
        self.assertFalse(self.can_log_in(Role.PATIENT, None, "1357"))
        self.change(PATIENT, "a good long password", "2468", "2468")
        self.assertFalse(self.can_log_in(Role.PATIENT, None, "a good long password"))
        self.assertTrue(self.can_log_in(Role.PATIENT, None, "2468"))

    def test_without_the_login_service_it_says_so_instead_of_crashing(self):
        self.ctx = SimpleNamespace(auth=None)
        self.assertIn("login service", self.change(PATIENT, "1357").text)


class ManageAccountsTests(Base):
    def test_a_clinician_resets_the_patients_pin_after_confirming_their_own_password(self):
        s = self.manage("1", "doctor-pw-1", "4321", "4321", "b")
        self.assertIn("The patient's PIN/password was reset", s.text)
        self.assertTrue(self.can_log_in(Role.PATIENT, None, "4321"))
        self.assertFalse(self.can_log_in(Role.PATIENT, None, "1357"))
        self.assertEqual(self.events("RSP"), [("dr", "clinician")])

    def test_the_wrong_clinician_password_resets_nothing(self):
        s = self.manage("1", "not-my-password", "b")
        self.assertIn("Invalid credentials.", s.text)
        self.assertTrue(self.can_log_in(Role.PATIENT, None, "1357"))
        self.assertEqual(self.events("RSP"), [])

    def test_a_reset_also_ends_a_lockout_so_the_patient_can_get_back_in(self):
        for _ in range(5):
            self.assertFalse(self.can_log_in(Role.PATIENT, None, "bad"))
        self.assertFalse(self.can_log_in(Role.PATIENT, None, "1357"))      # locked out
        self.manage("1", "doctor-pw-1", "4321", "4321", "b")
        self.assertTrue(self.can_log_in(Role.PATIENT, None, "4321"))

    def lock(self, role, name=None):
        for _ in range(5):
            self.assertFalse(self.can_log_in(role, name, "bad"))

    def test_unlocking_keeps_the_pin_and_lets_the_right_one_work_again(self):
        self.lock(Role.PATIENT)
        self.assertFalse(self.can_log_in(Role.PATIENT, None, "1357"))       # locked out
        s = self.manage("5", "1", "doctor-pw-1", "b")
        self.assertIn("the patient: locked for about 5 more minutes", s.text)
        self.assertIn("can log in again with their existing PIN", s.text)
        self.assertEqual(self.events("UNL"), [("dr>patient:", "clinician")])
        self.assertFalse(self.can_log_in(Role.PATIENT, None, "bad"))         # one wrong guess counts once
        self.assertTrue(self.can_log_in(Role.PATIENT, None, "1357"))         # the old PIN still works

    def test_unlocking_needs_the_clinicians_own_password(self):
        self.lock(Role.CARETAKER)
        self.assertIn("Invalid credentials.", self.manage("5", "1", "wrong", "b").text)
        self.assertEqual(self.events("UNL"), [])
        self.assertFalse(self.can_log_in(Role.CARETAKER, None, "2468"))      # still locked

    def test_another_clinician_can_be_unlocked_but_only_that_one(self):
        self.lock(Role.CLINICIAN, "dr_two")
        self.lock(Role.PATIENT)
        s = self.manage("5", "1", "doctor-pw-1", "b")                        # lists the patient first
        self.assertIn("2) clinician 'dr_two'", s.text)
        self.manage("5", "1", "doctor-pw-1", "b")                            # the patient is unlocked now
        self.assertTrue(self.can_log_in(Role.CLINICIAN, "dr_two", "second-pw-2"))
        self.assertEqual(self.events("UNL"), [("dr>patient:", "clinician"), ("dr>clinician:dr_two", "clinician")])

    def test_nothing_to_unlock_and_bad_choices(self):
        self.assertIn("No account is locked out right now.", self.manage("5", "b").text)
        self.lock(Role.PATIENT)
        self.assertIn("Unknown choice.", self.manage("5", "9", "b").text)
        self.assertIn("Cancelled.", self.manage("5", "", "b").text)
        self.assertEqual(self.events("UNL"), [])

    def test_unlock_clears_only_the_failures_before_it(self):
        self.lock(Role.PATIENT)
        self.manage("5", "1", "doctor-pw-1", "b")
        self.lock(Role.PATIENT)                                               # five fresh failures lock it again
        self.assertFalse(self.can_log_in(Role.PATIENT, None, "1357"))

    def test_reset_the_caretaker_and_missing_accounts(self):
        self.manage("2", "doctor-pw-1", "8642", "8642", "b")
        self.assertTrue(self.can_log_in(Role.CARETAKER, None, "8642"))
        self.assertEqual(self.events("RSC"), [("dr", "clinician")])
        accounts.remove_caretaker()
        self.assertIn("There is no caretaker account.", self.manage("2", "b").text)

    def test_removing_the_caretaker_needs_the_word_and_the_password(self):
        self.assertIn("Cancelled.", self.manage("3", "yes please", "b").text)
        self.assertIn("Invalid credentials.", self.manage("3", "REMOVE", "wrong", "b").text)
        self.assertTrue(self.can_log_in(Role.CARETAKER, None, "2468"))      # still there
        self.assertIn("caretaker account was removed", self.manage("3", "REMOVE", "doctor-pw-1", "b").text)
        self.assertFalse(self.can_log_in(Role.CARETAKER, None, "2468"))
        self.assertEqual(self.events("KRR"), [("dr", "clinician")])
        accounts.add_caretaker("1111")                                      # a new one can be created
        self.assertTrue(self.can_log_in(Role.CARETAKER, None, "1111"))

    def test_removing_another_clinician(self):
        self.auth.logout(self.auth.login(Role.CLINICIAN, "dr_two", "second-pw-2"))   # leaves a history behind
        s = self.manage("4", "DR_TWO", "dr_two", "doctor-pw-1", "b")        # capitals don't matter
        self.assertIn("'dr_two' was removed", s.text)
        self.assertFalse(self.can_log_in(Role.CLINICIAN, "dr_two", "second-pw-2"))
        self.assertEqual(accounts.clinician_names(), ["dr"])
        self.assertEqual(self.events("CRR"), [("dr>dr_two", "clinician")])
        history = [l.logType for l in logs_interaction.get_logs_by_type("authentication", "SLI")
                   if l.initiatingClinicianUserName == "dr_two"]
        self.assertEqual(history, ["SLI"])                                  # their past entries are kept

    def test_you_cannot_remove_yourself_so_a_clinician_always_remains(self):
        s = self.manage("4", "dr", "b")
        self.assertIn("No other clinician has that username.", s.text)
        accounts.remove_clinician("dr_two")
        self.assertIn("There is no other clinician account.", self.manage("4", "b").text)
        self.assertEqual(accounts.clinician_names(), ["dr"])

    def test_removing_a_clinician_asks_for_the_name_twice_and_the_password(self):
        self.assertIn("Cancelled.", self.manage("4", "dr_two", "dr_three", "b").text)
        self.assertIn("Invalid credentials.", self.manage("4", "dr_two", "dr_two", "wrong", "b").text)
        self.assertEqual(sorted(accounts.clinician_names()), ["dr", "dr_two"])

    def test_the_patient_account_cannot_be_removed_here(self):
        s = self.manage("9", "b")
        self.assertIn("The patient account can't be removed here.", s.text)
        self.assertIn("Unknown command.", s.text)
        self.assertIsNotNone(accounts.get_patient())


class PermissionTests(Base):
    def test_only_clinicians_can_manage_accounts(self):
        for role in (Role.PATIENT, Role.CARETAKER):
            with self.assertRaises(Forbidden):
                authorize(Session("x", role), Action.MANAGE_ACCOUNTS)
        authorize(DR, Action.MANAGE_ACCOUNTS)

    def test_everyone_can_change_their_own_secret(self):
        for session in (PATIENT, CARETAKER, DR):
            authorize(session, Action.CHANGE_OWN_SECRET)

    def test_the_menus_offer_the_right_items(self):
        engine, logs, clock = make_stack()
        ctx = AppContext(engine, SimulationRunner(engine, clock), clock, auth=self.auth)
        for session in (PATIENT, CARETAKER):
            labels = list(build_menus(session, ctx)[session.role])
            self.assertIn("Change my PIN or password", labels)
            self.assertNotIn("Manage accounts", labels)
        labels = list(build_menus(DR, ctx)[Role.CLINICIAN])
        self.assertIn("Change my password", labels)
        self.assertIn("Manage accounts", labels)

    def test_it_works_through_the_real_menu(self):
        engine, logs, clock = make_stack()
        ctx = AppContext(engine, SimulationRunner(engine, clock), clock, auth=self.auth)
        position = list(build_menus(PATIENT, ctx)[Role.PATIENT]).index("Change my PIN or password") + 1
        s = Script(str(position), "1357", "4321", "4321", "l")
        run_menu(PATIENT, ctx, s.input, s.out)
        self.assertTrue(self.can_log_in(Role.PATIENT, None, "4321"))

    def test_a_wrong_current_secret_through_the_menu_shows_a_plain_message(self):
        engine, logs, clock = make_stack()
        ctx = AppContext(engine, SimulationRunner(engine, clock), clock, auth=self.auth)
        position = list(build_menus(PATIENT, ctx)[Role.PATIENT]).index("Change my PIN or password") + 1
        s = Script(str(position), "0000", "l")
        run_menu(PATIENT, ctx, s.input, s.out)
        self.assertIn("Invalid credentials.", s.text)
        self.assertNotIn("Something went wrong", s.text)


if __name__ == "__main__":
    unittest.main()
