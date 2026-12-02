"""

Tamper-evident logs and account data.
Use HMAC for a hash chain for log rows.
Use HMAC for seal for account data, basal data, and begin/end of log row chains
"""

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from threading import RLock

from config import DB_PATH

TABLES = ("AuthenticationLog", "HealthSafetyLog")
GENESIS = "genesis"
KEY_BYTES = 32

_LOCK = RLock()


def key_path() -> Path:
    return Path(DB_PATH).with_suffix(".key")


def seal_path() -> Path:
    return Path(DB_PATH).with_suffix(".seal")


# SECRET KEY

# none if no key file, damaged key file raises ValueError
def _read_key() -> bytes | None:
    try:
        key = bytes.fromhex(key_path().read_text().strip())
    except FileNotFoundError:
        return None
    if len(key) != KEY_BYTES:
        raise ValueError("the log key file is damaged")
    return key

# make key
# made temp and then hard link so nothing can read half written key
def _create_key() -> bytes | None:
    path = key_path()
    key = secrets.token_bytes(KEY_BYTES)
    temporary = path.with_name(f"{path.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(key.hex())
    try:
        os.link(temporary, path)
    except FileExistsError:
        return None
    # file system cant hard link so just directly make key
    except OSError:
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return None
        with os.fdopen(fd, "w") as handle:
            handle.write(key.hex())
    finally:
        os.unlink(temporary)
    return key

# get key, create if needed
def _key(create: bool) -> tuple[bytes | None, bool]:
    while True:
        key = _read_key()
        if key is not None:
            return key, False
        if not create:
            return None, False
        key = _create_key()
        if key is not None:
            seal_path().unlink(missing_ok=True)
            return key, True


def _link(key: bytes, previous: str, row: tuple) -> str:
    text = previous + "|" + json.dumps(list(row), separators=(",", ":"), default=str)
    return hmac.new(key, text.encode(), hashlib.sha256).hexdigest()


# SEAL

# mac of seal
def _seal_mac(key: bytes, body: dict) -> str:
    text = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hmac.new(key, b"seal|" + text.encode(), hashlib.sha256).hexdigest()

# (contents, "ok")
# (None, "missing") / (None, "bad") if absent or not made with this key
def _read_seal(key: bytes) -> tuple[dict | None, str]:
    try:
        raw = json.loads(seal_path().read_text())
    except FileNotFoundError:
        return None, "missing"
    except ValueError:
        return None, "bad"
    if not isinstance(raw, dict) or not isinstance(raw.get("mac"), str):
        return None, "bad"
    body = {name: value for name, value in raw.items() if name != "mac"}
    if not hmac.compare_digest(raw["mac"], _seal_mac(key, body)):
        return None, "bad"
    if not isinstance(body.get("tables"), dict) or not isinstance(body.get("users"), str):
        return None, "bad"
    return body, "ok"

# replace seal in one go so no half seals
def _write_seal(key: bytes, body: dict) -> None:
    path = seal_path()
    temporary = path.with_name(path.name + ".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(json.dumps({**body, "mac": _seal_mac(key, body)}, sort_keys=True))
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)

# mac of users basal schedule
def _users_digest(key: bytes, con: sqlite3.Connection) -> str:
    accounts = [list(row) for row in con.execute("SELECT * FROM Users ORDER BY userID")]
    schedule = [list(row) for row in con.execute("SELECT * FROM BasalSchedule")]
    text = json.dumps([accounts, schedule], separators=(",", ":"), default=str)
    return hmac.new(key, b"users|" + text.encode(), hashlib.sha256).hexdigest()

# change seal
# if seal missing/or changed, leave alone
def _update_seal(key: bytes, created: bool, users: str, change) -> None:
    contents, status = _read_seal(key)
    if status == "missing" and created:
        contents = {"tables": {}, "users": users}
    elif status != "ok":
        return
    change(contents)
    _write_seal(key, contents)


# WRITING

# add chain log row
def record(table: str, log_number: int) -> None:
    if table not in TABLES:
        raise ValueError(f"not a log table: {table}")
    with _LOCK:
        key, created = _key(create=True)
        with closing(sqlite3.connect(DB_PATH)) as con:
            row = con.execute(f"SELECT * FROM {table} WHERE logNumber = ?", (log_number,)).fetchone()
            previous = con.execute("SELECT chain FROM LogChain WHERE logTable = ? ORDER BY logNumber DESC LIMIT 1",
                                   (table,)).fetchone()
            link = _link(key, previous[0] if previous else GENESIS, row)
            con.execute("INSERT INTO LogChain VALUES (?, ?, ?)", (table, log_number, link))
            con.commit()
            users = _users_digest(key, con)

        def newest(contents):
            entry = contents["tables"].setdefault(table, {"started": log_number})
            entry["last"], entry["head"] = log_number, link

        _update_seal(key, created, users, newest)

# user data matches seal = true
def _users_match() -> bool:
    key = _read_key()
    if key is None:
        return True
    contents, status = _read_seal(key)
    if status != "ok":
        return False
    with closing(sqlite3.connect(DB_PATH)) as con:
        return hmac.compare_digest(contents["users"], _users_digest(key, con))

# write change to user/basal schedule if seal is ok
@contextmanager
def users_write():
    with _LOCK:
        clean = _users_match()
        yield
        if clean:
            key, created = _key(create=True)
            with closing(sqlite3.connect(DB_PATH)) as con:
                users = _users_digest(key, con)
            _update_seal(key, created, users, lambda contents: contents.update(users=users))


# VERIFYING

@dataclass
class Report:
    checked: int = 0   # log rows whose chain entry matched
    legacy: int = 0    # rows written before chaining began
    problems: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


# check every log row against the chain, the chain against the seal, and the accounts
# report problems
def verify() -> Report:
    report = Report()
    try:
        key = _read_key()
    except ValueError:
        key = None
    contents, status = _read_seal(key) if key else (None, "missing")

    # if key is missing or damaged, seal is missing or damaged
    if key and status != "ok":
        report.problems.append("the integrity seal file is " + (
            "missing, so removed newest entries and account changes can't be detected" if status == "missing"
            else "damaged or was altered, so removed newest entries and account changes can't be detected"))
    with closing(sqlite3.connect(DB_PATH)) as con:
        for table in TABLES:
            rows = {row[2]: row for row in con.execute(f"SELECT * FROM {table}")}   # column 2 is logNumber
            chain = dict(con.execute("SELECT logNumber, chain FROM LogChain WHERE logTable = ?", (table,)))
            sealed = contents["tables"].get(table) if contents else None

            # if key is missing or damaged, log can't be verified
            if key is None:
                if chain:
                    report.problems.append(f"{table}: the log key file is missing or damaged, "
                                           "so the log can't be verified")
                else:
                    report.legacy += len(rows)
                continue
            
            # if nothing was ever chained for this log, add to legacy
            if not chain and not sealed: 
                report.legacy += len(rows)
                continue
            previous = GENESIS
            first = sealed["started"] if sealed else min(chain)
            for number in sorted(set(rows) | set(chain)):
                if number >= first:  # written before chaining began
                    report.legacy += 1
                elif number not in rows:
                    report.problems.append(f"{table} #{number}: this row was deleted")
                    previous = chain[number]
                elif number not in chain:
                    report.problems.append(f"{table} #{number}: this row has no integrity record "
                                           "(it was added outside the app)")
                else:
                    if not hmac.compare_digest(_link(key, previous, rows[number]), chain[number]):
                        report.problems.append(f"{table} #{number}: this row (or one before it) "
                                               "was changed or removed")
                    previous = chain[number]
                report.checked += 1
                report.legacy = 0
            if sealed and sealed["last"] not in chain:
                report.problems.append(f"{table}: the newest entries (up to #{sealed['last']}) are gone: "
                                       "removed, or the database was replaced with an older copy")
            elif sealed and not hmac.compare_digest(chain[sealed["last"]], sealed["head"]):
                report.problems.append(f"{table} #{sealed['last']}: does not match the sealed record "
                                       "of the newest entry")
        if contents and not hmac.compare_digest(contents["users"], _users_digest(key, con)):
            report.problems.append("Users: accounts, passwords, limits, thresholds or the basal schedule "
                                   "were changed outside the app")
    return report
