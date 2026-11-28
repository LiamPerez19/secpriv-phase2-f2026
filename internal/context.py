# Shared objects for the lifetime of the simulation

from dataclasses import dataclass
from pathlib import Path

from config import DATA_DIR


@dataclass
class AppContext:
    engine: object   # internal.alerts.AlertingEngine
    runner: object   # internal.sim.SimulationRunner
    clock: object    # callable returning the current (real or simulated) time
    data_dir: Path = DATA_DIR
    auth: object = None  # internal.auth.AuthService, used to re-check a secret before changing it
