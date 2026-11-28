"""The tamper-evident log chain: ordinary use verifies, and every kind of tampering is caught."""

import hashlib
import inspect
import os
import sqlite3
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from dosing.models import Role
from internal.auth import AuthService, Session, accounts
from internal.cli.integrity import report_lines, verify_logs_action, warn_if_tampered
from internal.cli.menus import build_menus
from internal.database import log_chain, logs_interaction
from internal.database.classes import Log
from internal.database.database_creator import create_database
from internal.database.log_writer import write_safety_log

DB = "Automated_Insulin_Delivery.db"


def gr(number):
    return Log("2026-01-01", f"05:{number:02d}:00", number, "GR", "", "", glucoseReading=100 + number)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        previous = os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(os.chdir, previous)
        create_database()
        accounts.add_clinician("dr", "doctor-pw-1")
        auth = AuthService()
        auth.logout(auth.login(Role.CLINICIAN, "dr", "doctor-pw-1"))         # 2 authentication rows
        for n in range(1, 5):                                                  # 4 safety rows
            write_safety_log(logs_interaction.add_GR_log, gr, lambda n=n: n)

    def attacker(self):
        """A connection from someone with full control of the database file: they can drop the triggers."""
        con = sqlite3.connect(DB)
        for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'").fetchall():
            con.execute(f"DROP TRIGGER {name}")
        return con

    def problems(self):
        return log_chain.verify().problems


class OrdinaryUseTests(Base):
    def test_normal_activity_verifies_and_every_row_is_checked(self):
        report = log_chain.verify()
        self.assertTrue(report.ok)
        self.assertEqual((report.checked, report.legacy), (6, 0))

    def test_the_key_is_a_private_file_next_to_the_database(self):
        self.assertTrue(Path("Automated_Insulin_Delivery.key").exists())
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat("Automated_Insulin_Delivery.key").st_mode), 0o600)

    def test_each_table_has_its_own_chain(self):
        con = sqlite3.connect(DB)
        counts = dict(con.execute("SELECT logTable, COUNT(*) FROM LogChain GROUP BY logTable").fetchall())
        self.assertEqual(counts, {"AuthenticationLog": 2, "HealthSafetyLog": 4})

    def test_a_write_that_collides_and_retries_is_chained_exactly_once(self):
        numbers = iter([1, 5])                                 # 1 is taken, so it retries with 5
        write_safety_log(logs_interaction.add_GR_log, gr, lambda: next(numbers))
        self.assertTrue(log_chain.verify().ok)
        self.assertEqual(log_chain.verify().checked, 7)

    def test_the_chain_table_cannot_be_edited_through_normal_sql(self):
        con = sqlite3.connect(DB)
        for sql in ("UPDATE LogChain SET chain = 'x'", "DELETE FROM LogChain"):
            with self.assertRaises(sqlite3.IntegrityError):
                con.execute(sql)

    def test_every_log_writer_is_filed_under_the_right_table(self):
        for name, function in inspect.getmembers(logs_interaction, inspect.isfunction):
            if name.startswith("add_") and name.endswith("_log"):
                writes_auth = "INSERT INTO AuthenticationLog" in inspect.getsource(function)
                self.assertEqual(function in logs_interaction.AUTH_LOG_WRITERS, writes_auth, name)
        for kind in ("SLI", "SLO", "LFL", "LLO", "CRC", "CTC", "VAL", "RSP", "RSC", "CRR", "KRR", "PWC", "PRC"):
            self.assertIn(getattr(logs_interaction, f"add_{kind}_log"), logs_interaction.AUTH_LOG_WRITERS)
        for kind in ("GR", "BOID", "BAID", "BOIR", "BAIR", "PSL", "HBSA", "LBSA", "ECN", "BSUS", "BRES", "SIMS", "SIME"):
            self.assertNotIn(getattr(logs_interaction, f"add_{kind}_log"), logs_interaction.AUTH_LOG_WRITERS)

    def test_rows_written_before_the_chain_existed_are_counted_but_not_called_tampering(self):
        os.remove(DB)
        os.remove("Automated_Insulin_Delivery.key")
        create_database()
        logs_interaction.add_GR_log(gr(1))                       # written the old way: no chain entry
        logs_interaction.add_GR_log(gr(2))
        write_safety_log(logs_interaction.add_GR_log, gr, lambda: 3)   # chaining starts here
        write_safety_log(logs_interaction.add_GR_log, gr, lambda: 4)
        report = log_chain.verify()
        self.assertTrue(report.ok)
        self.assertEqual((report.checked, report.legacy), (2, 2))


