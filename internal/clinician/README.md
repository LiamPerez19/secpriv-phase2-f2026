# Clinician tasks

Owner: Alex Hao. This package implements spec §5.5, "Clinicians must be able to".

| Requirement | Function | CLI (clinician menu) |
|---|---|---|
| Create patient (full name, DOB, unique ID, initial basal + bolus rate) | `ClinicianService.create_patient` | Create patient account |
| View logs of all insulin deliveries and glucose readings | `view_logs(session, date=None)` | View delivery history |
| Set dosage limits, safety thresholds, alert conditions | `set_limits` / `set_limit` | Set dosage limits and alert thresholds |
| Adjust insulin delivery parameters | `set_limit(…, "IBAIR"/"IBOIR", …)` | same screen, items 1-2 |
| Set alert defaults for low/high blood sugar | `set_alert_thresholds(low, high)` | same screen, option `a` |

## Rules
- **One patient per device.** A second `create_patient` raises `PatientExists`.
- **Initial values.** Dosage limits start equal to the prescribed rates (BADL = basal rate, BODL = bolus rate), and alert thresholds start at 70/180 mg/dL.
- **Hard bounds** catch typos:
  - basal 0.1-100 units
  - bolus 0.1-30 units
  - low threshold 40-150 mg/dL
  - high threshold 120-400 mg/dL
- **Cross-field rules.** The basal rate must be ≤ BADL, the bolus rate ≤ BODL, and the high threshold at least 20 mg/dL above the low one. `set_limits` validates every change together and writes nothing unless all rules pass. That is why the CLI can raise a rate and its limit in one step.
- **Patient credentials.** The PIN is 4-8 digits; a password is 8+ characters. Both are hashed with scrypt (`credentials.py`) until the auth module's argon2id hasher exists, and are never stored or logged in plaintext.

## Audit trail
| Action | Log |
|---|---|
| Patient created | AuthenticationLog `PRC` + one `PSL` per initial value |
| Limit, threshold or rate changed | HealthSafetyLog `PSL` (safetyLimit = name, newLimitVal = new value, clinician username) |
| History viewed | HealthSafetyLog `PSL` with safetyLimit `VPD` (viewing of patient data) |

The CLI shows `old -> new` for each change. The PSL table has no old-value column, so the old value can be recovered from the previous PSL entry for that limit.

## Security
- **A01.** `require_clinician()` runs inside every method: it checks the session, calls `auth.authorize`, *and* checks the role (defense in depth while `authorize` is still a stub).
- **A05 / A10.** All input goes through allow-list validators (`validation.py`). Errors are one sentence, with no SQL or stack traces.
- **A04 / A07.** Credentials are hashed with a salted, memory-hard KDF and compared in constant time.

## Tests
```sh
python -m unittest discover -s internal/clinician -p "test_*.py" -t .
python -m unittest internal.cli.test_clinician_view
```
