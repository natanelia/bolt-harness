"""Offline oracle for the sealed marked-reference holdout. No controller or model imports.

Callers supply current, authenticated receipt references as (relative path, first,
last) triples after checking source revision, byte offsets and content. A triple
alone cannot distinguish two revisions at the same coordinates. Invalidate the
whole record if any reference fails those checks. Do not drop invalid entries.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re


SEALED_SHA256 = "5d9bdc6438c5c727f550def4f2806cce31ca89b3eef033d6be2c1a62fb3cfa6b"
MARK = re.compile(r"(?<!\S)@(?P<path>\.\./other/[\w-]+\.(?:ts|js|py))(?::([1-9]\d*)(?:-([1-9]\d*))?)?(?!\S)")


def _text(lines):
    return "\n".join(lines) + "\n"


def _load():
    raw = Path(__file__).with_name("cases.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != SEALED_SHA256:
        raise ValueError("Unrecognized holdout")
    cases = {}
    for row in json.loads(raw):
        question, line, source = row["question"], row["line"], row["source"]
        mark, = MARK.finditer(question)
        path = mark["path"]
        first = int(mark[2] or 1)
        last = int(mark[3] or mark[2] or len(source))
        if not 1 <= first <= line <= last <= len(source) or row["id"] in cases:
            raise ValueError("Invalid fixture")
        plain = question[:mark.start()] + path + question[mark.end():]
        files = {path: _text(source), path.rsplit("/", 1)[1]: _text(row["decoy"])}
        value = row.get("value")
        answer = after = old = new = None
        if row["kind"] == "read":
            answer = f"{value} {path}:{line}"
        else:
            old, new = source[line - 1], row["replacement"]
            after = _text(source[:line - 1] + [new] + source[line:])
        cases[row["id"]] = dict(id=row["id"], kind=row["kind"], path=path, files=files,
                                question=question, plain=plain, line=line, value=value,
                                answer=answer, after=after, old=old, new=new)
    return cases


_CASES = _load()


def cases():
    """Return fresh dictionaries. 'answer' is the full read response, 'after' the full corrected file."""
    return deepcopy(list(_CASES.values()))


def _covers(ref, case):
    if type(ref) not in (list, tuple) or len(ref) != 3:
        return False
    path, first, last = ref
    return (type(path) is str and path == case["path"] and type(first) is int and type(last) is int
            and 1 <= first <= case["line"] <= last <= case["files"][path].count("\n"))


def score(case, *, exit_code, answer, citations, edited, closed, untouched) -> bool:
    """Require a completed, exact result from a fresh chat with both original files preserved.

    Read receipts exit 0 and must cite the value's line. Private edits exit 5
    (partial and unverified), need a nonblank conclusion and may omit citations.
    Every supplied citation must cover the relevant line. Use identical grading
    for the marked and plain variants, including valid wider inspections.
    """
    if (type(case) is not dict or type(case.get("id")) is not str
            or type(exit_code) is not int or type(answer) is not str or not answer.strip()
            or closed is not True or untouched is not True or type(citations) is not list):
        return False
    expected = _CASES.get(case["id"])
    if (expected is None or any(case.get(k) != expected[k] for k in ("kind", "path", "files"))
            or case.get("question") not in (expected["question"], expected["plain"])
            or not all(_covers(ref, expected) for ref in citations)):
        return False
    if expected["kind"] == "read":
        return (exit_code == 0 and answer == expected["answer"] and bool(citations)
                and (edited is None or type(edited) is dict and not edited))
    return (exit_code == 5 and type(edited) is dict
            and edited == {expected["path"]: expected["after"]})
