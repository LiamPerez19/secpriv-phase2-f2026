import inspect
import sqlite3
from contextlib import closing

from config import DB_PATH
from .classes import *


# close open connections
def _connect():
    return closing(sqlite3.connect(DB_PATH))


def _fetchall(sql, args):
    with _connect() as data_connection:
        return data_connection.execute(sql, args).fetchall()

#Helper functons for interacting with authentication and health and 
#safety log database tables

#BOID: Bolus insulin dose administration event
def add_BOID_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        BOIDLog = (log.date, log.time, log.logNumber, "BOID", log.insulinAmount, '', '', '', '', log.initiatingClinicianUserName, log.initiatingUserRole)

        data_cursor.execute("INSERT INTO HealthSafetyLog VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", BOIDLog)
        data_connection.commit()

#BAID: Basal insulin dose administration event
def add_BAID_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        BAIDLog = (log.date, log.time, log.logNumber, "BAID", log.insulinAmount, '', '', '', '', log.initiatingClinicianUserName, log.initiatingUserRole)

        data_cursor.execute("INSERT INTO HealthSafetyLog VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", BAIDLog)
        data_connection.commit()

#GR: Glucose reading event
def add_GR_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        GRLog = (log.date, log.time, log.logNumber, "GR", '', log.glucoseReading, '', '', '', '', '')

        data_cursor.execute("INSERT INTO HealthSafetyLog VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", GRLog)
        data_connection.commit()

#PSL: Patient safety limits change event
def add_PSL_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()

        if (log.safetyLimit == "LBSAT" or log.safetyLimit == "HBSAT"):
            #Changing alert threshold
            PSLLog = (log.date, log.time, log.logNumber, "PSL", '', '', log.safetyLimit, log.newLimitVal, '', log.initiatingClinicianUserName, log.initiatingUserRole)

        else:
            #Changing insulin dosage amount
            PSLLog = (log.date, log.time, log.logNumber, "PSL", '', '', log.safetyLimit, log.newLimitVal, '', log.initiatingClinicianUserName, log.initiatingUserRole)


        data_cursor.execute("INSERT INTO HealthSafetyLog VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", PSLLog)
        data_connection.commit()

#HBSA: High blood sugar alarm event
def add_HBSA_log(log): 
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        HBSALog = (log.date, log.time, log.logNumber, "HBSA", '', log.glucoseReading, '', '', '', '', '')

        data_cursor.execute("INSERT INTO HealthSafetyLog VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", HBSALog)
        data_connection.commit()

#LBSA: Low blood sugar alarm event
def add_LBSA_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        LBSALog = (log.date, log.time, log.logNumber, "LBSA", '', log.glucoseReading, '', '', '', '', '')

        data_cursor.execute("INSERT INTO HealthSafetyLog VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", LBSALog)
        data_connection.commit()

#SLO: System logout event
def add_SLO_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        SLOLog = (log.date, log.time, log.logNumber, "SLO", log.initiatingClinicianUserName, log.initiatingUserRole)

        data_cursor.execute("INSERT INTO AuthenticationLog VALUES (?, ?, ?, ?, ?, ?)", SLOLog)
        data_connection.commit()

#SLI: System login event
def add_SLI_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        SLILog = (log.date, log.time, log.logNumber, "SLI", log.initiatingClinicianUserName, log.initiatingUserRole)

        data_cursor.execute("INSERT INTO AuthenticationLog VALUES (?, ?, ?, ?, ?, ?)", SLILog)
        data_connection.commit()

#PWC: User pin / password change event
def add_PWC_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        PWCLog = (log.date, log.time, log.logNumber, "PWC", log.initiatingClinicianUserName, log.initiatingUserRole)

        data_cursor.execute("INSERT INTO AuthenticationLog VALUES (?, ?, ?, ?, ?, ?)", PWCLog)
        data_connection.commit()

#UNC: Username change event (for clinicians only. only clinicians have usernames)
def add_UNC_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        UNCLog = (log.date, log.time, log.logNumber, "UNC", log.initiatingClinicianUserName, "clinician")

        data_cursor.execute("INSERT INTO AuthenticationLog VALUES (?, ?, ?, ?, ?, ?)", UNCLog)
        data_connection.commit()

