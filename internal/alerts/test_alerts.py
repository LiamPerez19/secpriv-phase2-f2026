import io
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone

from dosing import DatabaseStore
from dosing.engine import system_actor
from dosing.models import Actor, Role
from harness.feed_readings import feed
from internal._testing import FakeLogs, FakeUsers, make_stack
from internal.alerts import HIGH, LOW, Alert, AlertService, classify
from internal.database.log_writer import write_safety_log

START = datetime(2026, 1, 1, 5, 0, tzinfo=timezone.utc)


def service_for(users, logs):
    """An AlertService on top of a store wired to these fakes."""
    return AlertService(DatabaseStore(reading_max_age=timedelta(minutes=15), users=users, logs=logs))
STEP = timedelta(minutes=1)


class ClassifyTests(unittest.TestCase):
    def test_edges(self):
        self.assertEqual(classify(69, 70, 180), LOW)
        self.assertIsNone(classify(70, 70, 180))     # equal to a threshold is in range
        self.assertIsNone(classify(180, 70, 180))
        self.assertEqual(classify(181, 70, 180), HIGH)
        self.assertIsNone(classify(120, 70, 180))


class EvaluateTests(unittest.TestCase):
    def setUp(self):
        self.users, self.logs = FakeUsers(), FakeLogs()
        self.service = service_for(self.users, self.logs)

    def kinds(self, *pairs):
        return [getattr(self.service.evaluate(v, START, prev), "kind", None) for v, prev in pairs]

    def test_transitions(self):
        self.assertEqual(self.kinds((200, None)), [HIGH])          # first reading out of range alerts
        self.assertEqual(self.kinds((205, 200)), [None])           # still high: no repeat
        self.assertEqual(self.kinds((100, 205)), [None])           # back in range
        self.assertEqual(self.kinds((190, 100)), [HIGH])           # re-entering alerts again
        self.assertEqual(self.kinds((60, 190)), [LOW])             # high -> low is a new alert
        self.assertEqual(self.kinds((100, None)), [None])

    def test_no_patient_falls_back_to_default_thresholds(self):
        service = service_for(FakeUsers(patient=False), self.logs)
        self.assertEqual(service.evaluate(400, START, None).kind, HIGH)
        self.assertEqual(service.evaluate(60, START, None).kind, LOW)
        self.assertIsNone(service.evaluate(100, START, None))      # in 70-180 range

    def test_read_alerts_roles(self):
        self.service.evaluate(200, START, None)
        for role in Role:
            self.assertEqual(len(self.service.read_alerts(Actor("x", role))), 1)
        with self.assertRaises(ValueError):
            self.service.read_alerts(Actor("", Role.PATIENT))


class StorageTests(unittest.TestCase):
    def test_round_trip_newest_first(self):
        logs = FakeLogs()
        store = service_for(FakeUsers(), logs)
        store.add(Alert(HIGH, 200.0, START))
        store.add(Alert(LOW, 55.0, START + 3 * STEP))
        listed = store.all_alerts()
        self.assertEqual([a.kind for a in listed], [LOW, HIGH])
        self.assertEqual(listed[1], Alert(HIGH, 200.0, START))
        self.assertEqual([row.logNumber for row in logs.rows], [1, 2])

    def test_thresholds(self):
        self.assertEqual(service_for(FakeUsers(65, 200), FakeLogs()).thresholds(), (65.0, 200.0))
        self.assertIsNone(service_for(FakeUsers(patient=False), FakeLogs()).thresholds())


class FailingUsers(FakeUsers):
    def get_patient_record(self):
        raise sqlite3.OperationalError("database is locked")


class FailureHandlingTests(unittest.TestCase):
    def test_database_error_is_not_treated_as_no_thresholds(self):
        store = service_for(FailingUsers(), FakeLogs())
        with self.assertRaises(sqlite3.OperationalError):
            store.thresholds()
        with self.assertRaises(sqlite3.OperationalError):
            store.evaluate(300, START, None)  # must not silently skip the alert

    def test_failed_alert_write_is_retried_on_the_next_reading(self):
        engine, logs, clock = make_stack()
        real_add = engine.alerts.add
        calls = []

        def flaky_add(alert):
            calls.append(alert)
            if len(calls) == 1:
                raise sqlite3.OperationalError("database is locked")
            real_add(alert)

        engine.alerts.add = flaky_add
        with self.assertRaises(sqlite3.OperationalError):
            feed(["100", "200"], engine, START, STEP, clock=clock, out=io.StringIO())
        self.assertEqual(engine.read_alerts(system_actor()), [])   # the 200 alert was not saved
        feed(["210"], engine, START + 2 * STEP, STEP, clock=clock)  # still high: alert is retried
        alerts = engine.read_alerts(system_actor())
        self.assertEqual([(a.kind, a.glucose) for a in alerts], [(HIGH, 210.0)])


