"""Start the pinned local peer with NymCode settings."""
import os
from pathlib import Path
import sys


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import peer

    key = os.environ.pop("NYMCODE_LOCAL_SECRET", "")
    if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
        raise SystemExit("Set a private, random NYMCODE_LOCAL_SECRET for NymCode and its peer.")
    os.environ["BOLT_LOCAL_SECRET"] = key
    peer.main()


if __name__ == "__main__":
    main()
