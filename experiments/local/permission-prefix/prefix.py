#!/usr/bin/env python3
"""One controller, every permission pair, optional offline one-token CPU replay."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import sys
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
from wire import (ACCESS, BINARY, CALLS, MEMORY, MODEL, PEER, ROOT, ROUTE, coordinates,
                  peer, presentations, require, sha)

INPUTS = (HERE, HERE.with_name("wire.py"), ROOT / "formal/check_permissions_runtime.py",
          *(ROOT / "scripts" / name for name in ("check_chat.py", "check_chat_export.py",
                                                "check_statusline.py", "compare.py", "measure_cli.py")))
# Identical in two independent scripted sessions on this controller.
ENVELOPE = "265f9c50164e892d5bb1dd38e1ec760838178d97045bb5d1cecbbb256efec602"
ARMS = ("cold", "retain")
FORGET = 2 * len(ROUTE)


def digest(x):
    return isinstance(x, str) and len(x) == 64 and set(x) <= set("0123456789abcdef")


def config(cpu=None, control=None, *, archived=False):
    if archived:
        from archived10 import recorder
        checksum = recorder
    else:
        checksum = sha
    require(checksum(Path(peer.__file__)) == PEER and sorted(zip(ROUTE, ROUTE[1:])) ==
            sorted((i, j) for i in "rysf" for j in "rysf"), "Changed peer or route")
    native = control is not None
    require((native and digest(control) and cpu in ([0, 1], [2, 3]) and all(type(c) is int for c in cpu))
            or (not native and cpu is None),
            "Wrong preflight or CPU pair")
    return dict(schema="bolt.permission-prefix/1", form="paired" if native else "scripted",
                drivers={str(path.relative_to(ROOT)): checksum(path) for path in INPUTS}, binary=BINARY, peer=PEER,
                model_identity=MODEL, scripted=control, route=ROUTE, after_forget=ACCESS[-1], cpu=cpu,
                decoder=(dict(runtime="llama-cpp-python 0.3.19 CPU", threads=2, batch_tokens=512, context=16384,
                              temperature=0, output_tokens=1, ttl_seconds=peer.PrefixSession.TTL,
                              address_mib=MEMORY, order=list(ARMS)) if native else None))


def common_tokens(previous, current):
    # llama-cpp-python 0.3.19 generate() always evaluates the last input token.
    n = 0
    for a, b in zip(previous, current[:-1]):
        if a != b:
            break
        n += 1
    return n


def one_token(cache):
    """Keep the production chat renderer, grammar and checked prefill callbacks.
    Bound the decoder to one token. The text never leaves the decoder adapter.
    """
    model = cache.model

    def prefill(request, checkpoint):
        model.checkpoint = checkpoint
        try:
            with cache.binding._utils.suppress_stdout_stderr(disable=False):
                result = model.create_chat_completion(
                    messages=[{"role": "user", "content": request["prompt"]}],
                    response_format={"type": "json_object", "schema": request["response_schema"]},
                    temperature=0, max_tokens=1)
        finally:
            model.checkpoint = None
        usage = result["usage"]
        require(usage["completion_tokens"] == 1 and usage["total_tokens"] == usage["prompt_tokens"] + 1
                and result["choices"][0]["finish_reason"] == "length", "Unexpected one-token stop")
        return dict(input_tokens=usage["prompt_tokens"], output_tokens=usage["completion_tokens"])

    return prefill


def evaluate(session, cache):
    """Measure the same in-memory requests in order with one model instance."""
    production_decide = cache.decide
    cache.decide = one_token(cache)
    reference = []
    try:
        for arm in ARMS:
            cache.clear()
            for i, request in enumerate(session.requests):
                if arm == "cold":
                    cache.clear()
                # Measure idle expiry separately from a changed permission,
                # and leave the original recheck inside infer() active.
                expired = cache.expiry is not None and cache.remaining() is None
                deadline = time.clock_gettime(time.CLOCK_BOOTTIME) + 150

                def checkpoint():
                    require(session.poll() is None and time.clock_gettime(time.CLOCK_BOOTTIME) < deadline,
                            "Controller gone or CPU request timed out")

                checkpoint()
                begin = time.perf_counter_ns()
                usage = cache.infer(request, checkpoint, session.pid, session.profile, session.key)
                elapsed = time.perf_counter_ns() - begin
                checkpoint()
                cache.retain()
                ids = tuple(map(int, cache.model.input_ids[:cache.retained]))
                if arm == "cold":
                    reference.append(ids)
                require(reference[i] == ids and len(ids) == usage["input_tokens"], "Prompt token mismatch")
                yield dict(index=i, arm=arm, elapsed_ns=elapsed, expired=expired,
                           common=common_tokens(reference[i-1] if i else (), ids),
                           evaluated=cache.evaluated, **usage)
    finally:
        cache.decide = production_decide
        cache.clear()


def integer(value, lo=0, hi=2**63-1):
    return type(value) is int and lo <= value <= hi


def encode(record):
    return (json.dumps(record, separators=(",", ":"), sort_keys=True, allow_nan=False) + "\n").encode()


def validate_requests(rows):
    require(len(rows) == CALLS, "Incomplete request set")
    for i, row in enumerate(rows):
        require(row["prefix"] == ENVELOPE and integer(row["prompt_bytes"], 1, 65536)
                and encode(row) == encode(dict(coordinates(i), prefix=row["prefix"],
                                               prompt_bytes=row["prompt_bytes"])), "Unexpected presentation")


def validate_evals(rows):
    require(len(rows) == 2 * CALLS, "Missing prompt measurement")
    for j, row in enumerate(rows):
        arm, i = ARMS[j // CALLS], j % CALLS
        n, hit = row["input_tokens"], row["cached_input_tokens"]
        expire, common = row["expired"], row["common"]
        require(set(row) == {"arm", "index", "elapsed_ns", "expired", "common", "evaluated", "input_tokens",
                             "output_tokens", "cached_input_tokens"} and row["arm"] == arm
                and integer(row["index"], i, i) and integer(row["elapsed_ns"], 1) and type(expire) is bool
                and integer(n, 1, 16383) and integer(row["output_tokens"], 1, 1)
                and integer(common, 1 if i else 0, min(rows[j-1]["input_tokens"], n-1) if i else 0)
                and (n, common) == (rows[i]["input_tokens"], rows[i]["common"]),
                "Unpaired decoder record or impossible prompt match")
        require((not expire or (arm == "retain" and i > 0))
                and integer(hit, 0, common) and integer(row["evaluated"], 1, n)
                and hit + row["evaluated"] == n
                and (not hit or (arm == "retain" and not expire and i not in (0, FORGET))),
                "Unaccounted prefill or ineligible reuse")


def category(i):
    if i == 0 or i == FORGET:
        return "initial" if i == 0 else "after_forget"
    if i % 2:
        return "within_task"
    return "reselected" if ACCESS[i//2] == ACCESS[i//2-1] else "changed"


def summary(requests, evaluations, native):
    validate_requests(requests)
    result = dict(pairs=len(ROUTE)-1, questions=len(ACCESS), scripted_requests=CALLS,
                  stable_envelopes=1, scopes=2, decoder_calls=len(evaluations))
    if not native:
        require(not evaluations, "Scripted controls cannot claim numerical reuse")
        return result
    validate_evals(evaluations)
    retained = evaluations[CALLS:]

    def totals(rows):
        eligible = [r for r in rows if not r["expired"] and r["index"] not in (0, FORGET)]
        return dict(requests=len(rows), expired=sum(r["expired"] for r in rows), eligible_requests=len(eligible),
                    hits=sum(r["cached_input_tokens"] > 0 for r in eligible),
                    input_tokens=sum(r["input_tokens"] for r in rows),
                    matched_tokens=sum(r["common"] for r in eligible),
                    cached_input_tokens=sum(r["cached_input_tokens"] for r in rows),
                    evaluated=sum(r["evaluated"] for r in rows))

    result.update(cold_ns=sum(r["elapsed_ns"] for r in evaluations[:CALLS]),
                  retain_ns=sum(r["elapsed_ns"] for r in retained), retain=totals(retained),
                  breakdown={group: totals([r for r in retained if category(r["index"]) == group])
                             for group in ("initial", "changed", "reselected", "within_task", "after_forget")})
    return result


def audit(path, scripted=False, control=None):
    chain = hashlib.sha256()
    with path.open("rb") as stream:
        def take(final=False):
            raw = stream.readline(8193)
            require(0 < len(raw) <= 8192, "Missing or oversized record")
            row = peer.strict_object(raw)
            require(encode(row) == raw, "Noncanonical or ambiguous evidence")
            if not final:
                chain.update(raw)
            return row

        header = take()
        native = header["config"]["form"] == "paired"
        cfg = config(header["config"]["cpu"], header["config"]["scripted"],
                     archived=sha(peer.__file__) != PEER)
        require(encode(header) == encode(dict(config=cfg)) and native == bool(cfg["decoder"])
                and (not scripted or not native) and (control is None or cfg["scripted"] == control),
                "Different driver, preflight or decoder")
        requests = [take() for _ in range(CALLS)]
        if native:
            setup = take()
            require(set(setup) == {"setup_ns"} and integer(setup["setup_ns"], 1), "Missing setup time")
        evaluations = [take() for _ in range(2 * CALLS)] if native else []
        result = summary(requests, evaluations, native)
        end = take(True)
        require(encode(end) == encode(dict(summary=result, digest=chain.hexdigest())) and not stream.read(1),
                "Changed or trailing evidence")
        return dict(form=cfg["form"], **result, **(setup if native else {}))


def capture(path, binary, gguf, control):
    require(sys.flags.isolated and sys.dont_write_bytecode and sys.platform == "linux"
            and os.uname().machine == "x86_64", "Use isolated Python -IB on Linux x86-64")
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    cpu = sorted(os.sched_getaffinity(0)) if gguf else None
    cfg = config(cpu, control)
    if gguf:
        require(sha(gguf) == MODEL, "Unexpected model")
        os.environ.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="2")
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY << 20, MEMORY << 20))
    chain = hashlib.sha256()
    with path.open("xb") as stream:
        def emit(row):
            encoded = encode(row)
            stream.write(encoded)
            stream.flush()
            chain.update(encoded)

        emit(dict(config=cfg))
        with presentations(binary) as session:
            requests, evaluations = session.rows, []
            validate_requests(requests)
            for request in requests:
                emit(request)
            if gguf:
                begin = time.perf_counter_ns()
                identity, cache = peer.llama_backend(gguf, threads=2, batch_tokens=512, reuse_prefix=True)
                require(identity == MODEL, "Model changed before load")
                emit(dict(setup_ns=time.perf_counter_ns() - begin))
                for row in evaluate(session, cache):
                    evaluations.append(row)
                    emit(row)
                    print(row["arm"], row["index"]+1, "/", CALLS, flush=True)
        require(config(cpu, control) == cfg and (not gguf or sha(gguf) == MODEL), "Input drift")
        emit(dict(summary=summary(requests, evaluations, bool(gguf)), digest=chain.hexdigest()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--capture", type=Path)
    action.add_argument("--audit", type=Path)
    for flag in ("binary", "gguf", "scripted"):
        parser.add_argument("--" + flag, type=Path)
    args = parser.parse_args()
    if args.capture and (not args.binary or bool(args.gguf) != bool(args.scripted)):
        parser.error("Use --binary alone for preflight. Add --gguf and --scripted for the paired capture.")
    if args.audit and (args.binary or args.gguf):
        parser.error("Audit does not launch a controller or use a model.")
    control = None
    if args.scripted:
        audit(args.scripted, scripted=True)
        control = sha(args.scripted)
    if args.capture:
        capture(args.capture, args.binary.resolve(strict=True),
                args.gguf.resolve(strict=True) if args.gguf else None, control)
    print(json.dumps(audit(args.capture or args.audit, control=control), sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Library and terminal errors can contain request or response text.
        trace = exc.__traceback__
        location = ""
        while trace is not None:
            path = Path(trace.tb_frame.f_code.co_filename)
            if path.parent == HERE.parent:
                location = f"{path.name} line {trace.tb_lineno}"
            trace = trace.tb_next
        raise SystemExit(f"Prefix observation failed at {location} ({type(exc).__name__}).") from None