class WriteRetryTests(unittest.TestCase):
    def collide(self, failures):
        numbers, written, state = iter(range(1, 100)), [], {"left": failures}

        def writer(log):
            if state["left"]:
                state["left"] -= 1
                raise sqlite3.IntegrityError("UNIQUE constraint failed: HealthSafetyLog.logNumber")
            written.append(log)

        return numbers, written, writer

    def test_retries_with_a_fresh_number(self):
        numbers, written, writer = self.collide(2)
        write_safety_log(writer, lambda n: n, lambda: next(numbers))
        self.assertEqual(written, [3])          # numbers 1 and 2 collided; 3 was free

    def test_gives_up_after_the_attempt_limit(self):
        numbers, written, writer = self.collide(99)
        with self.assertRaises(sqlite3.IntegrityError):
            write_safety_log(writer, lambda n: n, lambda: next(numbers), attempts=3)
        self.assertEqual(written, [])
        self.assertEqual(next(numbers), 4)      # exactly three numbers were tried

    def test_other_errors_are_not_retried(self):
        tries = []

        def writer(log):
            tries.append(log)
            raise sqlite3.OperationalError("database is locked")

        with self.assertRaises(sqlite3.OperationalError):
            write_safety_log(writer, lambda n: n, lambda: 1)
        self.assertEqual(len(tries), 1)


class EngineTests(unittest.TestCase):
    def test_feeding_a_sequence_raises_two_alerts(self):
        engine, logs, clock = make_stack()
        feed(["100", "200", "210", "100", "50"], engine, START, STEP, clock=clock)
        alerts = engine.read_alerts(system_actor())
        self.assertEqual([(a.kind, a.glucose) for a in alerts], [(LOW, 50.0), (HIGH, 200.0)])
        self.assertEqual(alerts[1].at, START + STEP)
        self.assertEqual(len([r for r in logs.rows if r.logType == "GR"]), 5)

    def test_rejected_reading_does_not_alert(self):
        engine, logs, clock = make_stack()
        feed(["abc", "9999"], engine, START, STEP, clock=clock, out=io.StringIO())
        self.assertEqual(engine.read_alerts(system_actor()), [])

    def test_previous_reading_is_loaded_after_restart(self):
        engine, logs, clock = make_stack()
        feed(["200"], engine, START, STEP, clock=clock)
        # a new engine over the same logs (as after a restart) must not re-alert on 210
        engine2, _, clock2 = make_stack()
        engine2._store.logs = logs
        engine2.alerts._logs = logs
        feed(["210"], engine2, START + STEP, STEP, clock=clock2)
        self.assertEqual(len(engine2.read_alerts(system_actor())), 1)

    def test_reset_previous_makes_next_reading_stand_alone(self):
        engine, logs, clock = make_stack()
        feed(["200"], engine, START, STEP, clock=clock)
        engine.reset_previous()
        feed(["210"], engine, START + STEP, STEP, clock=clock)
        self.assertEqual(len(engine.read_alerts(system_actor())), 2)

    def test_bolus_after_in_range_reading_still_works(self):
        engine, logs, clock = make_stack()
        feed(["100", "200", "100"], engine, START, STEP, clock=clock)
        engine.bolus(Actor("p", Role.PATIENT), 1)  # last reading is in range, so dosing is allowed
        self.assertEqual(len([r for r in logs.rows if r.logType == "BOID"]), 1)

    def test_refused_bolus_is_logged_as_refused_and_not_as_delivered(self):
        engine, logs, clock = make_stack()
        feed(["200"], engine, START, STEP, clock=clock)
        with self.assertRaises(ValueError):  # glucose outside safety thresholds
            engine.bolus(Actor("p", Role.PATIENT), 1)
        self.assertEqual([r for r in logs.rows if r.logType == "BOID"], [])
        (refused,) = [r for r in logs.rows if r.logType == "BOIR"]
        self.assertEqual((refused.insulinAmount, refused.glucoseReading, refused.safetyLimit),
                         (1, 200, "RANGE"))
        self.assertEqual((refused.initiatingClinicianUserName, refused.initiatingUserRole), ("", "patient"))

    def test_logs_between_returns_exactly_one_runs_rows(self):
        engine, logs, clock = make_stack()
        store = engine.alerts
        feed(["200"], engine, START, STEP, clock=clock)           # an earlier run: GR + HBSA
        first = store.next_log_number()
        feed(["100", "50"], engine, START + 5 * STEP, STEP, clock=clock)  # this run: GR, GR, LBSA
        last = store.next_log_number() - 1
        rows = store.logs_between(first, last)
        self.assertEqual([r.logType for r in rows], ["GR", "GR", "LBSA"])
        self.assertEqual(store.logs_between(first, first - 1), [])


if __name__ == "__main__":
    unittest.main()
