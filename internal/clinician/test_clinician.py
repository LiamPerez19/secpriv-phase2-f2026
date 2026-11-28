"""Unit tests for clinician tasks.

Run from the repository root:
    python -m unittest discover -s internal/clinician -p "test_*.py" -t .
"""

import unittest
from datetime import datetime, timezone

from dosing.models import Role
from internal.auth import Forbidden, Session
from internal.clinician import (
    ClinicianService, NoPatient, PatientExists, ValidationError, verify_secret,
)
from internal.clinician.fakes import FakeLogs, FakeUsers, make_patient
from internal.database.classes import Log

NOW = datetime(2026, 11, 13, 9, 30, tzinfo=timezone.utc)
CLINICIAN = Session("dr_smith", Role.CLINICIAN)

VALID = dict(first_name="Ada", middle_name="", last_name="Lovelace", dob="1990-05-17",
             patient_id="1001", basal_rate="20", bolus_rate="6", secret="4321")


def service(users=None, logs=None):
    users = users if users is not None else FakeUsers()
    logs = logs if logs is not None else FakeLogs()
    svc = ClinicianService(users, logs, clock=lambda: NOW,
                           next_safety_number=logs.next_safety_log_number,
                           next_auth_number=logs.next_authentication_log_number)
    return svc, users, logs


class CreatePatientTests(unittest.TestCase):
    def test_creates_patient_with_defaults_and_audit(self):
        svc, users, logs = service()
        patient = svc.create_patient(CLINICIAN, **VALID)

        self.assertIs(users.patient, patient)
        self.assertEqual(patient.userID, 1001)
        self.assertEqual((patient.IBAIR, patient.IBOIR), (20.0, 6.0))
        self.assertEqual((patient.BADL, patient.BODL), (20.0, 6.0))   # limits default to rates
        self.assertEqual((patient.LBSAT, patient.HBSAT), (70.0, 180.0))
        self.assertFalse(patient.authenticatorIsPwd)                   # 4321 is a PIN

        # PIN is hashed, never stored in plaintext
        self.assertNotIn("4321", patient.authenticator)
        self.assertTrue(verify_secret("4321", patient.authenticator))

        prc = logs.of("PRC")
        self.assertEqual(len(prc), 1)
        self.assertEqual(prc[0].initiatingClinicianUserName, "dr_smith")
        self.assertEqual(prc[0].date, "2026-11-13")
        self.assertEqual({log.safetyLimit for log in logs.of("PSL")},
                         {"IBAIR", "IBOIR", "BADL", "BODL", "LBSAT", "HBSAT"})

    def test_password_accepted(self):
        svc, users, _ = service()
        svc.create_patient(CLINICIAN, **{**VALID, "secret": "correct horse"})
        self.assertTrue(users.patient.authenticatorIsPwd)

    def test_rejects_bad_fields(self):
        bad = {
            "first_name": ["", "R2-D2", "x" * 30, "Robert'); DROP TABLE Users;--"],
            "last_name": [""],
            "dob": ["05/17/1990", "1990-02-30", "2099-01-01", "1800-01-01"],
            "patient_id": ["0", "-5", "abc", "1e3", "1234567890"],
            "basal_rate": ["-1", "0", "abc", "nan", "inf", "500"],
            "bolus_rate": ["31", "0x10", ""],
            "secret": ["12", "123456789", "short", " padded password "],
        }
        for field, values in bad.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    svc, users, logs = service()
                    with self.assertRaises(ValidationError):
                        svc.create_patient(CLINICIAN, **{**VALID, field: value})
                    self.assertIsNone(users.patient)   # nothing written on failure
                    self.assertEqual(logs.rows, [])

    def test_only_one_patient_per_device(self):
        svc, _, _ = service(FakeUsers(make_patient()))
        with self.assertRaises(PatientExists):
            svc.create_patient(CLINICIAN, **VALID)

    def test_non_clinicians_denied(self):
        for role in (Role.PATIENT, Role.CARETAKER):
            svc, users, logs = service()
            with self.subTest(role=role), self.assertRaises(Forbidden):
                svc.create_patient(Session("someone", role), **VALID)
            self.assertIsNone(users.patient)
        with self.assertRaises(Forbidden):
            service()[0].create_patient(Session("", Role.CLINICIAN), **VALID)
        with self.assertRaises(Forbidden):
            service()[0].create_patient(None, **VALID)


