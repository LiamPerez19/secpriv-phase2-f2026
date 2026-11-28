"""Tests for the clinician CLI screens, driven with scripted input.

Run from the repository root:
    python -m unittest internal.cli.test_clinician_view
"""

import unittest
from datetime import datetime, timezone

from dosing.models import Role
from internal.auth import Session
from internal.cli.clinician_view import (
    create_patient_menu, emergency_menu, history_menu, limits_menu,
)
from internal.clinician import ClinicianService
from internal.clinician.fakes import FakeLogs, FakeUsers, make_patient
from internal.database.classes import Log
from internal.extra import EmergencyResponder, SimulatedNotifier

NOW = datetime(2026, 11, 13, 9, 0, tzinfo=timezone.utc)
CLINICIAN = Session("dr_smith", Role.CLINICIAN)
PATIENT = Session("patient", Role.PATIENT)


def scripted(*answers):
    it = iter(answers)
    return lambda prompt="": next(it)


class Harness:
    def __init__(self, patient=None):
        self.users, self.logs = FakeUsers(patient), FakeLogs()
        self.service = ClinicianService(
            self.users, self.logs, clock=lambda: NOW,
            next_safety_number=self.logs.next_safety_log_number,
            next_auth_number=self.logs.next_authentication_log_number)
        self.responder = EmergencyResponder(
            self.users, self.logs, SimulatedNotifier(out=lambda _: None),
            next_number=self.logs.next_safety_log_number, clock=lambda: NOW)
        self.lines = []

    def out(self, line=""):
        self.lines.append(str(line))

    @property
    def text(self):
        return "\n".join(self.lines)


class CreatePatientScreen(unittest.TestCase):
    ANSWERS = ("Ada", "", "Lovelace", "1990-05-17", "1001", "20", "6")

    def test_success(self):
        h = Harness()
        ok = create_patient_menu(CLINICIAN, h.service, scripted(*self.ANSWERS), h.out,
                                 secret_fn=scripted("4321", "4321"))
        self.assertTrue(ok)
        self.assertIn("Ada Lovelace (ID 1001) created", h.text)
        self.assertNotIn("4321", h.text)

    def test_mismatched_pin(self):
        h = Harness()
        ok = create_patient_menu(CLINICIAN, h.service, scripted(*self.ANSWERS), h.out,
                                 secret_fn=scripted("4321", "1234"))
        self.assertFalse(ok)
        self.assertIsNone(h.users.patient)

    def test_validation_error_is_one_line(self):
        h = Harness()
        answers = list(self.ANSWERS)
        answers[3] = "17/05/1990"
        create_patient_menu(CLINICIAN, h.service, scripted(*answers), h.out,
                            secret_fn=scripted("4321", "4321"))
        self.assertEqual(h.lines[-1], "Error: date of birth must be YYYY-MM-DD")
        self.assertNotIn("Traceback", h.text)

    def test_patient_session_denied(self):
        h = Harness()
        create_patient_menu(PATIENT, h.service, scripted(*self.ANSWERS), h.out,
                            secret_fn=scripted("4321", "4321"))
        self.assertIn("Error: patient may not create patient", h.text)  # the central permission check
        self.assertIsNone(h.users.patient)


class LimitsScreen(unittest.TestCase):
    def test_change_one(self):
        h = Harness(make_patient())
        self.assertTrue(limits_menu(CLINICIAN, h.service, scripted("4", "12"), h.out))
        self.assertIn("Bolus dosage limit (units): 10 -> 12", h.text)

    def test_thresholds_together(self):
        h = Harness(make_patient())
        limits_menu(CLINICIAN, h.service, scripted("a", "80", "200"), h.out)
        self.assertEqual((h.users.patient.LBSAT, h.users.patient.HBSAT), (80.0, 200.0))

    def test_bad_value_and_choice(self):
        h = Harness(make_patient())
        self.assertFalse(limits_menu(CLINICIAN, h.service, scripted("4", "999"), h.out))
        self.assertIn("must be between", h.text)
        self.assertFalse(limits_menu(CLINICIAN, h.service, scripted("9"), h.out))
        self.assertFalse(limits_menu(CLINICIAN, h.service, scripted(""), h.out))

    def test_no_patient(self):
        h = Harness()
        self.assertFalse(limits_menu(CLINICIAN, h.service, scripted(), h.out))
        self.assertIn("create one first", h.text)


class HistoryScreen(unittest.TestCase):
    def test_lists_rows(self):
        h = Harness(make_patient())
        h.logs.add_GR_log(Log("2026-11-13", "08:00:00.000000", 1, "GR", "", "", glucoseReading=110.0))
        h.logs.add_BOID_log(Log("2026-11-13", "08:05:00.000000", 2, "BOID", "", "patient",
                                insulinAmount=4))
        self.assertEqual(history_menu(CLINICIAN, h.service, scripted(""), h.out), 2)
        self.assertIn("Glucose  110 mg/dL", h.text)
        self.assertIn("Bolus    4 units  (by patient)", h.text)


class EmergencyScreen(unittest.TestCase):
    def test_set_contact_and_toggle(self):
        h = Harness(make_patient())
        emergency_menu(CLINICIAN, h.responder, scripted("1", "Grace", "410-555-1234", "mother"), h.out)
        self.assertIn("Emergency contact set: Grace (mother) ******1234", h.text)
        emergency_menu(CLINICIAN, h.responder, scripted("3"), h.out)
        self.assertFalse(h.responder.suspend_enabled)
        self.assertIn("Suspend-basal-on-low OFF.", h.text)

    def test_invalid_phone(self):
        h = Harness(make_patient())
        emergency_menu(CLINICIAN, h.responder, scripted("1", "Grace", "call me", "mother"), h.out)
        self.assertIn("Error: phone may contain only digits", h.text)

    def test_feature_not_running(self):
        h = Harness(make_patient())
        self.assertFalse(emergency_menu(CLINICIAN, None, scripted(), h.out))


if __name__ == "__main__":
    unittest.main()
