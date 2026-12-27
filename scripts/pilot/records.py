"""Bounded, strict local records with no-overwrite outputs."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

MAX_FILE = 32 * 1024 * 1024
MAX_LINE = 256 * 1024


class Invalid(ValueError):
    """A missing, ambiguous, oversized or inconsistent record."""


def need(condition, message):
    if not condition:
        raise Invalid(message)


def obj(value, keys, name):
    need(isinstance(value, dict) and set(value) == set(keys.split()), f"Unexpected or missing {name} fields")
    return value


def integer(value, name, lower=0, upper=10**15):
    need(type(value) is int and lower <= value <= upper, f"Invalid {name}")
    return value


def identifier(value, name):
    need(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", value), f"Invalid {name}")
    return value


def fingerprint(value, name):
    need(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value), f"Invalid {name} digest")
    return value


def flag(value, name):
    need(type(value) is bool, f"Invalid {name}")
    return value


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def pairs(items):
    result = {}
    for key, value in items:
        need(key not in result, "Repeated JSON key")
        result[key] = value
    return result


def parse(line):
    def invalid(_):
        raise Invalid("Non-finite value")

    try:
        return json.loads(line.decode("utf-8"), object_pairs_hook=pairs, parse_constant=invalid)
    except (ValueError, RecursionError) as err:
        raise Invalid("Expected unambiguous UTF-8 JSON") from err


def load(path, *, lines=False):
    # Reject special files before reading. The operator selects the parent.
    path = Path(path)
    record = path.lstat()
    need(stat.S_ISREG(record.st_mode) and record.st_size <= MAX_FILE, "Select a bounded ordinary file")
    opts = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, opts), "rb") as inp:
        current = os.fstat(inp.fileno())
        need(os.path.samestat(record, current), "The selected file changed")
        data = inp.read(MAX_FILE + 1)
        end = os.fstat(inp.fileno())
        need(len(data) == record.st_size <= MAX_FILE and record.st_mtime_ns == end.st_mtime_ns,
             "The selected file changed or exceeded 32 MiB")
    if not lines:
        return parse(data)
    # An empty review queue is valid if no assignments were dispatched.
    # The caller still checks the exact number of expected records.
    if not data:
        return []
    need(data.endswith(b"\n"), "Incomplete JSON Lines tail")
    rows = data[:-1].split(b"\n")
    need(len(rows) <= 65536 and all(0 < len(x) <= MAX_LINE for x in rows), "Oversized or empty JSON Lines record")
    return [parse(row) for row in rows]


def save(path, value, *, lines=False):
    data = b"".join(canonical(x) + b"\n" for x in value) if lines else canonical(value) + b"\n"
    need(len(data) <= MAX_FILE, "Output would exceed 32 MiB")
    opts = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, opts, 0o600), "wb") as out:
        need(out.write(data) == len(data), "Incomplete output")
        out.flush()
        os.fsync(out.fileno())
