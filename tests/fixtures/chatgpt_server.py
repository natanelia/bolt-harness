"""Loopback-only ChatGPT protocol peer for the unit-test executable. No account access."""
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
import time
from urllib.parse import parse_qs

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

ISSUER = "https://auth.openai.com"
RESOURCE = "https://api.openai.com/v1"
SCOPE = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
CLIENT = "oaiapp_nymcode_local_synthetic"
KEYS_PATH = "/.well-known/jwks.json"
TOKEN_PATH = "/api/accounts/oauth/token"
RESPONSES = "/v1/responses"
MODELS = "/v1/models"
REVOKE = "/api/accounts/oauth/revoke"
SECRET = "synthetic-private-value-"
MODEL = "test-nymcode-model"


def check(condition, label):
    if not condition:
        raise ValueError(label)


def b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def integer(n):
    return b64(n.to_bytes((n.bit_length()+7)//8,"big"))


def encode(obj):
    return json.dumps(obj,separators=(",",":")).encode()


def unique(query):
    pairs = parse_qs(query,strict_parsing=True,keep_blank_values=True)
    check(all(len(v)==1 for v in pairs.values()),"Repeated parameter")
    return {k:v[0] for k,v in pairs.items()}


class Service(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1",0), Handler)
        self.key = rsa.generate_private_key(public_exponent=65537,key_size=2048)
        self.mode = "normal"
        self.calls = []
        self.failed = []
        self.attempt = None
        self.host_id = None
        self.access = self.refresh = None
        self.connections = []
        self.interrupt = None

    def jwt(self):
        now = int(time.time())
        mode = self.mode
        claims = dict(iss=ISSUER,sub="synthetic-account",aud=CLIENT,exp=now+600,
                      iat=now,nonce=self.attempt["nonce"])
        if mode=="wrong_account":
            claims["sub"] = "another-account"
        if mode=="expired_identity":
            claims["exp"]=now-2
        if mode=="wrong_nonce":
            claims["nonce"]="unrelated"
        if mode=="other_audience":
            claims["aud"]="another-client"
        if mode=="bad_issuer":
            claims["iss"]="https://invalid.example"
        header = dict(alg="RS256",kid="development")
        data = f"{b64(encode(header))}.{b64(encode(claims))}".encode()
        sig = self.key.sign(data,padding.PKCS1v15(),hashes.SHA256())
        if mode=="wrong_signature":
            sig = bytes([sig[0]^1])+sig[1:]
        return data.decode()+"."+b64(sig)

    def tokens(self,params):
        check(params["client_id"]==CLIENT and params["resource"]==RESOURCE,"Wrong OAuth client or resource")
        result = {}
        if params["grant_type"]=="authorization_code":
            check(set(params)=={"grant_type","client_id","resource","code","code_verifier","redirect_uri"}
                  and params["redirect_uri"]==self.attempt["redirect_uri"] and params["code"]==self.code
                  and b64(hashlib.sha256(params["code_verifier"].encode()).digest())==self.attempt["code_challenge"],
                  "Invalid code exchange or PKCE challenge")
            result["id_token"]=self.jwt()
        else:
            check(params==dict(client_id=CLIENT,resource=RESOURCE,grant_type="refresh_token",
                               refresh_token=self.refresh),"Stale refresh token or extra scopes")
            if self.mode=="concurrent":
                time.sleep(0.1)
            if self.mode=="reused":
                return 400,dict(error="refresh_token_reused")
            if self.mode=="uncertain_refresh":
                return 200,dict(token_type="Bearer")
            if self.mode=="refresh_busy":
                return 503,dict(error="service_unavailable")
        access=SECRET+"access-"+secrets.token_hex(8)
        refresh=SECRET+"refresh-"+secrets.token_hex(8)
        if self.mode!="wrong_account":
            self.access,self.refresh=access,refresh
        scopes=SCOPE if self.mode!="identity_only" else SCOPE.replace(" chatgpt.tokens.use.direct","")
        return 200,dict(result,access_token=access,refresh_token=refresh,
                        scope=scopes,token_type="Bearer",expires_in=15 if self.mode.startswith("short") else 3600)

    def response(self,request):
        check(set(request)=={"model","input","stream","store","text"}
              and request["stream"] is True and request["store"] is False
              and request["model"]==MODEL and request["text"]["format"]["strict"] is True
              and request["text"]["format"]["type"]=="json_schema"
              and [m["role"] for m in request["input"]]==["developer","user"]
              and all(set(m)=={"role","content"} for m in request["input"])
              and "secrets" in request["input"][0]["content"]
              and "span" in request["input"][0]["content"]
              and SECRET.encode() not in encode(request),"Invalid direct inference request")
        context=json.loads(request["input"][1]["content"])
        check("secret-fixture" not in json.dumps(context),"Unexpected project access")
        if context["mode"]=="ask":
            shapes=request["text"]["format"]["schema"]["properties"]["action"]["anyOf"]
            check(any("queries" in q["properties"] for q in shapes),"No grouped schema")
        action=self.decision(context)
        text=json.dumps(dict(action=action))
        identifier="response-"+secrets.token_hex(5)
        start=dict(id=identifier,status="in_progress")
        refusal=self.mode=="refusal"
        label="refusal" if refusal else "text"
        kind="refusal" if refusal else "output_text"
        if refusal:
            text="This request was declined."
        reasoning=dict(id="r1",type="reasoning",summary=[])
        part=dict(type=kind,**{label:text})
        item=dict(id="m1",type="message",role="assistant",status="completed",content=[part])
        final=dict(id=identifier,status="completed",error=None,output=[reasoning,item],
                   usage=dict(input_tokens=84,output_tokens=12,total_tokens=96,
                              input_tokens_details=dict(cached_tokens=5,cache_write_tokens=23,
                                  cache_write_tokens_details=dict(ttl_30m_tokens=20,ttl_12h_tokens=3)),
                              output_tokens_details=dict(reasoning_tokens=3)))
        data=[]
        def event(name,**fields):
            tag="response."+name
            data.append(b"event: "+tag.encode()+b"\r\ndata: "+encode(dict(
                type=tag,sequence_number=len(data),**fields))+b"\r\n\r\n")
        event("created",response=start)
        event("in_progress",response=start)
        if self.mode=="limit":
            event("failed",response=dict(id=identifier,status="failed",
                  error=dict(code="subscription_sharing_usage_limit_exceeded",message=SECRET)))
        elif self.mode=="tool":
            event("output_item.added",output_index=0,item=dict(type="function_call",name="forbidden"))
        else:
            event("output_item.added",output_index=0,item=reasoning)
            event("output_item.done",output_index=0,item=reasoning)
            current=dict(item,status="in_progress",content=[])
            event("output_item.added",output_index=1,item=current)
            if self.mode=="repeated_item":
                event("output_item.added",output_index=1,item=current)
            pos=dict(output_index=1,item_id="m1",content_index=0)
            event("content_part.added",**pos,part=dict(type=kind,**{label:""}))
            for chunk in (text[:7],text[7:]):
                event(kind+".delta",**pos,delta=chunk)
            if self.mode!="missing_end":
                event(kind+".done",**pos,**{label:text})
            event("content_part.done",**pos,part=part)
            if self.mode=="different_text":
                item["content"][0]["text"]="{}"
            event("output_item.done",output_index=1,item=item)
            if self.mode=="wrong_id":
                final["id"]="unexpected"
            if self.mode=="bad_usage":
                final["usage"]["input_tokens_details"]["cached_tokens"]=99
            if self.mode=="bad_reasoning":
                final["usage"]["output_tokens_details"]["reasoning_tokens"]=13
            if self.mode=="no_details":
                final["usage"].pop("input_tokens_details")
                final["usage"].pop("output_tokens_details")
            if self.mode=="changed_final":
                item["content"][0]["text"]="{}"
            if self.mode=="sequence_gap":
                data.pop(1)
            if self.mode=="bad_final_id":
                item["id"]="substituted"
            if self.mode=="premature_done":
                data.append(b"data: [DONE]\r\n\r\n")
            if self.mode!="lost":
                event("completed",response=final)
            if self.mode=="duplicate":
                event("completed",response=final)
            if self.mode=="done":
                data.append(b"data: [DONE]\r\n\r\n")
        return b": offline\r\n\r\n"+b"".join(data)

    def decision(self,context):
        if context["mode"]=="ask" and self.mode in ("grouped","single"):
            grouped=self.mode=="grouped"
            if not context["recent"]:
                action=(dict(op="inspect",queries=["label","saved","absent"],include_line=True)
                        if grouped else dict(op="inspect",query="label",path="",start=0,end=0))
            else:
                result=context["recent"][0]["result"]
                rows=result["results"] if grouped else [result]
                check([r["matches"] for r in rows]==([1,1,0] if grouped else [1]),"Wrong search results")
                action=dict(op="finish",answer="The selected text names the label.",
                            refs=[r["citation"]["span"] for r in rows if r["matches"]])
        elif context["mode"]=="ask":
            action=(dict(op="finish",answer="See the label in names.ts.",refs=["s1"])
                    if context["recent"] else dict(op="inspect",path="names.ts",start=1,end=0,query=""))
        else:
            check(context["base"]=="r0" and context["recent"],"Lost focused span")
            action=dict(op="change",base="r0",edits=[dict(span="s1",old="Grey",new="Gray")])
        return action


class Handler(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.1"

    def handle(self):
        # An intentionally malformed stream makes the reader close early.
        try:
            super().handle()
        except (BrokenPipeError,ConnectionResetError):
            pass

    def log_message(self,*_args):
        pass

    def reply(self,status,data,stream=False):
        body=data if isinstance(data,bytes) else encode(data)
        self.send_response(status)
        self.send_header("Content-Type","text/event-stream" if stream else "application/json")
        self.send_header("Content-Length",str(len(body)))
        if status==307:
            self.send_header("Location","/must-never-follow")
        self.end_headers()
        for i in range(0,len(body),127):
            self.wfile.write(body[i:i+127])

    def handle_call(self):
        s=self.server
        bearer=self.headers.get("Authorization")
        auth=self.path in (MODELS,RESPONSES)
        check(self.client_address[0]=="127.0.0.1" and
              (bearer=="Bearer "+s.access if auth else bearer is None),"Wrong authorization boundary")
        check(self.command==("GET" if self.path in (MODELS,KEYS_PATH) else "POST"),"Wrong method")
        size=int(self.headers.get("Content-Length","0"))
        check(size<=131072,"Request too large")
        body=self.rfile.read(size)
        if self.path==KEYS_PATH:
            key=s.key.public_key().public_numbers()
            return self.reply(200,dict(keys=[dict(kty="RSA",kid="development",alg="RS256",
                                                   use="sig",n=integer(key.n),e=integer(key.e))]))
        if self.path in (TOKEN_PATH,REVOKE):
            check(self.headers.get_content_type()=="application/x-www-form-urlencoded","Expected OAuth form")
            params=unique(body.decode())
            if self.path==TOKEN_PATH:
                return self.reply(*s.tokens(params))
            check(params==dict(client_id=CLIENT,token_type_hint="refresh_token",token=s.refresh),
                  "Wrong revocation target")
            return self.reply(503 if s.mode=="uncertain_revoke" else 200,b"")
        if self.path==MODELS:
            check(size==0, "Catalog request sent a body")
            item=dict(slug=MODEL,display_name="Fixture",visibility="list")
            if s.mode=="duplicate_models":
                return self.reply(200,dict(models=[item,item]))
            if s.mode=="ambiguous_catalog":
                return self.reply(200,b'{"models":[],"models":['+encode(item)+b']}')
            if s.mode=="unsafe_catalog":
                return self.reply(200,dict(models=[dict(item,display_name="Unsafe\u202e")]))
            if s.mode=="disconnected":
                return self.reply(401,dict(error=dict(code="token_revoked",message=SECRET)))
            return self.reply(200,dict(models=[dict(slug=MODEL,display_name="Fixture",visibility="list"),
                                               dict(slug="hidden",visibility="hide")]))
        check(self.path==RESPONSES,"Unexpected request destination")
        if s.mode=="redirect":
            return self.reply(307,{})
        if s.mode=="busy":
            return self.reply(503,dict(error=dict(code="subscription_sharing_usage_unavailable")))
        if s.mode=="ambiguous_401":
            return self.reply(401,dict(detail=SECRET))
        if s.mode=="unauthorized":
            return self.reply(401,dict(error=dict(code="invalid_token",message=SECRET)))
        if s.interrupt:
            callback,s.interrupt=s.interrupt,None
            callback()
        return self.reply(200,s.response(json.loads(body)),True)

    def do_GET(self):
        self.server.calls.append(self.path)
        self.server.connections.append(self.client_address)
        try:
            self.handle_call()
        except (BrokenPipeError,ConnectionResetError):
            pass
        except Exception as exc:
            self.server.failed.append(type(exc).__name__)
            self.reply(400,{})

    do_POST=do_GET
