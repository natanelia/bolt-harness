"""Offline-only recorder identities in 97571bd and the corresponding reviewed readers.

The executable and checker are independently pinned by check_release11.
Use this table only for replay of alpha.11. Captures identify their own code.
"""
from recorded_reader import verified

RECORDS = {
    "scripts/revision3_cli.py": (
        "669fd1ae103417d12fe4fa5c40c169740fa4d0663fd43affe8d21f12eb71540f",
        "09098af12fde133dd81b6672ec7db5ac6507d26f76b892a01591e0e4166b7cda",
    ),
    # alpha.12 adds explicit Sandboxed and managed permission display checks.
    "scripts/check_chat_goal.py": (
        "9b7df9bc975e9517fbf8657ee5fa0ce7a65a4a310ded13e6f6b4e12518876556",
        "b7b8392623e392c8a49a33f02fcc924c0a0a6f3d9586c48500095301aba6f3f1",
    ),
    # Replay .11 from its immutable checker source on subsequent releases.
    "scripts/check_addon_repair.py": (
        "95737f9ca097a7447df67f93a4bbfdc60d2630dd9e1ce14ea12adbb25a6dfed7",
        "74ba53e4d50739361b9718f6cfe1aeb5026daebe9d1b8140d8b114b50c5278fe",
    ),
    # Only offline replay reads this map. New captures require matching sources.
    "scripts/check_pricing11.py": (
        "b965abbac17dfb6eac1a818713053b26bd3b96e19659b043863ee032a8949d12",
        "59c5d9ed2a1ed75252e7d22f305500d3d0d6a46babbf18ac99989e2960ce9185",
    ),
}


def recorder(path):
    return verified(path, RECORDS, "alpha.11")
