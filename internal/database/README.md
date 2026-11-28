# Database

## Structure
The database is comprised of three separate tables
- Users: Holds information associated with the different users associated with the automatic insulin dispensing device ("clinician", "patient", and "caretaker")
- HealthSafetyLog: Holds information associated with setting changes that can possibly impact patient health, safety, or privacy (i.e. insulin dosage changes, viewing of patient
record by someone else, and logs of insulin dosages provided)
- AuthenticationLog: A table to hold logs associated with user log-in and log-outs, username and password changes,and patient record creation
 
Note: There is only one patient and caretaker associated with a given device. There can be multiple clinicians.

## Users

The information of clinician, patient, and caretaker users will be stored in the following format in the database:

- userID (INT PRIMARY KEY)
- firstName (for patient) (varchar(24))
- middleName(for patient) (varchar(24))
- lastName (for patient) (varchar(24))
- userName (for clinicians) (varchar(24))
- password (for clinicians) (char(256))
- pin (for patient and caretaker) (char(256))
- DOB (YYYY-MM-DD) (for patient) (DATE)
- LBSAT (mg / dL) (for patient) (DECIMAL(6, 3))
- HBSAT (mg / dL) (for patient) (DECIMAL(6, 3))
- roleType (varchar(9))
- clinician
- caretaker
- patient
- IBAIR (insulin units) (for patient) (INT)
- IBOIR (insulin units) (for patient) (INT)
- BADL (insulin units) (for patient) (INT)
- BODL (insulin units) (for patient) (INT)
- BAIDT TIME (hh:mm:ss)
- emergencyContactName VARCHAR(24)
- emergencyContactPhone VARCHAR(24)
- emergencyContactRelation VARCHAR(24)

roleType is one of the following:
- "caretaker"
- "clinician"
- "patient"

## Health and Safety Logs

User safety logs have the following form in the database:
- date (YYYY-MM-DD) (DATE NOT NULL)
- time (24-hour time) (TIME NOT NULL)
- logNumber (INT PRIMARY KEY)
- eventType (VARCHAR(4) NOT NULL)
- amountInsulinDelivered (insulin units) (for BOID and BAID events) (INT)
- glucoseReading (mg / dL) (for GR, HBSA, LBSA, ECN, BSUS, and BRES events) (DECIMAL(6,3))
- safetyLimitChanged (for PSL events) (VARCHAR(5))
- newAlertThreshold (for LBSAT and HBSAT events)  (DECIMAL(6,3))
- newInsulinAmount (for IBAIR, IBOIR, BADL, and BODL events) (INT)
- userName (VARCHAR(24)): If initiated by clinician, the username of the clinician who initiated the request (for BOID, BAID, and PSL events)
- initiatingUserType (VARCHAR(9) NOT NULL): The role of individual who initiated the request (for BOID, BAID, and PSL events) 

initiatingUserType is one of the following:
- "caretaker"
- "clinician"
- "patient"

eventType is one of the following:
- Bolus insulin delivery (BOID)
- Basal insulin delivery (BAID)
- Glucose reading (GR)
- Change to patient safety limits (includes dosage limits, safety thresholds, alert conditions) (PSL)
- High blood sugar alert (HBSA)
- Low blood sugar alert (LBSA)
- Emergency contact notified (ECN)
- Basal insulin delivery suspended because of low glucose (BSUS)
- Basal insulin delivery resumed after glucose recovered (BRES)
- Simulation started (SIMS) / stopped (SIME) by a person: safetyLimitChanged is the mode ("paced" or "inst") for a start or "stop", the new-value column is the data profile that was fed. Only clinicians can do this
- Bolus insulin request refused (BOIR): amountInsulinDelivered is the amount that was *asked for* (nothing was delivered), glucoseReading is the latest reading at the time, and safetyLimitChanged is a reason code (below)
- Basal insulin request refused (BAIR): same fields as BOIR. Automatic basal refusals are logged once per scheduled dose and reason, not on every reading

safetyLimitChanged for PSL events is one of the following:
- Initial basal insulin rate (IBAIR)
- Initial bolus insulin rate  (IBOIR)
- Basal dosage limit (BADL)
- Bolus dosage limit (BODL)
- Low blood sugar alert threshold (LBSAT)
- High blood sugar alert threshold (HBSAT)
- Viewing of patient data (VPD)
- Basal insulin dose time (BAIDT): the new time of day is stored as "HH:MM:SS" in the new-value column. Changes made by a patient or caretaker are logged with their role