class SetLimitsTests(unittest.TestCase):
    def setUp(self):
        self.svc, self.users, self.logs = service(FakeUsers(make_patient()))

    def test_change_is_applied_and_audited(self):
        old, new = self.svc.set_limit(CLINICIAN, "BODL", "12")
        self.assertEqual((old, new), (10.0, 12.0))
        self.assertEqual(self.users.patient.BODL, 12.0)
        (log,) = self.logs.of("PSL")
        self.assertEqual((log.safetyLimit, log.newLimitVal), ("BODL", 12.0))
        self.assertEqual(log.initiatingClinicianUserName, "dr_smith")
        self.assertEqual(log.initiatingUserRole, "clinician")

    def test_unchanged_value_not_logged(self):
        self.assertEqual(self.svc.set_limits(CLINICIAN, {"BODL": 10}), {})
        self.assertEqual(self.logs.rows, [])

    def test_alert_thresholds(self):
        changed = self.svc.set_alert_thresholds(CLINICIAN, "80", "200")
        self.assertEqual(changed, {"LBSAT": (70.0, 80.0), "HBSAT": (180.0, 200.0)})

    def test_consistency_rules(self):
        cases = [
            {"LBSAT": 170},                 # gap to HBSAT < 20
            {"LBSAT": 150, "HBSAT": 140},   # low above high
            {"BADL": 10},                   # below current basal rate 20
            {"IBOIR": 11},                  # above bolus limit 10
        ]
        for changes in cases:
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                self.svc.set_limits(CLINICIAN, changes)
        self.assertEqual(self.logs.rows, [])
        self.assertEqual(self.users.patient.BADL, 24.0)

    def test_hard_bounds_and_unknown(self):
        for name, value in [("BODL", 300), ("BADL", -1), ("HBSAT", 1000), ("LBSAT", 0),
                            ("IBAIR", "abc")]:
            with self.subTest(name=name), self.assertRaises(ValidationError):
                self.svc.set_limit(CLINICIAN, name, value)
        with self.assertRaises(ValidationError):
            self.svc.set_limit(CLINICIAN, "password", 1)

    def test_both_change_together(self):
        # raising the rate above the old limit works when the limit rises in the same call
        changed = self.svc.set_limits(CLINICIAN, {"IBOIR": 12, "BODL": 15})
        self.assertEqual(set(changed), {"IBOIR", "BODL"})

    def test_patient_and_caretaker_cannot_change_limits(self):
        for role in (Role.PATIENT, Role.CARETAKER):
            with self.subTest(role=role), self.assertRaises(Forbidden):
                self.svc.set_limit(Session("x", role), "BODL", 30)
        self.assertEqual(self.users.patient.BODL, 10.0)

    def test_no_patient(self):
        svc, _, _ = service()
        with self.assertRaises(NoPatient):
            svc.set_limit(CLINICIAN, "BODL", 5)


class ViewLogsTests(unittest.TestCase):
    def setUp(self):
        self.svc, _, self.logs = service(FakeUsers(make_patient()))
        rows = [("2026-11-12", "08:00:00", "BAID"), ("2026-11-13", "07:00:00", "GR"),
                ("2026-11-13", "06:00:00", "BOID"), ("2026-11-13", "06:30:00", "HBSA")]
        for number, (date, time, kind) in enumerate(rows, start=1):
            getattr(self.logs, f"add_{kind}_log")(Log(date, time, number, kind, "", ""))

    def test_all_deliveries_and_readings_sorted(self):
        kinds = [log.logType for log in self.svc.view_logs(CLINICIAN)]
        self.assertEqual(kinds, ["BAID", "BOID", "GR"])   # HBSA excluded, oldest first

    def test_filter_by_date_and_view_is_audited(self):
        kinds = [log.logType for log in self.svc.view_logs(CLINICIAN, "2026-11-13")]
        self.assertEqual(kinds, ["BOID", "GR"])
        self.assertEqual(self.logs.of("PSL")[-1].safetyLimit, "VPD")

    def test_bad_date_and_roles(self):
        with self.assertRaises(ValidationError):
            self.svc.view_logs(CLINICIAN, "13/11/2026")
        with self.assertRaises(Forbidden):
            self.svc.view_logs(Session("p", Role.PATIENT))


if __name__ == "__main__":
    unittest.main()
