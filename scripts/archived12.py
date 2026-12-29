"""Match the alpha.12 checkout recorders to the readers that select their frozen source."""
from recorded_reader import verified

RECORDS = {
    "scripts/check_pricing11.py": (
        "3c05351ebd8b406f18dabc05602388930fce73c116256b8429e11369b2be2053",
        "59c5d9ed2a1ed75252e7d22f305500d3d0d6a46babbf18ac99989e2960ce9185",
    ),
    "scripts/check_addon_repair.py": (
        "270380a3e1cc6ce7a957b75343276dfb9428c14ee4b13d329cbe495ff642c72d",
        "74ba53e4d50739361b9718f6cfe1aeb5026daebe9d1b8140d8b114b50c5278fe",
    ),
    "scripts/check_pricing12.py": (
        "ff1dc2d0bf68d422e8939212de3c3dba1a9352fd1583d274e26b084a106f8b61",
        "5b2d820de9745f6046ee66fca9db487e11c74fea5a51251ebb3cf6b46ee7422c",
    ),
}


def recorder(path):
    return verified(path, RECORDS, "alpha.12")