#PRC: Patient record creation event (for clinicians only)
def add_PRC_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        PRCLog = (log.date, log.time, log.logNumber, "PRC", log.initiatingClinicianUserName, "clinician")

        data_cursor.execute("INSERT INTO AuthenticationLog VALUES (?, ?, ?, ?, ?, ?)", PRCLog)
        data_connection.commit()

#RSP: A clinician reset the patient's PIN or password (userName is the clinician)
def add_RSP_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        RSPLog = (log.date, log.time, log.logNumber, "RSP", log.initiatingClinicianUserName, "clinician")

        data_cursor.execute("INSERT INTO AuthenticationLog VALUES (?, ?, ?, ?, ?, ?)", RSPLog)
        data_connection.commit()

#RSC: A clinician reset the caretaker's PIN or password (userName is the clinician)
def add_RSC_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        RSCLog = (log.date, log.time, log.logNumber, "RSC", log.initiatingClinicianUserName, "clinician")

        data_cursor.execute("INSERT INTO AuthenticationLog VALUES (?, ?, ?, ?, ?, ?)", RSCLog)
        data_connection.commit()

#UNL: A clinician cleared a lockout (userName is "unlocker>role:name"; name is only used for clinicians)
# ex) userName = "dr_smith>patient:"
def add_UNL_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        UNLLog = (log.date, log.time, log.logNumber, "UNL", log.initiatingClinicianUserName, "clinician")

        data_cursor.execute("INSERT INTO AuthenticationLog VALUES (?, ?, ?, ?, ?, ?)", UNLLog)
        data_connection.commit()

#CRR: A clinician account was removed (userName is "remover>removed")
def add_CRR_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        CRRLog = (log.date, log.time, log.logNumber, "CRR", log.initiatingClinicianUserName, "clinician")

        data_cursor.execute("INSERT INTO AuthenticationLog VALUES (?, ?, ?, ?, ?, ?)", CRRLog)
        data_connection.commit()

#KRR: The caretaker account was removed by a clinician (userName is the clinician)
def add_KRR_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        KRRLog = (log.date, log.time, log.logNumber, "KRR", log.initiatingClinicianUserName, "clinician")

        data_cursor.execute("INSERT INTO AuthenticationLog VALUES (?, ?, ?, ?, ?, ?)", KRRLog)
        data_connection.commit()

#CTC: Caretaker account creation event (the clinician who created it)
def add_CTC_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        CTCLog = (log.date, log.time, log.logNumber, "CTC", log.initiatingClinicianUserName, "clinician")

        data_cursor.execute("INSERT INTO AuthenticationLog VALUES (?, ?, ?, ?, ?, ?)", CTCLog)
        data_connection.commit()

#VAL: A clinician viewed the audit log
def add_VAL_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        VALLog = (log.date, log.time, log.logNumber, "VAL", log.initiatingClinicianUserName, "clinician")

        data_cursor.execute("INSERT INTO AuthenticationLog VALUES (?, ?, ?, ?, ?, ?)", VALLog)
        data_connection.commit()

#LFL: Failed login attempt. Clinician userName is the attempted one. Patient/caregiver userName is empty.
def add_LFL_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        LFLLog = (log.date, log.time, log.logNumber, "LFL", log.initiatingClinicianUserName, log.initiatingUserRole)

        data_cursor.execute("INSERT INTO AuthenticationLog VALUES (?, ?, ?, ?, ?, ?)", LFLLog)
        data_connection.commit()

#LLO: Login attempt refused because the account is locked out after too many failures
def add_LLO_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        LLOLog = (log.date, log.time, log.logNumber, "LLO", log.initiatingClinicianUserName, log.initiatingUserRole)

        data_cursor.execute("INSERT INTO AuthenticationLog VALUES (?, ?, ?, ?, ?, ?)", LLOLog)
        data_connection.commit()

#CRC: Clinician account creation event. The user name is the clinician who approved the new account.
# if first clinician account created, userName is empty.
def add_CRC_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        CRCLog = (log.date, log.time, log.logNumber, "CRC", log.initiatingClinicianUserName, "clinician")

        data_cursor.execute("INSERT INTO AuthenticationLog VALUES (?, ?, ?, ?, ?, ?)", CRCLog)
        data_connection.commit()

