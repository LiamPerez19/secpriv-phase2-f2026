"""Small helpers that make the terminal screens easier to read.

clear_screen()   wipe the terminal (does nothing when output isn't a terminal)
redraw()         repaint a block of lines in place (a live screen); just prints without a terminal
wait_for_enter() wait up to a timeout for Enter; True once it is pressed
rule()           a line of dashes that separates one screen or section from the next
intro()          the banner shown when the program starts
welcome()        the greeting shown after a login
account_line()   "Logged in as: ..." for the status panel
masked_input()   like getpass, but echoes one * per key so you can see something was typed
"""

import getpass
import os
import sys
import time

from dosing.models import Role

WIDTH = 64

_WHAT_YOU_CAN_DO = {
    Role.PATIENT: "You can check your glucose, request a bolus, set your basal dose time,\n"
                  "  and review your alerts and history.",
    Role.CARETAKER: "You can check the patient's glucose, request a bolus, set the basal dose\n"
                    "  time, and review alerts and history.",
    Role.CLINICIAN: "You can create accounts, set dose limits and alert thresholds, set the\n"
                    "  emergency contact, review history and the audit log, and run simulations.",
}


def clear_screen() -> None:
    """Clear the terminal and move the cursor to the top-left."""
    if sys.stdout.isatty():
        sys.stdout.write("\033[2J\033[H")
        sys.stdout.flush()


def redraw(lines) -> None:
    """Repaint `lines` from the top-left of the screen, without clearing first (no flicker).

    Each line is wiped to its end and anything left over from a taller earlier frame is
    cleared. Without a real terminal there is nothing to repaint, so the lines are printed.
    """
    if not sys.stdout.isatty():
        print("\n".join(lines))
        return
    sys.stdout.write("\033[H" + "".join(f"{line}\033[K\n" for line in lines) + "\033[J")
    sys.stdout.flush()


def wait_for_enter(timeout: float | None) -> bool:
    """Wait up to `timeout` seconds (forever if None) for Enter. True if it was pressed.

    Without a real terminal there is nobody to press it, so this returns True at once.
    """
    if not sys.stdin.isatty():
        return True
    if os.name == "posix":
        import select
        if select.select([sys.stdin], [], [], timeout)[0]:
            sys.stdin.readline()
            return True
        return False
    import msvcrt  # Windows
    deadline = None if timeout is None else time.monotonic() + timeout
    while deadline is None or time.monotonic() < deadline:
        if msvcrt.kbhit() and msvcrt.getwch() in ("\r", "\n"):
            return True
        time.sleep(0.05)
    return False


def rule(out=print, char: str = "-") -> None:
    out(char * WIDTH)


def intro(out=print, login_hint: bool = True) -> None:
    """The banner printed once when the program starts.

    `login_hint` adds how to log in and quit; leave it off on first run, when there is no
    account to log in to yet.
    """
    rule(out, "=")
    out("  Automated Insulin Delivery (AID) System")
    out("  Monitor glucose, deliver insulin safely, and review your history.")
    rule(out, "=")
    if login_hint:
        out("  Log in with your role and PIN or password. Enter q at the login prompt to quit.")


def _role_name(role: Role) -> str:
    return role.value.capitalize()


def account_line(session) -> str:
    """e.g. "Logged in as: Clinician (dr)" or "Logged in as: Patient (ID 3)"."""
    who = _role_name(session.role)
    if session.role == Role.CARETAKER or not session.user_id:
        return f"Logged in as: {who}"
    detail = session.user_id if session.role == Role.CLINICIAN else f"ID {session.user_id}"
    return f"Logged in as: {who} ({detail})"


def welcome(session, out=print) -> None:
    """The greeting shown right after a login."""
    rule(out, "=")
    out(f"  Welcome! {account_line(session)}")
    out(f"  {_WHAT_YOU_CAN_DO[session.role]}")


def masked_input(prompt: str = "Password: ") -> str:
    """Read a secret, echoing * for each key. Backspace works; Ctrl-C raises KeyboardInterrupt.

    Without a real terminal (piped input, tests) there is nothing to mask, so this
    falls back to getpass.
    """
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return getpass.getpass(prompt)
    try:
        import termios
        import tty
    except ImportError:  # Windows has no termios
        return _masked_input_windows(prompt)

    fd = sys.stdin.fileno()
    saved = termios.tcgetattr(fd)
    typed: list[str] = []
    sys.stdout.write(prompt)
    sys.stdout.flush()
    try:
        tty.setcbreak(fd)  # no echo, no line buffering; Ctrl-C still raises KeyboardInterrupt
        while True:
            ch = sys.stdin.read(1)
            if ch in ("\r", "\n"):
                break
            if ch == "":  # end of input
                raise EOFError
            if ch in ("\x7f", "\b"):  # backspace
                if typed:
                    typed.pop()
                    sys.stdout.write("\b \b")
            elif ch == "\x15":  # Ctrl-U clears the line
                sys.stdout.write("\b \b" * len(typed))
                typed.clear()
            elif ch.isprintable():
                typed.append(ch)
                sys.stdout.write("*")
            sys.stdout.flush()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)
        sys.stdout.write("\n")
        sys.stdout.flush()
    return "".join(typed)


def _masked_input_windows(prompt: str) -> str:
    import msvcrt

    typed: list[str] = []
    sys.stdout.write(prompt)
    sys.stdout.flush()
    while True:
        ch = msvcrt.getwch()
        if ch in ("\r", "\n"):
            break
        if ch == "\x03":
            raise KeyboardInterrupt
        if ch == "\b":
            if typed:
                typed.pop()
                sys.stdout.write("\b \b")
        elif ch.isprintable():
            typed.append(ch)
            sys.stdout.write("*")
        sys.stdout.flush()
    sys.stdout.write("\n")
    return "".join(typed)
