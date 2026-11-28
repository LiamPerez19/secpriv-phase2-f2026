"""
In-memory stand-ins for internal.database, shared by the alert and simulation tests.
"""

from types import SimpleNamespace


class FakeUsers:
    def __init__(self, low=70, high=180, patient=True, basal_time="08:00:00"):
        self.patient = (SimpleNamespace(LBSAT=low, HBSAT=high, BODL=10, BADL=10, IBAIR=5, BAIDT=basal_time)
                        if patient else None)
        self.schedule = None  # (units, due as ISO text), like the BasalSchedule table

    def save_basal_schedule(self, units, due):
        self.schedule = (units, due)

    def load_basal_schedule(self):
        return self.schedule

    def advance_basal_schedule(self, due):
        self.schedule = (self.schedule[0], due)

    def get_patient_record(self):
        if self.patient is None:
            raise TypeError("'NoneType' object is not subscriptable")  # what the real helper does
        return self.patient

# fake logs
class FakeLogs:
    def __init__(self):
        self.rows = []

    def _add(self, log):
        self.rows.append(log)

    def next_health_safety_log_number(self):
        return len(self.rows) + 1

    add_GR_log = add_BOID_log = add_BAID_log = add_HBSA_log = add_LBSA_log = _add
    add_BOIR_log = add_BAIR_log = add_PSL_log = add_SIMS_log = add_SIME_log = _add

    def get_logs_by_type(self, category, kind):
        assert category == "safety"
        return [row for row in self.rows if row.logType == kind]

    def get_logs_by_range(self, category, first, last):
        assert category == "safety"
        return [row for row in self.rows if first <= row.logNumber <= last]

# make a stack of fakes
def make_stack(low=70, high=180, patient=True, basal_time="08:00:00"):
    from datetime import timedelta

    from internal.alerts import AlertingEngine
    from dosing import DatabaseStore
    from internal.sim import DemoClock

    users, logs = FakeUsers(low, high, patient, basal_time), FakeLogs()
    clock = DemoClock()
    store = DatabaseStore(reading_max_age=timedelta(minutes=15), users=users, logs=logs)
    return AlertingEngine(store, clock=clock), logs, clock
