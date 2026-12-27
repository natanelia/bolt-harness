#!/usr/bin/env python3
"""Exercise direct ChatGPT sign-in without a CLI, real credentials or external services."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import errno
import fcntl
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import pty
import re
import select
import signal
import subprocess
import sys
import tempfile
import termios
import threading
import time
from urllib.parse import urlsplit, urlencode

from compare import ROOT, require, sha

FIXTURES = ROOT/"tests/fixtures"
sys.path.insert(0,str(FIXTURES))
from chatgpt_server import (CLIENT, ISSUER, KEYS_PATH, MODEL, MODELS, RESOURCE, RESPONSES,
                            REVOKE, SCOPE, SECRET, TOKEN_PATH, Service, unique)

PASSPHRASE = b"fixture-only unlock phrase"
LOGIN = ["login","--no-browser","--passphrase"]
MODEL_ARGS = ["--json","--model",MODEL,"--file","names.ts","--focus","names.ts","--max-decisions","1"]
FIX = ["fix","Use Gray in the label",*MODEL_ARGS,"--contract","cases.json"]
ASK = ["ask","Locate the label","--json","--model",MODEL,"--read","names.ts","--max-decisions","2"]
MARK = "provider::chatgpt::isolated_broker_process"
AUTH = [TOKEN_PATH,KEYS_PATH]


def callback(server,link,mode,returning):
    url = urlsplit(link)
    q = unique(url.query)
    require(url.scheme+"://"+url.netloc+url.path==ISSUER+"/api/accounts/authorize" and not url.fragment
            and q["client_id"]==(CLIENT if returning else "dynamic_agent_client")
            and q["response_type"]=="code" and q["resource"]==RESOURCE
            and q["code_challenge_method"]=="S256" and q["scope"]==SCOPE
            and q.get("agent_name_hint")== (None if returning else "Bolt")
            and not any(k in q for k in ("client_secret","access_token","id_token_hint","refresh_token"))
            and q.get("prompt")==("consent" if mode=="enable" else None),
            "Incorrect authorization request")
    require(re.fullmatch(r"urn:uuid:[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
                         q["ext_agent_host_id"]),"Invalid stable host identifier")
    if server.host_id:
        require(q["ext_agent_host_id"]==server.host_id,"Unstable host identifier")
    for field in ("state","nonce","code_challenge"):
        require(re.fullmatch("[a-zA-Z0-9_-]{43}",q[field]) and
                (server.attempt is None or server.attempt[field]!=q[field]),"Repeated or missing OAuth random value")
    server.attempt=q
    server.host_id=q["ext_agent_host_id"]
    server.code="fixture-authorization-code-"+q["state"][:6]
    dest=urlsplit(q["redirect_uri"])
    require(dest.hostname=="127.0.0.1" and dest.port and dest.path=="/auth/callback"
            and dest.scheme=="http" and not dest.query,"Unexpected callback origin")
    def post(params,status,host=None,extra=""):
        conn=HTTPConnection("127.0.0.1",dest.port,timeout=5)
        try:
            conn.request("GET",dest.path+"?"+urlencode(params)+extra,headers={"Host":host or dest.netloc})
            r=conn.getresponse()
            checkbody=r.read()
            require(r.status==status and r.getheader("Cache-Control")=="no-store" and
                    q["state"].encode() not in checkbody and server.code.encode() not in checkbody,"Bad callback reply")
        finally:
            conn.close()
    fields={"state":q["state"],"code":server.code}
    if not returning and mode!="no_client":
        fields["client_id"]=CLIENT
    if mode=="wrong_client":
        fields["client_id"]="oaiapp_different"
    if mode=="wrong_issuer":
        fields["iss"]="https://example.invalid"
    if mode=="denied":
        fields["error"]="access_denied"
    post(dict(fields,state="stale"),400)
    post(fields,400,host="invalid.test")
    post(fields,400,extra="&state=duplicate")
    post(fields,400 if mode in ("denied","no_client","wrong_client","wrong_issuer") else 200)


def controlling_terminal():
    os.setsid()
    fcntl.ioctl(0,termios.TIOCSCTTY,0)


def interact(command,env,cwd,server,mode,returning,can_auth,wrong_phrase,barrier=None,deadline_seconds=30,
             on_notice=None):
    master,slave=pty.openpty()
    try:
        proc=subprocess.Popen(command,cwd=cwd,env=env,stdin=slave,stdout=slave,stderr=slave,
                              preexec_fn=controlling_terminal)
    except BaseException:
        os.close(master)
        raise
    finally:
        os.close(slave)
    data=bytearray()
    responded=sent=0
    noticed=0
    deadline=time.monotonic()+deadline_seconds
    try:
        while True:
            readable,_,_=select.select([master],[],[],max(0,deadline-time.monotonic()))
            require(readable,"Stalled terminal in "+mode)
            try:
                block=os.read(master,4096)
            except OSError as e:
                if e.errno==errno.EIO:
                    break
                raise
            if not block:
                break
            received=time.monotonic_ns() if on_notice is not None else 0
            data.extend(block)
            require(len(data)<128*1024,"Unexpected terminal volume")
            if on_notice is not None and b"\n" in block:
                # Expose only a timestamp for a complete line, never account input.
                finished=data.rsplit(b"\n",1)[0]
                count=finished.count(b'"operation":"receiving"')+finished.count(b"Receiving   ChatGPT")
                if count>noticed:
                    on_notice(received)
                    noticed=count
            prompts=sum(data.count(k) for k in (b"ChatGPT password): ",b"Repeat the local passphrase: ",
                                                b"Unlock the local Bolt vault: "))
            if prompts>sent:
                require(prompts<=2,"Excessive local prompts")
                while termios.tcgetattr(master)[3]&termios.ECHO:
                    require(time.monotonic()<deadline,"Prompt left echo enabled")
                    time.sleep(0.001)
                if barrier:
                    barrier.wait(timeout=12)
                if mode=="prompt_cancel":
                    proc.send_signal(signal.SIGINT)
                elif mode!="prompt_timeout":
                    os.write(master,(b"other test phrase" if wrong_phrase else PASSPHRASE)+b"\n")
                sent+=1
            auth=re.search(rb"https://auth\.openai\.com/api/accounts/authorize\?[^\r\n]+\r?\n",data)
            if auth and not responded:
                responded+=1
                if mode=="cancel":
                    proc.send_signal(signal.SIGINT)
                elif mode!="timeout":
                    require(can_auth or mode in ("denied","no_client"),"Live exchange forbidden")
                    callback(server,auth[0].strip().decode(),mode,returning)
        status=proc.wait(timeout=4)
        if sent:
            require(termios.tcgetattr(master)[3]&termios.ECHO,"Did not restore terminal echo in "+mode)
        require(SECRET.encode() not in data and PASSPHRASE not in data
                and b"fixture-authorization-code-" not in data,"Leaked credential or terminal input")
        events=[json.loads(line) for line in data.splitlines() if line.startswith(b'{"')]
        return status,events,responded
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid,signal.SIGKILL)
            proc.wait()
        os.close(master)


def exercise(binary,unit,server,root):
    work=root/"checkout"
    home=root/"home"
    state=root/"state"
    for p in (home,work,root/"empty"):
        p.mkdir(mode=0o700)
    (root/"temporary-fixture").touch()
    src=b'export const label = "Grey";\nexport const saved = 42;\n'
    (work/"names.ts").write_bytes(src)
    (work/"excluded.ts").write_text("secret-fixture")
    cases=[dict(name=k,path="names.ts",literal=t,before=b,after=a) for k,t,b,a in
           (("old","Grey",1,0),("new","Gray",0,1),("keep","saved",1,1))]
    (work/"cases.json").write_text(json.dumps(dict(kind="text",cases=cases)))
    env=dict(HOME=str(home),PATH=str(root/"empty"),LANG="C",LC_ALL="C",CODEX_HOME=str(work/".codex"),
             OPENAI_API_KEY=SECRET+"unused",CODEX_API_KEY=SECRET+"unused",HTTPS_PROXY="http://127.0.0.1:1",
             OPENAI_BASE_URL="http://127.0.0.1:1",BROWSER="/missing")
    results={}

    def one(mode,args,rc,calls=(),*,returning=False,production=False,wrong_phrase=False):
        server.calls.clear()
        server.mode=mode
        flags=["--state",str(state),*args]
        if production:
            command=[binary,*flags]
            run_env=env
        else:
            command=[unit,"--ignored","--exact",MARK,"--nocapture"]
            run_env=dict(env,BOLT_UNIT_ARGS=json.dumps(["bh",*flags]),BOLT_UNIT_PORT=str(server.server_port))
        code,events,browser=interact(command,run_env,work,server,mode,returning,not production,wrong_phrase)
        require(code==rc and server.calls==list(calls) and not server.failed,
                f"{mode} failed with {code}, calls={server.calls}, peer={server.failed}")
        row=dict(exit=code,calls=server.calls.copy(),browser=browser,release=production)
        require(mode not in results,"Repeated test ID")
        results[mode]=row
        if "--json" in args:
            require(events and events[-1]["exit"]==rc and sum(e["event"]=="terminal" for e in events)==1,
                    "Missing single terminal event for "+mode)
            row["status"]=events[-1]["status"]
        print(mode,code,len(server.calls),"local calls",flush=True)
        return events

    first=one("status",["login","status","--json"],4,production=True)[-1]["result"]
    require(first["login"]=="signed_out" and first["direct"] and not first["codex_cli"]
            and not first["inference"] and first["credential_owner"]=="bolt" and not state.exists()
            and not (home/".bolt-auth").exists(),"Unexpected local state")
    one("prompt_cancel",LOGIN,130,production=True)
    one("prompt_timeout",[*LOGIN,"--timeout","1"],3,production=True)
    one("denied",LOGIN,4,production=True)
    one("no_client",LOGIN,4,production=True)
    one("cancel",LOGIN,130,production=True)
    one("timeout",[*LOGIN,"--timeout","3"],3,production=True)
    if unit:
        one("wrong_issuer",LOGIN,4)
        for mode in ("wrong_nonce","wrong_signature","other_audience","expired_identity","bad_issuer"):
            one(mode,LOGIN,4,AUTH)
        one("first",LOGIN,0,AUTH)
        initial = (home/".bolt-auth/profile-default.json").read_bytes()
        one("reuse",LOGIN,0)
        one("wrong_client",[*LOGIN,"--reauthorize"],4,returning=True)
        one("wrong_account",[*LOGIN,"--reauthorize"],4,AUTH,returning=True)
        require(initial==(home/".bolt-auth/profile-default.json").read_bytes(),"Replaced existing registration")
        saved=one("stored",["login","status","--json"],0,production=True)[-1]["result"]
        require(saved["login"]=="chatgpt" and saved["protection"]=="passphrase","Wrong local status")
        one("vault_locked",["models","--json"],2,wrong_phrase=True)
        one("unlock_logout",["logout","--json"],2,wrong_phrase=True)
        profile=home/".bolt-auth/profile-default.json"
        require(initial==profile.read_bytes(),"Locked logout destroyed credentials")
        damaged=json.loads(initial)
        damaged["session"]["expires"]+=10
        profile.write_text(json.dumps(damaged))
        one("tamper",["models","--json"],2)
        profile.write_bytes(initial)
        alt=home/".bolt-auth/profile-alt.json"
        alt.write_bytes(initial)
        alt.chmod(0o600)
        one("moved",["models","--json","--account","alt"],2)
        alt.unlink()
        one("other",["models","--json","--account","alt"],4)
        catalog=one("catalog",["models","--json"],0,[MODELS])[-1]["result"]
        require(catalog["models"]==[dict(slug=MODEL,display_name="Fixture")],"Hidden model displayed")
        probe=one("doctor",["doctor","--live","--probe-chatgpt","default","--json"],0,[MODELS])[-1]["result"]
        require(probe==dict(route="chatgpt",account="default",catalog="available",visible_models=1,
                entitlement="unknown",inference=False,project_bytes=0),"A catalog cannot prove inference entitlement")
        for bad in ("duplicate_models","ambiguous_catalog","unsafe_catalog"):
            one(bad,["doctor","--live","--probe-chatgpt","default","--json"],4,[MODELS])
        answer=one("ask",ASK,0,[RESPONSES,RESPONSES])[-1]["receipt"]
        usage=answer["usage"]
        require(len(answer["references"])==1 and usage["chatgpt_requests"]==usage["reported_turns"]==2
                and not usage["codex_invocations"] and not usage["api_key_calls"]
                and usage["cached_input_tokens"]==10 and usage["input_tokens"]==168
                and usage["new_input_tokens"]==158 and usage["reasoning_tokens"]==6
                and usage["cache_write_reports"]==usage["cache_lifetime_reports"]==2
                and usage["cache_write_input_tokens"]==46 and usage["ordinary_input_tokens"]==112
                and usage["cache_write_tokens_details"]==dict(ttl_30m_tokens=40,ttl_12h_tokens=6)
                and usage["non_reasoning_output_tokens"]==18 and usage["output_tokens"]==24
                and usage["token_coverage"]["complete"] and usage["token_coverage"]["effective_cached_share"]==10/168
                and usage["token_coverage"]["eligible_hit_rate"] is None
                and server.connections[-2]==server.connections[-1],"Session reuse or accounting mismatch")
        for mode,n in (("single",1),("grouped",2)):
            r=one(mode,ASK,0,[RESPONSES]*2)[-1]["receipt"]
            require(len(r["references"])==n and r["usage"]["decisions"]==2,"Incorrect citations")
        fixed=one("fix",FIX,0,[RESPONSES])[-1]["receipt"]
        usage=fixed["usage"]
        require(fixed["provider"]=="chatgpt" and fixed["chatgpt"]==dict(profile="default",model=MODEL)
                and len(fixed["before"]["failures"])==0
                and fixed["after"]["passed"]==3 and fixed["status"]=="verified" and usage["checks"]==2
                and usage["edits"]==usage["decisions"]==usage["chatgpt_requests"]==1 and not fixed["host_changes"],
                "Incomplete ChatGPT repair")
        reviewed=one("review",["review",fixed["task"],"--json"],0,production=True)[-1]["receipt"]
        require(fixed==reviewed,"Receipt replay mismatch")
        no_details=one("no_details",FIX,0,[RESPONSES])[-1]["receipt"]["usage"]
        require(no_details["cached_input_tokens"] is None and no_details["reasoning_tokens"] is None
                and no_details["cache_write_input_tokens"] is None and no_details["ordinary_input_tokens"] is None
                and no_details["cache_write_tokens_details"] is None and no_details["cache_write_reports"]==0
                and no_details["input_tokens"]==84 and no_details["output_tokens"]==12,
                "Missing optional usage was treated as a zero")
        one("done",FIX,0,[RESPONSES])
        open_failures=("limit","redirect","busy","ambiguous_401","refusal")
        for mode in (*open_failures,"tool","wrong_id","different_text","bad_usage","bad_reasoning","duplicate","lost",
                     "repeated_item","missing_end","changed_final","sequence_gap","bad_final_id","premature_done"):
            status=4 if mode in open_failures else 6
            r=one(mode,FIX,status,[RESPONSES])[-1]["receipt"]
            require(not r["usage"]["edits"] and bool(r["unresolved_effects"])==(status==6)
                    and r["usage"]["chatgpt_requests"]==1,"Unexpected action or retry")
        server.interrupt=lambda: (work/"names.ts").write_bytes(src+b"// saved during model wait\\n")
        stale=one("stale",FIX,5,[RESPONSES])[-1]["receipt"]
        require(not stale["usage"]["edits"] and (work/"names.ts").read_bytes()!=src,"Lost concurrent edits")
        (work/"names.ts").write_bytes(src)
        one("unauthorized",FIX,4,[RESPONSES])
        one("after_denial",ASK,4,production=True)
        one("return",LOGIN,0,AUTH,returning=True)
        one("disconnected",["models","--json"],4,[MODELS])
        one("after_disconnect",["models","--json"],4,production=True)
        one("short",[*LOGIN,"--reauthorize"],0,AUTH,returning=True)
        one("refresh_busy",["models","--json"],4,[TOKEN_PATH])
        one("rotate",["models","--json"],0,[TOKEN_PATH,MODELS])
        one("short_concurrent",[*LOGIN,"--reauthorize"],0,AUTH,returning=True)
        server.calls.clear()
        server.mode="concurrent"
        barrier=threading.Barrier(2)
        def competing_process(_index):
            args=["bh","--state",str(state),"models","--json"]
            isolated=dict(env,BOLT_UNIT_ARGS=json.dumps(args),BOLT_UNIT_PORT=str(server.server_port))
            rc,events,screen=interact([unit,"--ignored","--exact",MARK,"--nocapture"],isolated,
                                       work,server,"concurrent",False,True,False,barrier)
            require(rc==screen==0 and events[-1]["result"]==catalog,"Concurrent session failed")
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(competing_process,range(2)))
        require(server.calls==[TOKEN_PATH,MODELS,MODELS] and not server.failed,"Rotated more than once")
        results["concurrent"]=dict(exit=0,browser=0,calls=server.calls.copy(),release=False,
                                   status="answered",processes=2)
        one("logout",["logout","--json"],0,[REVOKE])
        one("after_logout",ASK,4,production=True)
        one("identity_only",LOGIN,4,AUTH,returning=True)
        one("no_plan",FIX,4)
        one("enable",[*LOGIN,"--enable-plan"],0,AUTH,returning=True)
        one("uncertain_revoke",["logout","--json"],6,[REVOKE])
        unknown=one("local_logout",["login","status","--json"],4,production=True)[-1]["result"]
        require(unknown["login"]=="signed_out_unconfirmed","Remote revocation overclaimed")
        one("never_retry_revoke",ASK,4,production=True)
        one("short_again",[*LOGIN,"--reauthorize"],0,AUTH,returning=True)
        one("reused",["models","--json"],4,[TOKEN_PATH])
        one("retired",["models","--json"],4)
        one("short_pending",LOGIN,0,AUTH,returning=True)
        one("uncertain_refresh",["models","--json"],6,[TOKEN_PATH])
        one("no_refresh_retry",["models","--json"],4)
        one("manual_retire",["logout","--json"],6)
        one("repeat_retire",["logout","--json"],6)
    for path in root.rglob("*"):
        if path.is_file():
            data=path.read_bytes()
            require(all(marker not in data for marker in (SECRET.encode(),b"fixture-authorization-code-",
                    b"auth.openai.com/api/accounts/authorize",PASSPHRASE,b"eyJhbGciOiJSUzI1NiI")),"Unexpected persisted secret")
            if home in path.parents:
                require(not path.stat().st_mode&0o077,"Account material visible to others")
    require((work/"names.ts").read_bytes()==src and not (work/".codex").exists(),"Unexpected host change")
    return dict(schema="bolt.direct-login/1",binary=sha(binary),script=sha(Path(__file__)),
                peer=sha(FIXTURES/"chatgpt_server.py"),unit=sha(unit) if unit else None,
                empty_path=True,external_network=False,real_inference=False,live_login=False,
                cases=results,local_status=first)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--unit",type=Path,help="Test-only Rust binary for the complete, synthetic direct flow")
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    os.umask(0o077)
    with Service() as s,tempfile.TemporaryDirectory(prefix="bolt-login-test-") as d:
        thread=threading.Thread(target=s.serve_forever,daemon=True)
        thread.start()
        try:
            result=exercise(args.binary.resolve(strict=True),args.unit.resolve(strict=True) if args.unit else None,s,Path(d))
        finally:
            s.shutdown()
            thread.join()
    with args.out.open("x",encoding="utf-8") as f:
        f.write(json.dumps(result,sort_keys=True,indent=2)+"\n")
    print(len(result["cases"]),"offline checks. No external requests or CLI dependency.")


if __name__=="__main__":
    main()
