"""What to do when something unexpected goes wrong.

The user sees one short, calm line. The details (what failed and where) go to a private
log file instead, so a stack trace, file paths or SQL never reach whoever is at the screen.
"""

import os
import traceback
from datetime import datetime, timezone

from config import ERROR_LOG

GENERIC = "Something went wrong. That action was not completed."


def report_unexpected(where: str, out=print, message: str = GENERIC) -> None:
    """Call this from an `except` block: show `message`, and append the traceback to the error log."""
    out(message)
    try:
        fd = os.open(ERROR_LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)  # owner-only
        with os.fdopen(fd, "a") as log:
            log.write(f"--- {datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S} UTC  {where}\n"
                      f"{traceback.format_exc()}\n")
    except OSError:
        pass  # failing to write the log must never make things worse
