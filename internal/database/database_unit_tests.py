from .classes import *
from .users_interaction import *
from .logs_interaction import *

#Python assert function: https://www.geeksforgeeks.org/python/python-assert-keyword/
def test_add_patient():
    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()

    #Test patient with a password
    new_patient1 = Patient(1, "Bob", "Jones", "Steve", "1999-09-27", 10, 10, 10, 10, 70, 180, "12:00:00", "hashed_pwd", True, "Sally", "000-000-0000", "friend")
    add_patient(new_patient1)

    #Test patient with a PIN
    new_patient2 = Patient(2, "Alice", "Macoy", "Hewlett", "2000-09-27", 10, 10, 10, 10, 70, 180, "13:00:00", "hashed_pin", False, "Jack", "000-000-0000", "friend")
    add_patient(new_patient2)

    result = data_cursor.execute("SELECT firstName, password, pin FROM Users")

    #Fetch statements: https://docs.python.org/3/library/sqlite3.html#sqlite3.Cursor.fetchone
    list = result.fetchall()

    assert list[0] == ("Bob", "hashed_pwd", '')
    assert list[1] == ("Alice", '', 'hashed_pin') 

    #Delete one patient for future tests (only one patient assumed, as per project guidelines)
    #Reference - delete statements: https://www.w3schools.com/sql/sql_delete.asp
    data_cursor.execute("DELETE FROM Users WHERE userID = 2")
    data_connection.commit()

def test_next_userID():
    next_ID = next_userID()
    assert next_ID == 2

def test_add_caretaker():
    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()

    #Test caretaker with a password
    caretaker1 = Caretaker(3, "hashed_pwd", True)
    add_caretaker(caretaker1)

    #Test caretaker with a PIN
    caretaker2 = Caretaker(4, "hashed_pin", False)
    add_caretaker(caretaker2)

    result = data_cursor.execute("SELECT userID, password, pin from Users WHERE roleType = 'caretaker'")
    result = result.fetchall()
  
    assert result[0] == (3, "hashed_pwd", "")
    assert result[1] == (4, "", "hashed_pin")

    #Delete one caretaker for future tests (only one caretaker assumed, as per project guidelines)
    #Reference - delete statements: https://www.w3schools.com/sql/sql_delete.asp
    data_cursor.execute("DELETE FROM Users WHERE userID = 4")
    data_connection.commit()

def test_add_clinician():
    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()

    clinician1 = Clinician(5, "Doctor 1", "hashed_pwd1")
    add_clinician(clinician1)

    clinician2 = Clinician(6, "Doctor 2", "hashed_pwd2")
    add_clinician(clinician2)

    result = data_cursor.execute("SELECT userID, userName, password, PIN from Users WHERE roleType = 'clinician'")
    result = result.fetchall()
    
    assert result[0] == (5, "Doctor 1", "hashed_pwd1", "")
    assert result[1] == (6, "Doctor 2", "hashed_pwd2", "")

def test_get_patient_record():

    patient = get_patient_record()

    assert patient.userID == 1
    assert patient.firstName == "Bob"
    assert patient.middleName == "Jones"
    assert patient.lastName == "Steve"
    assert patient.birthday == "1999-09-27"
    assert patient.IBAIR == 10
    assert patient.IBOIR == 10
    assert patient.BADL == 10
    assert patient.BODL == 10
    assert patient.LBSAT == 70
    assert patient.HBSAT == 180
    assert patient.BAIDT == "12:00:00"
    assert patient.authenticator == "hashed_pwd"
    assert patient.authenticatorIsPwd == True
    assert patient.emergencyContactName == "Sally"
    assert patient.emergencyContactPhone == "000-000-0000"
    assert patient.emergencyContactRelation == "friend"

    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()
    data_cursor.execute("DELETE FROM Users WHERE userID = 1")
    data_connection.commit()

    #Test patient with a PIN
    new_patient2 = Patient(2, "Alice", "Macoy", "Hewlett", "2000-09-27", 10, 10, 10, 10, 70, 180, "13:00:00", "hashed_pin", False, "Jack", "000-000-0000", "friend")
    add_patient(new_patient2)

    patient = get_patient_record()

    assert patient.userID == 2
    assert patient.firstName == "Alice"
    assert patient.middleName == "Macoy"
    assert patient.lastName == "Hewlett"
    assert patient.birthday == "2000-09-27"
    assert patient.IBAIR == 10
    assert patient.IBOIR == 10
    assert patient.BADL == 10
    assert patient.BODL == 10
    assert patient.LBSAT == 70
    assert patient.HBSAT == 180
    assert patient.BAIDT == "13:00:00"
    assert patient.authenticator == "hashed_pin"
    assert patient.authenticatorIsPwd == False
    assert patient.emergencyContactName == "Jack"
    assert patient.emergencyContactPhone == "000-000-0000"
    assert patient.emergencyContactRelation == "friend"

    #Re-add the first patient for future tests
    data_cursor.execute("DELETE FROM Users WHERE userID = 2") 
    data_connection.commit()

    new_patient1 = Patient(1, "Bob", "Jones", "Steve", "1999-09-27", 10, 10, 10, 10, 70, 180, "12:00:00", "hashed_pwd", True, "Sally", "000-000-0000", "friend")
    add_patient(new_patient1)  

