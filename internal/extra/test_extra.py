"""Unit tests for the extra feature (emergency contact + suspend-on-low).

Run from the repository root:
    python -m unittest discover -s internal/extra -p "test_*.py" -t .
"""

import unittest
from datetime import datetime, timedelta, timezone

from dosing import DatabaseStore
from dosing._test_store import Store, open_database
from dosing.models import Actor, Role, Settings
from internal.alerts.core import AlertService
from internal.auth import Forbidden, Session
from internal.clinician import NoPatient, ValidationError
from internal.clinician.fakes import FakeLogs, FakeUsers, make_patient
from internal.extra import (
    BasalSuspended, EmergencyResponder, SafetyEngine, SimulatedNotifier,
    banner_lines, validate_contact,
)

START = datetime(2026, 11, 13, 5, 0, tzinfo=timezone.utc)
MIN = timedelta(minutes=1)
CLINICIAN = Session("dr_smith", Role.CLINICIAN)
CONTACT = dict(emergencyContactName="Grace", emergencyContactPhone="+14105551234",
               emergencyContactRelation="mother")


def responder(patient=None, **kwargs):
    users = FakeUsers(patient if patient is not None else make_patient(**CONTACT))
    logs = FakeLogs()
    sent = []
    notifier = SimulatedNotifier(out=lambda line: None, sent=sent)
    r = EmergencyResponder(users, logs, notifier, next_number=logs.next_safety_log_number,
                           clock=lambda: START, **kwargs)
    return r, users, logs, sent


def feed(r, values, start=START, step=MIN):
    """Feed readings one minute apart; return list of event lists."""
    return [r.observe(value, start + i * step) for i, value in enumerate(values)]


class ContactTests(unittest.TestCase):
    def test_normalizes_and_masks(self):
        c = validate_contact(" Grace ", "+1 (410) 555-1234", "mother")
        self.assertEqual((c.name, c.phone, c.relation), ("Grace", "+14105551234", "mother"))
        self.assertEqual(c.masked_phone, "*******1234")

    def test_rejects_bad_input(self):
        for name, phone, relation in [
            ("", "4105551234", "mother"),
            ("Grace", "555", "mother"),                       # too few digits
            ("Grace", "1234567890123456", "mother"),          # too many digits
            ("Grace", "410-555-1234; DROP TABLE Users", "mother"),
            ("Grace", "4105551234", ""),
            ("<script>", "4105551234", "mother"),
        ]:
            with self.subTest(name=name, phone=phone), self.assertRaises(ValidationError):
                validate_contact(name, phone, relation)

    def test_set_contact_clinician_only_and_logged_without_number(self):
        r, users, logs, _ = responder(make_patient())
        r.set_contact(CLINICIAN, "Grace", "410 555 1234", "mother")
        self.assertEqual(users.patient.emergencyContactPhone, "4105551234")
        (log,) = logs.of("PSL")
        self.assertEqual((log.safetyLimit, log.newLimitVal), ("EMCON", None))
        self.assertEqual(log.initiatingClinicianUserName, "dr_smith")
        for role in (Role.PATIENT, Role.CARETAKER):
            with self.subTest(role=role), self.assertRaises(Forbidden):
                r.set_contact(Session("x", role), "Mallory", "4105550000", "friend")
        self.assertEqual(users.patient.emergencyContactName, "Grace")

    def test_set_contact_needs_patient(self):
        r = EmergencyResponder(FakeUsers(), FakeLogs(), SimulatedNotifier(out=lambda _: None))
        with self.assertRaises(NoPatient):
            r.set_contact(CLINICIAN, "Grace", "4105551234", "mother")


class SuspendOnLowTests(unittest.TestCase):
    def test_suspend_then_resume_with_hysteresis(self):
        r, _, logs, _ = responder()
        events = feed(r, [90, 72, 65, 60, 72, 79, 80, 95])
        self.assertIn("BSUS", events[2])                      # 65 < 70 -> suspend
        self.assertTrue(all("BSUS" not in e for e in events[3:]))   # no repeat suspend
        self.assertEqual(events[4], [])                       # 72: back in range but < 80
        self.assertEqual(events[5], [])                       # 79: still suspended
        self.assertEqual(events[6], ["BRES"])                 # 80 = 70 + 10 -> resume
        self.assertFalse(r.suspended)
        self.assertEqual([len(logs.of(k)) for k in ("BSUS", "BRES")], [1, 1])

    def test_uses_patient_threshold(self):
        r, *_ = responder(make_patient(LBSAT=80.0, **CONTACT))
        feed(r, [79])
        self.assertTrue(r.suspended)

    def test_disabled(self):
        r, *_ = responder()
        r.set_enabled(CLINICIAN, suspend=False)
        feed(r, [50, 45])
        self.assertFalse(r.suspended)

    def test_disabling_while_suspended_resumes_and_logs(self):
        r, _, logs, _ = responder()
        feed(r, [50])
        r.set_enabled(CLINICIAN, suspend=False)
        self.assertFalse(r.suspended)
        self.assertEqual(len(logs.of("BRES")), 1)
        self.assertEqual(logs.of("PSL")[-1].safetyLimit, "SOLEN")

    def test_toggle_is_clinician_only(self):
        r, *_ = responder()
        for role in (Role.PATIENT, Role.CARETAKER):
            with self.subTest(role=role), self.assertRaises(Forbidden):
                r.set_enabled(Session("x", role), suspend=False, notify=False)
        self.assertTrue(r.suspend_enabled and r.notify_enabled)


