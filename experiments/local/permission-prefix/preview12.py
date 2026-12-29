#!/usr/bin/env python3
"""Run the same permission and local token replay with the alpha.12 client.

This entry point always runs in its own isolated process. Include it among
the recorded inputs so a control cannot be relabelled across versions.
"""
from pathlib import Path
import sys

HERE = Path(__file__).resolve()
BINARY = "e56e8fb49107254e050e156acaf050557b72605fad692c7d255b8e1ef2ecf0f4"
PEER = "dbe827527d3f0f05191ef0d0e5703ea3f7e382ba8abeea07dea44444c937da48"


if __name__ == "__main__":
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Use python3 -IB to capture or python3 -ISB to audit.")
    sys.path.insert(0, str(HERE.parent))
    import wire
    wire.BINARY, wire.PEER = BINARY, PEER
    import prefix
    prefix.INPUTS += (HERE,)
    try:
        # Never take the archived10 fallback for this release. The live
        # backend and the ordered command schema must both match.
        prefix.require(prefix.sha(wire.peer.__file__) == PEER, "Wrong peer")
        prefix.main()
    except Exception as exc:
        trace = exc.__traceback__
        where = HERE.name
        while trace is not None:
            path = Path(trace.tb_frame.f_code.co_filename)
            if path.parent == HERE.parent:
                where = f"{path.name} line {trace.tb_lineno}"
            trace = trace.tb_next
        raise SystemExit(f"Prefix observation failed at {where} ({type(exc).__name__}).") from None