def test_get_hashed_clinician_password():
    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()

    password = get_hashed_clinician_password("Doctor 1")
    assert password == "hashed_pwd1"

def test_get_hashed_caretaker_login():

    login = get_hashed_caretaker_login()
    assert login == "hashed_pwd"

    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()
    data_cursor.execute("DELETE FROM Users WHERE userID = 3")
    data_connection.commit()

    #Test caretaker with a PIN
    caretaker2 = Caretaker(4, "hashed_pin", False)
    add_caretaker(caretaker2)

    login = get_hashed_caretaker_login()
    assert login == "hashed_pin"

    #Add caretaker 3 back for future tests
    data_cursor.execute("DELETE FROM Users WHERE userID = 4")
    data_connection.commit()

    caretaker1 = Caretaker(3, "hashed_pwd", True)
    add_caretaker(caretaker1)

def test_set_patient_IBAIR():
    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()
    set_patient_IBAIR(20)

    result = data_cursor.execute("SELECT IBAIR from Users WHERE roleType = 'patient'")
    result = result.fetchone()
    
    assert result == (20,)

def test_set_patient_IBOIR():
    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()
    set_patient_IBOIR(30)

    result = data_cursor.execute("SELECT IBOIR from Users WHERE roleType = 'patient'")
    result = result.fetchone()
    
    assert result == (30,)

def test_set_patient_BADL():
    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()
    set_patient_BADL(40)

    result = data_cursor.execute("SELECT BADL from Users WHERE roleType = 'patient'")
    result = result.fetchone()
    
    assert result == (40,)

def test_set_patient_BODL():
    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()
    set_patient_BODL(50)

    result = data_cursor.execute("SELECT BODL from Users WHERE roleType = 'patient'")
    result = result.fetchone()
    
    assert result == (50,) 

def test_set_patient_LBSAT():
    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()
    set_patient_LBSAT(60)

    result = data_cursor.execute("SELECT LBSAT from Users WHERE roleType = 'patient'")
    result = result.fetchone()
    
    assert result == (60,)  

def test_set_patient_HBSAT():
    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()
    set_patient_HBSAT(70,)

    result = data_cursor.execute("SELECT HBSAT from Users WHERE roleType = 'patient'")
    result = result.fetchone()
    
    assert result == (70,)  

def test_set_patient_BAIDT():
    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()
    set_patient_BAIDT("14:00:00")

    result = data_cursor.execute("SELECT BAIDT from Users WHERE roleType = 'patient'")
    result = result.fetchone()

    assert result == ("14:00:00",)

def test_set_clinician_password():
    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()
    set_clinician_password("Doctor 1", "new_hashed_pwd")

    result = data_cursor.execute("SELECT password from Users WHERE roleType = 'clinician' AND userName = 'Doctor 1'")
    result = result.fetchone()
    
    assert result== ("new_hashed_pwd",)   

