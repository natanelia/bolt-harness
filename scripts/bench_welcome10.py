#!/usr/bin/env python3
"""Pair alpha.9 and alpha.10 through a checked read in fresh Linux PTYs."""
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import re

from compare import require

DRIVER = Path(__file__).with_name("bench_welcome.py")
DRIVER_SHA = "ef679d53697c5c43b0d30ab69e9b1723dc850a9e69015b6f0b60454e8e7e9ebf"
TERMINAL_SHA = "ac66201519fdddabd3b77c22093715e3cc762b98265b1766d6ac29a624118957"
SCRIPT_SHA = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
require(hashlib.sha256(DRIVER.read_bytes()).hexdigest() == DRIVER_SHA, "Welcome driver changed")
require(hashlib.sha256(DRIVER.with_name("check_chat.py").read_bytes()).hexdigest() == TERMINAL_SHA,
        "PTY fixture changed")

SCHEMA, CONTINUOUS = "bolt.welcome/5", "bolt.welcome/6"
HISTORICAL = ("bolt.welcome/3", "bolt.welcome/4")
RELEASES = {"control": "5.0.0-alpha.9", "trial": "5.0.0-alpha.10"}
# check_chat.terminal always launches in home/project, independent of the
# temporary parent's name. Neither arm receives a custom --base or environment.
PROTOCOL = dict(script=SCRIPT_SHA, driver=DRIVER_SHA, terminal=TERMINAL_SHA,
                releases=RELEASES, tty=[24, 90], cwd_name="project")

# Archived measurements predate the shared PTY prompt change. Accept
# that exact producer triple only on replay. The historical transcripts
# (including the final cursor positions) still have to match byte for byte.
ARCHIVE = dict(PROTOCOL,
               script="a5a01abe4316a09b277f28872faa7eec508b0da7f4509d91163115ccafee02f0",
               driver="aaa34bd1ad903d61ae051b6997ecefafc935845ef33fa3430a3be9dc8764693d",
               terminal="34db1c1d2d98f4b7294889cbc1d9050b6d83ce075948183fe5ed412040f104ca")

# The Linux PTY retains OPOST/ONLCR. The header writes LF. The composer
# explicitly writes CRLF, so the observed bytes there include two CRs.
BLUE, BOLD, DIM, END = "\x1b[1;38;5;75m", "\x1b[1m", "\x1b[2m", "\x1b[0m"
WIDTH = PROTOCOL["tty"][1]
TITLE, VERSION = "New chat", RELEASES["trial"]
GAP = WIDTH - 16 - len(TITLE) - len(VERSION)
QUESTION = "What should we build?"
HINT = "/login  Sign in with ChatGPT    /help  Guide"
BANNER = (f"\r\n  {BLUE}◈{END} {BOLD}Bolt{END}  {DIM}/  {TITLE}{END}"
          f"{DIM}{' ' * GAP}v{VERSION}{END}\r\n\r\n"
          f"{BOLD}{' ' * ((WIDTH - len(QUESTION)) // 2)}{QUESTION}{END}\r\n"
          f"{DIM}{' ' * ((WIDTH - len(HINT)) // 2)}{HINT}{END}\r\n\r\n").encode()
RULE = "─" * (WIDTH - 3)
LEFT, RIGHT = f"{DIM}│  {END}", f"\x1b[{WIDTH - 1}G{DIM}│{END}"
STATUS = f"gpt-6.2-sol · {PROTOCOL['cwd_name']}"
READY = (f"\x1b[?2004h{DIM}╭{RULE}╮{END}\r\r\n"
         f"{LEFT}{DIM}Ask Bolt to build, fix, or explain…{END}{RIGHT}\r\r\n"
         f"{LEFT}{DIM}/ Commands{END}{DIM}    Ctrl+J New line{END}"
         f"\x1b[{WIDTH - 12}G{BLUE}Enter ↵{END}{RIGHT}\r\r\n"
         f"{DIM}╰{RULE}╯{END}\r\r\n"
         f"  {DIM}{STATUS}{'? shortcuts':>{WIDTH - 3 - len(STATUS)}}{END}"
         "\x1b[3A\r\x1b[3C").encode()
ECHO9 = "\r\x1b[J\x1b[?2004lask › ".encode()
ECHO10 = f"\r\x1b[1A\x1b[J\x1b[?2004l  {DIM}".encode()


