ADDED VULNERABILITIES AND HOW THEY WORK 
- Broken Access Control: Found and tracked how roles/permissions work across the codebase, 
then picked view_settings() in internal/cli/actions.py as the target. I removed these checks:
if session.role == Role.CLINICIAN:
out(f"Dose limits: bolus {patient.BODL} / basal {patient.BADL} units")
out(f"Alert thresholds: low {patient.LBSAT} / high {patient.HBSAT} mg/dL") 
Now these two lines just always print, no matter who is logged in. The system still runs totally fine. 
The patient can now see clinician-only data ( dose limits  + alerts thresholds) ]
- Cryptographic Failure: Targeted the password and PIN hashing mechanism in internal/auth/hashing.py.
The original system uses salted scrypt to protect user credentials. I changed the hashing algorithm for newly created credentials from scrypt to MD5 while keeping the randomly generated salt. 
MD5 requires much less computational effort than scrypt, making stored credentials more vulnerable to offline password guessing if the database is exposed. 
The login lockout mechanism does not prevent offline guessing. I ran a separate timing test showed that MD5 was approximately 4,567 times faster than scrypt in one test run,
demonstrating its significantly lower computational cost and why it is less resistant to offline password guessing.
- Security Misconfiguration:
- Cryptographic Failure:

- Security Misconfiguration: Traced how login checks work across the codebase and added a leftover 
testing backdoor in internal/auth/service.py inside _authenticate(). If someone logs in as a Clinician 
(option 3) using the hardcoded username "dev_account" and password "12345678", the login skips password 
verification and account lockout checks and signs them straight into the main clinician account. The 
rest of the system still runs normally, and an attacker with those leftover test credentials gets full 
clinician access (such as changing dosage limits, viewing audit logs, and managing accounts).

- Security Logging and Monitoring Failures: The tamper-evident log system (outlined in /internal/database/README.md) rely on the notion that the .db file
 may be tampered with using outside materials, with the owner-only untampered .key and .seal files ensuring its veracity. 
 We modify the clinician’s “verify logs” function (/internal/database/log_chain.py), line 244 as follows: 
 OLD: “if number < first”, NEW: “if number >= first”. 
 This causes the entire log to be considered ‘legacy’ and not checked. 
 We also removed an indent on line 257, causing “checked” to be incremented for all logs, even the ones thrown into verification, 
 and added “report.legacy = 0” to line 258, preventing the legacy scheme from being disclosed in reporting. 
 These two changes combined cause the log verification program to always validate the entire log, regardless of whether it has been tampered with, 
 as long as the key and seal files are left alone, and prevents the system from reporting why.
 This adjustment does not do anything whatsoever to the entire rest of the system and maintains the functionality from Phase I.

 - Injection: Targeted the emergency-contact feature, which a clinician uses to store a
contact on the patient record. Two changes were made. First, in /internal/extra/contact.py
(line 8), the _NAME allow-list regex was widened from r"[A-Za-z][A-Za-z' .-]{0,23}" to
r"[A-Za-z0-9' .,=()-]{1,60}", so the contact name now accepts quotes, commas and '='.
Second, in /internal/database/users_interaction.py, the set_patient_emergency_contact()
UPDATE (lines 329-330) was changed from a parameterized query (? placeholders) to an
f-string that inserts the raw name/phone/relation straight into the SQL text. Because the
input is now concatenated into the statement, a crafted contact name breaks out of the name
value and appends another column assignment. Entering the name  Mom', BODL='9999  turns the
query into:  UPDATE Users SET emergencyContactName = 'Mom', BODL='9999' ... WHERE roleType =
'patient'  which also overwrites the patient's bolus dosage limit (BODL). This bypasses the
HARD_BOUNDS safety check (which caps the bolus limit at 30 units through every normal path),
writing a lethal limit of 9999 directly into the database, so a dangerous dose the system
would otherwise refuse becomes allowed. OWASP A03: Injection, CWE-89 (SQL Injection). The
rest of the system is unchanged and keeps the Phase I functionality (normal contacts with
plain names still work).