class NotificationTests(unittest.TestCase):
    def test_notifies_once_per_episode(self):
        r, _, logs, sent = responder()
        feed(r, [100, 190, 210, 250, 230])                    # one high episode
        self.assertEqual(len(sent), 1)
        contact, message, at = sent[0]
        self.assertEqual(contact.name, "Grace")
        self.assertIn("HIGH", message)
        self.assertEqual(at, START + MIN)
        self.assertEqual(len(logs.of("ECN")), 1)
        self.assertFalse(r.suspended)                         # highs never suspend

    def test_low_message_mentions_suspension(self):
        r, _, _, sent = responder()
        feed(r, [60])
        self.assertIn("suspended", sent[0][1])

    def test_cooldown_suppresses_bouncing(self):
        r, _, _, sent = responder()
        feed(r, [190, 175, 185, 170, 195])                    # crosses 180 three times in 5 min
        self.assertEqual(len(sent), 1)
        r.observe(170, START + timedelta(minutes=40))
        r.observe(200, START + timedelta(minutes=41))         # new episode after cooldown
        self.assertEqual(len(sent), 2)

    def test_high_then_low_are_separate(self):
        r, _, _, sent = responder()
        feed(r, [200, 60])
        self.assertEqual(len(sent), 2)

    def test_no_contact_logged_as_failed_attempt(self):
        r, _, logs, sent = responder(make_patient())
        feed(r, [55])
        self.assertEqual(sent, [])
        self.assertEqual(len(logs.of("ECN")), 1)
        status = r.status()
        self.assertFalse(status.last_notify_ok)
        self.assertTrue(any("no contact configured" in line for line in banner_lines(status)))

    def test_notifier_failure_does_not_break_suspend(self):
        class Broken:
            def notify(self, *args):
                raise OSError("modem offline")
        users, logs = FakeUsers(make_patient(**CONTACT)), FakeLogs()
        r = EmergencyResponder(users, logs, Broken(), next_number=logs.next_safety_log_number)
        r.observe(50, START)
        self.assertTrue(r.suspended)
        self.assertFalse(r.status().last_notify_ok)

    def test_notify_disabled(self):
        r, _, _, sent = responder()
        r.set_enabled(CLINICIAN, notify=False)
        feed(r, [300, 40])
        self.assertEqual(sent, [])

    def test_banner(self):
        r, *_ = responder()
        feed(r, [60])
        text = "\n".join(banner_lines(r.status()))
        self.assertIn("BASAL INSULIN SUSPENDED", text)
        self.assertIn("Emergency contact notified of low", text)


class SafetyEngineTests(unittest.TestCase):
    """End-to-end with Eric's in-memory store and Clara's AlertService."""

    def setUp(self):
        self.now = START
        users, logs = FakeUsers(make_patient(**CONTACT)), FakeLogs()
        self.store = Store(open_database(":memory:"))
        alerts = AlertService(DatabaseStore(reading_max_age=timedelta(minutes=15), users=users, logs=logs))
        self.sent = []
        r = EmergencyResponder(users, logs, SimulatedNotifier(out=lambda _: None, sent=self.sent),
                               thresholds=alerts.thresholds,
                               next_number=logs.next_safety_log_number, clock=lambda: self.now)
        self.engine = SafetyEngine(self.store, clock=lambda: self.now, alerts=alerts, responder=r)
        self.engine.configure(Actor("dr_smith", Role.CLINICIAN),
                              Settings(10, 24, 70, 180, timedelta(minutes=15)))
        self.patient = Actor("patient", Role.PATIENT)
        self.system = Actor("SYSTEM", Role.CLINICIAN)

    def reading(self, value):
        self.now += MIN
        self.engine.record_glucose(self.system, value, self.now)

    def test_bolus_blocked_while_suspended_then_allowed(self):
        self.reading(60)
        self.assertTrue(self.engine.responder.suspended)
        self.assertEqual(len(self.sent), 1)
        with self.assertRaises(BasalSuspended):
            self.engine.bolus(self.patient, 2)
        self.reading(75)                                      # in range, but below resume level
        with self.assertRaises(BasalSuspended):
            self.engine.bolus(self.patient, 2)
        self.reading(85)                                      # resumed
        self.engine.bolus(self.patient, 2)
        self.assertEqual(len(self.store.load_deliveries()), 1)

    def test_automatic_basal_blocked_while_suspended(self):
        self.reading(55)
        with self.assertRaises(BasalSuspended):
            self.engine.run_due()
        self.assertEqual(self.store.refusals, [])             # no dose was due, so nothing to log

    def test_suspended_refusals_are_logged_with_the_suspension_reason(self):
        self.reading(60)
        with self.assertRaises(BasalSuspended):
            self.engine.bolus(self.patient, 2)
        self.assertEqual(self.store.refusals, [("bolus", self.patient, 2, "SUSP")])
        self.reading(85)                                      # resumed
        self.engine.bolus(self.patient, 2)
        self.assertEqual(len(self.store.refusals), 1)

    def test_suspension_is_a_value_error(self):
        # existing CLI/feeder code catches ValueError for engine safety refusals
        self.assertTrue(issubclass(BasalSuspended, ValueError))


if __name__ == "__main__":
    unittest.main()
