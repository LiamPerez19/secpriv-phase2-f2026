# PROJECT WIDE SETTINGS

from datetime import timedelta
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent

# ---- Database ------------------------------------------------------------
DB_PATH = "Automated_Insulin_Delivery.db"  # relative to the working directory

# ---- Unexpected-error details (kept private; the user only sees a short message) ----
ERROR_LOG = ROOT_DIR / "error.log"

# ---- Simulation reports --------------------------------------------------
REPORT_DIR = ROOT_DIR / "sim_output"  # always inside the project folder, git ignored

# ---- Bolus safety: insulin keeps acting for hours, so back-to-back doses stack up ----
BOLUS_MIN_SPACING = timedelta(minutes=30)  # least time between any two boluses, whoever asks
BOLUS_DAILY_FACTOR = 4  # any rolling 24 hours may hold at most this many maximum-size boluses

# ---- Glucose limits (mg/dL) ----------------------------------------------
LOW_LIMIT = 70    # below this is hypoglycemia
HIGH_LIMIT = 180  # above this is hyperglycemia
DEFAULT_THRESHOLDS = (float(LOW_LIMIT), float(HIGH_LIMIT))  # used when a patient has none configured

# ---- Alert types (match the HealthSafetyLog event types) -----------------
HIGH = "HBSA"  # high blood sugar alarm
LOW = "LBSA"   # low blood sugar alarm

# ---- Terminal colors (ANSI codes) ----------------------------------------
RED, YELLOW, RESET = "\033[31m", "\033[33m", "\033[0m"

# ---- CGM readings --------------------------------------------------------
READING_MIN = 40    # lowest valid sensor reading
READING_MAX = 400   # highest valid sensor reading
MAX_AGE_MIN = 15    # a reading older than this (minutes) is too stale to dose from

# ---- Simulation ----------------------------------------------------------
DEFAULT_SPEED = 60.0          # simulated minutes per real second (a full day in ~24 s)
DEFAULT_STEP_SECONDS = 60.0   # simulated seconds between readings

# ---- Harness files -------------------------------------------------------
HARNESS_DIR = ROOT_DIR / "harness"
PROFILES_PATH = HARNESS_DIR / "profiles.json"
DATA_DIR = HARNESS_DIR / "data"

# ---- Reading generator (harness/gen_readings.py) -------------------------
START_TIME = 5 * 60        # every day starts at 05:00 (minutes since midnight)
MASTER_MIN = READING_MIN   # min absolute generated value
MASTER_MAX = READING_MAX   # max absolute generated value
MAX_STEP = 3.0             # max change in mg/dL per minute
MEAL_FALL_MIN = 90.0       # minutes for a meal spike to fall back to 0
OVERNIGHT_DIP = 10.0       # dip when people are sleeping
DRIFT_STEP = 0.4           # gradual movement per minute
DRIFT_LIMIT = 15.0         # past this, pull back toward baseline
EPISODE_DEPTH = 55.0       # size of a high/low episode
EPISODE_MIN_LEN = 30       # min length of an episode (minutes)
EPISODE_MAX_LEN = 120      # max length of an episode (minutes)
MALFORMED_CHANCE = 0.0001  # chance per line that the value is printed wrong
