#!/usr/bin/env python3
"""Local interoperability test using Codex's experimental app-server protocol.

Creates a temporary Codex home. The client only opens an ephemeral thread and
calls Bolt's local MCP server. There is no turn/start or authentication request.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
from queue import Empty, Queue
import shutil
import subprocess
import tempfile
import threading
import time


def require(ok, why):
    if not ok:
        raise RuntimeError(why)


class Peer:
    def __init__(self, p):
        self.p = p
        self.queue = Queue(maxsize=128)
        self.seq = 0
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        while True:
            line = self.p.stdout.readline(2*1024*1024)
            if not line or not line.endswith(b"\n"):
                self.queue.put(None)
                return
            self.queue.put(line)

    def send(self, message):
        self.p.stdin.write((json.dumps(message)+"\n").encode())
        self.p.stdin.flush()

    def rpc(self, method, **kwargs):
        require(method in {"initialize", "thread/start", "mcpServerStatus/list", "mcpServer/tool/call"},
                "Unexpected Codex method")
        self.seq += 1
        self.send({"jsonrpc":"2.0", "id": self.seq, "method": method, "params": kwargs})
        end = time.monotonic()+30
        while True:
            try:
                data = self.queue.get(timeout=max(0,end-time.monotonic()))
            except Empty as err:
                raise RuntimeError("Timeout in "+method) from err
            require(data is not None, "Incomplete response to "+method)
            msg = json.loads(data)
            if "id" not in msg:
                continue
            require(msg["id"] == self.seq and "method" not in msg, "Unexpected RPC or request ID")
            if "error" in msg:
                raise RuntimeError(f"{method} failed with code {msg['error']['code']}")
            return msg["result"]

    def tool(self, thread, name, **args):
        response = self.rpc("mcpServer/tool/call", threadId=thread, server="bolt", tool=name, arguments=args)
        require(not response.get("isError"), "Local tool failed")
        data = json.loads(response["content"][0]["text"])
        require("events" in data and data["events"], "MCP request refused")
        return data["events"]


def exercise(peer, base, sample=None):
    peer.rpc("initialize", clientInfo={"name":"bolt_local_test", "version":"1.0.0"},
             capabilities={"experimentalApi":True})
    peer.send({"jsonrpc":"2.0","method":"initialized"})
    status = peer.rpc("mcpServerStatus/list", serverName="bolt", detail="full")
    entry, = [d for d in status["data"] if d["name"] == "bolt"]
    tools = sorted(entry["tools"])
    required = ["bolt_change", "bolt_discover", "bolt_finish", "bolt_inspect", "bolt_run", "bolt_start"]
    require(tools == required, "Unexpected Bolt tool inventory")
    if sample is None:
        print("Codex discovered all six Bolt MCP tools.", flush=True)
    else:
        sample["discovered_ns"] = time.monotonic_ns()
    session = peer.rpc("thread/start", cwd=str(base), ephemeral=True, sandbox="read-only", approvalPolicy="never")
    thread = session["thread"]["id"]
    if sample is not None:
        sample["ready_ns"] = time.monotonic_ns()
        sample["roundtrips_us"] = []
    calls = []

    def call(name, **args):
        sent = time.monotonic_ns()
        events = peer.tool(thread,name,**args)
        if sample is not None:
            sample["finish_ns"] = time.monotonic_ns()
            sample["roundtrips_us"].append((sample["finish_ns"]-sent)//1000)
        calls.append((name,events))
        return events

    start = call("bolt_start",goal="Use metre for the unit",mode="fix")
    require(start[0]["event"]=="plan" and start[-1]["event"]=="decision_required","Task did not open")
    inspected = call("bolt_inspect",path="units.ts",start=1,end=0,query="")
    first = inspected[0]["result"]
    require(first["editable"] and '"meter"' in first["text"],"Incorrect source")
    attempt = call("bolt_change",base=first["base"],edits=[dict(span=first["span"],old="meter",new="metres")])
    response, = [e["result"] for e in attempt if e.get("op") == "change"]
    require(response["check"]["failures"] == ["unit"], "Wrong candidate was not rejected")
    fresh, = response["fresh"]
    final = call("bolt_change",base=fresh["base"],edits=[dict(span=fresh["span"],old="metres",new="metre")])
    require(final[-1]["event"]=="terminal" and final[-1]["status"]=="verified","Missing checked patch")
    receipt = final[-1]["receipt"]
    require(receipt["usage"]["decisions"]==3 and receipt["usage"]["edits"]==2
            and receipt["usage"]["checks"]==3 and receipt["usage"]["codex_invocations"]==0
            and not receipt["host_changes"] and not receipt["unresolved_effects"],"Unexpected effects")
    observations = [e["data"] for _,batch in calls for e in batch if e.get("operation") == "evidence"]
    require([x["failures"] for x in observations] == [[],["unit"],[]]
            and all(not x["skips"] and x["total"] == 3 for x in observations)
            and observations[-1] == receipt["after"] and observations[0] == receipt["before"]
            and not receipt["usage"]["api_key_calls"], "Changed or missing evidence")
    if sample is not None:
        sample["observable"] = [x["observed_digest"] for x in observations]
        sample["receipt"] = receipt
        # Read the client counter after the terminal event. It describes one
        # process, excluding Bolt and other descendants. It can be unavailable.
        sample["client_hwm_kib"] = None
        if os.name == "posix" and Path("/proc/self/status").exists():
            try:
                fields = Path(f"/proc/{peer.p.pid}/status").read_text().splitlines()
                marked = next((line for line in fields if line.startswith("VmHWM:")), None)
                if marked and marked.split()[-1] == "kB":
                    sample["client_hwm_kib"] = int(marked.split()[1])
            except (OSError, ValueError):
                pass
    return {"schema":"bolt.codex-client/1","tools":tools, "sequence":[name for name,_ in calls],
            "provider":"session","inference_requested":False,"credentials_supplied":False,
            "task_status":receipt["status"],"case_count":receipt["after"]["total"],
            "edits":receipt["usage"]["edits"], "decisions":receipt["usage"]["decisions"],
            "first_failure":response["check"]["failures"],"checks":receipt["usage"]["checks"],
            "checkout_changed":False,"checker":receipt["checker"]}


def probe(exe, binary, sample=None):
    """Start a private, disposable client. No method to initiate inference is permitted."""
    with tempfile.TemporaryDirectory(prefix="bolt-codex-") as tmp:
        base = Path(tmp).resolve()
        project = base/"code"
        project.mkdir()
        home = base/"codex-home"
        home.mkdir()
        original = b'export const unit = "meter";\nexport const scale = 100;\n'
        (project/"units.ts").write_bytes(original)
        checks = base/"cases.json"
        cases = [dict(name=n,path="units.ts",literal=q,before=b,after=a) for n,q,b,a in
                 [("unit",'"metre"',0,1),("old",'"meter"',1,0),("scale","100",1,1)]]
        checks.write_text(json.dumps(dict(kind="text",cases=cases)),encoding="utf-8")
        env = dict(HOME=str(base),CODEX_HOME=str(home),PATH=os.defpath,LANG="C",NO_COLOR="1")
        if os.name == "nt":
            env.update(SystemRoot=os.environ["SystemRoot"],TEMP=str(base),TMP=str(base),USERPROFILE=str(base))
        version = subprocess.check_output([exe,"--version"],cwd=base,env=env,stderr=subprocess.DEVNULL,
                                          timeout=8,text=True).strip()
        require(version.startswith("codex-cli "), "Unexpected Codex CLI")
        argv = ["mcp", "--base", str(project), "--state", str(base/"state"), "--scope",".","--contract",str(checks)]
        server = "mcp_servers.bolt={command="+json.dumps(str(binary))+",args="+json.dumps(argv)+"}"
        cmd = [exe,"--no-daemon","app-server","--stdio","-c",server,"-c","analytics.enabled=false",
               "-c","feedback.enabled=false","--disable","apps","--disable","plugins","--disable","hooks",
               "--disable","multi_agent","--enable","skip_host_skill_discovery"]
        if sample is not None:
            sample["start_ns"] = time.monotonic_ns()
        p = subprocess.Popen(cmd,cwd=base,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        try:
            report = exercise(Peer(p),base,sample)
        finally:
            p.stdin.close()
            try:
                p.wait(timeout=7)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        if sample is not None:
            sample["exit_ns"] = time.monotonic_ns()
            require(p.returncode == 0, "Client did not exit cleanly")
        require((project/"units.ts").read_bytes()==original and list(project.iterdir())==[project/"units.ts"],
                "Unexpected source change")
        report.update(codex=version,binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest())
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path,help="Trusted path to bh")
    parser.add_argument("--codex",type=Path,default=shutil.which("codex"),help="Trusted path to the native Codex CLI")
    parser.add_argument("--out",type=Path)
    args = parser.parse_args()
    require(args.codex, "Codex is unavailable")
    exe, binary = Path(args.codex).resolve(strict=True), args.binary.resolve(strict=True)
    report = probe(exe,binary)
    data=json.dumps(report,indent=2,sort_keys=True)
    print(data)
    if args.out:
        with args.out.open("x",encoding="utf-8",newline="\n") as f:
            f.write(data+"\n")


if __name__ == "__main__":
    main()
