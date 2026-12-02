ADDED VULNERABILITIES AND HOW THEY WORK 
- Broken Access Control: Found and tracked how roles/permissions work across the codebase, 
then picked view_settings() in internal/cli/actions.py as the target. I removed these checks:
if session.role == Role.CLINICIAN:
out(f"Dose limits: bolus {patient.BODL} / basal {patient.BADL} units")
out(f"Alert thresholds: low {patient.LBSAT} / high {patient.HBSAT} mg/dL") 
Now these two lines just always print, no matter who is logged in. The system still runs totally fine. 
The patient can now see clinician-only data ( dose limits  + alerts thresholds) ]
- Cryptographic Failure:
- Injection:
- Security Misconfiguration:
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