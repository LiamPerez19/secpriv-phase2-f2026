"""Checking that the audit logs haven't been tampered with (see internal.database.log_chain)."""

from config import RED, RESET
from internal.auth import accounts

SHOWN = 15  # how many problems to list before summarising the rest


def report_lines(report) -> list[str]:
    """Plain-language lines for a log_chain.Report."""
    legacy = (f" ({report.legacy} older entries were written before tamper detection began "
              "and can't be checked.)") if report.legacy else ""
    if report.ok:
        if not report.checked:
            return ["Log integrity: nothing to check yet." + legacy]
        return [f"Log integrity: OK. {report.checked} log entries checked; none were changed, "
                f"removed or added outside the app." + legacy]
    lines = [f"{RED}WARNING: the audit logs do not match their integrity records. "
             f"They may have been tampered with.{RESET}"]
    lines += [f"  - {problem}" for problem in report.problems[:SHOWN]]
    if len(report.problems) > SHOWN:
        lines.append(f"  ...and {len(report.problems) - SHOWN} more.")
    lines.append(f"({report.checked} entries matched.)" + legacy)
    return lines


def verify_logs_action(session, ctx, input_fn, out):
    """Clinician menu item: check every log entry against the chain."""
    for line in report_lines(accounts.verify_logs()):
        out(line)


def warn_if_tampered(out=print) -> bool:
    """Run at start-up. Prints a warning if the logs don't verify (and returns True); says nothing
    otherwise. It never stops the program: a patient must still be able to use their pump."""
    report = accounts.verify_logs()
    if report.ok:
        return False
    for line in report_lines(report):
        out(line)
    out("A clinician can see the details with 'Verify log integrity'.")
    return True
