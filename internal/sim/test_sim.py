import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dosing import DatabaseStore
from dosing.engine import system_actor
from internal._testing import make_stack
from internal.alerts import AlertingEngine, HIGH, LOW
from internal.database.database_creator import create_database
from internal.sim import (
    DemoClock, RunReport, SimulationRunner, describe_file,
)

START = datetime(2026, 1, 1, 5, 0, tzinfo=timezone.utc)

# temp database, data file, runner
class TempDirCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def data_file(self, values, name="demo_5_0500.txt"):
        path = self.dir / name
        path.write_text("\n".join(str(v) for v in values) + "\n")
        return path

    def runner(self, **kwargs):
        engine, logs, clock = make_stack()
        return SimulationRunner(engine, clock, report_dir=self.dir / "out", **kwargs), engine, logs, clock

# tests for describe_file func
class DescribeFileTests(unittest.TestCase):
    # test that profile and start time are extracted from the file name
    def test_profile_and_start_from_name(self):
        profile, start = describe_file("harness/data/hyper_prone_1440_0500.txt")
        self.assertEqual(profile, "hyper_prone")
        self.assertEqual((start.hour, start.minute, start.tzinfo), (5, 0, timezone.utc))

    # test that unrecognised names are rejected
    def test_unrecognised_name_is_rejected(self):
        for name in ("whatever.txt", "stable_0500.txt", "stable_1440_500.txt"):
            with self.assertRaises(ValueError, msg=name):
                describe_file(name)

# tests for instant run
class InstantTests(TempDirCase):

    # 5 readings instant run
    # 2 alerts (low then high)
    def test_instant_run_alerts_report_and_clock(self):
        runner, engine, logs, clock = self.runner()
        start = time.monotonic()
        status = runner.run_instant(self.data_file([100, 200, 210, 100, 50]))
        self.assertLess(time.monotonic() - start, 5)
        self.assertEqual((status.state, status.fed, status.total), ("finished", 5, 5))
        self.assertEqual([a.kind for a in engine.read_alerts(system_actor())], [LOW, HIGH])
        text = status.report_path.read_text()
        self.assertIn("** HIGH ALERT **", text)
        self.assertIn("** LOW ALERT **", text)
        self.assertIn("alerts:            2 (1 high, 1 low)", text)
        self.assertEqual(clock(), status.sim_time)  # clock ends at the last simulated reading
        self.assertEqual(status.sim_time - describe_file(self.data_file([1]))[1], timedelta(minutes=4))

    # run same file twice gives two alerts (making sure reset previous is working for readings)
    def test_second_run_starts_fresh(self):
        runner, engine, logs, clock = self.runner()
        path = self.data_file([200, 210])
        runner.run_instant(path)
        runner.run_instant(path)
        self.assertEqual(len(engine.read_alerts(system_actor())), 2)  # one per run, not suppressed

    # run two files gives two separate reports (alerts from first NOT shown in second)
    def test_each_report_contains_only_its_own_run(self):
        runner, engine, logs, clock = self.runner()
        first = runner.run_instant(self.data_file([200, 210, 50]))       # same simulated times
        second = runner.run_instant(self.data_file([100, 110, 120]))     # no alerts at all
        self.assertIn("readings recorded: 3", first.summary_lines)
        self.assertIn("alerts:            2 (1 high, 1 low)", first.summary_lines)
        self.assertIn("readings recorded: 3", second.summary_lines)      # not 6
        self.assertIn("alerts:            0 (0 high, 0 low)", second.summary_lines)
        self.assertNotIn("ALERT", second.report_path.read_text())

    # bad lines dont crash the run
    def test_bad_lines_are_counted_not_fatal(self):
        runner, engine, logs, clock = self.runner()
        status = runner.run_instant(self.data_file([100, "abc", 200]))
        self.assertEqual(status.state, "finished")
        self.assertIn("lines rejected:    1", status.summary_lines)

    # missing file raises error
    def test_missing_file_raises(self):
        runner, *_ = self.runner()
        with self.assertRaises(FileNotFoundError):
            runner.run_instant(self.dir / "nope.txt")