def test_set_secret():
    
    set_secret("patient", "new_hashed_patient_pwd", True)
    set_secret("caretaker", "new_hashed_caretaker_pwd", True)

    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()

    result = data_cursor.execute("SELECT userID, password, PIN from Users WHERE roleType = 'patient' OR roleType = 'caretaker'")
    result = result.fetchall()

    assert result[0] == (1, "new_hashed_patient_pwd", "",)
    assert result[1] == (3, "new_hashed_caretaker_pwd", "",)

    data_cursor.execute("DELETE FROM Users WHERE userID = 1")
    data_cursor.execute("DELETE FROM Users WHERE userID = 3")
    data_connection.commit()

    #Test patient with a PIN
    new_patient2 = Patient(2, "Alice", "Macoy", "Hewlett", "2000-09-27", 10, 10, 10, 10, 70, 180, "13:00:00", "hashed_pin", False, "Jack", "000-000-0000", "friend")
    add_patient(new_patient2)

     #Test caretaker with a PIN
    caretaker2 = Caretaker(4, "hashed_pin", False)
    add_caretaker(caretaker2)

    set_secret("patient", "new_hashed_patient_pin", False)
    set_secret("caretaker", "new_hashed_caretaker_pin", False)

    result = data_cursor.execute("SELECT userID, password, PIN from Users WHERE roleType = 'patient' OR roleType = 'caretaker'")
    result = result.fetchall()

    assert result[0] == (2, "", "new_hashed_patient_pin",)
    assert result[1] == (4, "", "new_hashed_caretaker_pin",)

def test_add_BOID_log():

    BOID_log = Log("2026-11-13", "12:00:00", 1, "BOID", "Doctor 1", "clinician", 10)
    add_BOID_log(BOID_log)

    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()
    result = data_cursor.execute("SELECT * from HealthSafetyLog WHERE logNumber = 1")
    result = result.fetchone()

    assert result == ("2026-11-13", "12:00:00", 1, "BOID", 10, '', '', '', '', "Doctor 1", "clinician")

    #Add additional logs to support future testing of other functions (used below)
    BOID_log1 = Log("2026-11-13", "12:00:00", 100, "BOID", '', "patient", 20)
    BOID_log2 = Log("2026-11-13", "12:00:00", 101, "BOID", '', "caretaker", 20)
    add_BOID_log(BOID_log1)
    add_BOID_log(BOID_log2)

def test_next_health_safety_log_number():
    next_num = next_health_safety_log_number()
    assert next_num == 102

def test_add_BAID_log():
    BAID_log = Log("2026-11-14", "13:00:00", 2, "BAID", "Doctor 2", "clinician", 11)
    add_BAID_log(BAID_log)

    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()
    result = data_cursor.execute("SELECT * from HealthSafetyLog WHERE logNumber = 2")
    result = result.fetchone()

    assert result == ("2026-11-14", "13:00:00", 2, "BAID", 11, '', '', '', '', "Doctor 2", "clinician") 

def test_add_GR_log():
    GR_log = Log("2026-11-15", "14:00:00", 3, "GR", '', '', '', "180", '', '')
    add_GR_log(GR_log)

    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()
    result = data_cursor.execute("SELECT * from HealthSafetyLog WHERE logNumber = 3")
    result = result.fetchone()

    assert result == ("2026-11-15", "14:00:00", 3, "GR", '', 180, '', '', '', '','')
     
def test_add_PSL_log():
    #Example log logging the fact that a clinician changed the patient's low blood sugar alert threshold to 60
    PSL_log = Log("2026-11-15", "14:00:00", 102, "PSL", 'Doctor 1', 'clinician', '', '', 'LBSAT', '60')
    add_PSL_log(PSL_log)

    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()
    result = data_cursor.execute("SELECT * from HealthSafetyLog WHERE logNumber = 102")
    result = result.fetchone()

    assert result == ("2026-11-15", "14:00:00", 102, "PSL", '', '', 'LBSAT', 60, '', 'Doctor 1', 'clinician')