def get_logs_by_type(logCategory, type):
    log_objs = []
    type_tuple = (type,)

    if (logCategory == "safety"):
        logs = _fetchall("SELECT * from HealthSafetyLog WHERE eventType = ?", type_tuple)
        translation_func = get_health_safety_log

    elif (logCategory == "authentication"):
        logs = _fetchall("SELECT * from AuthenticationLog WHERE eventType = ?", type_tuple)
        translation_func = get_authentication_log

    for log_item in logs:
        log_obj = translation_func(log_item)
        log_objs.append(log_obj)

    return log_objs 

def get_logs_by_range(logCategory, start, end):
    log_objs = []
    tuple = (start,end)

    if (logCategory == "safety"):
        logs = _fetchall("SELECT * from HealthSafetyLog WHERE logNumber >= ? AND logNumber <= ?", tuple)
        translation_func = get_health_safety_log

    elif (logCategory == "authentication"):
        logs = _fetchall("SELECT * from AuthenticationLog WHERE logNumber >= ? AND logNumber <= ?", tuple)
        translation_func = get_authentication_log

    for log_item in logs:
        log_obj = translation_func(log_item)
        log_objs.append(log_obj)

    return log_objs

#Date in the format: "YYYY-MM-DD"
def get_logs_by_date(logCategory, date):

    log_objs = []
    logs = []
    date_tuple = (date,)

    if (logCategory == "safety"):
        logs = _fetchall("SELECT * from HealthSafetyLog WHERE date = ?", date_tuple)
        translation_func = get_health_safety_log

    elif (logCategory == "authentication"):
        logs = _fetchall("SELECT * from AuthenticationLog WHERE date = ?", date_tuple)
        translation_func = get_authentication_log

    for log_item in logs:
        log_obj = translation_func(log_item)
        log_objs.append(log_obj)

    return log_objs

def get_logs_by_user_type(logCategory, userType):

    logs = []
    log_objs = []
    user_type_tuple = (userType,)

    if (logCategory == "safety"):
        logs = _fetchall("SELECT * from HealthSafetyLog WHERE initiatingUserType = ?", user_type_tuple)
        translation_func = get_health_safety_log

    elif (logCategory == "authentication"):
        logs = _fetchall("SELECT * from AuthenticationLog WHERE initiatingUserType = ?", user_type_tuple)
        translation_func = get_authentication_log

    for log_item in logs:
        log_obj = translation_func(log_item)
        log_objs.append(log_obj)

    return log_objs

def get_logs_by_clinician(logCategory, userName):

    logs = []
    log_objs = []
    userName_tuple = (userName,)

    if (logCategory == "safety"):
        logs = _fetchall("SELECT * from HealthSafetyLog WHERE initiatingUserType = 'clinician' AND userName = ?", userName_tuple)
        translation_func = get_health_safety_log

    elif (logCategory == "authentication"):
        logs = _fetchall("SELECT * from AuthenticationLog WHERE initiatingUserType = 'clinician' AND userName = ?", userName_tuple)
        translation_func = get_authentication_log

    for log_item in logs:
        log_obj = translation_func(log_item)
        log_objs.append(log_obj)

    return log_objs

def get_authentication_log(logTuple):
    log = Log(logTuple[0],
            logTuple[1],
            logTuple[2],
            logTuple[3],
            logTuple[4],
            logTuple[5])

    return log

def get_health_safety_log(logTuple):

    log = Log(logTuple[0],
            logTuple[1],
            logTuple[2],
            logTuple[3],
            logTuple[9],
            logTuple[10],
            logTuple[4],
            logTuple[5],
            logTuple[6],
            logTuple[7]
            )

    #Check if we are setting a new alert threshold or 
    #updating a prescribed insulin amount
    if (logTuple[7] == ''):
        #We must update insulin dosage amount instead, not alert threshold
        log.newLimitVal = logTuple[8]
            
    return log