class TamperingTests(Base):
    def test_changing_a_row_is_detected_and_pinpointed(self):
        self.attacker().execute("UPDATE HealthSafetyLog SET glucoseReading = 55 WHERE logNumber = 2").connection.commit()
        self.assertEqual(self.problems(),
                         ["HealthSafetyLog #2: this row (or one before it) was changed or removed"])

    def test_changing_the_who_of_a_login_is_detected(self):
        con = self.attacker()
        con.execute("UPDATE AuthenticationLog SET userName = 'someone_else' WHERE logNumber = 1")
        con.commit()
        (problem,) = self.problems()
        self.assertTrue(problem.startswith("AuthenticationLog #1"))

    def test_deleting_a_row_is_detected(self):
        con = self.attacker()
        con.execute("DELETE FROM HealthSafetyLog WHERE logNumber = 3")
        con.commit()
        self.assertEqual(self.problems(), ["HealthSafetyLog #3: this row was deleted"])

    def test_deleting_a_row_and_its_chain_entry_is_still_detected(self):
        con = self.attacker()
        con.execute("DELETE FROM HealthSafetyLog WHERE logNumber = 3")
        con.execute("DELETE FROM LogChain WHERE logTable = 'HealthSafetyLog' AND logNumber = 3")
        con.commit()
        self.assertEqual(len(self.problems()), 1)                # the next row no longer follows the one before

    def test_slipping_in_a_forged_row_is_detected(self):
        con = self.attacker()
        con.execute("INSERT INTO HealthSafetyLog VALUES ('2026-01-01','06:00:00',5,'BOID',9,'','','','','','patient')")
        con.commit()
        self.assertEqual(self.problems(),
                         ["HealthSafetyLog #5: this row has no integrity record (it was added outside the app)"])

    def test_an_attacker_without_the_key_cannot_repair_the_chain(self):
        """They change a row and recompute its entry with an ordinary hash: it still doesn't verify."""
        con = self.attacker()
        con.execute("UPDATE HealthSafetyLog SET glucoseReading = 55 WHERE logNumber = 2")
        row = con.execute("SELECT * FROM HealthSafetyLog WHERE logNumber = 2").fetchone()
        previous = con.execute("SELECT chain FROM LogChain WHERE logTable='HealthSafetyLog' AND logNumber = 1").fetchone()[0]
        forged = hashlib.sha256((previous + "|" + str(list(row))).encode()).hexdigest()
        con.execute("UPDATE LogChain SET chain = ? WHERE logTable='HealthSafetyLog' AND logNumber = 2", (forged,))
        con.commit()
        self.assertTrue(self.problems())

    def test_editing_a_chain_entry_is_detected(self):
        con = self.attacker()
        con.execute("UPDATE LogChain SET chain = 'deadbeef' WHERE logTable='AuthenticationLog' AND logNumber = 2")
        con.commit()
        self.assertTrue(any(p.startswith("AuthenticationLog #2") for p in self.problems()))

    def test_a_missing_key_file_is_reported_not_a_crash(self):
        os.remove("Automated_Insulin_Delivery.key")
        problems = self.problems()
        self.assertEqual(len(problems), 2)                       # one per table
        self.assertTrue(all("key file is missing" in p for p in problems))

    def test_tampering_with_one_table_names_only_that_table(self):
        con = self.attacker()
        con.execute("UPDATE HealthSafetyLog SET glucoseReading = 1")
        con.commit()
        self.assertTrue(all(p.startswith("HealthSafetyLog") for p in self.problems()))


