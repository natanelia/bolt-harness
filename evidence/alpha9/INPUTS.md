# Reproduce the alpha.9 input archive

The source of record is Git revision `f0a380a82617eeab424891ad8f1c5b3bd48b0e97`. The archive is data. Its 141 UTF-8 entries cover all 140 files staged by the six-target builder and the reviewed `scripts/smoke.sh`. The maintenance report binds all 109 checker inputs, the smoke script and original records. The 31 other entries let `--capture` compare historical guest, example and lane fixture files against the right revision.

Generate from the root of a trusted Bolt checkout with that commit present. Keep the compact sorted `{controller, source}` layout used for alpha.7. The captured run used Linux x86-64, Python 3.12.14 and zlib 1.3.2. Other gzip encoders may produce different bytes. Run this command to compare with the committed archive without overwriting it.

```sh
python3 -ISB - <<'PY'
import gzip, hashlib, io, json, subprocess, tarfile
from pathlib import Path
rev = "f0a380a82617eeab424891ad8f1c5b3bd48b0e97"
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
assert len(source) == 141
record = {"controller": rev, "source": source}
text = json.dumps(record, sort_keys=True, separators=(",", ":"))
packed = gzip.compress(text.encode("utf-8"), compresslevel=9, mtime=0)
print(hashlib.sha256(packed).hexdigest(), len(packed))
assert packed == Path("evidence/alpha9/inputs.json.gz").read_bytes()
PY
```

Expected SHA-256 is `e1ecfab1e072cb1d86aa6ed17f1780b61bcd78c9b01007571ec0395470bd0268` for 407,085 bytes. The audit checks this digest before decoding. The checker source identity is `fb1b9a69e843377a748be376a57b457bd98c32c800d1e74be4dcc62ebd19ed20`.
