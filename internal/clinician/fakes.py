"""In-memory stand-ins for internal.database users_interaction / logs_interaction.

Used by the clinician and extra-feature unit tests so they run without a
database file. They implement the same function names the real modules expose.
"""

from internal.database.classes import Patient


def make_patient(**overrides) -> Patient:
    fields = dict(
        userID=1001, firstName="Ada", middleName="", lastName="Lovelace",
        birthday="1990-01-01", IBAIR=20.0, IBOIR=6.0, BADL=24.0, BODL=10.0,
        LBSAT=70.0, HBSAT=180.0, BAIDT="08:00:00",
        authenticator="scrypt$x", authenticatorIsPwd=False,
        emergencyContactName="", emergencyContactPhone="", emergencyContactRelation="",
    )
    fields.update(overrides)
    return Patient(**fields)


class FakeUsers:
    def __init__(self, patient: Patient | None = None):
        self.patient = patient

    def add_patient(self, patient):
        self.patient = patient

    def patient_exists(self):
        return self.patient is not None

    def get_patient_record(self):
        if self.patient is None:
            raise TypeError("'NoneType' object is not subscriptable")  # mimic real helper
        return self.patient

    def _set(self, field, value):
        setattr(self.patient, field, value)

    def set_patient_IBAIR(self, value): self._set("IBAIR", value)
    def set_patient_IBOIR(self, value): self._set("IBOIR", value)
    def set_patient_BADL(self, value): self._set("BADL", value)
    def set_patient_BODL(self, value): self._set("BODL", value)
    def set_patient_LBSAT(self, value): self._set("LBSAT", value)
    def set_patient_HBSAT(self, value): self._set("HBSAT", value)

    def set_patient_safety_limits(self, BODL, BADL, LBSAT, HBSAT):
        self._set("BODL", BODL)
        self._set("BADL", BADL)
        self._set("LBSAT", LBSAT)
        self._set("HBSAT", HBSAT)

    def set_patient_emergency_contact(self, name, phone, relation):
        self.patient.emergencyContactName = name
        self.patient.emergencyContactPhone = phone
        self.patient.emergencyContactRelation = relation


class FakeLogs:
    """Stores (table, log) tuples; numbers are assigned by the caller."""

    SAFETY = {"BOID", "BAID", "GR", "PSL", "HBSA", "LBSA", "ECN", "BSUS", "BRES"}

    def __init__(self):
        self.rows = []

    def _add(self, kind):
        def add(log):
            log.logType = kind
            table = "safety" if kind in self.SAFETY else "authentication"
            self.rows.append((table, log))
        return add

    def __getattr__(self, name):
        if name.startswith("add_") and name.endswith("_log"):
            return self._add(name[4:-4])
        raise AttributeError(name)

    def of(self, kind):
        return [log for _, log in self.rows if log.logType == kind]

    def get_logs_by_type(self, category, kind):
        return [log for table, log in self.rows if table == category and log.logType == kind]

    def get_logs_by_date(self, category, date):
        return [log for table, log in self.rows if table == category and log.date == date]

    def next_authentication_log_number(self):
        return sum(1 for table, _ in self.rows if table == "authentication") + 1

    def next_safety_log_number(self):
        return sum(1 for table, _ in self.rows if table == "safety") + 1

    next_health_safety_log_number = next_safety_log_number  # the name DatabaseStore uses