class SealTests(Base):
    """What the chain alone can't see: emptied chains, cut-off ends, rolled-back files, edited accounts."""

    def test_emptying_the_chain_table_is_not_mistaken_for_older_entries(self):
        self.attacker().execute("DELETE FROM LogChain").connection.commit()
        report = log_chain.verify()
        self.assertFalse(report.ok)
        self.assertEqual(report.legacy, 0)
        self.assertEqual(report.checked, 0)

    def test_removing_the_first_chain_entries_does_not_hide_edits_to_the_first_rows(self):
        con = self.attacker()
        con.execute("DELETE FROM LogChain WHERE logTable = 'HealthSafetyLog' AND logNumber <= 2")
        con.execute("UPDATE HealthSafetyLog SET glucoseReading = 55 WHERE logNumber = 1")
        con.commit()
        problems = self.problems()
        self.assertTrue(any(p.startswith("HealthSafetyLog #1") and "no integrity record" in p for p in problems))

    def test_cutting_rows_off_the_end_is_detected(self):
        con = self.attacker()
        con.execute("DELETE FROM HealthSafetyLog WHERE logNumber = 4")
        con.execute("DELETE FROM LogChain WHERE logTable = 'HealthSafetyLog' AND logNumber = 4")
        con.commit()
        (problem,) = self.problems()
        self.assertIn("HealthSafetyLog: the newest entries (up to #4) are gone", problem)

    def test_restoring_an_older_copy_of_the_database_is_detected(self):
        import shutil
        shutil.copy(DB, "older.db")
        write_safety_log(logs_interaction.add_GR_log, gr, lambda: 5)
        self.assertTrue(log_chain.verify().ok)
        shutil.copy("older.db", DB)
        self.assertTrue(any("newest entries" in p for p in self.problems()))

    def test_a_missing_seal_file_is_reported(self):
        os.remove("Automated_Insulin_Delivery.seal")
        (problem,) = self.problems()
        self.assertIn("integrity seal file is missing", problem)

    def test_an_edited_seal_file_is_reported_and_not_repaired_by_later_writes(self):
        seal = Path("Automated_Insulin_Delivery.seal")
        import json
        contents = json.loads(seal.read_text())
        contents["tables"]["HealthSafetyLog"]["last"] = 3          # as if the newest entry never existed
        seal.write_text(json.dumps(contents))
        self.assertTrue(any("seal file is damaged" in p for p in self.problems()))
        write_safety_log(logs_interaction.add_GR_log, gr, lambda: 5)
        self.assertTrue(any("seal file is damaged" in p for p in self.problems()))

    def test_the_seal_file_is_private(self):
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat("Automated_Insulin_Delivery.seal").st_mode), 0o600)

    def test_swapping_a_password_hash_is_detected(self):
        from internal.auth.hashing import hash_secret
        con = self.attacker()
        con.execute("UPDATE Users SET password = ? WHERE roleType = 'clinician'", (hash_secret("attacker-pw"),))
        con.commit()
        self.assertEqual(len(self.problems()), 1)
        self.assertIn("Users:", self.problems()[0])

    def test_raising_a_dose_limit_is_detected(self):
        accounts.add_patient("Pat", "", "Lee", "2000-01-01", 1, 1, 5, 5, "4321")
        self.assertTrue(log_chain.verify().ok)
        con = self.attacker()
        con.execute("UPDATE Users SET BODL = 500 WHERE roleType = 'patient'")
        con.commit()
        self.assertTrue(any(p.startswith("Users:") for p in self.problems()))

    def test_a_changed_basal_schedule_is_detected(self):
        from internal.database import users_interaction
        users_interaction.save_basal_schedule(1.0, "2026-01-01T08:00:00")
        self.assertTrue(log_chain.verify().ok)
        con = self.attacker()
        con.execute("UPDATE BasalSchedule SET units = 50")
        con.commit()
        self.assertTrue(any(p.startswith("Users:") for p in self.problems()))

    def test_ordinary_account_changes_keep_verifying(self):
        accounts.add_patient("Pat", "", "Lee", "2000-01-01", 1, 1, 5, 5, "4321")
        accounts.add_caretaker("2468")
        accounts.change_secret(Role.CLINICIAN, "dr", "doctor-pw-2")
        accounts.change_secret(Role.PATIENT, None, "9999", is_password=False)
        accounts.remove_caretaker()
        self.assertTrue(log_chain.verify().ok)

    def test_a_later_ordinary_change_does_not_bless_earlier_tampering(self):
        con = self.attacker()
        con.execute("UPDATE Users SET userName = 'mallory' WHERE roleType = 'clinician'")
        con.commit()
        accounts.add_caretaker("2468")                           # a perfectly ordinary change
        self.assertTrue(any(p.startswith("Users:") for p in self.problems()))

    def test_a_failed_change_does_not_move_the_seal(self):
        with self.assertRaises(sqlite3.IntegrityError):          # the same user ID twice
            from internal.database import users_interaction
            from internal.database.classes import Caretaker
            users_interaction.add_caretaker(Caretaker(1, "x", False))
        self.assertTrue(log_chain.verify().ok)