# tests for paced run
class LiveTests(TempDirCase):
    # to wait for things to run to test the results
    def wait_for(self, predicate, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.01)
        return False

    # extremely fast paced run
    def test_paced_run_completes(self):
        runner, engine, logs, clock = self.runner(tick=0.001)
        runner.run_paced(self.data_file([100, 200, 210, 100, 50]), speed=1e6)
        runner.wait(5)
        status = runner.status()
        self.assertEqual((status.state, status.fed), ("finished", 5))
        self.assertEqual(len(engine.read_alerts(system_actor())), 2)
        self.assertTrue(status.report_path.exists())
        self.assertIn("mode:       paced", status.report_path.read_text())

    # stop the run after a few readings
    def test_stop(self):
        runner, engine, logs, clock = self.runner(tick=0.005)
        runner.run_paced(self.data_file([100] * 500), speed=300)  # 0.2 s per reading
        self.assertTrue(self.wait_for(lambda: runner.status().fed >= 3))
        runner.stop()
        runner.wait(5)
        status = runner.status()
        self.assertEqual(status.state, "stopped")
        self.assertLess(status.fed, 500)
        # stopping still writes the report
        self.assertTrue(status.report_path.exists())

    # 0.5 m/s to 1e6 m/s in the middle of the run
    def test_speed_change_takes_effect_mid_run(self):
        runner, *_ = self.runner(tick=0.005)
        runner.run_paced(self.data_file([100] * 200), speed=0.5)
        self.assertTrue(self.wait_for(lambda: runner.status().fed >= 1))
        runner.set_speed(1e6)
        runner.wait(5)
        self.assertEqual(runner.status().state, "finished")

    # dose requested during a paced run appears in the report
    def test_dose_requested_during_a_paced_run_appears_in_the_report(self):
        from dosing.models import Actor, Role
        runner, engine, logs, clock = self.runner(tick=0.005)
        runner.run_paced(self.data_file([100] * 60), speed=300)
        self.assertTrue(self.wait_for(lambda: runner.status().fed >= 3))
        engine.bolus(Actor("p", Role.PATIENT), 2)       # like a patient using the menu mid-run
        runner.set_speed(1e6)
        runner.wait(5)
        status = runner.status()
        self.assertEqual(status.state, "finished", status.error)
        self.assertIn("doses:             1(1 bolus, 0 basal)", status.summary_lines)
        self.assertIn("DOSE 2 units  bolus (given by patient)", status.report_path.read_text())

    # cannot start twice, 0 -1 nan are invalid speeds
    def test_cannot_start_twice_and_speed_validated(self):
        runner, *_ = self.runner(tick=0.005)
        runner.run_paced(self.data_file([100] * 100), speed=300)
        with self.assertRaises(RuntimeError):
            runner.run_paced(self.data_file([100]))
        with self.assertRaises(RuntimeError):
            runner.run_instant(self.data_file([100]))
        for bad in (0, -1, float("nan")):
            with self.assertRaises(ValueError):
                runner.set_speed(bad)
        runner.stop()
        runner.wait(5)

    # instant run and then bolus
    def test_bolus_works_at_simulated_time_during_run(self):
        runner, engine, logs, clock = self.runner()
        runner.run_instant(self.data_file([100, 120]))
        from dosing.models import Actor, Role
        engine.bolus(Actor("p", Role.PATIENT), 2)  # sim clock is at the last reading, so it is fresh
        self.assertEqual(len([r for r in logs.rows if r.logType == "BOID"]), 1)

