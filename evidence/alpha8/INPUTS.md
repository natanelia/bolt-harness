# Reproduce the alpha.8 input archive

The source of record is Git revision `0fe0e4bb0a255ea404045e65f1c5cfbbcdad477c`. The archive is data. Its 140 UTF-8 entries cover all 139 files staged by the six-target builder and the reviewed `scripts/smoke.sh`. The platform PIN still binds exactly the 109 checker inputs, smoke script and original records. The 30 other entries let `--capture` compare historical guest, example and lane fixture files against the right revision.

Generate from the root of a trusted Bolt checkout with that commit present. Keep the compact sorted `{controller, source}` layout used for alpha.7. The captured run used Linux x86-64, Python 3.12.14 and zlib 1.3.2. Other gzip encoders may produce different bytes. Run this command to compare with the committed archive without overwriting it.

```sh
python3 -ISB - <<'PY'
import gzip, hashlib, io, json, subprocess, tarfile
from pathlib import Path
rev = "0fe0e4bb0a255ea404045e65f1c5cfbbcdad477c"
paths = ["Cargo.toml", "Cargo.lock", "build.rs", "src", "crates", "guest",
         "examples", "tests/fixtures/lanes", "scripts/smoke.sh"]
data = subprocess.check_output(["git", "archive", "--format=tar", rev, *paths])
source = {}
with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as files:
    for entry in files:
        if entry.isdir():
            continue
        assert entry.isreg() and entry.name not in source
        source[entry.name] = files.extractfile(entry).read().decode("utf-8")
assert len(source) == 140
record = {"controller": rev, "source": source}
text = json.dumps(record, sort_keys=True, separators=(",", ":"))
packed = gzip.compress(text.encode("utf-8"), compresslevel=9, mtime=0)
print(hashlib.sha256(packed).hexdigest(), len(packed))
assert packed == Path("evidence/alpha8/inputs.json.gz").read_bytes()
PY
```

Expected SHA-256 is `beddb8b4ef3bc08da5f5477f5306e9148a639eae791032ca4cd0af43d95ae787` for 402,718 bytes. The audit checks this digest before decoding. The checker source identity is `b9c0419d70256e745f460fbee94b851ebfc97efab3aca91c2eec20a74765b8f4`. Retaining those checks allows future numbered development previews to carry alpha.8 observations without claiming the current binaries were measured.
