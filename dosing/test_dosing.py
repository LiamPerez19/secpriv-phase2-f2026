from dosing._test_store import Store, open_database
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import math
import os
import sqlite3
import tempfile
import unittest

from dosing import (
    Actor,
    CommandInput,
    Engine,
    Role,
    Settings,
    COMMAND_BOLUS,
    COMMAND_CONFIGURE,
    COMMAND_READ_DELIVERIES,
    COMMAND_READ_GLUCOSE,
    COMMAND_READ_SCHEDULE,
    COMMAND_READ_SETTINGS,
    COMMAND_RECORD_GLUCOSE,
    COMMAND_RUN_DUE,
    COMMAND_SCHEDULE_BASAL,
)


CLINICIAN = Actor("doctor", Role.CLINICIAN)
PATIENT = Actor("patient", Role.PATIENT)
CARETAKER = Actor("caretaker", Role.CARETAKER)
START = datetime(2026, 10, 22, 12, tzinfo=timezone.utc)


class DosingTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.temp_dir.name, "test.db")
        self.connection = open_database(self.path)
        self.clock = [START]
        self.engine = Engine(Store(self.connection), lambda: self.clock[0])
        self.engine.configure(
            CLINICIAN,
            Settings(5, 10, 70, 250, timedelta(minutes=15)),
        )
        self.engine.record_glucose(PATIENT, 110, START)

    def tearDown(self):
        self.connection.close()
        self.temp_dir.cleanup()

    def count(self, table):
        return self.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def test_bolus_limits_and_roles(self):
        for units in (-1, 0, 5.01, math.nan, math.inf):
            with self.subTest(units=units):
                with self.assertRaises((ValueError, sqlite3.Error)):
                    self.engine.bolus(PATIENT, units)
                self.assertEqual(self.count("deliveries"), 0)
        self.engine.bolus(PATIENT, 5)
        self.clock[0] += timedelta(minutes=30)                 # the minimum gap between boluses
        self.engine.record_glucose(PATIENT, 110, self.clock[0])
        self.engine.bolus(PATIENT, 1)
        with self.assertRaises(ValueError):
            self.engine.bolus(CLINICIAN, 1)
        with self.assertRaises(ValueError):
            self.engine.bolus(Actor("", Role.PATIENT), 1)

    def test_every_refused_request_is_reported_with_a_reason_code(self):
        store = self.engine._store
        cases = (
            ("limit", lambda: self.engine.bolus(PATIENT, 5.01), PATIENT, 5.01, "LIMIT"),
            ("role", lambda: self.engine.bolus(CLINICIAN, 1), CLINICIAN, 1, "ROLE"),
        )
        for name, request, actor, units, reason in cases:
            with self.subTest(name):
                with self.assertRaises(ValueError):
                    request()
                self.assertEqual(store.refusals[-1], ("bolus", actor, units, reason))
        self.clock[0] += timedelta(seconds=1)
        self.engine.record_glucose(PATIENT, 69, self.clock[0])             # below the safe range
        with self.assertRaises(ValueError):
            self.engine.bolus(PATIENT, 1)
        self.assertEqual(store.refusals[-1][3], "RANGE")
        self.clock[0] += timedelta(minutes=16)                             # reading now too old
        with self.assertRaises(ValueError):
            self.engine.bolus(PATIENT, 1)
        self.assertEqual(store.refusals[-1][3], "STALE")
        self.assertEqual(self.count("deliveries"), 0)

    def test_caretaker_four_hour_refusal_has_its_own_reason(self):
        self.engine.bolus(CARETAKER, 1)
        self.clock[0] += timedelta(hours=1)
        self.engine.record_glucose(PATIENT, 110, self.clock[0])
        with self.assertRaises(ValueError):
            self.engine.bolus(CARETAKER, 1)
        self.assertEqual(self.engine._store.refusals, [("bolus", CARETAKER, 1, "4HOUR")])

    def test_a_second_bolus_too_soon_is_refused_whoever_gave_the_first(self):
        store = self.engine._store
        self.engine.bolus(PATIENT, 1)                              # at START, on the reading from setUp
        for minutes in (0, 29):
            self.clock[0] = START + timedelta(minutes=minutes)
            if minutes:
                self.engine.record_glucose(PATIENT, 110, self.clock[0])   # keep the reading fresh
            for actor in (PATIENT, CARETAKER):
                with self.subTest(actor=actor.role.value, minutes=minutes):
                    with self.assertRaises(ValueError) as raised:
                        self.engine.bolus(actor, 1)
                    self.assertEqual(raised.exception.reason, "SPACE")
                    self.assertEqual(store.refusals[-1], ("bolus", actor, 1, "SPACE"))
        self.assertEqual(self.count("deliveries"), 1)

    def test_a_bolus_is_allowed_again_after_the_gap(self):
        self.engine.bolus(PATIENT, 1)
        self.clock[0] += timedelta(minutes=30)
        self.engine.record_glucose(PATIENT, 110, self.clock[0])
        self.engine.bolus(PATIENT, 1)
        self.assertEqual(self.count("deliveries"), 2)

    def test_the_rolling_24_hour_total_is_capped(self):
        # the maximum bolus is 5 units, so 4 x 5 = 20 units in any rolling 24 hours
        for i in range(4):
            self.clock[0] = START + timedelta(hours=i)
            if i:                                              # setUp already recorded the reading at START
                self.engine.record_glucose(PATIENT, 110, self.clock[0])
            self.engine.bolus(PATIENT, 5)
        self.clock[0] = START + timedelta(hours=4)
        self.engine.record_glucose(PATIENT, 110, self.clock[0])
        with self.assertRaises(ValueError) as raised:
            self.engine.bolus(PATIENT, 1)
        self.assertEqual(raised.exception.reason, "DAILY")
        self.assertIn("20 units", str(raised.exception))
        self.assertEqual(self.engine._store.refusals[-1], ("bolus", PATIENT, 1, "DAILY"))
        # ...but the window rolls: once the first dose is more than 24 hours old, there is room again
        self.clock[0] = START + timedelta(hours=24, minutes=1)
        self.engine.record_glucose(PATIENT, 110, self.clock[0])
        self.engine.bolus(PATIENT, 5)

    def test_requests_that_go_through_are_not_logged_as_refusals(self):
        self.engine.bolus(PATIENT, 1)
        self.engine.schedule_basal(PATIENT, 2, self.clock[0] + timedelta(hours=1))
        self.assertEqual(self.engine._store.refusals, [])

    def test_changing_the_basal_time_is_logged_and_a_refused_change_is_not(self):
        store = self.engine._store
        due = self.clock[0] + timedelta(hours=3)
        self.engine.schedule_basal(PATIENT, 2, due)
        self.assertEqual(store.config_changes, [(PATIENT, "BAIDT", due.strftime("%H:%M:%S"))])
        with self.assertRaises(ValueError):                                # too big a dose
            self.engine.schedule_basal(PATIENT, 11, due)
        self.assertEqual(len(store.config_changes), 1)
        self.assertEqual(store.refusals[-1], ("basal", PATIENT, 11, "LIMIT"))

    def test_the_automatic_basal_schedule_is_not_a_user_configuration_change(self):
        store = self.engine._store
        store.load_basal_plan = lambda: (2, "12:30:00")
        store.save_schedule = lambda units, due: None
        self.engine.schedule_patient_basal()
        self.assertEqual(store.config_changes, [])

    def test_a_basal_dose_that_stays_unsafe_is_logged_once_per_reason(self):
        store = self.engine._store
        due = self.clock[0] + timedelta(minutes=1)
        self.engine.schedule_basal(PATIENT, 2, due)
        self.clock[0] = due
        self.engine.record_glucose(PATIENT, 69, self.clock[0])             # unsafe: below range
        for _ in range(4):                                                  # checked after every reading
            with self.assertRaises(ValueError):
                self.engine.run_due()
        self.assertEqual([(k, u, r) for k, _, u, r in store.refusals], [("basal", 2, "RANGE")])
        self.clock[0] += timedelta(minutes=16)                              # now the reading is stale: new reason
        with self.assertRaises(ValueError):
            self.engine.run_due()
        self.assertEqual([r for *_, r in store.refusals], ["RANGE", "STALE"])
        self.engine.record_glucose(PATIENT, 110, self.clock[0])
        self.engine.run_due()                                               # finally safe: delivered
        self.assertEqual(self.count("deliveries"), 1)
        self.assertEqual(len(store.refusals), 2)

    def test_caretaker_interval_across_actors(self):
        self.engine.bolus(CARETAKER, 1)
        self.clock[0] += timedelta(hours=4) - timedelta(microseconds=1)
        self.engine.record_glucose(PATIENT, 110, self.clock[0])
        with self.assertRaises(ValueError):
            self.engine.bolus(Actor("other", Role.CARETAKER), 1)
        self.clock[0] += timedelta(microseconds=1)
        self.engine.record_glucose(PATIENT, 110, self.clock[0])
        self.engine.bolus(CARETAKER, 1)

    def test_glucose_safety(self):
        for value in (69, 251):
            with self.subTest(value=value):
                self.clock[0] += timedelta(seconds=1)
                self.engine.record_glucose(PATIENT, value, self.clock[0])
                with self.assertRaises(ValueError):
                    self.engine.bolus(PATIENT, 1)

        self.clock[0] += timedelta(minutes=15, microseconds=1)
        with self.assertRaises(ValueError):
            self.engine.bolus(PATIENT, 1)
        with self.assertRaises(ValueError):
            self.engine.record_glucose(
                PATIENT, 100, self.clock[0] + timedelta(seconds=1)
            )
        self.connection.execute("DELETE FROM readings")
        with self.assertRaises(ValueError):
            self.engine.bolus(PATIENT, 1)

    def test_safety_boundaries(self):
        for value in (70, 250):
            with self.subTest(value=value):
                self.clock[0] += timedelta(hours=1)               # clear of the previous bolus
                self.engine.record_glucose(PATIENT, value, self.clock[0])
                self.clock[0] += timedelta(minutes=15)
                self.engine.bolus(PATIENT, 1)

    def test_database_reopen(self):
        self.engine.bolus(CARETAKER, 1)
        self.connection.close()
        self.connection = open_database(self.path)
        reopened = Engine(Store(self.connection), lambda: self.clock[0])
        with self.assertRaises(ValueError):
            reopened.bolus(CARETAKER, 1)
        self.assertEqual(self.count("deliveries"), 1)

    def test_configuration(self):
        with self.assertRaises(ValueError):
            self.engine.configure(PATIENT, Settings(5, 10, 70, 250, timedelta(minutes=1)))
        with self.assertRaises(ValueError):
            self.engine.configure(CLINICIAN, Settings(0, 10, 70, 250, timedelta(minutes=1)))
        self.engine.configure(CLINICIAN, Settings(1, 10, 70, 250, timedelta(minutes=1)))
        with self.assertRaises(ValueError):
            self.engine.bolus(PATIENT, 2)

    def test_basal_schedule_and_retry(self):
        with self.assertRaises(ValueError):
            self.engine.schedule_basal(CLINICIAN, 2, self.clock[0])
        for units, due in (
            (11, self.clock[0]),
            (2, self.clock[0] - timedelta(seconds=1)),
            (2, self.clock[0] + timedelta(hours=24, microseconds=1)),
        ):
            with self.assertRaises(ValueError):
                self.engine.schedule_basal(PATIENT, units, due)
        due = self.clock[0] + timedelta(minutes=1)
        self.engine.schedule_basal(PATIENT, 2, due)
        self.engine.run_due()
        self.assertEqual(self.count("deliveries"), 0)
        self.clock[0] = due
        self.engine.run_due()
        self.engine.run_due()
        self.assertEqual(self.count("deliveries"), 1)

        with self.assertRaises(ValueError):
            self.engine.schedule_basal(
                CARETAKER, 2, self.clock[0] + timedelta(hours=24, microseconds=-1)
            )
        self.engine.schedule_basal(CARETAKER, 3, self.clock[0] + timedelta(hours=24))
        self.clock[0] += timedelta(hours=24)
        with self.assertRaises(ValueError):
            self.engine.run_due()
        self.engine.record_glucose(PATIENT, 110, self.clock[0])
        self.engine.run_due()
        self.assertEqual(self.count("deliveries"), 2)

    def test_basal_rechecks_current_settings(self):
        self.engine.schedule_basal(PATIENT, 10, self.clock[0])
        self.engine.configure(CLINICIAN, Settings(5, 2, 70, 250, timedelta(minutes=1)))
        with self.assertRaises(ValueError):
            self.engine.run_due()
        self.assertEqual(self.count("deliveries"), 0)

    def test_delivery_history_persists_across_engines(self):
        self.engine.bolus(CARETAKER, 1)
        other = Engine(Store(self.connection), lambda: self.clock[0])
        with self.assertRaises(ValueError):
            other.bolus(CARETAKER, 1)
        self.assertEqual(self.count("deliveries"), 1)

    def test_concurrent_caretaker_requests(self):
        with ThreadPoolExecutor(max_workers=20) as pool:
            results = list(pool.map(self._attempt_bolus, range(20)))
        self.assertEqual(sum(results), 1)
        self.assertEqual(self.count("deliveries"), 1)

    def _attempt_bolus(self, _):
        try:
            self.engine.bolus(CARETAKER, 1)
            return True
        except ValueError:
            return False

    def test_execute_commands(self):
        result = self.engine.execute(PATIENT, COMMAND_READ_GLUCOSE)
        self.assertEqual(result.glucose.value, 110)
        self.assertEqual(result.glucose.at, START)

        with self.assertRaises(ValueError):
            self.engine.execute(PATIENT, COMMAND_CONFIGURE, CommandInput(
                settings=Settings(5, 10, 70, 250, timedelta(minutes=15))
            ))
        self.engine.execute(CLINICIAN, COMMAND_CONFIGURE, CommandInput(
            settings=Settings(5, 10, 70, 250, timedelta(minutes=15))
        ))
        result = self.engine.execute(CLINICIAN, COMMAND_READ_SETTINGS)
        self.assertEqual(result.settings.max_bolus, 5)

        self.clock[0] += timedelta(seconds=1)
        self.engine.execute(
            PATIENT,
            COMMAND_RECORD_GLUCOSE,
            CommandInput(glucose=120, at=self.clock[0]),
        )
        self.assertIsNone(self.engine.execute(PATIENT, COMMAND_READ_SCHEDULE).schedule)
        self.engine.execute(PATIENT, COMMAND_BOLUS, CommandInput(units=2))
        deliveries = self.engine.execute(PATIENT, COMMAND_READ_DELIVERIES).deliveries
        self.assertEqual((len(deliveries), deliveries[0].units, deliveries[0].kind), (1, 2, "bolus"))

        due = self.clock[0] + timedelta(hours=1)
        self.engine.execute(
            PATIENT,
            COMMAND_SCHEDULE_BASAL,
            CommandInput(units=3, due=due),
        )
        self.assertEqual(
            self.engine.execute(PATIENT, COMMAND_READ_SCHEDULE).schedule.units, 3
        )
        with self.assertRaises(ValueError):
            self.engine.execute(PATIENT, COMMAND_RUN_DUE)
        self.engine.execute(CLINICIAN, COMMAND_RUN_DUE)
        self.clock[0] = due
        self.engine.execute(
            PATIENT,
            COMMAND_RECORD_GLUCOSE,
            CommandInput(glucose=120, at=due),
        )
        self.engine.execute(CLINICIAN, COMMAND_RUN_DUE)
        with self.assertRaises(ValueError):
            self.engine.execute(PATIENT, "not-a-command")


if __name__ == "__main__":
    unittest.main()

