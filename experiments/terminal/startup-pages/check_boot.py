"""Static check for the Linux musl entry placement experiment. Run from Bolt's source root."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path.cwd() / "scripts"))
from package import linux_profile, require


def inspect(path):
    data = path.read_bytes()
    arm = struct.unpack_from("<H", data, 18)[0] == 183
    linux_profile(data, arm)
    entry, program, sections, _, _, _, count, stride, total, names = struct.unpack_from(
        "<QQQIHHHHHH", data, 24)
    require(stride == 64 and names < total and sections + 64 * total <= len(data), "ELF section table")
    rows = [struct.unpack_from("<IIQQQQIIQQ", data, sections + 64*i) for i in range(total)]
    strings = rows[names][4]
    by_name = {data[strings + r[0]:data.index(b"\0", strings + r[0])].decode(): r for r in rows}
    region, text = by_name[".bolt_interactive"], by_name[".text"]
    headers = [struct.unpack_from("<IIQQQQQQ", data, program + 56*i) for i in range(count)]
    require(any(r[0] == 0x6474e552 and r[1] == 4 and r[6] > 0 for r in headers), "Missing GNU_RELRO")
    require(region[2] == text[2] == 6, "Entrypoint and default text must be allocated and executable")
    for block in (region, text):
        require(any(h[:2] == (1, 5) and h[3] <= block[3] and h[3] + h[5] >= block[3] + block[5]
                    and h[3] - h[2] == block[3] - block[4] for h in headers),
                "A code section is outside the RX segment")
    return dict(machine="arm64" if arm else "x86_64", sha256=hashlib.sha256(data).hexdigest(),
                file_bytes=len(data), load_flags=[h[1] for h in headers if h[0] == 1],
                entry_section=next((k for k, r in by_name.items() if r[3] <= entry < r[3] + r[5]), None),
                interactive_bytes=region[5], default_text_bytes=text[5])


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("control", type=Path)
parser.add_argument("trial", type=Path, nargs="?")
args = parser.parse_args()
base = inspect(args.control)
print(json.dumps(dict(control=base)))
if args.trial:
    trial = inspect(args.trial)
    gain = trial["interactive_bytes"] - base["interactive_bytes"]
    loss = base["default_text_bytes"] - trial["default_text_bytes"]
    print(json.dumps(dict(trial=trial, interactive_gain=gain, text_loss=loss)))
    require((base["machine"], base["load_flags"]) == (trial["machine"], trial["load_flags"]),
            "Target or segment permissions changed")
    require(base["entry_section"] == ".text" and trial["entry_section"] == ".bolt_interactive",
            "Expected CRT entry move")
    require(gain >= 16384 and abs(gain - loss) < 4096,
            "No clear group movement. Inspect the map before attributing a result.")
