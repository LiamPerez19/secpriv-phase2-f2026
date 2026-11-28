import contextlib
import io
import os
import tempfile
from datetime import datetime, timedelta, timezone
from unittest import TestCase

from dosing import Engine
from dosing._test_store import Store, open_database, to_timestamp
from harness.feed_readings import DemoClock, feed, parse_reading

START = datetime(2026, 11, 5, 5, 0, tzinfo=timezone.utc)
STEP = timedelta(minutes=1)

class FeedReadingsTests(TestCase):
    def setUp(self):
        # use a temp database
        self.connection = open_database(":memory:")
        self.clock = DemoClock(START)
        self.engine = Engine(store=Store(self.connection), clock=self.clock)

    # run feed with sim clock
    def run_feed(self, lines, start=START):
        self.clock.now = start
        return feed(lines, self.engine, start, STEP, clock=self.clock, out=io.StringIO())

    # get stored readings from database
    def stored(self):
        return self.connection.execute("SELECT at, glucose FROM readings ORDER BY at").fetchall()

    # normal case
    def test_records_each_line_one_step_apart(self):
        summary = self.run_feed(["100", "110", "120", "130", "140"])
        self.assertEqual(summary.recorded, 5)
        rows = self.stored()
        self.assertEqual([r["glucose"] for r in rows], [100, 110, 120, 130, 140])
        self.assertEqual([r["at"] for r in rows],
                         [to_timestamp(START + i * STEP) for i in range(5)])

    # malformed case; letters, neg num, too big, empty, decimal, hex
    def test_malformed_lines_are_skipped_but_keep_their_slot(self):
        summary = self.run_feed(["100", "abc", "-104", "99999", "", "85.5", "0x55", "120"])
        self.assertEqual(summary.recorded, 2)
        self.assertEqual(sum(summary.rejected.values()), 6)
        rows = self.stored()
        self.assertEqual([r["glucose"] for r in rows], [100, 120])
        self.assertEqual(rows[1]["at"], to_timestamp(START + 7 * STEP))

    # past and future start case 
    def test_simulated_clock_allows_past_and_future_starts(self):
        # 30 days ago
        past = START - timedelta(days=30)
        # 30 days from now
        future = datetime.now(timezone.utc) + timedelta(days=30)
        self.assertEqual(self.run_feed(["100"], start=past).recorded, 1)
        self.assertEqual(self.run_feed(["100"], start=future).recorded, 1)

    # after_line runs once per line, bad ones included, with the clock at that line's time
    def test_after_line_hook_sees_every_line_on_its_own_time(self):
        seen = []
        feed(["100", "abc", "120"], self.engine, START, STEP, clock=self.clock, out=io.StringIO(),
             after_line=lambda n, at: seen.append((n, at, self.clock())))
        self.assertEqual([(n, at) for n, at, _ in seen], [(i, START + i * STEP) for i in range(3)])
        self.assertTrue(all(at == now for _, at, now in seen))

    # a stop from before_line means the stopped line never reaches after_line
    def test_after_line_is_not_called_for_lines_that_were_stopped(self):
        seen = []
        feed(["100", "110", "120"], self.engine, START, STEP, clock=self.clock, out=io.StringIO(),
             before_line=lambda n, at: n < 2, after_line=lambda n, at: seen.append(n))
        self.assertEqual(seen, [0, 1])

    # parse reading too small/big rejected
    def test_parse_reading_bounds(self):
        self.assertEqual(parse_reading(" 120\n"), (120, None))
        self.assertIsNone(parse_reading("19")[0])
        self.assertIsNone(parse_reading("601")[0])
        self.assertIsNone(parse_reading("+120")[0])

    # parse reading on the bounds case
    def test_parse_reading_exact_bounds(self):
        self.assertEqual(parse_reading("40"), (40, None))
        self.assertEqual(parse_reading("400"), (400, None))
        self.assertEqual(parse_reading("39")[1], "outside 40-400 mg/dL")
        self.assertEqual(parse_reading("401")[1], "outside 40-400 mg/dL")
        self.assertEqual(parse_reading("0")[1], "outside 40-400 mg/dL")
        self.assertEqual(parse_reading("99999")[1], "outside 40-400 mg/dL")

    # parse reading letter and symbols rejected
    def test_parse_reading_rejects_letters_and_symbols(self):
        bad = [
            "abc", "ABC", "a100", "100a", "1a0", "O100", "l00",   # letters
            "0x55", "0b101", "1e2", "1E2",                          # hex, binary, exponent
            "-104", "+120", "--5", "100-", "1-00",                  # signs
            "85.5", "100.", ".5", "1,000", "1_000", "100/2",        # decimals, separators
            "10 0", "1\t00", "100 mg/dL", "100mg/dL",               # inner whitespace, units
            "NaN", "inf", "None", "null", "true",                   # words
            "#100", "$100", "100%", "(100)", "[100]", "'100'", '"100"', # symbols
            "１００", "٣٣٣", "१००", 
            "100\x00", "\x00", "﻿100",
        ]
        for text in bad:
            with self.subTest(text=text):
                self.assertEqual(parse_reading(text), (None, "not integer"))

    # parse reading empty with whitespace rejected
    def test_parse_reading_empty_and_whitespace_only(self):
        for text in ["", " ", "   ", "\t", "\n", "\r\n", " \t \n"]:
            with self.subTest(text=text):
                self.assertEqual(parse_reading(text), (None, "empty"))

    # parse reading strips spaces
    def test_parse_reading_strips_surrounding_whitespace(self):
        for text in ["100\n", "100\r\n", "  100", "100  ", "\t100\t", " 100 \n"]:
            with self.subTest(text=text):
                self.assertEqual(parse_reading(text), (100, None))

    # parse reading leading zeros ok
    def test_parse_reading_leading_zeros(self):
        self.assertEqual(parse_reading("0100"), (100, None))
        self.assertEqual(parse_reading("000040"), (40, None))
        self.assertEqual(parse_reading("0000")[1], "outside 40-400 mg/dL")

    # parse reading very long number rejected
    def test_parse_reading_very_long_number(self):
        self.assertEqual(parse_reading("9" * 5000)[1], "too long")

    def test_parse_reading_length_boundary(self):
        self.assertEqual(parse_reading("9" * 10)[1], "outside 40-400 mg/dL")
        self.assertEqual(parse_reading("9" * 11)[1], "too long")

    def test_parse_reading_padded_values(self):
        self.assertEqual(parse_reading("00000000100"), (100, None))
        self.assertEqual(parse_reading("0" * 5000)[1], "outside 40-400 mg/dL")
        self.assertEqual(parse_reading("0" * 5000 + "100"), (100, None))


