"""Protected local resumable session handles: never put bearer-like Location URLs in public ledgers."""
import os, pathlib, re, secrets, stat, urllib.parse, json, hashlib, hmac

class SessionHold(Exception): pass
_LOCAL_STRICT=False
def _local_expected():
    return pathlib.Path(os.environ['LOCALAPPDATA'])/'rockstargtavi-sosyal'/'private-session-v1'
def _acl_policy(owner,user,protected,aces,*,directory):
    allowed={user,'S-1-5-18','S-1-5-32-544'}
    if owner!=user or (directory and not protected):raise SessionHold('private session owner or DACL protection')
    seen=set()
    for typ,flags,mask,sid in aces:
        if typ!=0 or sid not in allowed or (directory and flags&16) or not ((mask&0x001f01ff)==0x001f01ff or mask&0x10000000):
            raise SessionHold('private session ACL broader or incomplete')
        seen.add(sid)
    if seen!=allowed:raise SessionHold('private session ACL incomplete')
def _owner_acl(p,*,directory):
    try:
        import win32security,win32api,win32con
        token=win32security.OpenProcessToken(win32api.GetCurrentProcess(),win32con.TOKEN_QUERY)
        user=win32security.ConvertSidToStringSid(win32security.GetTokenInformation(token,win32security.TokenUser)[0])
        info=win32security.GetNamedSecurityInfo(str(p),win32security.SE_FILE_OBJECT,win32security.OWNER_SECURITY_INFORMATION|win32security.DACL_SECURITY_INFORMATION)
        owner=win32security.ConvertSidToStringSid(info.GetSecurityDescriptorOwner())
        control=info.GetSecurityDescriptorControl()[0]
        dacl=info.GetSecurityDescriptorDacl()
        if dacl is None:raise SessionHold('null private session DACL')
        aces=[]
        for i in range(dacl.GetAceCount()):
            ace=dacl.GetAce(i)
            if len(ace)!=3:raise SessionHold('unsupported private session ACE')
            (typ,flags),mask,sid=ace;aces.append((typ,flags,mask,win32security.ConvertSidToStringSid(sid)))
        _acl_policy(owner,user,bool(control&0x1000),aces,directory=directory)
    except SessionHold:raise
    except Exception:raise SessionHold('private session ACL verification unavailable') from None
def require_local_owner_storage():
    global _LOCAL_STRICT
    if os.name!='nt':raise SessionHold('local Windows storage required')
    expected=_local_expected()
    p=_directory()
    if p!=expected.absolute() or p!=expected.resolve():raise SessionHold('local session path not exact')
    _owner_acl(p,directory=True)
    _LOCAL_STRICT=True
    return p

def _directory():
    raw=os.environ.get("KOMIXI_PRIVATE_SESSION_DIR")
    if not raw: raise SessionHold("private session storage not configured")
    p=pathlib.Path(raw)
    if not p.is_absolute() or not p.is_dir() or p.is_symlink():raise SessionHold("private session storage unavailable")
    if any(q.is_symlink() for q in (p,*p.parents)):raise SessionHold("private session storage link")
    if os.name=="posix" and (p.stat().st_uid!=os.getuid() or stat.S_IMODE(p.stat().st_mode)&0o077):raise SessionHold("private session storage permissions")
    if os.name=="nt":
        # The directory is independently provisioned owner/System/Admin only. Reject NT reparse points.
        if any(getattr(q.stat(),"st_file_attributes",0)&0x400 for q in (p,*p.parents)):raise SessionHold("private session storage reparse point")
        try:import win32crypt
        except ImportError:raise SessionHold("private session encryption unavailable") from None
    resolved=p.resolve()
    repo=pathlib.Path(__file__).resolve().parents[1]
    if resolved==repo or repo in resolved.parents:raise SessionHold("private session path inside repository")
    if _LOCAL_STRICT:
        expected=_local_expected()
        if resolved!=expected.absolute() or resolved!=expected.resolve():raise SessionHold('local session path not exact')
        _owner_acl(resolved,directory=True)
    return resolved

def _valid_location(url):
    try:
        u=urllib.parse.urlsplit(url)
        return u.scheme=="https" and u.hostname == "www.googleapis.com" and not u.username and not u.password and u.port in (None,443) and len(url)<=8192 and u.path=="/upload/youtube/v3/videos" and not u.fragment and bool(urllib.parse.parse_qs(u.query).get("upload_id"))
    except (ValueError,TypeError):return False

def _seal(b):
    if os.name=="nt":
        import win32crypt
        return win32crypt.CryptProtectData(b,"Komixi private resumable session",None,None,None,1)
    return b

def _open(b):
    if os.name=="nt":
        import win32crypt
        return win32crypt.CryptUnprotectData(b,None,None,None,1)[1]
    return b

def ready():
    try:_directory();return True
    except (OSError,SessionHold):return False

def binding(record):
    try:
        values={k:record[k] for k in ("id","onay_nesil","medya_sha256","boyut","metin_ozeti","platform","bicim","hesap","gizli")}
        if not isinstance(values["id"],str) or not values["id"] or type(values["onay_nesil"]) is not int or values["onay_nesil"]<=0 or type(values["boyut"]) is not int or values["boyut"]<=0:
            raise ValueError()
        if values["platform"]!="youtube" or values["bicim"]!="short" or values["gizli"] is not True or not isinstance(values["hesap"],str) or not values["hesap"]:raise ValueError()
        for k in ("medya_sha256","metin_ozeti"):
            if not isinstance(values[k],str) or not re.fullmatch(r"[0-9a-f]{64}",values[k]):raise ValueError()
        return hashlib.sha256(json.dumps(values,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    except (KeyError,TypeError,ValueError):raise SessionHold("invalid private intent binding") from None

def save(url, record):
    if not _valid_location(url):raise SessionHold("invalid private session location")
    fingerprint=binding(record)
    p=_directory();ref=secrets.token_hex(32);f=p/(ref+".session")
    try:
        sealed=_seal(json.dumps({"url":url,"binding":fingerprint},separators=(",",":")).encode("utf-8"))
        fd=os.open(f,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,"wb") as out:out.write(sealed);out.flush();os.fsync(out.fileno())
        if _LOCAL_STRICT:_owner_acl(f,directory=False)
        return ref
    except Exception:raise SessionHold("private session persistence failed") from None

def load(ref, record):
    if not isinstance(ref,str) or not re.fullmatch(r"[0-9a-f]{64}",ref):raise SessionHold("invalid session reference")
    p=_directory();f=p/(ref+".session")
    try:
        st=f.lstat()
        if not stat.S_ISREG(st.st_mode) or getattr(st,"st_file_attributes",0)&0x400 or st.st_size>32768:raise SessionHold("invalid session object")
        if os.name=="posix" and (st.st_uid!=os.getuid() or stat.S_IMODE(st.st_mode)&0o077):raise SessionHold("private session object permissions")
        if _LOCAL_STRICT:_owner_acl(f,directory=False)
        data=json.loads(_open(f.read_bytes()).decode("utf-8"))
        if not hmac.compare_digest(data["binding"],binding(record)):raise SessionHold("private intent mismatch")
        url=data["url"]
        if not _valid_location(url):raise SessionHold("invalid session object")
        return url
    except Exception:raise SessionHold("private session unavailable") from None

