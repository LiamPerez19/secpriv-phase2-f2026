import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dosing.models import Role
from internal._testing import make_stack
from internal.auth import Session
from internal.auth import AuthService, accounts
from internal.cli import ui
from internal.cli.login import prompt_login
from internal.cli.setup import create_clinician_account, ensure_clinician
from internal.cli.menus import run_menu
from internal.context import AppContext
from internal.database import logs_interaction, users_interaction
from internal.database.database_creator import create_database
from internal.sim import SimulationRunner

ROOT = Path(__file__).resolve().parents[2]


class Script:
    """Scripted input; collects what the screen prints."""

    def __init__(self, *answers):
        self.answers = iter(answers)
        self.lines = []

    def input(self, prompt=""):
        return next(self.answers)

    def out(self, text=""):
        self.lines.append(str(text))


class LayoutTests(unittest.TestCase):
    def test_rule_is_a_line_of_dashes(self):
        lines = []
        ui.rule(lines.append)
        ui.rule(lines.append, "=")
        self.assertEqual(lines, ["-" * ui.WIDTH, "=" * ui.WIDTH])

    def test_account_line_per_role(self):
        self.assertEqual(ui.account_line(Session("dr_smith", Role.CLINICIAN)),
                         "Logged in as: Clinician (dr_smith)")
        self.assertEqual(ui.account_line(Session("3", Role.PATIENT)), "Logged in as: Patient (ID 3)")
        self.assertEqual(ui.account_line(Session("caretaker", Role.CARETAKER)),
                         "Logged in as: Caretaker")

    def test_clear_screen_only_writes_to_a_real_terminal(self):
        import io
        fake = io.StringIO()
        with mock.patch.object(ui.sys, "stdout", fake):
            ui.clear_screen()                      # StringIO is not a terminal
        self.assertEqual(fake.getvalue(), "")
        fake.isatty = lambda: True
        with mock.patch.object(ui.sys, "stdout", fake):
            ui.clear_screen()
        self.assertEqual(fake.getvalue(), "\033[2J\033[H")

    def test_intro_and_welcome(self):
        lines = []
        ui.intro(lines.append)
        text = "\n".join(lines)
        self.assertIn("Automated Insulin Delivery", text)
        self.assertIn("q at the login prompt to quit", text)
        lines.clear()
        ui.intro(lines.append, login_hint=False)
        text = "\n".join(lines)
        self.assertIn("Automated Insulin Delivery", text)
        self.assertNotIn("Log in with your role", text)
        lines.clear()
        ui.welcome(Session("dr_smith", Role.CLINICIAN), lines.append)
        text = "\n".join(lines)
        self.assertIn("Welcome! Logged in as: Clinician (dr_smith)", text)
        self.assertIn("create accounts", text)

    def test_menu_shows_welcome_account_line_above_simulation_and_separators(self):
        engine, logs, clock = make_stack()
        ctx = AppContext(engine, SimulationRunner(engine, clock), clock)
        s = Script("l")
        run_menu(Session("3", Role.PATIENT), ctx, s.input, s.out)
        text = "\n".join(s.lines)
        self.assertIn("Welcome! Logged in as: Patient (ID 3)", text)
        self.assertLess(text.index("| Logged in as: Patient (ID 3)"), text.index("| Simulation:"))
        self.assertLess(text.index("| Simulation:"), text.index("1) View latest glucose"))
        self.assertIn("-" * ui.WIDTH, s.lines)
        self.assertEqual(s.lines[-1], "Logged out.")
        # no two separator lines in a row
        rules = [i for i, line in enumerate(s.lines) if line == "-" * ui.WIDTH]
        self.assertTrue(all(b - a > 1 for a, b in zip(rules, rules[1:])))


class FirstRunSetupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        previous = os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(os.chdir, previous)
        create_database()

    def test_tells_the_user_to_log_in_with_the_credentials_they_entered(self):
        s = Script("dr_jones")
        secrets = iter(["doctor-pw-123", "doctor-pw-123"])
        self.assertTrue(ensure_clinician(s.input, lambda prompt: next(secrets), s.out))
        text = "\n".join(s.lines)
        self.assertIn("Account created for clinician 'dr_jones'.", text)
        self.assertIn("log in below", text.lower())
        self.assertIn("username and password you just entered", text)
        self.assertLess(text.index("First run"), text.index("Account created"))
        self.assertEqual(s.lines[-2].startswith("Account created"), True)   # confirmation, then the hint
        # and those credentials really do log in
        session = AuthService().login(Role.CLINICIAN, "dr_jones", "doctor-pw-123")
        self.assertEqual(session.role, Role.CLINICIAN)

    def test_no_message_when_a_clinician_already_exists(self):
        accounts.add_clinician("dr_jones", "doctor-pw-123")
        s = Script()
        self.assertTrue(ensure_clinician(s.input, lambda prompt: "", s.out))
        self.assertEqual(s.lines, [])

    def test_quitting_creates_nothing_and_says_nothing_about_an_account(self):
        s = Script("")
        self.assertFalse(ensure_clinician(s.input, lambda prompt: "", s.out))
        self.assertNotIn("Account created", "\n".join(s.lines))
        self.assertFalse(accounts.has_clinician())