# tests for report
class BasalTests(TempDirCase):
    """The patient's daily basal dose is given by the simulation at their basal time."""

    def basal_runner(self, basal_time, **stack):
        engine, logs, clock = make_stack(basal_time=basal_time, **stack)
        runner = SimulationRunner(engine, clock, report_dir=self.dir / "out", tick=0.001)
        return runner, logs

    def basal_doses(self, logs):
        return [row for row in logs.rows if row.logType == "BAID"]

    def test_dose_is_given_once_at_the_basal_time(self):
        runner, logs = self.basal_runner("05:03:00")
        status = runner.run_instant(self.data_file([100] * 10))       # 05:00 .. 05:09
        (dose,) = self.basal_doses(logs)
        self.assertEqual((dose.time[:5], dose.insulinAmount), ("05:03", 5))   # the patient's basal amount
        self.assertEqual((dose.initiatingClinicianUserName, dose.initiatingUserRole), ("SYSTEM", "clinician"))
        self.assertIn("doses:             1(0 bolus, 1 basal)", status.summary_lines)
        self.assertIn("daily dose scheduled for 2026-", status.basal_note)
        self.assertIn("05:03  DOSE 5 units  basal (given automatically)", status.report_path.read_text())

    def test_no_dose_before_the_basal_time_is_reached(self):
        runner, logs = self.basal_runner("08:00:00")
        runner.run_instant(self.data_file([100] * 10))
        self.assertEqual(self.basal_doses(logs), [])

    def test_dose_waits_for_glucose_to_be_in_range(self):
        runner, logs = self.basal_runner("05:01:00")
        runner.run_instant(self.data_file([300, 300, 100, 100]))     # due at 05:01 but too high until 05:02
        (dose,) = self.basal_doses(logs)
        self.assertEqual(dose.time[:5], "05:02")

    def test_a_dose_held_back_for_unsafe_glucose_is_logged_once_with_the_reason(self):
        runner, logs = self.basal_runner("05:01:00")
        runner.run_instant(self.data_file([300, 300, 300, 300, 100]))   # unsafe from 05:01 until 05:04
        (refusal,) = [r for r in logs.rows if r.logType == "BAIR"]
        self.assertEqual((refusal.insulinAmount, refusal.glucoseReading, refusal.safetyLimit),
                         (5, 300, "RANGE"))
        self.assertEqual((refusal.initiatingClinicianUserName, refusal.initiatingUserRole),
                         ("SYSTEM", "clinician"))
        self.assertEqual(len(self.basal_doses(logs)), 1)                # then it was given at 05:04

    def test_paced_runs_give_it_too(self):
        runner, logs = self.basal_runner("05:03:00")
        runner.run_paced(self.data_file([100] * 10), speed=1e6)
        runner.wait(5)
        self.assertEqual(runner.status().state, "finished")
        self.assertEqual(len(self.basal_doses(logs)), 1)

    def test_same_day_again_gives_no_second_dose_and_says_why(self):
        runner, logs = self.basal_runner("05:03:00")
        runner.run_instant(self.data_file([100] * 10))
        again = runner.run_instant(self.data_file([100] * 10))
        self.assertEqual(len(self.basal_doses(logs)), 1)             # the 24-hour rule holds
        self.assertIn("not scheduled (basal would overlap previous dose)", again.basal_note)
        self.assertEqual(again.state, "finished")

    def test_a_refused_schedule_does_not_stop_the_run(self):
        runner, logs = self.basal_runner("05:03:00")
        runner.engine._store.users.patient.IBAIR = 50                 # more than the max basal (10)
        status = runner.run_instant(self.data_file([100] * 10))
        self.assertEqual(status.state, "finished")
        self.assertIn("basal dose outside prescribed limit", status.basal_note)
        self.assertEqual(self.basal_doses(logs), [])

    def test_no_patient_means_nothing_to_schedule(self):
        runner, logs = self.basal_runner("05:03:00", patient=False)
        status = runner.run_instant(self.data_file([100] * 10))
        self.assertEqual((status.state, status.basal_note), ("finished", ""))
        self.assertEqual(self.basal_doses(logs), [])