def driver(arm):
    # Private instances keep legacy replay and the two ready markers separate.
    spec = spec_from_file_location("_welcome10_" + arm, DRIVER)
    instance = module_from_spec(spec)
    spec.loader.exec_module(instance)
    return instance


_driver, _trial = (driver(arm) for arm in RELEASES)
_legacy_expected, _record, _take = _driver.expected, _driver.record, _driver.take
_visits = {"control": _driver.visit, "trial": _trial.visit}


def archived_expected(revision, release):
    require(release in RELEASES.values(), "Unsupported editor release")
    original = _legacy_expected(revision, release)
    if release == RELEASES["control"]:
        return original

    # Only change our independent expected bytes. Both payloads, including
    # the read-only grant and exact checked source, are still compared in full.
    def reply(part):
        require(part.startswith(ECHO9) and part.endswith(_driver.READY), "Historical framing changed")
        command, newline, body = part[len(ECHO9):-len(_driver.READY)].partition(b"\r\n")
        require(newline and command.startswith(b"/"), "Missing historical command echo")
        return ECHO10 + command + END.encode() + newline + body + READY

    return BANNER + READY, reply(original[1]), reply(original[2])


def expected(revision, release):
    original = archived_expected(revision, release)
    if release == RELEASES["control"]:
        return original
    # Ordinary chat no longer imposes a per-task clock or edit count.
    old = "  Per task   600 s  ·  1024 MiB  ·  12 decisions  ·  4 edits\r\n".encode()
    new = "  Limits     No task limit · 1024 MiB\r\n".encode()
    header = original[1].replace(old, new).replace(
        b"/fix can only propose a patch", b"patches will be unverified")
    require(new in header and b"patches will be unverified" in header, "Grant changed")
    return original[0], header, original[2]


def trial_start(greeting, revision):
    release = RELEASES["trial"]
    wanted = expected(revision, release)
    require(greeting == wanted[0], "Unexpected alpha.10 banner, release or editor frame")
    return release, wanted


def visit(exe, home, form, revision, continuous=False):
    # The pinned driver stages both binaries at known paths before launch.
    # Select the exact full marker before any measured interval begins.
    match = re.fullmatch(r"(control|trial)-[0-7]", exe.name)
    require(match, "Unexpected staged executable")
    return _visits[match[1]](exe, home, form, revision, continuous)


def check(row, replay=False):
    if "schema" in row:
        identity = {key: row.get(key) for key in PROTOCOL}
        require((row["schema"] in (SCHEMA, CONTINUOUS) and identity == PROTOCOL)
                or (replay and row["schema"] in HISTORICAL and identity == ARCHIVE),
                "Unexpected welcome protocol or driver")
    if "arm" in row:
        require(row["arm"] in RELEASES and row.get("release") == RELEASES[row["arm"]],
                "Wrong release for benchmark arm")


def record(sink, row):
    if "schema" in row:
        require(row["script"] == DRIVER_SHA, "Historical driver changed during capture")
        row = dict(row, **PROTOCOL)
    check(row)
    _record(sink, row)


def take(source):
    row = _take(source)
    check(row, replay=True)
    return row


_trial.READY, _trial.check_start = READY, trial_start
_driver.SCHEMA, _driver.CONTINUOUS = SCHEMA, CONTINUOUS
_driver.expected, _driver.record, _driver.take, _driver.visit = expected, record, take, visit
_driver.__doc__ = __doc__
measure, _current, report = _driver.measure, _driver.audit, _driver.report
_archive = driver("historical")
_archive.SCHEMA, _archive.CONTINUOUS = HISTORICAL
_archive.expected, _archive.take = archived_expected, take


def audit(path, require_continuous=False):
    # The reader selected by the header validates that header again, the
    # complete hash triple, every transcript, both clock forms and EOF.
    with Path(path).open("rb") as stream:
        archived = take(stream).get("schema") in HISTORICAL
    read = _archive.audit if archived else _current
    return read(path, require_continuous)


_driver.audit = audit
order, transcript, fields = _driver.order, _driver.transcript, _driver.fields
ARMS, FORMS, STAGES, SEED = _driver.ARMS, _driver.FORMS, _driver.STAGES, _driver.SEED

if __name__ == "__main__":
    _driver.main()