def test_add_HBSA_log():
    HBSA_log = Log("2026-11-17", "16:00:00", 5, "HBSA", '', '', '', 180, '', '')
    add_HBSA_log(HBSA_log)

    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()
    result = data_cursor.execute("SELECT * from HealthSafetyLog WHERE logNumber = 5")
    result = result.fetchone()

    assert result == ("2026-11-17", "16:00:00", 5, "HBSA", '', 180, '', '', '', '','') 

def test_add_LBSA_log():
    LBSA_log = Log("2026-11-18", "17:00:00", 6, "LBSA", '', '', '', 180, '', '')
    add_LBSA_log(LBSA_log)

    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()
    result = data_cursor.execute("SELECT * from HealthSafetyLog WHERE logNumber = 6")
    result = result.fetchone()

    assert result == ("2026-11-18", "17:00:00", 6, "LBSA", '', 180, '', '', '', '','')  

def test_add_SLO_log():

    #Clinician logout
    SLO_log = Log("2026-11-21", "18:00:00", 7, "SLO", "Doctor 2", 'clinician', '', '', '', '')
    add_SLO_log(SLO_log)

    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()
    result = data_cursor.execute("SELECT * from AuthenticationLog WHERE logNumber = 7")
    result = result.fetchone()

    assert result == ("2026-11-21", "18:00:00", 7, "SLO", "Doctor 2", 'clinician')

    #Caretaker logout
    SLO_log = Log("2026-11-21", "19:00:00", 11, "SL0", '', 'caretaker', '', '', '', '')
    add_SLO_log(SLO_log)

    result1 = data_cursor.execute("SELECT * from AuthenticationLog WHERE logNumber = 11")
    result1 = result1.fetchone()

    assert result1 == ("2026-11-21", "19:00:00", 11, "SLO", '', 'caretaker')

    #Patient logout
    SLO_log = Log("2026-11-31", "20:00:00", 12, "SL0", '', 'patient', '', '', '', '')
    add_SLO_log(SLO_log)

    result2= data_cursor.execute("SELECT * from AuthenticationLog WHERE logNumber = 12")
    result2 = result2.fetchone()

    assert result2 == ("2026-11-31", "20:00:00", 12, "SLO", '', 'patient')

def test_next_authentication_log_number():

    next_number = next_authentication_log_number()
    assert next_number == 13

def test_add_SLI_log():
   
    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()

    #Patient login
    SLI_log = Log("2026-11-20", "19:00:00", 8, "SLI", '', 'patient', '', '', '', '')
    add_SLI_log(SLI_log)
    result = data_cursor.execute("SELECT * from AuthenticationLog WHERE logNumber = 8")
    result = result.fetchone()
    assert result == ("2026-11-20", "19:00:00", 8, "SLI", '', "patient")

    #Clinician login
    SLI_log1 = Log("2026-11-20", "20:00:00", 9, "SLI", 'Doctor 2', 'clinician', '', '', '', '')
    add_SLI_log(SLI_log1)
    result1 = data_cursor.execute("SELECT * from AuthenticationLog WHERE logNumber = 9")
    result1 = result1.fetchone()
    assert result1 == ("2026-11-20", "20:00:00", 9, "SLI", 'Doctor 2', "clinician")

    #Caretaker login
    SLI_log2 = Log("2026-11-11", "21:00:00", 10, "SLI", '', 'caretaker', '', '', '', '')
    add_SLI_log(SLI_log2)
    result2 = data_cursor.execute("SELECT * from AuthenticationLog WHERE logNumber = 10")
    result2 = result2.fetchone()
    assert result2 == ("2026-11-11", "21:00:00", 10, "SLI", '', "caretaker")

def test_add_PWC_log():
    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()

    PWC_log = Log("2026-11-11", "21:00:00", 33, "PWC", '', 'patient', '', '', '', '')
    add_PWC_log(PWC_log)
    result = data_cursor.execute("SELECT * from AuthenticationLog WHERE logNumber = 33")
    result = result.fetchone()
    
    assert result == ("2026-11-11", "21:00:00", 33, "PWC", '', "patient")

