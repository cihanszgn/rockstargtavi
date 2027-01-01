"""One-shot signed private identity probe. No publisher import, credentials, media, session insert or public update."""
import http.client,ipaddress,json,os,re,sys,urllib.parse,urllib.request
AUD="komixi-private-session-v1"
PORT=8449
TAILNET_NETWORKS=(ipaddress.ip_network("100.64.0.0/10"),ipaddress.ip_network("fd7a:115c:a1e0::/48"))
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
def token():
    try:
        url=os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"];secret=os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]
        u=urllib.parse.urlsplit(url)
        if (u.scheme!="https" or not u.hostname or not u.hostname.endswith(".actions.githubusercontent.com")
            or u.username or u.password or u.port not in (None,443) or u.fragment or not secret):raise ValueError()
        q=urllib.parse.parse_qsl(u.query,keep_blank_values=True)
        if any(k=="audience" for k,v in q):raise ValueError()
        q.append(("audience",AUD));target=urllib.parse.urlunsplit((u.scheme,u.netloc,u.path,urllib.parse.urlencode(q),""))
        with urllib.request.build_opener(NoRedirect).open(urllib.request.Request(target,headers={"Authorization":"Bearer "+secret}),timeout=10) as r:
            raw=r.read(65537)
            if r.status!=200 or len(raw)>65536:raise ValueError()
        t=json.loads(raw).get("value")
        if not isinstance(t,str) or not t or len(t)>16000:raise ValueError()
        return t
    except Exception:raise RuntimeError("remote OIDC unavailable") from None

def ready():
    conn=None
    try:
        host=os.getenv("KOMIXI_PRIVATE_SESSION_ORACLE_HOST","")
        if not re.fullmatch(r"[a-z0-9-]+\.[a-z0-9-]+\.ts\.net",host):raise ValueError()
        expected=tuple(ipaddress.ip_address(x) for x in os.getenv("KOMIXI_PRIVATE_SESSION_ORACLE_PEERS","").split(","))
        if not 1<=len(expected)<=2 or len(set(expected))!=len(expected) or not all(any(x in n for n in TAILNET_NETWORKS) for x in expected):raise ValueError()
        auth=token();conn=http.client.HTTPSConnection(host,PORT,timeout=25);conn.connect();conn.auto_open=False
        peer=ipaddress.ip_address(conn.sock.getpeername()[0])
        if peer not in expected:raise ValueError()
        conn.request("POST","/ajan/komixi/private-session/v1/ready",body=b"{}",headers={"Authorization":"Bearer "+auth,"Content-Type":"application/json"})
        resp=conn.getresponse();raw=resp.read(65537)
        return resp.status==200 and len(raw)<=65536 and json.loads(raw)=={"state":"ready"}
    except Exception:return False
    finally:
        if conn:
            try:conn.close()
            except Exception:pass

def main():
    if (os.getenv("GITHUB_ACTIONS")!="true" or os.getenv("GITHUB_EVENT_NAME")!="workflow_dispatch"
        or os.getenv("GITHUB_REPOSITORY")!="cihanszgn/rockstargtavi" or os.getenv("GITHUB_REPOSITORY_ID")!="1451210113"
        or os.getenv("GITHUB_REPOSITORY_OWNER_ID")!="61523633" or os.getenv("GITHUB_REF")!="refs/heads/main"
        or os.getenv("GITHUB_WORKFLOW_REF")!="cihanszgn/rockstargtavi/.github/workflows/sosyal.yml@refs/heads/main"
        or os.getenv("KOMIXI_PRIVATE_SESSION_CANARY_ONLY")!="1" or os.getenv("KOMIXI_PRIVATE_SESSION_REMOTE")!="1"):
        return 2
    if not ready():return 3
    print("KOMIXI_PRIVATE_IDENTITY_READY: no media/insert")
    return 0
if __name__=="__main__":sys.exit(main())
