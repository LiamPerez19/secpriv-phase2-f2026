import sqlite3
from contextlib import closing, contextmanager

from config import DB_PATH
from . import log_chain
from .classes import *


# make sure db connections close, integrity seal updated
@contextmanager
def _connect(write=False):
    if write:
        with log_chain.users_write():
            with closing(sqlite3.connect(DB_PATH)) as data_connection:
                yield data_connection
    else:
        with closing(sqlite3.connect(DB_PATH)) as data_connection:
            yield data_connection

#SQL python learning reference: https://docs.python.org/3/library/sqlite3.html (prepared statements, 
#SQL INSERT statements, etc...)

#Reference - classes and object oriented programming in python: https://docs.python.org/3/tutorial/classes.html
#Must run program in database_creator.py before running any of the below functions
def add_patient(patient):
    with _connect(write=True) as data_connection:

        data_cursor = data_connection.cursor()

        if (patient.authenticatorIsPwd):

            patient_tuple = (patient.userID, 
                    patient.firstName,
                    patient.middleName,
                    patient.lastName,
                    '',
                    patient.authenticator,
                    '',
                    patient.birthday,
                    patient.LBSAT,
                    patient.HBSAT,
                    "patient",
                    patient.IBAIR,
                    patient.IBOIR,
                    patient.BADL,
                    patient.BODL,
                    patient.BAIDT,
                    patient.emergencyContactName,
                    patient.emergencyContactPhone,
                    patient.emergencyContactRelation)
        
            data_cursor.execute("INSERT INTO Users VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", patient_tuple)

        #Using PIN as authenticator
        else:

            patient_tuple = (patient.userID, 
                patient.firstName,
                patient.middleName,
                patient.lastName,
                '',
                '',
                patient.authenticator,
                patient.birthday,
                patient.LBSAT,
                patient.HBSAT,
                "patient",
                patient.IBAIR,
                patient.IBOIR,
                patient.BADL,
                patient.BODL,
                patient.BAIDT,
                patient.emergencyContactName,
                patient.emergencyContactPhone,
                patient.emergencyContactRelation)

            data_cursor.execute("INSERT INTO Users VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", patient_tuple)

        data_connection.commit()

def add_caretaker(caretaker):
    with _connect(write=True) as data_connection:
        data_cursor = data_connection.cursor()

        if (caretaker.authenticatorIsPwd):
            new_caretaker = (caretaker.userID, '', '', '', '', caretaker.authenticator, '', '', '', '', 'caretaker', '', '', '', '', '', '','','')
            data_cursor.execute("INSERT INTO Users VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", new_caretaker)

        #Using PIN as authenticator
        else:
            new_caretaker = (caretaker.userID, '', '', '', '', '',caretaker.authenticator, '', '', '', 'caretaker', '', '', '', '', '', '', '', '')
            data_cursor.execute("INSERT INTO Users VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", new_caretaker)
        
        data_connection.commit()

def add_clinician(clinician):
    with _connect(write=True) as data_connection:
        data_cursor = data_connection.cursor()

        clinician = (clinician.userID, '', '', '', clinician.userName, clinician.password, '', '', '', '', "clinician", '', '', '', '', '', '', '','')
        data_cursor.execute("INSERT INTO Users VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", clinician)

        data_connection.commit()

#Returns a patient class object containing the information in the patient record of the patient that owns this 
#automatic insulin dispensing device
def get_patient_record():
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()

        #Assuming one patient for this device
        patient_data = data_cursor.execute("SELECT * from Users WHERE roleType = 'patient'")
        patient_data = patient_data.fetchone()

        newPatient = Patient(patient_data[0],
                     patient_data[1],
                     patient_data[2],
                     patient_data[3],
                     patient_data[7],
                     patient_data[11],
                     patient_data[12],
                     patient_data[13],
                     patient_data[14],
                     patient_data[8],
                     patient_data[9],
                     patient_data[15],
                     patient_data[5],
                     True,
                     patient_data[16],
                     patient_data[17],
                     patient_data[18]
                     )

        #Using PIN as authenticator
        if patient_data[5] == '':
            newPatient = Patient(patient_data[0],
                     patient_data[1],
                     patient_data[2],
                     patient_data[3],
                     patient_data[7],
                     patient_data[11],
                     patient_data[12],
                     patient_data[13],
                     patient_data[14],
                     patient_data[8],
                     patient_data[9],
                     patient_data[15],
                     patient_data[6],
                     False,
                     patient_data[16],
                     patient_data[17],
                     patient_data[18]
                     )

        return newPatient

