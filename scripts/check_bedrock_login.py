#!/usr/bin/env python3
"""Drive a real terminal with synthetic AWS profiles and optional loopback replies."""
import argparse
import contextlib
import fcntl
import hashlib
import http.server
import json
import os
from pathlib import Path
import pty
import re
import shutil
import subprocess
import sys
import tempfile
import termios
import threading
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
from check_chat import receive, PLAIN, PROMPT

IAM = b"ASIAEXAMPLEFORTESTS1"
SECRET = b"aws-fake-secret-key-for-local-testing"
SESSION = b"aws-temp-token-for-local-testing"
KEY = b"synthetic-bedrock-api-key-do-not-echo"
PHRASE = b"local test passphrase only"
SECRETS = (IAM,SECRET,SESSION,KEY,PHRASE)
CHOOSE = b"Number or Enter for selected"
FIELD = b"Enter to continue"


class Chat:
    def __init__(self,fd):
        self.fd=fd
        self.transcript=bytearray()

    def read(self,marker=PLAIN,must=b""):
        data=receive(self.fd,marker,timeout=12)
        self.transcript.extend(data)
        assert not any(key in self.transcript for key in SECRETS), "credential in terminal output"
        assert must in data, (must,data[-520:])
        return data

    def send(self,line,marker=PLAIN,must=b"",enter=True):
        os.write(self.fd,line+(b"\r" if enter else b""))
        return self.read(marker,must)


@contextlib.contextmanager
def terminal(binary,home,args=("chat","--print"),**extra):
    master,slave=pty.openpty()
    termios.tcsetwinsize(slave,(26,90))
    original=termios.tcgetattr(slave)

    def controlling():
        os.setsid()
        fcntl.ioctl(0,termios.TIOCSCTTY,0)

    env=dict(HOME=str(home),TERM="xterm-256color",PATH="",LANG="C.UTF-8",**extra)
    with subprocess.Popen([binary,*args],env=env,cwd=home/"project",stdin=slave,stdout=slave,
                          stderr=slave,preexec_fn=controlling) as child:
        try:
            yield Chat(master)
            os.write(master,b"/exit\r")
            assert child.wait(timeout=6)==0
            assert termios.tcgetattr(slave)==original,"terminal settings leaked"
        finally:
            if child.poll() is None:
                child.kill()
            os.close(master)
            os.close(slave)


def fresh(root,name):
    d=root/name
    (d/"project").mkdir(parents=True)
    return d


def config(home,override=False):
    directory=home/("shared" if override else ".aws")
    directory.mkdir()
    config=directory/"config"
    credentials=directory/"credentials"
    config.write_text("[profile work]\nregion = eu-west-1\n[default]\nregion = us-east-1\n")
    credentials.write_bytes(b"[work]\naws_access_key_id = "+IAM+b"\naws_secret_access_key = "+SECRET+
        b"\naws_session_token = "+SESSION+b"\n[default]\naws_bearer_token_bedrock="+KEY+b"\n")
    return config,credentials


