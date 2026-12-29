"""Optional pinned data for the unsigned Linux companion. Nothing is fetched or executed."""
from hashlib import sha256
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import stat
from statistics import median_low
import tarfile

ROOT = Path(__file__).resolve().parent
MIB = 1 << 20
NAME = "Bolt-Local-0.3.0-alpha.12-linux-x86_64.tar.gz"
HASH = "374fc19ba8fa901f3e29dfe4161fa9b3523d2f371caae5d46270141dc38cbd49"
LANDINGS = {
    "3af8b2b9c43a1194a4b874e8ce9eba4210e3a709903a3849f00a7efc7e7a1087",
    "e0c36f74f0b8ee37677f0b6a26ec607fe582395b0a3c20713d137446dcf3d97e",
    "8147c4b3cbfb805fbf94eb2efaf9f94b169ca767194c3370517e07a2c3ff434d",
    "71b6441f76d906147f918d546f0b51864011bc0db4761787c745456ae0adf276",
}
RAW = "8e7c93beae9512cc12b032c83af94c8e2c16d0a68569d941b6b28f2c1dbbee5e"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def regular(path, maximum, pin=None):
    file = path.lstat()
    require(stat.S_ISREG(file.st_mode) and 0 < file.st_size <= maximum, "Unexpected input " + path.name)
    content = path.read_bytes()
    require(len(content) == file.st_size and (pin is None or sha256(content).hexdigest() == pin),
            "Changed input " + path.name)
    return content


def local_link(index):
    require(sha256(index).hexdigest() in LANDINGS, "New landing page needs a fresh review")
    links = [
        (b"or connect a local model.", b'or <a href="local.html"><u>use a local model on Linux</u></a>.'),
        (b'<a href="guest.html">', b'<a href="local.html">Bolt Local for Linux</a>\n          <a href="guest.html">'),
    ]
    for original, replacement in links:
        require(index.count(original) == 1, "Unrecognized landing page")
        index = index.replace(original, replacement)
    return index


def samples(raw):
    # Limit this download to the information needed to recompute the time and memory results.
    # No host pressure, disk identifiers, process IDs, paths, or prompts.
    require(sha256(raw).hexdigest() == RAW, "Unexpected measurement log")
    meta, *rows, _, _ = map(json.loads, raw.splitlines())
    require(meta["schema"] == "bolt.local-open/2" and meta["arch"] == "x86_64"
            and meta["options"] == dict(threads=2, guided=False, reuse_prefix=False, memory_mib=4096)
            and meta["cpus"] == [0, 1] and meta["seed"] == 834719 and "8573C" in meta["cpu"], "Unexpected launch configuration")
    require(meta["rounds"] == 100 and len(rows) == 101, "Incomplete launch pairs")
    output = [{key: meta[key] for key in ("kernel", "cpu", "arch", "cpus", "model", "model_bytes", "launcher",
                                         "control", "prepare_ns", "rounds", "python", "seed")}]
    output[0].update(schema="bolt.local.launch-summary/2", warmup_pair=0, options=meta["options"],
                     percentiles="nearest rank", command="start to prompt, no model request", source_sha256=RAW)
    for i, row in enumerate(rows):
        require(i == row["pair"] and sorted(row["order"]) == ["deferred", "direct"], "Unexpected launch order")
        safe = dict(pair=i, order=row["order"])
        for arm in row["order"]:
            v = row["results"][arm]
            safe[arm] = dict(ns=v["ns"], app_pss_kib=v["app"]["pss_kib"], peer_pss_kib=v["peer"]["pss_kib"])
        output.append(safe)
    return "".join(json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n" for row in output).encode()


def headline(data):
    """Publish the supervised prompt interval and simultaneous process PSS."""
    header, warm, *rows = map(json.loads, data.splitlines())
    require(warm["pair"] == 0 and [v["pair"] for v in rows] == list(range(1, 101)), "Missing launch pairs")
    require(type(header["prepare_ns"]) is int and header["prepare_ns"] > 0, "Missing setup duration")
    values = [v["deferred"] for v in rows]
    require(all(type(v[k]) is int and v[k] > 0 for v in values for k in ("ns", "app_pss_kib", "peer_pss_kib")),
            "Missing duration or memory")
    times = sorted(v["ns"] for v in values)
    pss = median_low(v["app_pss_kib"] + v["peer_pss_kib"] for v in values)
    return {"LOCAL_P50": f"{median_low(times)/1e6:.1f}", "LOCAL_P95": f"{times[94]/1e6:.1f}",
            "LOCAL_PSS": f"{pss/1024:.1f}", "LOCAL_SETUP": f"{header['prepare_ns']/1e9:.1f}"}


class Code(HTMLParser):
    def __init__(self):
        super().__init__()
        self.collect = False
        self.source = ""

    def handle_starttag(self, tag, attrs):
        if tag == "pre":
            self.collect = True

    def handle_endtag(self, tag):
        if tag == "pre":
            self.collect = False

    def handle_data(self, data):
        if self.collect:
            self.source += data


def overlay(source, bundle, evidence):
    require(bundle.name == NAME, "Unexpected companion name")
    archive = regular(bundle, 5*MIB, HASH)
    raw = regular(evidence, 128*1024, RAW)
    seen = False
    for name, data in source:
        if name == "index.html":
            require(not seen, "Duplicate index")
            seen = True
            data = local_link(data)
        yield name, data
    require(seen, "Missing index")
    check = f"{HASH}  {NAME}\n".encode()
    html = regular(ROOT/"local-template.html", 64*1024).decode()
    summary = samples(raw)
    for token, value in {**headline(summary), "LOCAL_BUNDLE": NAME, "LOCAL_DIGEST": HASH,
                         "LOCAL_SIZE": f"{len(archive)/MIB:.1f} MiB"}.items():
        require(html.count(token) == 1, "Missing companion metadata")
        html = html.replace(token, value)
    excerpt = Code()
    excerpt.feed(html)
    excerpt.close()
    # Authenticate first, then read one known member from the in-memory package.
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        expected = tar.extractfile(NAME.removesuffix(".tar.gz") + "/examples/checkout/shop/shipping.py").read()
        require((excerpt.source+"\n").encode() == expected, "Example differs from installed file")
    yield "local.html", html.encode()
    yield "local.js", regular(ROOT/"local-source.js", 32*1024)
    yield "local.css", regular(ROOT/"local-source.css", 32*1024)
    yield "downloads/"+NAME, archive
    yield "downloads/Bolt-Local-SHA256SUMS.txt", check
    yield "downloads/Bolt-Local-startup.jsonl", summary
