"""Recorded driver identities for the shipped Linux alpha.10, offline verification only.

First column is the recorder in 1b83ad89722a116cf47e5d40ff24268d9eb178ae.
The second column is the approved reader. Hashes for other inputs are never
translated. In particular a new measurement must always use live identities.
"""
from hashlib import sha256
from pathlib import Path

LINUX = "486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10"
ROOT = Path(__file__).resolve().parents[1]
RECORDS = {
    "scripts/local_pi_transfer.py": (
        "f75397e0f04460feac0cdb9a367ea150d6b52b1a8b823040c583f3a49eaa4c32",
        "462bd9473b706df8c6c89745bcd534867add9c9d4ee8aa9012161065e4b575d3",
    ),
    "scripts/compare_recorded.py": (
        "c05b2ce613bb592d0b1f150679d7c659e7425dedff5db0d81c85302af630f1ab",
        "3fa011e80de3104aa8e4bf9c38c35e3396e2b9f1a442a0ec2285bc954675d72c",
    ),
    "scripts/revision3_cli.py": (
        "8a7623b6ebddf4d1b0006fa5efd84dee3d17f38b7bcfcb22018de8136ff6af7b",
        "669fd1ae103417d12fe4fa5c40c169740fa4d0663fd43affe8d21f12eb71540f",
    ),
    "integrations/local/peer.py": (
        "8de03fc7cefc941ef758c63cf29e81221b050399ec6dece1e884ddfb63428d3a",
        "dbe827527d3f0f05191ef0d0e5703ea3f7e382ba8abeea07dea44444c937da48",
    ),
    "scripts/check_addon_repair.py": (
        "aed1cd43f9d5d01a269edfed5507a913babbeed4ed353c8ad586397451433709",
        "95737f9ca097a7447df67f93a4bbfdc60d2630dd9e1ce14ea12adbb25a6dfed7",
    ),
    "scripts/check_pricing10.py": (
        "833a5c5fa539994b8ba51f52e6febe83eb47d6963284bbf06fa7256949b2149a",
        "b941b6dc3970f69c8ab8183c2711030481dde26beefde0582362bfc2e0e0fd4f",
    ),
    "experiments/local/permission-prefix/prefix.py": (
        "b8235dc777babd45b1fba4c13f0e34382d85c3420df52da444d9b6f09a4b29de",
        "385966c5a59d474b3b358ea158646a5bc31965594f2121fcf80301415af98b69",
    ),
}


def pinned(path):
    return RECORDS[path.relative_to(ROOT).as_posix()][0]


def recorder(path):
    """Verify the reader at this exact source path before using its old identity."""
    relative = path.relative_to(ROOT).as_posix()
    if not path.is_file() or path.is_symlink():
        raise ValueError("Missing or linked reader for " + relative)
    with path.open("rb") as stream:
        data = stream.read(2 * 1024 * 1024 + 1)
    if not data or len(data) > 2 * 1024 * 1024:
        raise ValueError("Invalid alpha.10 reader size for " + relative)
    actual = sha256(data).hexdigest()
    versions = RECORDS.get(relative)
    if versions is None:
        return actual
    recorded, reviewed = versions
    if actual != reviewed:
        raise ValueError("Unreviewed alpha.10 reader for " + relative)
    return recorded