def test_add_UNC_log():
    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()

    UNC_log = Log("2026-11-11", "21:00:00", 32, "UNC", 'Doctor 2', 'clinician', '', '', '', '')
    add_UNC_log(UNC_log)
    result = data_cursor.execute("SELECT * from AuthenticationLog WHERE logNumber = 32")
    result = result.fetchone()

    assert result == ("2026-11-11", "21:00:00", 32, "UNC", 'Doctor 2', "clinician")

def test_add_PRC_log():
    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()

    PRC_log = Log("2026-11-11", "21:00:00", 31, "PRC", 'Doctor 2', 'clinician', '', '', '', '')
    add_PRC_log(PRC_log)
    result = data_cursor.execute("SELECT * from AuthenticationLog WHERE logNumber = 31")
    result = result.fetchone()

    assert result == ("2026-11-11", "21:00:00", 31, "PRC", 'Doctor 2', "clinician")

def test_get_logs_by_type():
    SLI_logs = get_logs_by_type("authentication", "SLI") 
    assert len(SLI_logs) == 3 #Logins for all three user types

    SLO_logs = get_logs_by_type("authentication", "SLO") 
    assert len(SLO_logs) == 3 #Logouts for all three user types

    BOID_logs = get_logs_by_type("safety", "BOID") 
    assert len(BOID_logs) == 3 

    BAID_logs = get_logs_by_type("safety", "BAID")
    assert len(BAID_logs) == 1

    GR_logs = get_logs_by_type("safety", "GR")
    assert len(GR_logs) == 1

    PSL_logs = get_logs_by_type("safety", "PSL")
    assert len(PSL_logs) == 1

    HBSA_logs = get_logs_by_type("safety", "HBSA")
    assert len(HBSA_logs) == 1

    LBSA_logs = get_logs_by_type("safety", "LBSA")
    assert len(LBSA_logs) == 1

    PWC_logs = get_logs_by_type("authentication", "PWC")
    assert len(LBSA_logs) == 1

    UNC_logs = get_logs_by_type("authentication", "UNC")
    assert len(LBSA_logs) == 1

    PRC_logs = get_logs_by_type("authentication", "PRC")
    assert len(PRC_logs) == 1
   
def test_get_logs_by_range():

    safety_logs_in_range = get_logs_by_range("safety", 1, 15)
    #Should be 5 logs: logs with logNumbers 1, 2, 3, 5, 6, 7
    assert len(safety_logs_in_range) == 5

    authentication_logs_in_range = get_logs_by_range("authentication", 1, 15)
    #Should be 6 logs: logs with logNumbers 7, 11, 12, 8, 9, 10
    assert len(authentication_logs_in_range) == 6

def test_get_logs_by_date():

    logs = get_logs_by_date("safety", "2026-11-15") 
    assert logs[0].date == "2026-11-15"
    assert logs[0].logType == "GR"
    assert logs[0].logNumber == 3

    logs = get_logs_by_date("authentication", "2026-11-11") 
    assert logs[0].date == "2026-11-11"
    assert logs[0].logType == "SLI"
    assert logs[0].logNumber == 10

def test_get_logs_by_user_type():
    
    logs1 = get_logs_by_user_type("safety", "patient")
    assert len(logs1) == 1 #BOID

    logs2 = get_logs_by_user_type("safety", "clinician")
    assert len(logs2) == 3 #BOID, BAID, and PSL events

    logs3 = get_logs_by_user_type("safety", "caretaker")
    assert len(logs3) == 1 #BOID

    logs4 = get_logs_by_user_type("authentication", "patient")
    assert len(logs4) == 3 #SLI, SLO, and PWC

    logs5 = get_logs_by_user_type("authentication", "clinician")
    assert len(logs5) == 4 #SLI, SLO, UNC, and PRC

    logs6 = get_logs_by_user_type("authentication", "caretaker")
    assert len(logs6) == 2 #SLI, SLO