class FeedScriptLoginTests(TestCase):
    """The command-line script writes readings, so it needs a clinician login like the app does."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        previous = os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(os.chdir, previous)
        from internal.database.database_creator import create_database
        create_database()
        from internal.auth import accounts
        accounts.add_clinician("dr", "doctor-pw-1")
        with open("demo_1440_0500.txt", "w") as readings:
            readings.write("\n".join(["100", "110", "120"]) + "\n")

    def run_script(self, user, password):
        from harness.feed_readings import main
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--user", user, "--file", "demo_1440_0500.txt"], secret_fn=lambda prompt: password)
        return code, out.getvalue(), err.getvalue()

    def rows(self, table, kind):
        from internal.database import logs_interaction
        return logs_interaction.get_logs_by_type(table, kind)

    def test_a_clinician_can_feed_readings_and_the_run_is_logged_under_their_name(self):
        code, out, _ = self.run_script("dr", "doctor-pw-1")
        self.assertEqual(code, 0)
        self.assertIn("Reading from demo_1440_0500.txt", out)
        self.assertEqual(len(self.rows("safety", "GR")), 3)
        (started,) = self.rows("safety", "SIMS")
        (stopped,) = self.rows("safety", "SIME")
        self.assertEqual((started.initiatingClinicianUserName, started.safetyLimit, started.newLimitVal),
                         ("dr", "file", "demo_1440_0500"))
        self.assertEqual(stopped.initiatingClinicianUserName, "dr")
        self.assertEqual([r.logType for r in self.rows("authentication", "SLI") + self.rows("authentication", "SLO")],
                         ["SLI", "SLO"])

    def test_the_wrong_password_feeds_nothing(self):
        code, out, err = self.run_script("dr", "wrong-password")
        self.assertEqual(code, 2)
        self.assertIn("Invalid credentials.", err)
        self.assertEqual(self.rows("safety", "GR"), [])
        self.assertEqual(len(self.rows("authentication", "LFL")), 1)         # and the attempt is on record

    def test_an_unknown_user_feeds_nothing(self):
        code, _, err = self.run_script("ghost", "doctor-pw-1")
        self.assertEqual(code, 2)
        self.assertEqual(self.rows("safety", "GR"), [])

    def test_repeated_wrong_passwords_lock_the_account(self):
        for _ in range(5):
            self.run_script("dr", "bad")
        code, _, err = self.run_script("dr", "doctor-pw-1")                    # even the right one
        self.assertEqual(code, 2)
        self.assertIn("Too many failed attempts", err)
        self.assertEqual(self.rows("safety", "GR"), [])

    def test_without_a_database_it_says_so(self):
        os.remove("Automated_Insulin_Delivery.db")
        code, _, err = self.run_script("dr", "doctor-pw-1")
        self.assertEqual(code, 2)
        self.assertIn("No AID database", err)

    def test_a_user_name_is_required(self):
        from harness.feed_readings import main
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(["--file", "demo_1440_0500.txt"])