class ReportTests(unittest.TestCase):
    def log(self, number, kind, minute, glucose=None, units=None, role=""):
        from internal.database.classes import Log
        at = START + timedelta(minutes=minute)
        return Log(at.date().isoformat(), at.time().isoformat(timespec="microseconds"), number, kind,
                   "", role, insulinAmount=units, glucoseReading=glucose)

    # report in order, percentage of time in range correct, rendered text correct
    def test_built_from_log_rows(self):
        logs = [self.log(1, "GR", 0, 100), self.log(2, "GR", 1, 200), self.log(3, "HBSA", 1, 200),
                self.log(4, "GR", 2, 50), self.log(5, "LBSA", 2, 50),
                self.log(6, "BOID", 3, units=2, role="patient"), self.log(7, "GR", 3, 120)]
        report = RunReport.from_logs("p", "instant", START, timedelta(minutes=1), (70, 180), logs)
        self.assertEqual([r.value for r in report.readings], [100, 200, 50, 120])
        self.assertEqual([a.kind for a in report.alerts], [HIGH, LOW])
        self.assertEqual([(d.units, d.detail) for d in report.doses], [(2, "bolus (given by patient)")])
        self.assertEqual(report.time_in_range(), 50.0)
        self.assertIn("doses:             1(1 bolus, 0 basal)", report.summary_lines())
        text = report.render()
        self.assertIn("05:01  200 mg/dL  ** HIGH ALERT **", text)
        self.assertIn("05:02  50 mg/dL  ** LOW ALERT **", text)
        self.assertIn("05:03  DOSE 2 units  bolus (given by patient)", text)
        self.assertIn("percentage of readings that were in glucose range:     50.0% (70-180 mg/dL)", text)

    # ignore PSL row for report
    def test_ignores_other_row_types(self):
        logs = [self.log(1, "PSL", 0), self.log(2, "GR", 1, 100)]
        report = RunReport.from_logs("p", "paced", START, timedelta(minutes=1), (70, 180), logs)
        self.assertEqual(len(report.readings), 1)
        self.assertEqual(report.time_in_range(), 100.0)   # the one reading (100) is in range

    # no logs -> time in range is none
    def test_time_in_range_is_none_without_readings(self):
        report = RunReport.from_logs("p", "paced", START, timedelta(minutes=1), (70, 180), [])
        self.assertIsNone(report.time_in_range())

# tests against  real sqlite database
class RealDatabaseTests(TempDirCase):

    # change to temp dir to make database
    def setUp(self):
        super().setUp()
        previous = os.getcwd()
        os.chdir(self.dir)
        self.addCleanup(os.chdir, previous)

    # full day through real database
    def test_full_day_through_real_database(self):
        create_database()
        create_database()
        clock = DemoClock()
        engine = AlertingEngine(DatabaseStore(reading_max_age=timedelta(minutes=15)), clock=clock)
        runner = SimulationRunner(engine, clock, report_dir=self.dir / "out")
        status = runner.run_instant(self.data_file([100, 200, 210, 100, 50, 55]))
        self.assertEqual(status.state, "finished", status.error)
        import sqlite3
        with sqlite3.connect("Automated_Insulin_Delivery.db") as conn:
            rows = dict(conn.execute(
                "SELECT eventType, COUNT(*) FROM HealthSafetyLog GROUP BY eventType").fetchall())
            numbers = [n for (n,) in conn.execute("SELECT logNumber FROM HealthSafetyLog")]
        self.assertEqual(rows, {"GR": 6, "HBSA": 1, "LBSA": 1})
        self.assertEqual(len(numbers), len(set(numbers)))
        alerts = engine.read_alerts(system_actor())
        self.assertEqual([(a.kind, a.glucose) for a in alerts], [(LOW, 50.0), (HIGH, 200.0)])

    # log number taken by other handled correctly
    def test_number_taken_by_another_process_is_retried(self):
        import sqlite3
        from internal.database.log_writer import write_safety_log
        from internal.database import logs_interaction
        from internal.database.classes import Log
        create_database()
        make = lambda n: Log("2026-01-01", "05:00:00", n, "GR", "", "", glucoseReading=100)
        write_safety_log(logs_interaction.add_GR_log, make)       # takes number 1
        stale = iter([1, 1, 2])                                    # a rival got 1; our view is stale
        write_safety_log(logs_interaction.add_GR_log, make, lambda: next(stale))
        with sqlite3.connect("Automated_Insulin_Delivery.db") as conn:
            numbers = [n for (n,) in conn.execute("SELECT logNumber FROM HealthSafetyLog ORDER BY 1")]
        self.assertEqual(numbers, [1, 2])

if __name__ == "__main__":
    unittest.main()