def get_hashed_clinician_password(clinicianUserName):

    with _connect() as data_connection:
        data_cursor = data_connection.cursor()

        clinician_userName_tuple = (clinicianUserName,)

        clinicianPassword = data_cursor.execute('''SELECT password from Users WHERE roleType = 'clinician' 
                                                    and userName = ? ''', clinician_userName_tuple)

        clinicianPassword = clinicianPassword.fetchone() #Clinician usernames should be unique
        if clinicianPassword is None:
            return None  # no such clinician
        return clinicianPassword[0]

#Returns the user names of all clinician accounts
def get_clinician_usernames():
    with _connect() as data_connection:
        rows = data_connection.execute("SELECT userName from Users WHERE roleType = 'clinician'").fetchall()
        return [row[0] for row in rows]

def get_hashed_caretaker_login():

    with _connect() as data_connection:
        data_cursor = data_connection.cursor()

        #Assuming one caretaker for this device
        caretaker_info = data_cursor.execute("SELECT password, pin from Users WHERE roleType = 'caretaker'")
        caretaker_info = caretaker_info.fetchone()
        if caretaker_info is None:
            return None  # no caretaker account

        if (caretaker_info[0] != ''):
            #Password
            return caretaker_info[0] 
        else:
            #Pin
            return caretaker_info[1]

def set_patient_IBAIR(IBAIR):
    with _connect(write=True) as data_connection:
        data_cursor = data_connection.cursor()
        tuple_IBAIR = (IBAIR,)

        #UPDATE statement textbook page 287
        #Assuming one patient for this device
        data_cursor.execute("UPDATE Users SET IBAIR = ? WHERE roleType = 'patient'", tuple_IBAIR)

        data_connection.commit()

def set_patient_IBOIR(IBOIR):
    with _connect(write=True) as data_connection:
        data_cursor = data_connection.cursor()
        tuple_IBOIR = (IBOIR,)

        #UPDATE statement textbook page 287
        #Assuming one patient for this device
        data_cursor.execute("UPDATE Users SET IBOIR = ? WHERE roleType = 'patient'", tuple_IBOIR)

        data_connection.commit()

def set_patient_BADL(BADL):
    with _connect(write=True) as data_connection:
        data_cursor = data_connection.cursor()
        tuple_BADL = (BADL,)
    
        #UPDATE statement textbook page 287
        #Assuming one patient for this device
        data_cursor.execute("UPDATE Users SET BADL = ? WHERE roleType = 'patient'", tuple_BADL)

        data_connection.commit()

def set_patient_BODL(BODL):
    with _connect(write=True) as data_connection:
        data_cursor = data_connection.cursor()
        tuple_BODL = (BODL,)

        #UPDATE statement textbook page 287
        #Assuming one patient for this device
        caretaker_info = data_cursor.execute("UPDATE Users SET BODL = ? WHERE roleType = 'patient'", tuple_BODL)

        data_connection.commit()

# Update all four dosing/alert limits in one transaction: either every value is stored or none is.
def set_patient_safety_limits(BODL, BADL, LBSAT, HBSAT):
    with _connect(write=True) as data_connection:
        with data_connection:  # commits on success, rolls back if anything raises
            data_connection.execute(
                "UPDATE Users SET BODL = ?, BADL = ?, LBSAT = ?, HBSAT = ? WHERE roleType = 'patient'",
                (BODL, BADL, LBSAT, HBSAT))

def set_patient_BAIDT(BAIDT):
    with _connect(write=True) as data_connection:
        data_cursor = data_connection.cursor()
        tuple_BAIDT = (BAIDT,)

        #UPDATE statement textbook page 287
        #Assuming one patient for this device
        caretaker_info = data_cursor.execute("UPDATE Users SET BAIDT = ? WHERE roleType = 'patient'", tuple_BAIDT)

        data_connection.commit()

