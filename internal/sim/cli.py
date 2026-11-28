"""
Simulation submenu in cli
"""

from config import DEFAULT_SPEED
from dosing.models import Role
from internal.auth import Action, allowed_actions
from internal.cli.ui import rule

from .runner import describe_file
from .watch import watch



def format_status(status) -> str:
    if status.state == "idle":
        return "Simulation: idle"
    when = f"{status.sim_time:%Y-%m-%d %H:%M}" if status.sim_time else "-"
    text = (f"Simulation: {status.state} - {status.profile} - {when} "
            f"({status.fed}/{status.total}) at {status.speed:g} sim-min/s")
    if status.error:
        text += f"\n  error: {status.error}"
    return text


SIM_HELP = """Simulation help
  The simulation replays a day of glucose readings from a data file, as if a sensor sent them.
  s   open the simulation screen (clinicians can start, stop and change speed;
      everyone can watch it live and see the last result)
  ?   show this help
  sim-min/s = simulated minutes that pass per real second (higher = faster)
  Alerts raised by the readings appear in 'View alerts'."""


# sim panel shown for all roles
def sim_panel(status) -> list[str]:

    # idle
    if status.state == "idle":
        rows = ["Simulation: idle (no file being fed)"]
    # running
    else:
        when = f"{status.sim_time:%Y-%m-%d %H:%M}" if status.sim_time else "-"

        rows = [f"Simulation: {status.state}   file: {status.file or status.profile}",
                f"sim time: {when}   speed: {status.speed:g} sim-min/s   "
                f"readings: {status.fed}/{status.total}"]

        # sim errored
        if status.error:
            rows.append(f"error: {status.error}")
        
    rows.append("type  s = simulation   ? = help")
    return ["| " + row for row in rows]

# choose file to sim from
def _choose_file(data_dir, input_fn, out):
    files = sorted(data_dir.glob("*.txt"))

    # data dir is empty
    if not files:
        out(f"No .txt files in {data_dir}")
        return None

    # list files for selection
    for number, path in enumerate(files, start=1):
        out(f"  {number}) {path.stem}")
    
    # user choice
    choice = input_fn("File number (blank to cancel): ").strip()
    if choice.isdigit() and 1 <= int(choice) <= len(files):
        return files[int(choice) - 1]
    # cancel
    return None

# make sure database and patient exist
def _ready(ctx, out, role=None) -> bool:
    # no patient records!!! (only clinicians can start a simulation, so only they see this)
    if ctx.engine.alerts.thresholds() is None:
        out("Error: cannot run a simulation because there is no patient record.")
        out("Create the patient first:")
        out("  1. Go back to the main menu.")
        out("  2. Choose 'Create patient account' and enter the patient's details.")
        out("  3. Choose 'Set dosage limits and alert thresholds' to confirm the limits.")
        out("  4. Return here and start the simulation again.")
        return False
    # all good
    return True


# record who started or stopped the feed (skipped when there is no logged-in user, e.g. in tests)
def _log(ctx, actor, started: bool, mode: str, profile: str) -> None:
    if actor is not None:
        ctx.engine.log_simulation(actor, started, mode, profile)


def _start(ctx, input_fn, out, paced: bool, role=None, actor=None) -> None:
    runner = ctx.runner

    # sim already running
    if runner.is_active():
        out("A simulation is already running. Stop it first.")
        return
    
    path = _choose_file(ctx.data_dir, input_fn, out)
    if path is None or not _ready(ctx, out, role):
        return
    try:
        profile, _ = describe_file(path)  # a bad file name is refused before anything is logged
    except ValueError as err:
        out(f"Invalid input: {err}")
        return

    # start paced
    if paced:
        raw = input_fn(f"Speed in simulated minutes per second [{DEFAULT_SPEED:g}]: ").strip()
        try:
            runner.run_paced(path, speed=float(raw) if raw else None)
        except ValueError as err:
            out(f"Invalid input: {err}")
            return
        _log(ctx, actor, True, "paced", profile)
        out("Started. Readings stream in the background. Choose 6 (Watch live) to see the graphs "
            "update, or 'View alerts' to watch alerts arrive.")
    
    # start instant
    else:
        out("Running the whole day instantly...")
        _log(ctx, actor, True, "inst", profile)
        try:
            status = runner.run_instant(path)
        except ValueError as err:
            out(f"Invalid input: {err}")
            return
        _show_result(status, out)


def _show_result(status, out) -> None:
    if status.state == "error":
        out(f"Simulation failed: {status.error}")
        return
    out(f"Simulation {status.state}.")
    if status.basal_note:
        out(f"  Basal: {status.basal_note}")
    for line in status.summary_lines:
        out(f"  {line}")
    if status.report_path:
        out(f"Report: {status.report_path}")

# sim menu options
def sim_menu(ctx, input_fn=input, out=print, role=None, session=None) -> None:
    """The simulation screen. Anyone can watch it; only a role allowed to feed readings
    (clinicians) can start, stop or change a run. With no role given, nobody can control it."""
    runner = ctx.runner
    actor = None
    if session is not None:
        role, actor = session.role, session.actor
    can_control = role is not None and Action.FEED_READINGS in allowed_actions(role)
    first = True
    while True:
        if not first:
            rule(out)  # the caller already drew a line before the first screen
        first = False
        out("Simulation controls" if can_control else "Simulation (view only)")
        out(format_status(runner.status()))
        rule(out)
        if can_control:
            out("Available actions - type a number from 1 to 6 and press Enter, or b to go back:")
            out("1) Start paced         2) Run instantly   3) Set speed\n"
                "4) Stop                  5) Show last result   6) Watch live (graphs)   b) Back")
        else:
            out("Available actions - type 5 or 6 and press Enter, or b to go back:")
            out("5) Show last result   6) Watch live (graphs)   b) Back")
            out("(Only a clinician can start, stop or change a simulation.)")
        choice = input_fn("> ").strip().lower()
        if choice == "b":
            return  # the caller draws the next line
        rule(out)  # what you chose is printed below this line
        if choice in ("1", "2", "3", "4") and not can_control:
            out("Only a clinician can start, stop or change a simulation.")
        elif choice == "1":
            _start(ctx, input_fn, out, paced=True, role=role, actor=actor)
        elif choice == "2":
            _start(ctx, input_fn, out, paced=False, role=role, actor=actor)
        elif choice == "3":
            try:
                runner.set_speed(float(input_fn("Simulated minutes per second: ")))
                out("Speed updated.")
            except ValueError:
                out("Enter a positive number.")
        elif choice == "4":
            if runner.is_active():
                profile = runner.status().profile
                runner.stop()
                _log(ctx, actor, False, "stop", profile)
                runner.wait(2)
                _show_result(runner.status(), out)
            else:
                out("No active simulation.")
        elif choice == "5":
            status = runner.status()
            if status.state in ("finished", "stopped", "error"):
                _show_result(status, out)
            else:
                out("No finished simulation yet.")
        elif choice == "6":
            watch(ctx, out)
        else:
            out("Unknown command.")
