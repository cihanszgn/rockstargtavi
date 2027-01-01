"""One-shot signed private identity probe. No publisher import, credentials, media, session insert or public update."""
import http.client,ipaddress,json,os,re,sys,urllib.parse,urllib.request
import hashlib,pathlib,platform,socket,ssl,subprocess,tarfile,tempfile,time
AUD="komixi-private-session-v1"
PORT=8449
TAILNET_NETWORKS=(ipaddress.ip_network("100.64.0.0/10"),ipaddress.ip_network("fd7a:115c:a1e0::/48"))
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
def token(audience=AUD):
    try:
        url=os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"];secret=os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]
        u=urllib.parse.urlsplit(url)
        if (u.scheme!="https" or not u.hostname or not u.hostname.endswith(".actions.githubusercontent.com")
            or u.username or u.password or u.port not in (None,443) or u.fragment or not secret):raise ValueError()
        q=urllib.parse.parse_qsl(u.query,keep_blank_values=True)
        if any(k=="audience" for k,v in q):raise ValueError()
        q.append(("audience",audience));target=urllib.parse.urlunsplit((u.scheme,u.netloc,u.path,urllib.parse.urlencode(q),""))
        with urllib.request.build_opener(NoRedirect).open(urllib.request.Request(target,headers={"Authorization":"Bearer "+secret}),timeout=10) as r:
            raw=r.read(65537)
            if r.status!=200 or len(raw)>65536:raise ValueError()
        t=json.loads(raw).get("value")
        if not isinstance(t,str) or not t or len(t)>16000:raise ValueError()
        return t
    except Exception:raise RuntimeError("remote OIDC unavailable") from None

class PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self,host,peer,port,timeout):
        super().__init__(host,port,timeout=timeout);self.peer=peer
    def connect(self):
        raw=socket.create_connection((str(self.peer),self.port),self.timeout)
        try:self.sock=ssl.create_default_context().wrap_socket(raw,server_hostname=self.host)
        except Exception:raw.close();raise

def ready():
    conn=None
    try:
        host=os.getenv("KOMIXI_PRIVATE_SESSION_ORACLE_HOST","")
        if not re.fullmatch(r"[a-z0-9-]+\.[a-z0-9-]+\.ts\.net",host):raise ValueError()
        expected=tuple(ipaddress.ip_address(x) for x in os.getenv("KOMIXI_PRIVATE_SESSION_ORACLE_PEERS","").split(","))
        if not 1<=len(expected)<=2 or len(set(expected))!=len(expected) or not all(any(x in n for n in TAILNET_NETWORKS) for x in expected):raise ValueError()
        auth=token();peer=next((x for x in expected if x.version==4),expected[0]);conn=PinnedHTTPSConnection(host,peer,PORT,timeout=25);conn.connect();conn.auto_open=False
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

# Official vendor archive, same bytes verified by the preceding official action run.
VERSION="1.104.4"
PACKAGE_SHA="624ea093d47d62cf56f17b8332d74b8decda4a1faa610ebc60a1de334b2b3dc9"
PACKAGE_URL="https://pkgs.tailscale.com/stable/tailscale_1.104.4_amd64.tgz"
PACKAGE_CAP=100*1024*1024

def package(directory):
    archive=directory/"tailscale.tgz";digest=hashlib.sha256();total=0
    with urllib.request.build_opener(NoRedirect).open(PACKAGE_URL,timeout=35) as r,archive.open("xb") as out:
        if r.status!=200 or r.geturl()!=PACKAGE_URL:raise RuntimeError("official distribution identity")
        while True:
            data=r.read(1024*1024)
            if not data:break
            total+=len(data)
            if total>PACKAGE_CAP:raise RuntimeError("package limit")
            digest.update(data);out.write(data)
    if digest.hexdigest()!=PACKAGE_SHA:raise RuntimeError("package checksum")
    with tarfile.open(archive,"r:gz") as tf:
        for name in ("tailscale","tailscaled"):
            member=tf.getmember(f"tailscale_{VERSION}_amd64/{name}")
            if not member.isfile() or not 0<member.size<=PACKAGE_CAP:raise RuntimeError("package member")
            raw=tf.extractfile(member).read(PACKAGE_CAP+1)
            if len(raw)!=member.size:raise RuntimeError("package member size")
            q=directory/name;q.write_bytes(raw);q.chmod(0o700)
    return directory/"tailscale",directory/"tailscaled"

def command(args,timeout=30):
    # No shell, no echoing commands or raw stdout/stderr on failure; JWT never logged.
    result=subprocess.run(args,capture_output=True,text=True,timeout=timeout)
    if result.returncode:raise RuntimeError("command exit "+str(result.returncode))
    return result.stdout

def daemon_pids():
    return {int(row.split()[0]) for row in command(["ps","-eo","pid=,comm="]).splitlines() if len(row.split())==2 and row.split()[1]=="tailscaled"}

