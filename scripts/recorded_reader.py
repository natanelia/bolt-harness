"""Match a historical recorder only to its reviewed reader at the same path."""
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def verified(path, versions, version, *, root=ROOT):
    relative = path.relative_to(root).as_posix()
    if not path.is_file() or path.is_symlink() or path.resolve() != path:
        raise ValueError("Missing or linked reader for " + relative)
    with path.open("rb") as stream:
        data = stream.read(2 * 1024 * 1024 + 1)
    if not data or len(data) > 2 * 1024 * 1024:
        raise ValueError(f"Invalid {version} reader size for " + relative)
    actual = sha256(data).hexdigest()
    pair = versions.get(relative)
    if pair is None:
        return actual
    recorded, reviewed = pair
    if actual != reviewed:
        raise ValueError(f"Unreviewed {version} reader for " + relative)
    return recorded