#Returns the next free log number for the HealthSafetyLog table
def next_health_safety_log_number():
    with _connect() as data_connection:
        (highest,) = data_connection.execute("SELECT MAX(logNumber) FROM HealthSafetyLog").fetchone()
        return (highest or 0) + 1

# Extra feature events (emergency contact notification)
# These reuse the HealthSafetyLog table

# DATABASE COLUMN CHANGES
# For Refused dose requests:
# amountInsulinDelivered holds the amount that was ASKED for (nothing was delivered)
# glucoseReading the latest reading at the time (empty if there was none)
# safetyLimitChanged a short reason code (LIMIT, NOGLU, STALE, RANGE, 4HOUR, SUSP, OVRLP, ...)

#BOIR: Bolus insulin dose request refused
def add_BOIR_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        glucose = '' if log.glucoseReading is None else log.glucoseReading
        BOIRLog = (log.date, log.time, log.logNumber, "BOIR", log.insulinAmount, glucose, log.safetyLimit, '', '', log.initiatingClinicianUserName, log.initiatingUserRole)

        data_cursor.execute("INSERT INTO HealthSafetyLog VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", BOIRLog)
        data_connection.commit()

#BAIR: Basal insulin dose (or basal schedule) request refused
def add_BAIR_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        glucose = '' if log.glucoseReading is None else log.glucoseReading
        BAIRLog = (log.date, log.time, log.logNumber, "BAIR", log.insulinAmount, glucose, log.safetyLimit, '', '', log.initiatingClinicianUserName, log.initiatingUserRole)

        data_cursor.execute("INSERT INTO HealthSafetyLog VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", BAIRLog)
        data_connection.commit()

# DATABASE COLUMN CHANGES
# Simulated CGM feed started or stopped by a person Requests:
# safetyLimitChanged holds the mode ("paced" or "inst") for a start, or "stop"
#column holds the name of the data profile that was fed.

#SIMS: Simulation started
def add_SIMS_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        SIMSLog = (log.date, log.time, log.logNumber, "SIMS", '', '', log.safetyLimit, log.newLimitVal, '', log.initiatingClinicianUserName, log.initiatingUserRole)

        data_cursor.execute("INSERT INTO HealthSafetyLog VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", SIMSLog)
        data_connection.commit()

#SIME: Simulation stopped
def add_SIME_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        SIMELog = (log.date, log.time, log.logNumber, "SIME", '', '', log.safetyLimit, log.newLimitVal, '', log.initiatingClinicianUserName, log.initiatingUserRole)

        data_cursor.execute("INSERT INTO HealthSafetyLog VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", SIMELog)
        data_connection.commit()

#ECN: Emergency contact notified (high or low glucose event)
def add_ECN_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        ECNLog = (log.date, log.time, log.logNumber, "ECN", '', log.glucoseReading, '', '', '', '', "system")

        data_cursor.execute("INSERT INTO HealthSafetyLog VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", ECNLog)
        data_connection.commit()

#BSUS: Basal insulin delivery suspended because of low glucose
def add_BSUS_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        BSUSLog = (log.date, log.time, log.logNumber, "BSUS", '', log.glucoseReading, '', '', '', '', "system")

        data_cursor.execute("INSERT INTO HealthSafetyLog VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", BSUSLog)
        data_connection.commit()

#BRES: Basal insulin delivery resumed after glucose recovered
def add_BRES_log(log):
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()
        BRESLog = (log.date, log.time, log.logNumber, "BRES", '', log.glucoseReading, '', '', '', '', "system")

        data_cursor.execute("INSERT INTO HealthSafetyLog VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", BRESLog)
        data_connection.commit()

#Returns the next free log number for the AuthenticationLog table
def next_authentication_log_number():
    with _connect() as data_connection:
        (highest,) = data_connection.execute("SELECT MAX(logNumber) FROM AuthenticationLog").fetchone()
        return (highest or 0) + 1


#determine which func are AuthenticationLog and which are HealthSafetyLog
AUTH_LOG_WRITERS = frozenset(
    function for name, function in list(globals().items())
    if name.startswith("add_") and name.endswith("_log")
    and "INSERT INTO AuthenticationLog" in inspect.getsource(function))