def launch_and_probe():
    client=os.getenv("KOMIXI_WIF_CLIENT_ID","");audience=os.getenv("KOMIXI_WIF_AUDIENCE","")
    if not re.fullmatch(r"[A-Za-z0-9_-]{10,100}",client) or audience!="api.tailscale.com/"+client:raise RuntimeError("WIF identity config")
    if os.getenv("RUNNER_OS")!="Linux" or os.getenv("RUNNER_ARCH")!="X64" or platform.machine()!="x86_64":raise RuntimeError("hosted Linux AMD64 required")
    if daemon_pids() or pathlib.Path("/sys/class/net/tailscale0").exists():raise RuntimeError("existing network daemon")
    with tempfile.TemporaryDirectory(prefix="komixi-identity-") as temp:
        d=pathlib.Path(temp);cli,daemon=package(d);sock=d/"tailscaled.sock";proc=None;owned=None;verified=False;cleanup=True
        base=["sudo","-n",str(cli),"--socket="+str(sock)]
        try:
            proc=subprocess.Popen(["sudo","-n",str(daemon),"--state=mem:","--socket="+str(sock)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            for _ in range(80):
                if proc.poll() is not None:raise RuntimeError("daemon exited")
                if sock.exists():break
                time.sleep(.1)
            if not sock.exists():raise RuntimeError("daemon socket unavailable")
            pids=daemon_pids()
            if len(pids)!=1:raise RuntimeError("daemon identity")
            candidate=next(iter(pids));actual=command(["sudo","-n","readlink",f"/proc/{candidate}/exe"]).strip()
            if actual!=str(daemon):raise RuntimeError("daemon executable identity")
            owned=candidate
            jwt=token(audience)
            try:
                # Vendor WIF format; route and DNS each specified exactly once, false.
                command(base+["up","--accept-routes=false","--accept-dns=false","--advertise-tags=tag:komixi-github","--hostname=komixi-canary-"+os.environ["GITHUB_RUN_ID"],"--client-id="+client+"?preauthorized=true&ephemeral=true","--id-token="+jwt],timeout=45)
            finally:jwt=None
            prefs=json.loads(command(base+["debug","prefs"]));status=json.loads(command(base+["status","--json"]));me=status.get("Self",{})
            if prefs.get("RouteAll") is not False or prefs.get("CorpDNS") is not False or prefs.get("ExitNodeID") not in (None,"") or prefs.get("ExitNodeIP") not in (None,"") or status.get("BackendState")!="Running" or me.get("Tags")!=["tag:komixi-github"]:raise RuntimeError("restricted route/DNS/tag proof")
            print("KOMIXI_WIF_NETWORK_READY: no routes/DNS; restricted tag",flush=True)
            verified=ready()
        finally:
            # Startup failure may precede normal ownership discovery. Recover only
            # a process whose executable is the exact uniquely extracted binary.
            if owned is None and proc is not None:
                try:
                    matches=[pid for pid in daemon_pids() if command(["sudo","-n","readlink",f"/proc/{pid}/exe"]).strip()==str(daemon)]
                    if len(matches)==1:owned=matches[0]
                    elif matches:cleanup=False
                except Exception:cleanup=False
            if owned is not None:
                try:command(base+["logout"],timeout=10)
                except Exception:cleanup=False
                try:
                    if command(["sudo","-n","readlink",f"/proc/{owned}/exe"]).strip()!=str(daemon):raise RuntimeError("cleanup daemon mismatch")
                    command(["sudo","-n","kill","-TERM",str(owned)],timeout=10)
                except Exception:cleanup=False
            if proc is not None:
                try:proc.wait(timeout=10)
                except subprocess.TimeoutExpired:cleanup=False
            if daemon_pids():cleanup=False
        return verified and cleanup

def main():
    if (os.getenv("GITHUB_ACTIONS")!="true" or os.getenv("GITHUB_EVENT_NAME")!="workflow_dispatch"
        or os.getenv("GITHUB_REPOSITORY")!="cihanszgn/rockstargtavi" or os.getenv("GITHUB_REPOSITORY_ID")!="1451210113"
        or os.getenv("GITHUB_REPOSITORY_OWNER_ID")!="61523633" or os.getenv("GITHUB_REF")!="refs/heads/main"
        or os.getenv("GITHUB_WORKFLOW_REF")!="cihanszgn/rockstargtavi/.github/workflows/sosyal.yml@refs/heads/main"
        or os.getenv("KOMIXI_PRIVATE_SESSION_CANARY_ONLY")!="1" or os.getenv("KOMIXI_PRIVATE_SESSION_REMOTE")!="1" or not re.fullmatch(r"[0-9]{1,20}",os.getenv("GITHUB_RUN_ID",""))):
        return 2
    try:
        if not launch_and_probe():return 3
    except Exception:
        # No raw command lines, URLs, tokens, private peer or tracebacks in public logs.
        print("KOMIXI_WIF_IDENTITY_HOLD: restricted probe did not complete",flush=True);return 3
    print("KOMIXI_PRIVATE_IDENTITY_READY: no media/insert")
    return 0
if __name__=="__main__":sys.exit(main())