def check(binary,root):
    cases=[]
    d=fresh(root,"ansi")
    config(d)
    with terminal(binary,d,["chat"]) as chat:
        chat.read(PROMPT)
        help_text=re.sub(rb"\x1b\[[0-9;]*m",b"",chat.send(b"/help",PROMPT,b"/bedrock"))
        assert re.search(rb"/bedrock +AWS profile or Bedrock API key",help_text)
        assert re.search(rb"/openai +Sign in with your ChatGPT plan",help_text)
        chat.send(b"/permissions",PROMPT,b"Sign in to ChatGPT or Amazon Bedrock with /login")
        picker=chat.send(b"/login",b"Esc cancel",b"Amazon Bedrock")
        assert b"/bedrock" in picker and b"/openai" in picker
        chat.send(b"\x1b[B",b"Esc cancel",enter=False)
        chat.send(b"",b"Esc cancel",b"work")
        chat.send(b"work",b"Type to filter",b"eu-west-1")
        data=chat.send(b"haiku",b"Connect to Bedrock")
        if b"Esc cancel" not in data.split(b"Connect to Bedrock")[-1]:
            chat.read(b"Esc cancel")
        chat.send(b"2",PROMPT,b"Bedrock selected")
        chat.send(b"/login status",PROMPT,b"eu.anthropic.claude-haiku")
        chat.send(b"/login bedrock",b"Esc cancel",b"work")
        chat.send(b"\x1b",PROMPT,b"cancelled",enter=False)
        chat.send(b"/login status",PROMPT,b"work")
    cases+=["help_spacing","provider_hint","ansi_provider","arrow_keys","type_to_filter","escape"]

    with terminal(binary,d,["chat"],NO_COLOR="1") as chat:
        chat.read(PROMPT)
        def menu(keys):
            return chat.send(keys,b"Esc close",enter=False)
        def cancel():
            chat.send(b"\x1b",PROMPT,b"Sign-in cancelled",enter=False)
        panel=menu(b"/login")
        assert panel.index(b"/bedrock") < panel.index(b"/openai")
        assert b"/openai" in menu(b" ")
        filtered=menu(b"b")
        assert b"/bedrock" in filtered and b"/openai" not in filtered
        chat.send(b"\t",b"Enter ",b"/login bedrock ",enter=False)
        chat.send(b"",b"Esc cancel",b"work")
        cancel()
        chat.send(b"/bedrock",b"Esc cancel",b"work")
        cancel()
        chat.send(b"/login",b"Esc cancel")
        chat.send(b"/bedrock",b"work")
        cancel()
        chat.send(b"/login status",PROMPT,b"Signed out")
    cases+=["inline_providers","filter_and_tab","bedrock_shortcut","picker_slash_filter"]
    numbers=fresh(root,"numeric")
    shared,creds=config(numbers)
    with shared.open("a") as out:
        out.write("[profile 123456789012-dev]\nregion = us-west-2\n")
    with creds.open("ab") as out:
        out.write(b"[123456789012-dev]\naws_bearer_token_bedrock="+KEY+b"\n")
    with terminal(binary,numbers,["chat"],AWS_PROFILE="absent",NO_COLOR="1") as chat:
        chat.read(PROMPT)
        chat.send(b"/login bedrock",b"Esc cancel",b"preferred AWS profile is unavailable")
        chat.send(b"123456789012-dev",b"Type to filter",b"us-west-2")
        chat.send(b"",b"Esc cancel",b"AWS profile 123456789012-dev")
        chat.send(b"2",PROMPT,b"Bedrock selected")
        chat.send(b"/login status",PROMPT,b"123456789012-dev")
    cases+=["missing_preferred_profile","numeric_profile_filter"]
    with terminal(binary,d,["chat","--provider","bedrock","--aws-profile","absent","--print"]) as chat:
        chat.read(must=b"AWS profile unavailable")
        chat.send(b"/login status",must=b"signed out")
        chat.send(b"/login bedrock",CHOOSE,b"work")
        chat.send(b"\x03",must=b"cancelled",enter=False)
    with terminal(binary,d,["chat","--provider","bedrock","--aws-profile","work","--print"]) as chat:
        chat.read(CHOOSE,b"eu-west-1")
        chat.send(b"",CHOOSE,b"AWS profile work")
        chat.send(b"2",must=b"Bedrock selected")
    cases+=["missing_named_profile","pinned_profile"]
    with terminal(binary,d,["chat","--provider","bedrock","--print","--region","us-west-2",
                            "--model","amazon.example-v1:0","--allow-metered"],AWS_PROFILE="work") as chat:
        chat.read(CHOOSE,b"work")
        data=chat.send(b"",CHOOSE,b"us-west-2")
        assert b"amazon.example-v1:0" in data
        chat.send(b"2",must=b"Bedrock selected")
        chat.send(b"/login status",must=b"work")
    cases+=["existing_launcher_without_token"]
    with terminal(binary,d,["chat"],AWS_PROFILE="work") as chat:
        chat.read(PROMPT)
        goal=b"Where is the invoice total calculated?"
        chat.send(goal,PROMPT,b"/login")
        chat.send(b"/login bedrock",b"Esc cancel",b"work")
        chat.send(b"",b"Type to filter",b"Bedrock model")
        chat.send(b"",b"Esc cancel",b"Connect to Bedrock")
        response=chat.send(b"2",PROMPT,b"Bedrock selected")
        assert goal not in response
        chat.send(b"/edit",goal)
        chat.send(b"\x15/login status",PROMPT,b"work")
    cases+=["explicit_draft_recall_after_login"]
    d=fresh(root,"named")
    config_file,credentials=config(d)
    original=config_file.read_bytes(), credentials.read_bytes()
    saved=d/".bolt-auth"/"bedrock.json"
    with terminal(binary,d,AWS_PROFILE="work") as chat:
        chat.read()
        chat.send(b"/login",CHOOSE,b"Amazon Bedrock")
        data=chat.send(b"2",CHOOSE,b"work")
        assert data.index(b"work")<data.index(b"default")
        chat.send(b"",CHOOSE,b"Bedrock model")
        chat.send(b"",CHOOSE,b"eu.anthropic.claude-")
        chat.send(b"",must=b"Bedrock selected")
        chat.send(b"/login status",must=b"work")
        chat.send(b"/permissions",b"Pick a letter",b"Bedrock")
        os.write(chat.fd,b"r")
        time.sleep(.08)  # A physical permission choice and Enter must be separate inputs.
        chat.send(b"",must=b"Read only")
        chat.send(b"/show",must=b"eu.anthropic")
        chat.send(b"/login bedrock",CHOOSE,b"saved")
        chat.send(b"\x03",must=b"cancelled",enter=False)
        chat.send(b"/login status",must=b"work")
        assert b"Preview this project" not in chat.transcript
        assert b"aws_secret_access_key" not in saved.read_bytes()
        assert all(needle not in saved.read_bytes() for needle in SECRETS)
        assert saved.stat().st_mode & 0o077==0
    assert (config_file.read_bytes(),credentials.read_bytes())==original
    cases.extend(["provider_picker","named_profile","profile_region","project_permissions","cancel_keeps_route"])
    previous=saved.read_bytes()
    with terminal(binary,d) as chat:
        chat.read()
        chat.send(b"/login bedrock",CHOOSE,b"work")
        chat.send(b"",CHOOSE,b"Connect to Bedrock")
        chat.send(b"",must=b"Bedrock selected")
        chat.send(b"/login bedrock",CHOOSE,b"default")
        chat.send(b"2",CHOOSE,b"us-east-1")
        chat.send(b"",CHOOSE,b"replace saved Bedrock")
        chat.send(b"",must=b"Bedrock selected")
        chat.send(b"/login status",must=b"default")
        chat.send(b"/logout",must=b"Disconnected")
        assert saved.read_bytes()==previous
    cases+=["switch_profile_region","temporary_account_preserves_saved"]
    with terminal(binary,d) as chat:
        chat.read()
        chat.send(b"/login bedrock",CHOOSE,b"saved")
        chat.send(b"",CHOOSE,b"Connect to Bedrock")
        chat.send(b"",must=b"Bedrock selected")
        credentials.write_bytes(original[1]+b"\n")
        chat.send(b"/login status",must=b"AWS files changed")
        chat.send(b"/logout",must=b"AWS files")
        chat.send(b"/login status",must=b"signed out")
        assert not saved.exists()
    cases+=["remembered_profile","file_change","disconnect"]
    d=fresh(root,"override")
    cfg,creds=config(d,True)
    with terminal(binary,d,["chat","--provider","bedrock","--print"],AWS_CONFIG_FILE=str(cfg),
                  AWS_SHARED_CREDENTIALS_FILE=str(creds),AWS_REGION="us-west-2",AWS_PROFILE="work") as chat:
        chat.read(CHOOSE,b"work")
        chat.send(b"",CHOOSE,b"us-west-2")
        chat.send(b"5",FIELD,b"Model or inference profile ID")
        chat.send(b"my.inference-v1:0",CHOOSE,b"my.inference-v1:0")
        chat.send(b"2",must=b"Bedrock selected")
        chat.send(b"/login status",must=b"my.inference-v1:0")
        assert not (d/".bolt-auth").exists()
    cases+=["aws_file_overrides","custom_model","session_only"]
    d=fresh(root,"paste")
    with terminal(binary,d,["login","bedrock","--print"]) as chat:
        chat.read(CHOOSE,b"Paste a Bedrock API key")
        chat.send(b"",FIELD,b"Hidden")
        chat.send(b"\x1b[200~"+KEY+b"\x1b[201~",CHOOSE,b"AWS region")
        chat.send(b"",CHOOSE,b"Bedrock model")
        chat.send(b"",CHOOSE,b"Connect to Bedrock")
        chat.send(b"\x1b[200~1\x1b[201~",must=b"cancelled")
        chat.send(b"/login status",must=b"signed out")
        assert list(d.iterdir())==[d/"project"]
    cases+=["hidden_key","pasted_consent_blocked"]
    if sys.platform=="linux":
        with terminal(binary,d,AWS_DEFAULT_REGION="eu-central-1") as chat:
            chat.read()
            chat.send(b"/login bedrock",CHOOSE,b"Paste")
            chat.send(b"",FIELD,b"Hidden")
            chat.send(KEY,CHOOSE,b"eu-central-1")
            chat.send(b"",CHOOSE,b"Bolt vault")
            chat.send(b"2",b"Create a local Bolt passphrase")
            chat.send(PHRASE,b"Repeat the local passphrase")
            chat.send(PHRASE,must=b"Bedrock selected")
            for f in (d/".bolt-auth").iterdir():
                assert not any(v in f.read_bytes() for v in SECRETS)
        with terminal(binary,d) as chat:
            chat.read()
            chat.send(b"/login bedrock",CHOOSE,b"Saved Bedrock API key")
            chat.send(b"",b"Unlock the local Bolt vault")
            chat.send(PHRASE,CHOOSE,b"Connect to Bedrock")
            chat.send(b"",must=b"Bedrock selected")
            chat.send(b"/logout",must=b"Removed")
        cases+=["encrypted_key_remember","unlock","remove_saved_key"]
    d=fresh(root,"ambient")
    with terminal(binary,d,AWS_ACCESS_KEY_ID=IAM.decode(),AWS_SECRET_ACCESS_KEY=SECRET.decode(),
                  AWS_SESSION_TOKEN=SESSION.decode(),AWS_REGION="us-west-2") as chat:
        chat.read()
        chat.send(b"/login bedrock",CHOOSE,b"AWS credentials from this terminal")
        chat.send(b"",CHOOSE,b"us-west-2")
        chat.send(b"",CHOOSE,b"Connect to Bedrock")
        chat.send(b"2",must=b"Bedrock selected")
    cases+=["environment_iam"]
    d=fresh(root,"region")
    (d/".aws").mkdir()
    (d/".aws/config").write_text("[default]\nregion = ap-southeast-1\n")
    with terminal(binary,d) as chat:
        chat.read()
        chat.send(b"/login bedrock",CHOOSE,b"Paste")
        chat.send(b"",FIELD,b"Hidden")
        chat.send(KEY,CHOOSE,b"ap-southeast-1")
        chat.send(b"",CHOOSE,b"Connect to Bedrock")
        chat.send(b"",must=b"Bedrock selected")
        chat.send(b"/login status",must=b"Bedrock API key")
        chat.send(b"/logout",must=b"Disconnected")
        assert not (d/".bolt-auth").exists()
    cases+=["region_only_config","session_key"]
    d=fresh(root,"denied")
    policy=d/"policy.json"
    policy.write_text(json.dumps(dict(schema="bolt.policy/1",version=1,projects=[str(d/"project")],
        allow=["read"],seconds=60,memory_mib=1024,max_edits=1,max_decisions=1,
        require_contract=True,expires_ms=int(time.time()*1000)+120000)))
    with terminal(binary,d,BOLT_MANAGED_POLICY=str(policy)) as chat:
        chat.read()
        chat.send(b"/login bedrock",must=b"Managed policy denied")
        assert not (d/".bolt-auth").exists()
    cases+=["policy_denial"]
    if sys.platform=="linux" and not any(Path(p).exists() for p in ["/usr/local/bin/aws","/opt/homebrew/bin/aws","/usr/bin/aws"]):
        d=fresh(root,"sso")
        (d/".aws").mkdir()
        (d/".aws/config").write_text("[profile dev]\nsso_session=org\nsso_account_id=123456789012\nsso_role_name=viewer\nregion=us-east-1\n[sso-session org]\nsso_region=us-east-1\n")
        helper=d/".local/bin/aws"
        helper.parent.mkdir(parents=True)
        helper.write_text("""#!/bin/sh
test -z "$AWS_ENDPOINT_URL$AWS_BEARER_TOKEN_BEDROCK$AWS_ACCESS_KEY_ID$PYTHONPATH" || exit 8
test "$AWS_EC2_METADATA_DISABLED" = true || exit 9
case "$*" in
  "--no-cli-pager --profile dev sso login") echo success > "$HOME/browser";;
  "--no-cli-pager --profile dev configure export-credentials --format process")
    test -f "$HOME/browser" || exit 1
    echo '{"Version":1,"AccessKeyId":"ASIAEXAMPLEFORTESTS1","SecretAccessKey":"aws-fake-secret-key-for-local-testing","SessionToken":"aws-temp-token-for-local-testing","Expiration":"2099-12-01T00:00:00Z"}';;
  *) exit 3;;
esac
""")
        helper.chmod(0o700)
        with terminal(binary,d,AWS_ENDPOINT_URL="https://example.invalid",AWS_PROFILE="dev") as chat:
            chat.read()
            chat.send(b"/login bedrock",CHOOSE,b"SSO")
            assert not (d/"browser").exists()
            chat.send(b"",CHOOSE,b"Open browser")
            chat.send(b"",CHOOSE,b"Bedrock model")
            chat.send(b"",CHOOSE,b"Connect to Bedrock")
            chat.send(b"",must=b"Bedrock selected")
            chat.send(b"/login status",must=b"dev")
        cases+=["sso_browser_fixture","cli_isolation"]
        with (d/".aws/config").open("a") as out:
            out.write("[profile production]\nregion=eu-central-1\nrole_arn=arn:aws:iam::123456789012:role/Test\nsource_profile=dev\n")
        helper.write_text(helper.read_text().replace("dev configure","production configure"))
        (d/"browser").unlink()
        with terminal(binary,d,AWS_PROFILE="production") as chat:
            chat.read()
            chat.send(b"/login bedrock",CHOOSE,b"Role")
            chat.send(b"",CHOOSE,b"Refresh dev")
            chat.send(b"",CHOOSE,b"eu-central-1")
            chat.send(b"",CHOOSE,b"AWS profile production")
            chat.send(b"",must=b"Bedrock selected")
            chat.send(b"/login status",must=b"production")
        cases+=["browser_for_sso_source_role"]
    return cases