def test_get_logs_by_clinitian():   

    safety_logs = get_logs_by_clinician("safety", "Doctor 2") 
    authentication_logs = get_logs_by_clinician("authentication", "Doctor 2") 

    assert len(safety_logs) == 1
    assert safety_logs[0].logType == "BAID"
    assert safety_logs[0].initiatingClinicianUserName == "Doctor 2"
    assert safety_logs[0].initiatingUserRole == "clinician"

    assert len(authentication_logs) == 4 #SLI, SLO, UNC, and PRC events
    assert authentication_logs[1].logType == "SLI"
    assert authentication_logs[1].initiatingClinicianUserName == "Doctor 2"
    assert authentication_logs[1].initiatingUserRole == "clinician"
    assert authentication_logs[0].logType == "SLO"
    assert authentication_logs[0].initiatingClinicianUserName == "Doctor 2"
    assert authentication_logs[0].initiatingUserRole == "clinician"
  
def test_patient_exists():
    patient_added = patient_exists()
    assert patient_added == True

def test_set_patient_emergency_contact():
    new_patient = Patient(200, "Ashley", "Jones", "Steve", "1999-09-27", 10, 10, 10, 10, 70, 180, "12:00:00", "hashed_pwd", True, "", "", "")
    add_patient(new_patient)
    set_patient_emergency_contact("Mara", "000-000-0000", "friend")

    data_connection = sqlite3.connect("Automated_Insulin_Delivery.db")
    data_cursor = data_connection.cursor()
    result = data_cursor.execute("SELECT * FROM Users WHERE userID = 200")
    result = result.fetchone()
    assert result[16] == "Mara"
    assert result[17] == "000-000-0000"
    assert result[18] == "friend"

def test_add_ECN_log():
    ECN_log = Log("2026-11-20", "20:00:00", 300, "ECN", '', '', '', 180, '', '')
    add_ECN_log(ECN_log)
    logs = get_logs_by_type("safety", "ECN")
    assert len(logs) == 1
    assert logs[0].date == "2026-11-20"
    assert logs[0].time == "20:00:00"
    assert logs[0].logNumber == 300
    assert logs[0].logType == "ECN"

def test_add_BSUS_log():
    BSUS_log = Log("2026-11-20", "20:00:00", 301, "BSUS", '', '', '', 200, '', '')
    add_BSUS_log(BSUS_log)
    logs = get_logs_by_type("safety", "BSUS")
    assert len(logs) == 1
    assert logs[0].date == "2026-11-20"
    assert logs[0].time == "20:00:00"
    assert logs[0].logNumber == 301
    assert logs[0].logType == "BSUS"

def test_add_BRES_log():
    BRES_log = Log("2026-11-20", "20:00:00", 302, "BRES", '', '', '', 220, '', '')
    add_BRES_log(BRES_log)
    logs = get_logs_by_type("safety", "BRES")
    assert len(logs) == 1
    assert logs[0].date == "2026-11-20"
    assert logs[0].time == "20:00:00"
    assert logs[0].logNumber == 302
    assert logs[0].logType == "BRES"

def run_user_table_tests():
    test_add_patient()
    test_next_userID()
    test_add_caretaker()
    test_add_clinician()
    test_get_patient_record()
    test_get_hashed_clinician_password()
    test_get_hashed_caretaker_login()
    test_set_patient_IBAIR()
    test_set_patient_IBOIR()
    test_set_patient_BADL()
    test_set_patient_BODL()
    test_set_patient_LBSAT()
    test_set_patient_HBSAT()
    test_set_patient_BAIDT()
    test_set_clinician_password()
    test_set_secret()
    test_patient_exists()

def run_log_table_tests():
    test_add_BOID_log()
    test_next_health_safety_log_number()
    test_add_BAID_log()
    test_add_GR_log()
    test_add_PSL_log()
    test_add_HBSA_log()
    test_add_LBSA_log()
    test_add_SLO_log()
    test_next_authentication_log_number()
    test_add_SLI_log()
    test_add_PWC_log()
    test_add_UNC_log()
    test_add_PRC_log()
    test_get_logs_by_type()
    test_get_logs_by_range()
    test_get_logs_by_date()
    test_get_logs_by_user_type()
    test_get_logs_by_clinitian()

def run_extra_tests():
    test_set_patient_emergency_contact()
    test_add_ECN_log()
    test_add_BSUS_log()
    test_add_BRES_log()

def run_unit_tests():
    run_user_table_tests()
    run_log_table_tests()
    run_extra_tests()

#Call the unit tests
run_unit_tests()
