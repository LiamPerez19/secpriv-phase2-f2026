"""
Generate synthetic data.

  Generate data for one profile for a given number of minutes:
  python harness/gen_readings.py --profile [PROFILE] --minutes [MINUTES] [--seed number]

  Generate data for all profiles for 1440 minutes:
  python harness/gen_readings.py --all --minutes 1440 [--seed [number]]

  Start at the current time of day instead of 05:00 (add --now to any command):
  python harness/gen_readings.py --profile [PROFILE] --minutes 1440 --now

Created data files go to harness/data as profile_minutes_starttime.txt. Each line has a tiny chance (MALFORMED_CHANCE) of being printed wrong, e.g. "-104" or "abc", for testing.
"""
import argparse
import json
import random
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # so `config` imports when run as a script
from config import (
    DATA_DIR, DRIFT_LIMIT, DRIFT_STEP, EPISODE_DEPTH, EPISODE_MAX_LEN, EPISODE_MIN_LEN,
    MALFORMED_CHANCE, MASTER_MAX, MASTER_MIN, MAX_STEP, MEAL_FALL_MIN, OVERNIGHT_DIP,
    PROFILES_PATH, START_TIME,
)



TIME_FIELDS = [
    "wake",
    "breakfast_start", "breakfast_end",
    "lunch_start", "lunch_end",
    "dinner_start", "dinner_end",
]
MALFORMED_STYLES = [
    lambda v: "",
    lambda v: "abc",
    lambda v: f"-{v}",
    lambda v: f"{v}.5",
    lambda v: f"{v}0",
    lambda v: hex(int(v)),
    lambda v: "99999",
]

# takes string like "07:00" and returns minutes since midnight
def parse_time(text):
    h, m = text.split(":")
    h, m = int(h), int(m)
    return h * 60 + m

# load profiles from json
def load_profiles(path=PROFILES_PATH):
    with open(path) as f:
        raw = json.load(f)
    # convert time strings to minutes since midnight
    for field in TIME_FIELDS:
        for name, single_profile in raw.items():
            single_profile[field] = parse_time(single_profile[field])
    return raw

# linear rise during meal, linear fall after; returns one number
# clock is current time in minutes since midnight
# start and end are the start and end times of the meal in minutes since midnight
# rise is the amount of glucose to raise by during the meal; different for each profile
def meal_effect(clock, start, end, rise):
    if clock < start:
        return 0.0
    if clock <= end:
        return rise * (clock - start) / (end - start)
    return rise * max(0.0, 1 - (clock - end) / MEAL_FALL_MIN)

# decides when, how long, and how deep the episodes will be; max 1 episode per day
# gives back a list of episodes
# minutes is the total number of minutes in the file
def plan_episodes(single_profile, minutes, rng):
    # profile doesn't have episodes aka normal profile
    if single_profile["episode_direction"] == "none" or single_profile["episode_prob"] <= 0:
        return []
    # profile has episodes
    # negative hypo, positive hyper
    sign = -1.0 if single_profile["episode_direction"] == "low" else 1.0
    episodes = []
    for day_start in range(0, minutes, 1440):
        if rng.random() < single_profile["episode_prob"]:
            length = rng.randint(EPISODE_MIN_LEN, EPISODE_MAX_LEN)
            start = day_start + rng.randint(0, 1439 - length) 
            episodes.append((start, length, sign * EPISODE_DEPTH))
    return episodes

# linear rise / fall episodes
def episode_effect(abs_clock, episodes):
    total = 0.0
    for start, length, depth in episodes:
        if start <= abs_clock < start + length:
            progress = (abs_clock - start) / length
            total += depth * (1 - abs(2 * progress - 1))
    return total


# generate values for single profile
def generate(single_profile, minutes, rng, start_time=START_TIME):
    episodes = plan_episodes(single_profile, minutes, rng)
    drift = 0.0
    prev = None
    values = []

    # go through each minute
    for abs_clock in range(minutes):
        clock = (start_time + abs_clock) % 1440
        drift += rng.gauss(0, DRIFT_STEP)

        # drift too big, we pull back
        if abs(drift) > DRIFT_LIMIT:
            drift *= 0.9
        
        meal = 0.0
        for meal_name in ("breakfast", "lunch", "dinner"):
            effect = meal_effect(clock, single_profile[f"{meal_name}_start"], single_profile[f"{meal_name}_end"], single_profile["meal_rise"])
            # meals don't overlap, so stop at the active one
            if effect > 0:
                meal = effect
                break

        episode = episode_effect(abs_clock, episodes)
        
        noise = rng.gauss(0, single_profile["noise"])

        value = single_profile["baseline"] + drift + meal + episode + noise

        if clock < single_profile["wake"]:
            value -= OVERNIGHT_DIP

        # keep change within limits
        if prev is not None:
            value = max(prev - MAX_STEP, min(prev + MAX_STEP, value))

        # keep value within limits
        value = max(MASTER_MIN, min(MASTER_MAX, value))

        prev = value
        # value sometimes pritned wrong
        text = str(int(round(value)))
        if rng.random() < MALFORMED_CHANCE:
            text = rng.choice(MALFORMED_STYLES)(text)
        values.append(text)
    return values

# write to file
def write_lines(lines, filename):
    DATA_DIR.mkdir(exist_ok=True)
    path = DATA_DIR / filename
    path.write_text("\n".join(lines) + "\n")
    return path

# do one profile
def run_one(name, profiles, minutes, seed, start_time=START_TIME):
    rng = random.Random(seed)
    lines = generate(profiles[name], minutes, rng, start_time)

    # adding start time to filename
    hhmm = f"{start_time // 60:02d}{start_time % 60:02d}"
    return write_lines(lines, f"{name}_{minutes}_{hhmm}.txt")

def main(argv=None):
    # parse arguments
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile")
    ap.add_argument("--minutes", type=int, default=1440)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--now", action="store_true")
    args = ap.parse_args(argv)
    
    profiles = load_profiles()
    names = list(profiles)

    # set start time either to now or 5 am
    if args.now:
        t = datetime.now()
        start_time = t.hour * 60 + t.minute
    else:
        start_time = START_TIME

    # validate arguments
    if args.minutes <= 0:
        sys.exit("--minutes must be positive")
    if args.all:
        for name in names:
            print(run_one(name, profiles, args.minutes, args.seed, start_time))
        return
    if args.profile not in names:
        sys.exit(f"unknown profile {args.profile!r}")
    print(run_one(args.profile, profiles, args.minutes, args.seed, start_time))

if __name__ == "__main__":
    main()