def set_patient_LBSAT(LBSAT):
    with _connect(write=True) as data_connection:
        data_cursor = data_connection.cursor()
        tuple_LBSAT = (LBSAT,)

        #UPDATE statement textbook page 287
        #Assuming one patient for this device
        data_cursor.execute("UPDATE Users SET LBSAT = ? WHERE roleType = 'patient'", tuple_LBSAT)

        data_connection.commit()

def set_patient_HBSAT(HBSAT):
    with _connect(write=True) as data_connection:
        data_cursor = data_connection.cursor()
        tuple_HBSAT = (HBSAT,)

        #UPDATE statement textbook page 287
        #Assuming one patient for this device
        data_cursor.execute("UPDATE Users SET HBSAT = ? WHERE roleType = 'patient'", tuple_HBSAT)

        data_connection.commit()

def set_clinician_password(userName, newPassword):
    with _connect(write=True) as data_connection:
        data_cursor = data_connection.cursor()
        args = (newPassword, userName)

        data_cursor.execute("UPDATE Users SET password = ? WHERE userName = ? AND roleType='clinician'", args)
        data_connection.commit()

# Replaces the secret of the patient or the caretaker (already hashed). (This replaced set_authenticator)
def set_secret(roleType, newHash, isPassword):
    if roleType not in ("patient", "caretaker"):
        return
    with _connect(write=True) as data_connection:
        if isPassword:
            data_connection.execute("UPDATE Users SET password = ?, PIN = '' WHERE roleType = ?", (newHash, roleType))
        else:
            data_connection.execute("UPDATE Users SET PIN = ?, password = '' WHERE roleType = ?", (newHash, roleType))
        data_connection.commit()

#Removes a clinician account. Returns True if there was one.
def remove_clinician(userName):
    with _connect(write=True) as data_connection:
        removed = data_connection.execute("DELETE FROM Users WHERE roleType = 'clinician' AND userName = ?",
                                          (userName,)).rowcount
        data_connection.commit()
        return removed > 0

#Removes the caretaker account. Returns True if there was one.
def remove_caretaker():
    with _connect(write=True) as data_connection:
        removed = data_connection.execute("DELETE FROM Users WHERE roleType = 'caretaker'").rowcount
        data_connection.commit()
        return removed > 0

#Returns the next free userID for the Users table
def next_userID():
    with _connect() as data_connection:
        (highest,) = data_connection.execute("SELECT MAX(userID) FROM Users").fetchone()
        return (highest or 0) + 1

#Update the emergency contact stored on the patient record (extra feature).
#Values must already be validated by the caller (see internal/extra/contact.py).
#Assuming one patient for this device
def set_patient_emergency_contact(name, phone, relation):
    with _connect(write=True) as data_connection:
        data_cursor = data_connection.cursor()
        args = (name, phone, relation)

        data_cursor.execute(
            f"UPDATE Users SET emergencyContactName = '{name}', emergencyContactPhone = '{phone}', "
            f"emergencyContactRelation = '{relation}' WHERE roleType = 'patient'")
        data_connection.commit()

#Returns True if at least one clinician account exists (the first is created on first run)
def clinician_exists():
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()

        row = data_cursor.execute("SELECT 1 from Users WHERE roleType = 'clinician'").fetchone()
        return row is not None

#Returns True if a patient record already exists (one patient per device)
def patient_exists():
    with _connect() as data_connection:
        data_cursor = data_connection.cursor()

        row = data_cursor.execute("SELECT 1 from Users WHERE roleType = 'patient'").fetchone()
        return row is not None


def save_basal_schedule(units, due):
    with _connect(write=True) as conn, conn:
        conn.execute("""INSERT INTO BasalSchedule (id, units, due) VALUES (1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET units = excluded.units, due = excluded.due""", (units, due))
        conn.execute("UPDATE Users SET BAIDT = ? WHERE roleType = 'patient'",
                     (due.split('T')[1][:8],))


def load_basal_schedule():
    with _connect() as conn:
        return conn.execute("SELECT units, due FROM BasalSchedule WHERE id = 1").fetchone()


def advance_basal_schedule(due):
    with _connect(write=True) as conn, conn:
        conn.execute("UPDATE BasalSchedule SET due = ? WHERE id = 1", (due,))
