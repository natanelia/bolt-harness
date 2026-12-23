"""Time the official app-server's local file transport with an empty profile. No turn or login."""
import base64
import shutil
import subprocess
import time
from pathlib import Path

from search_fixtures import HIT, LINE, LINE_BYTES, PATTERN, require
from search_sessions import encode, read_json


class Files:
    def __init__(self,exe,project,env,paths):
        self.project=project
        self.seq=0
        self.paths = paths
        self.rg = Path(shutil.which("rg",path=env["PATH"])).resolve(strict=True)
        command = [exe,"--no-daemon","app-server","--stdio","-c","analytics.enabled=false",
                   "-c","feedback.enabled=false","--disable","apps","--disable","plugins",
                   "--disable","hooks","--disable","multi_agent","--enable","skip_host_skill_discovery"]
        self.p = subprocess.Popen(command,cwd=project,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL)

    def rpc(self,method,**params):
        require(method in ("initialize","fs/readFile","command/exec"),"Operation not permitted")
        self.seq+=1
        message=encode(dict(jsonrpc="2.0",method=method,id=self.seq,params=params))
        start=time.monotonic_ns()
        self.p.stdin.write(message)
        self.p.stdin.flush()
        while True:
            row=read_json(self.p)
            if "id" not in row:
                continue
            require(row["id"]==self.seq and "result" in row and "method" not in row,
                    f"Invalid response to {method}: {row.get('error',{}).get('code')}")
            return row["result"],start

    def initialize(self):
        self.rpc("initialize",clientInfo=dict(name="bolt_files_lab",version="1.0.0"))
        self.p.stdin.write(encode(dict(jsonrpc="2.0",method="initialized")))
        self.p.stdin.flush()

    def search(self):
        # Only this trusted system executable with the constant comparison query.
        r,start=self.rpc("command/exec",command=[str(self.rg),"--no-config","--no-ignore","--hidden",
                         "-nHF","--no-heading","--color","never","-j1","--",PATTERN,"."],
                         sandboxPolicy=dict(type="readOnly",networkAccess=False),
                         cwd=str(self.project),timeoutMs=7000)
        ns=time.monotonic_ns()-start
        require(r["exitCode"]==0 and not r["stderr"] and
                r["stdout"].removeprefix("./")==f"{HIT}:{LINE}:"+LINE_BYTES.decode(),
                "Unexpected command output "+r["stderr"][:100])
        return ns

    def read(self,path):
        r,start=self.rpc("fs/readFile",path=str(self.paths[path]))
        body=base64.b64decode(r["dataBase64"],validate=True)
        return body,time.monotonic_ns()-start