class KeyFileTests(Base):
    def test_a_damaged_key_file_is_reported_not_a_crash(self):
        Path("Automated_Insulin_Delivery.key").write_text("")
        problems = self.problems()
        self.assertEqual(len(problems), 2)
        self.assertTrue(all("key file is missing or damaged" in p for p in problems))

    def test_the_key_is_32_random_bytes_and_new_keys_differ(self):
        first = Path("Automated_Insulin_Delivery.key").read_text()
        self.assertEqual(len(bytes.fromhex(first)), 32)
        os.remove("Automated_Insulin_Delivery.key")
        log_chain._key(create=True)
        self.assertNotEqual(Path("Automated_Insulin_Delivery.key").read_text(), first)

    def test_no_temporary_files_are_left_behind(self):
        self.assertEqual(sorted(p for p in os.listdir(".") if p.endswith(".tmp")), [])


class ScreenTests(Base):
    def test_a_clean_log_reads_ok(self):
        lines = []
        verify_logs_action(None, None, None, lines.append)
        self.assertEqual(len(lines), 1)
        self.assertIn("Log integrity: OK. 6 log entries checked", lines[0])

    def test_tampering_gives_a_warning_with_the_details(self):
        con = self.attacker()
        con.execute("UPDATE HealthSafetyLog SET glucoseReading = 55 WHERE logNumber = 2")
        con.commit()
        lines = []
        verify_logs_action(None, None, None, lines.append)
        text = "\n".join(lines)
        self.assertIn("WARNING", text)
        self.assertIn("may have been tampered with", text)
        self.assertIn("HealthSafetyLog #2", text)

    def test_a_long_list_of_problems_is_cut_short(self):
        con = self.attacker()
        for n in range(1, 21):
            con.execute("INSERT INTO HealthSafetyLog VALUES ('2026-01-01','07:00:00',?,'GR','','100','','','','','')", (100 + n,))
        con.commit()
        text = "\n".join(report_lines(log_chain.verify()))
        self.assertIn("...and 5 more.", text)

    def test_the_start_up_check_is_quiet_when_all_is_well_and_loud_when_not(self):
        lines = []
        self.assertFalse(warn_if_tampered(lines.append))
        self.assertEqual(lines, [])
        con = self.attacker()
        con.execute("DELETE FROM AuthenticationLog WHERE logNumber = 1")
        con.commit()
        self.assertTrue(warn_if_tampered(lines.append))
        self.assertTrue(any("WARNING" in line for line in lines))
        self.assertTrue(any("Verify log integrity" in line for line in lines))

    def test_a_fresh_install_has_nothing_to_complain_about(self):
        os.remove(DB)
        os.remove("Automated_Insulin_Delivery.key")
        create_database()
        self.assertFalse(warn_if_tampered(lambda _: None))
        self.assertIn("nothing to check yet", report_lines(log_chain.verify())[0])

    def test_only_clinicians_get_the_menu_item(self):
        ctx = SimpleNamespace(engine=None, runner=None, clock=None, auth=None, data_dir=None)
        self.assertIn("Verify log integrity", build_menus(Session("dr", Role.CLINICIAN), ctx)[Role.CLINICIAN])
        self.assertNotIn("Verify log integrity", build_menus(Session("2", Role.PATIENT), ctx)[Role.PATIENT])


if __name__ == "__main__":
    unittest.main()
