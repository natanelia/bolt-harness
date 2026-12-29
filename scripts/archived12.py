"""Match the alpha.12 checkout recorders to the readers that select their frozen source."""
from recorded_reader import verified

RECORDS = {
    "scripts/check_addon_repair.py": (
        "270380a3e1cc6ce7a957b75343276dfb9428c14ee4b13d329cbe495ff642c72d",
        "74ba53e4d50739361b9718f6cfe1aeb5026daebe9d1b8140d8b114b50c5278fe",
    ),
    "scripts/check_pricing12.py": (
        "ff1dc2d0bf68d422e8939212de3c3dba1a9352fd1583d274e26b084a106f8b61",
        "1acf5e3b1fe864d946524fcdd6e99ffe41456111cca7f864982d082d5ed97f65",
    ),
}


def recorder(path):
    return verified(path, RECORDS, "alpha.12")