class CreateClinicianTests(unittest.TestCase):
    """More clinicians can be added from the login screen, but only with an existing one's approval."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        previous = os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(os.chdir, previous)
        create_database()
        accounts.add_clinician("dr_one", "first-pw-123")
        self.auth = AuthService()

    def create(self, answers, secrets):
        s = Script(*answers)
        secrets = iter(secrets)
        created = create_clinician_account(self.auth, s.input, lambda prompt: next(secrets), s.out)
        return created, s

    def exists(self, name):
        return users_interaction.get_hashed_clinician_password(name) is not None

    def test_an_existing_clinician_approves_and_the_new_one_can_log_in(self):
        created, s = self.create(["dr_one", "dr_two"], ["first-pw-123", "second-pw-123", "second-pw-123"])
        self.assertTrue(created)
        self.assertIn("Account created for clinician 'dr_two'", s.lines[-1])
        session = self.auth.login(Role.CLINICIAN, "dr_two", "second-pw-123")
        self.assertEqual(session.user_id, "dr_two")

    def test_the_audit_log_names_the_approving_clinician(self):
        self.create(["dr_one", "dr_two"], ["first-pw-123", "second-pw-123", "second-pw-123"])
        (log,) = logs_interaction.get_logs_by_type("authentication", "CRC")
        self.assertEqual((log.initiatingClinicianUserName, log.initiatingUserRole), ("dr_one", "clinician"))
        kinds = [l.logType for l in logs_interaction.get_logs_by_range("authentication", 1, 10**6)]
        self.assertEqual(kinds, ["SLI", "CRC", "SLO"])      # approver in, account created, approver out

    def test_wrong_approver_password_creates_nothing(self):
        created, s = self.create(["dr_one"], ["not-the-password"])
        self.assertFalse(created)
        self.assertIn("Invalid credentials.", s.lines)
        self.assertEqual(logs_interaction.get_logs_by_type("authentication", "CRC"), [])
        self.assertEqual(users_interaction.get_clinician_usernames(), ["dr_one"])

    def test_unknown_approver_is_refused_the_same_way(self):
        created, s = self.create(["nobody"], ["whatever-123"])
        self.assertFalse(created)
        self.assertIn("Invalid credentials.", s.lines)

    def test_repeated_wrong_approvals_lock_out_like_any_login(self):
        for _ in range(10):
            created, s = self.create(["dr_one"], ["wrong-password"])
        self.assertFalse(created)
        self.assertTrue(any("Too many failed attempts" in line for line in s.lines))
        created, s = self.create(["dr_one"], ["first-pw-123"])     # even the right password is refused now
        self.assertFalse(created)

    def test_taken_and_malformed_usernames_are_asked_again(self):
        created, s = self.create(["dr_one", "DR_ONE", "a b", "ab", "dr_two"],
                                 ["first-pw-123", "second-pw-123", "second-pw-123"])
        self.assertTrue(created)
        text = "\n".join(s.lines)
        self.assertEqual(text.count("That username is already taken."), 1)   # DR_ONE is dr_one
        self.assertEqual(text.count("Use 3-24 letters"), 2)                   # "a b" and "ab"
        self.assertEqual(sorted(users_interaction.get_clinician_usernames()), ["dr_one", "dr_two"])

    def test_short_passwords_are_asked_again(self):
        created, s = self.create(["dr_one", "dr_two"],
                                 ["first-pw-123", "short", "second-pw-123", "second-pw-123"])
        self.assertTrue(created)
        self.assertIn("Password must be at least 8 characters", "\n".join(s.lines))

    def test_mismatched_confirmation_is_asked_again(self):
        created, s = self.create(["dr_one", "dr_two"],
                                 ["first-pw-123", "second-pw-123", "different-123", "second-pw-123", "second-pw-123"])
        self.assertTrue(created)
        self.assertTrue(self.auth.login(Role.CLINICIAN, "dr_two", "second-pw-123"))

    def test_blank_answers_cancel_without_creating_anything(self):
        created, s = self.create([""], [])
        self.assertFalse(created)
        self.assertEqual(s.lines[-1], "Cancelled.")
        created, s = self.create(["dr_one", ""], ["first-pw-123"])     # approved, then changed their mind
        self.assertFalse(created)
        self.assertEqual(users_interaction.get_clinician_usernames(), ["dr_one"])
        self.assertEqual(logs_interaction.get_logs_by_type("authentication", "CRC"), [])

    def test_option_4_on_the_login_screen_leads_back_to_the_login_prompt(self):
        s = Script("4", "dr_one", "dr_two", "q")
        secrets = iter(["first-pw-123", "second-pw-123", "second-pw-123"])
        session = prompt_login(self.auth, s.input, lambda prompt: next(secrets), s.out)
        self.assertIsNone(session)                          # q ended the prompt; creating didn't log anyone in
        self.assertEqual(sorted(users_interaction.get_clinician_usernames()), ["dr_one", "dr_two"])
        self.assertTrue(any("Account created for clinician 'dr_two'" in line for line in s.lines))

    def test_first_run_rejects_a_malformed_username_too(self):
        os.remove("Automated_Insulin_Delivery.db")
        create_database()
        s = Script("bad name", "dr_one")
        secrets = iter(["first-pw-123", "first-pw-123"])
        self.assertTrue(ensure_clinician(s.input, lambda prompt: next(secrets), s.out))
        self.assertIn("Use 3-24 letters", "\n".join(s.lines))
        self.assertEqual(users_interaction.get_clinician_usernames(), ["dr_one"])


class MaskedInputTests(unittest.TestCase):
    def test_without_a_terminal_it_falls_back_to_getpass(self):
        with mock.patch.object(ui.sys.stdin, "isatty", return_value=False), \
                mock.patch.object(ui.getpass, "getpass", return_value="secret") as fake:
            self.assertEqual(ui.masked_input("PIN: "), "secret")
        fake.assert_called_once_with("PIN: ")

    @unittest.skipUnless(os.name == "posix", "needs a pseudo-terminal")
    def test_echoes_asterisks_and_handles_backspace(self):
        import pty
        import select
        import time

        master, slave = pty.openpty()
        code = ("from internal.cli.ui import masked_input\n"
                "print('RESULT=' + repr(masked_input('PIN: ')))")
        proc = subprocess.Popen([sys.executable, "-c", code], stdin=slave, stdout=slave,
                                stderr=slave, cwd=ROOT, close_fds=True)
        os.close(slave)

        def drain(wait):
            data = b""
            while select.select([master], [], [], wait)[0]:
                try:
                    chunk = os.read(master, 1024)
                except OSError:
                    break
                if not chunk:
                    break
                data += chunk
            return data

        seen = drain(1.0)                       # wait for the prompt
        for key in (b"1", b"2", b"x", b"\x7f", b"3", b"4", b"\r"):   # x is erased by backspace
            os.write(master, key)
            time.sleep(0.03)
            seen += drain(0.1)
        seen += drain(0.5)
        proc.wait(5)
        os.close(master)
        text = seen.decode()
        self.assertIn("RESULT='1234'", text)
        self.assertNotIn("1234", text.replace("RESULT='1234'", ""))   # the digits were never echoed
        self.assertIn("***", text)


if __name__ == "__main__":
    unittest.main()