def requests(binary,root,sdk=None):
    """Only a cfg(test) binary accepts this port. No AWS endpoint is contacted."""
    d=fresh(root,"chat")
    config_file,credentials=config(d)
    sample=d/"project"/"names.ts"
    sample.write_text("export const color = 'Grey';\n")
    replies=[]
    answers=[]

    class Fixture(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def do_POST(self):
            assert self.path=="/model/eu.anthropic.claude-sonnet-4-6/converse"
            n=int(self.headers["Content-Length"])
            assert 0<n<96*1024
            data=self.rfile.read(n)
            assert all(key not in data for key in SECRETS)
            assert self.headers["X-Amz-Content-Sha256"]==hashlib.sha256(data).hexdigest()
            assert self.headers["X-Amz-Security-Token"].encode()==SESSION
            auth=self.headers["Authorization"]
            assert auth.startswith("AWS4-HMAC-SHA256 Credential="+IAM.decode()+"/")
            assert "/eu-west-1/bedrock/aws4_request" in auth
            assert len(replies)<4
            if sdk:
                sdk(d,dict(path=self.path,body=data.decode(),contentType=self.headers["Content-Type"],
                           date=self.headers["X-Amz-Date"],token=self.headers["X-Amz-Security-Token"],
                           hash=self.headers["X-Amz-Content-Sha256"],authorization=auth))
            replies.append(json.loads(data))
            if len(replies)%2:
                action=dict(op="inspect",path="names.ts",start=1,end=1,query="")
            else:
                assert b"Grey" in data
                answer="The value is Grey." if not answers else "It is a string."
                action=dict(op="finish",answer=answer,refs=["s1"])
                answers.append(answer)
            tool=dict(toolUseId="t1",name="bolt_action",input=dict(action=action))
            content=[dict(toolUse=tool)]
            usage=dict(inputTokens=42,outputTokens=17,totalTokens=59)
            body=json.dumps(dict(stopReason="tool_use",usage=usage,
                output=dict(message=dict(role="assistant",content=content)))).encode()
            self.send_response(200)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with http.server.HTTPServer(("127.0.0.1",0),Fixture) as server:
        server.timeout=8
        thread=threading.Thread(target=server.serve_forever,kwargs={"poll_interval":.05},daemon=True)
        thread.start()
        try:
            flags=["--ignored","--exact","provider::bedrock::tests::interactive_profile","--nocapture"]
            with terminal(binary,d,flags,AWS_PROFILE="work",BOLT_TEST_CHAT_PORT=str(server.server_port)) as chat:
                chat.read()
                chat.send(b"/login bedrock",CHOOSE,b"work")
                chat.send(b"",CHOOSE,b"eu-west-1")
                chat.send(b"",CHOOSE,b"Connect to Bedrock")
                chat.send(b"",must=b"Bedrock selected")
                chat.send(b"/permissions",b"Pick a letter",b"Bedrock")
                os.write(chat.fd,b"r")
                time.sleep(.08)
                chat.send(b"",must=b"Read only")
                chat.send(b"What is the color in names.ts?",must=b"The value is Grey.")
                chat.send(b"What type is the color in names.ts?",must=b"It is a string.")
                assert b"Preview this project" not in chat.transcript
                assert b"Review request" not in chat.transcript
                sent=len(replies)
                config_file.write_bytes(config_file.read_bytes()+b"\n")
                chat.send(b"Explain the code in names.ts",must=b"AWS files changed")
                assert len(answers)==2 and len(replies)==sent==4
        finally:
            server.shutdown()
            thread.join()
    for p in d.rglob("*"):
        if p.is_file() and p!=credentials:
            assert not any(key in p.read_bytes() for key in SECRETS),"credential in local history"
    assert sample.read_text()=="export const color = 'Grey';\n"
    return ["two_signed_chats","permission_reuse","stale_profile_before_dispatch","private_history"]


def identity(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class SdkCheck:
    def __init__(self, modules):
        self.modules = modules.resolve(strict=True)
        self.node = shutil.which("node")
        self.driver = Path(__file__).resolve().with_name("check_bedrock_request.cjs")
        self.report = dict(driver=identity(self.driver), requests=0)
        if not self.node:
            raise SystemExit("The optional SDK comparison needs Node.js.")

    def __call__(self, home, request):
        # Resolve credentials in the disposable home with no inherited AWS settings.
        result = subprocess.run([self.node, self.driver, self.modules], input=json.dumps(request),
                                cwd=home, env=dict(HOME=str(home), AWS_EC2_METADATA_DISABLED="true"),
                                text=True, stdout=subprocess.PIPE, check=True, timeout=8)
        versions = json.loads(result.stdout)
        assert versions == self.report.setdefault("versions", versions)
        self.report["requests"] += 1


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Run this check with Python assertions enabled.")
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--fixture",type=Path,help="Rust bh unit-test executable for local Converse replies")
    parser.add_argument("--sdk-modules",type=Path,help="Trusted local node_modules for offline SDK signature comparison")
    args=parser.parse_args()
    if args.sdk_modules and not args.fixture:
        parser.error("--sdk-modules requires --fixture")
    binary = args.binary.resolve(strict=True)
    fixture = args.fixture.resolve(strict=True) if args.fixture else None
    before = dict(binary=identity(binary), script=identity(Path(__file__)),
                  fixture=identity(fixture) if fixture else None)
    sdk = SdkCheck(args.sdk_modules) if args.sdk_modules else None
    with tempfile.TemporaryDirectory(prefix="bolt-aws-login-") as tmp:
        root=Path(tmp).resolve()
        cases=check(binary,root)
        if fixture:
            cases+=requests(fixture,root,sdk)
        if sdk:
            assert sdk.report["requests"] == 4 and sdk.report["driver"] == identity(sdk.driver)
            before["sdk"] = sdk.report
        assert before["binary"] == identity(binary) and before["script"] == identity(Path(__file__))
        assert not fixture or before["fixture"] == identity(fixture)
        print(json.dumps(dict(schema="bolt.bedrock-login/1", **before, scenarios=cases,
                              local_chats=2 if fixture else 0, aws_calls=0), indent=2))