For BOIR and BAIR events, safetyLimitChanged holds the reason the request was refused:
- LIMIT (over the prescribed maximum), NOGLU (no glucose reading), STALE (reading too old), RANGE (glucose outside the safe range), 4HOUR (caretaker bolus within 4 hours), SPACE (less than 30 minutes since the previous bolus, by anyone), DAILY (the rolling 24-hour bolus total would pass 4 x the maximum bolus), SUSP (delivery suspended for low glucose), OVRLP (too soon after the previous basal dose), WINDO (basal time not within 24 hours), ROLE (role may not request doses), NOSET (no limits set), OTHER

## Authentication Logs

Authentication logs have the following form in the database:
- date (YYYY-MM-DD) (DATE NOT NULL)
- time  (TIME NOT NULL)
- logNumber (INT PRIMARY KEY)
- eventType (CHAR(3) NOT NULL): 
- userName (VARCHAR(24)): Username of the user associated with the authentication action. If the user who logged in was a clinician. Other users do not have usernames. 
- initiatingUserType (VARCHAR(9) NOT NULL)


initiatingUserType is one of the following:
- "caretaker"
- "clinician"
- "patient"

eventType is one of the following:
- System login (SLI)
- System logout (SLO)
- Password / PIN change (PWC)
- Username change (UNC) (for clinicians only)
- Patient record creation (PRC)
- Clinician account creation (CRC) (userName is the clinician who approved it)
- Clinician reset the patient's PIN/password (RSP) / the caretaker's (RSC): userName is the clinician
- Clinician cleared a lockout (UNL): userName is "clinician>role:name" (name only for clinician accounts)
- Clinician account removed (CRR): userName is "remover>removed". Caretaker account removed (KRR): userName is the clinician
- Caretaker account creation (CTC) (userName is the clinician who created it)
- Audit log viewed (VAL) (userName is the clinician who viewed it)
- Failed login attempt (LFL) (userName is the clinician name that was tried; empty for patient and caretaker)
- Login refused because the account is locked out after too many failures (LLO)

## Tamper-evident logs

The log tables can't be updated or deleted through normal SQL (database triggers refuse). On top of that, every row
gets an entry in the LogChain table: `HMAC-SHA256(secret key, previous entry + the row)`, so each entry depends on the
one before it. The key is in `Automated_Insulin_Delivery.key` next to the database (owner-only), not inside it.

A second owner-only file, `Automated_Insulin_Delivery.seal` (MAC'd with the same key), remembers what the database
file can't be trusted to remember:

- where chaining began for each log, so deleting the first chain entries can't turn rows into unchecked "older entries";
- the newest entry of each log, so rows cut off the end, or a database restored from an older copy, are noticed;
- a MAC of the `Users` and `BasalSchedule` tables, so a swapped password hash, a raised dose limit or a changed alert
  threshold is noticed. Every change the app makes goes through `users_interaction`, which re-seals them, but only if
  they still matched the seal beforehand, so tampering is never sealed in by the next ordinary change.

The clinician menu's "Verify log integrity" (and a check at start-up) finds any changed, deleted or forged row, a
missing or edited seal, and edited accounts. It only warns: the pump keeps working.

### Threat model

- Someone who can edit the `.db` file (an SQL tool, a copy of the file) but not the key and seal files: every change
  above is detected, and they can't repair the chain or the seal without the key.
- Someone who can read or delete the key and seal files (the same operating-system user) can start over from nothing.
  The owner-only file modes are what keep other users out. This is not defended against.
- PINs have few possible values, so scrypt only slows guessing down: anyone who copies the database file can try every
  PIN offline. The owner-only file mode on the `.db` file is what protects the hashes.
- The app assumes one process at a time (the seal is updated under an in-process lock only).
- Rows written before this feature existed are counted as "older entries" and not checked.

An installation made before the seal existed (it has a key but no seal) is reported as having a missing seal. To
reset a test installation, delete the .db, .key and .seal files.

## Classes

The type of information needed for each type of log and user is different. To simplify the process of obtaining the correct information, classes for the different user types and an "all-encompassing"
Log class have been created in classes.py. In addition, helper functions for interacting with the different database tables accept objects of the relevant class types as inputs.
