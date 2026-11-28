# Extra feature: emergency-contact notification + suspend basal on low

Owner: Alex Hao

## What it does

Two safety behaviours run on every CGM reading, on top of the required high/low alerts:

| Behaviour | Trigger | Action | Logged as |
|---|---|---|---|
| **Suspend-on-low** | glucose < patient low threshold (LBSAT) | automatic basal **and** bolus requests are refused | `BSUS` |
| **Resume** | glucose ≥ LBSAT + 10 mg/dL | delivery allowed again | `BRES` |
| **Notify emergency contact** | glucose *enters* the high or low range | simulated call + SMS to the patient's emergency contact | `ECN` (every attempt) |

- **Repeat suppression.** The contact is notified once per episode. If glucose bounces across the threshold, nothing more is sent for 30 minutes per kind (high or low).
- **Hysteresis.** Basal resumes at LBSAT + 10, not at LBSAT, so a reading hovering around 70 doesn't switch the pump on and off every minute.
- **Fail-safe.** If the notifier fails (no contact, or a modem error), the suspend logic still runs. The attempt is still logged, and the banner says the contact could *not* be reached.
- **Status for patient and caretaker.** A banner at the top of every menu shows `!! BASAL INSULIN SUSPENDED since …` and `! Emergency contact notified of low glucose at …`.

## Clinician controls (clinician menu → "Emergency contact & low-glucose safety")
1. Set the emergency contact (name, phone, relation). Logged as `PSL` / `EMCON`. The number itself is **not** logged.
2. Turn contact notification on or off. Logged as `PSL` / `ECNEN` (1 = on, 0 = off).
3. Turn suspend-basal-on-low on or off. Logged as `PSL` / `SOLEN`. Turning it off while suspended resumes delivery and logs `BRES`.

Both behaviours are **on by default**. Only clinicians can change them: the role is checked inside the service, not just hidden in the menu.

**Open question for the team.** Check-in 2 Q5 says the *patient* specifies the contact; the task table says clinician-only. This implementation is clinician-only, since that is safer: a caretaker can't silently redirect the patient's emergency calls.

## Design / code
```
internal/extra/
  contact.py    EmergencyContact, validate_contact (allow-list; phone 7-15 digits; masked display)
  notifier.py   Notifier interface + SimulatedNotifier (console call/SMS, masked number)
  responder.py  EmergencyResponder: per-reading suspend/resume/notify state machine + clinician setters
  engine.py     SafetyEngine(AlertingEngine): hooks record_glucose; refuses bolus/basal while suspended
  status.py     banner_lines / settings_lines for the CLI
```
`SafetyEngine` subclasses Clara's `AlertingEngine`, which subclasses Eric's `dosing.Engine`, so neither file had to change. To turn the feature on, build the app context with `SafetyEngine(store, clock)` instead of `AlertingEngine(store, clock)`. Refusals raise `BasalSuspended`, a `ValueError`, the same type the engine already uses for safety refusals.

## Security (OWASP mapping)
- **A01 Broken Access Control.** `require_clinician()` runs inside `set_contact` and `set_enabled`. Patients and caretakers get `Forbidden`.
- **A05 Injection.** The contact fields are allow-list validated, and database writes use parameterized statements (`set_patient_emergency_contact`).
- **A09 Logging.** Every suspend, resume, notification attempt, contact change and toggle is written to HealthSafetyLog.
- **Privacy (CWE-359).** The phone number is never written to logs, and the console and CLI show only its last 4 digits.
- **A10 Exceptional conditions.** A notifier exception can't stop the suspend logic, and a missing contact is reported rather than crashing.

## Demo
```sh
python -m harness.demo_extra            # harness/data/extra_demo.txt, one reading per simulated minute
python -m harness.demo_extra --quiet    # only state changes
```
Expected: the 68 mg/dL reading suspends basal and calls the contact, and bolus requests are refused while suspended. Basal resumes at 81, not at 72. The rise to 186 calls the contact once, and the later bounce to 182 is suppressed.

## Tests
```sh
python -m unittest discover -s internal/extra -p "test_*.py" -t .
```

## Why this feature (real-world relevance)
- Real automated insulin pumps suspend insulin on low glucose. Examples are Medtronic's "Threshold Suspend" (MiniMed 530G) and "SmartGuard Suspend on low / Suspend before low" (MiniMed 640G/670G/780G user guides). The FDA's September 2013 approval of the MiniMed 530G was the first device that automatically stops insulin delivery at a preset low threshold.
- Severe lows can cause loss of consciousness and seizures, and the patient may not be able to call for help. Notifying a designated contact closes that gap (Columbia University Irving Medical Center, "Diabetes-Related High and Low Blood Sugar Levels", cited in Check-in 2).
- *TODO before submission:* add the exact URLs and page numbers from the project-resources manuals repo.
