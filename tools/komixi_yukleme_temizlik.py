"""Fail-closed, Windows-only generated-media cleanup.
A caller must provide a freshly persisted origin receipt from authenticated YouTube status,
and hold the actual exclusive Komixi job lease. Nothing fetches, uploads or notifies here.
"""
from __future__ import annotations
import hashlib, json, os, pathlib, re, stat
from datetime import datetime, timezone

_ID = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)-(klip|canli)-(\d{2,4})\Z")
_HEX = re.compile(r"[0-9a-f]{64}\Z")
_VIDEO = re.compile(r"[A-Za-z0-9_-]{11}\Z")
_REPARSE = 0x400

def _hex(s):
    return isinstance(s,str) and bool(_HEX.fullmatch(s))

def youtube_receipt(row, response, observed_at, *, expected_channel):
    """Parse an authenticated videos.list(part=status,id=...) response; no I/O.
    Failure does not change the existing upload-complete ledger status."""
    if not isinstance(expected_channel,str) or not re.fullmatch(r"UC[A-Za-z0-9_-]+",expected_channel):
        return None
    if not isinstance(row,dict) or row.get("sosyal_tur")!="klip" or row.get("durum")!="tamam" or row.get("gizli") is not True or row.get("platform")!="youtube" or row.get("bicim")!="short":
        return None
    vid, sha, gen, account = row.get("kimlik"),row.get("medya_sha256"),row.get("onay_nesil"),row.get("hesap")
    if not isinstance(account,str) or not account or not isinstance(vid,str) or not _VIDEO.fullmatch(vid) or not _hex(sha) or type(gen) is not int or gen<1:
        return None
    if row.get("url")!=f"https://www.youtube.com/shorts/{vid}":
        return None
    items=response.get("items") if isinstance(response,dict) else None
    if not isinstance(items,list) or len(items)!=1 or not isinstance(items[0],dict):
        return None
    item=items[0]; s=item.get("status"); snippet=item.get("snippet")
    if not isinstance(snippet,dict) or snippet.get("channelId")!=expected_channel: return None
    if item.get("id")!=vid or not isinstance(s,dict) or s.get("privacyStatus")!="private" or s.get("uploadStatus")!="processed" or s.get("publishAt"):
        return None
    if not isinstance(observed_at,datetime) or observed_at.tzinfo is None:
        return None
    return dict(source="youtube.videos.list",id=row.get("id"),video_id=vid,media_sha256=sha,generation=gen,
                account=account,channel_id=expected_channel,privacy="private",upload_status="processed",verified_at=observed_at.astimezone(timezone.utc).isoformat())

def currently_private(row,expected_channel):
    """Actual authenticated read only; a historic receipt cannot prove current privacy."""
    try:
        import youtube_kanal as yt
        token,_=yt.erisim("klip")
        vid=row.get("kimlik")
        if not isinstance(vid,str) or not _VIDEO.fullmatch(vid): return False
        _,response=yt.istek("GET","https://www.googleapis.com/youtube/v3/videos?part=status,snippet&id="+vid,
                            basliklar={"Authorization":f"Bearer {token}"},zaman=30)
        return youtube_receipt(row,response,datetime.now(timezone.utc),expected_channel=expected_channel) is not None
    except Exception:  # Unknown authentication/network/schema must preserve bytes.
        return False

def proof(clip_id, entry, ledger, *, fresh_persisted_origin):
    """Require exactly one completed private receipt; any in-flight or other unresolved row holds bytes."""
    if fresh_persisted_origin is not True or not isinstance(ledger,dict) or not isinstance(entry,dict) or entry.get("tur")!="klip":
        return None
    rows=[r for r in ledger.values() if isinstance(r,dict) and r.get("id")==clip_id]
    if len(rows)!=1:
        return None
    r=rows[0]; a=entry.get("onay") or {}; y=entry.get("yayinda") or {}; b=entry.get("buyuk") or {}
    qual=entry.get("kalite") or {}
    if not all(isinstance(v,dict) for v in (a,y,b,qual)):
        return None
    sha=r.get("medya_sha256"); gen=r.get("onay_nesil"); vid=r.get("kimlik"); q=r.get("temizlik_kaniti"); account=r.get("hesap")
    if (r.get("temizlik_adayi") is not True or r.get("sosyal_tur")!="klip" or r.get("durum")!="tamam" or r.get("platform")!="youtube" or r.get("bicim")!="short" or r.get("gizli") is not True
        or not isinstance(account,str) or not account or any(x!=account for x in (entry.get("hesap"),y.get("hesap")))
        or a.get("otomatik") is not True or a.get("gizli") is not True or entry.get("beklet")
        or not _hex(sha) or type(gen) is not int or gen<1 or not isinstance(vid,str) or not _VIDEO.fullmatch(vid)
        or entry.get("youtube")!=r.get("url") or r.get("url")!=f"https://www.youtube.com/shorts/{vid}"
        or any(x!=sha for x in (a.get("medya_sha256"),a.get("video_sha256"),y.get("medya_sha256"),y.get("video_sha256"),
                                qual.get("medya_sha256")))
        or any(x!=gen for x in (a.get("nesil"),y.get("onay_nesil"),b.get("baglanti_nesil"),b.get("onay_nesil")))
        or not isinstance(q,dict)):
        return None
    expected=dict(source="youtube.videos.list",id=clip_id,video_id=vid,media_sha256=sha,generation=gen,
                  account=account,privacy="private",upload_status="processed")
    if not isinstance(q.get("channel_id"),str) or not re.fullmatch(r"UC[A-Za-z0-9_-]+",q["channel_id"]): return None
    if any(q.get(k)!=v for k,v in expected.items()):
        return None
    try:
        stamp=datetime.fromisoformat(q["verified_at"])
        if stamp.tzinfo is None: return None
    except (KeyError,TypeError,ValueError):
        return None
    return sha

def _direct(p):
    """No links, Windows junctions/reparse or hardlink media; all existing ancestors checked."""
    p=pathlib.Path(p)
    for x in [p,*p.parents]:
        try: s=x.lstat()
        except FileNotFoundError:
            if x==p: continue
            return False
        if stat.S_ISLNK(s.st_mode) or getattr(s,"st_file_attributes",0)&_REPARSE:
            return False
    return p.resolve(strict=False)==p.absolute()

def _strict_json(path):
    if not _direct(path) or not path.is_file():
        raise ValueError("unsafe metadata path")
    def pairs(items):
        d=dict(items)
        if len(d)!=len(items): raise ValueError("duplicate JSON key")
        return d
    return json.loads(path.read_text(encoding="utf-8"),object_pairs_hook=pairs)

def paths(root,clip_id,sha):
    """Derive literal allowlisted output paths from stable clip key, never accept external path."""
    m=_ID.fullmatch(clip_id) if isinstance(clip_id,str) else None
    if not m or ".." in clip_id or not _hex(sha):
        return []
    root=pathlib.Path(root)
    if root.name!="cikti" or not root.is_absolute() or not _direct(root):
        return []
    folder,kind,num=m.groups(); d=root/folder; stem=f"{kind}-{num}"
    meta=d/(stem+".json"); final=d/(stem+".mp4")
    try:
        if _strict_json(meta).get("dosya")!=final.name or not _direct(final):
            return []
    except (OSError,TypeError,ValueError,AttributeError):
        return []
    result=[(final,sha)]
    side=d/(stem+".temiz.json"); clean=d/(stem+".temiz.mp4")
    if side.exists():
        try:
            v=_strict_json(side)
            if v.get("yazili_sha256")==sha and _hex(v.get("temiz_sha256")) and _direct(clean):
                result.append((clean,v["temiz_sha256"]))
        except (OSError,TypeError,ValueError,AttributeError): pass
    return result

def _norm(p):
    return os.path.normcase(os.path.normpath(str(p).removeprefix("\\\\?\\")))

def _delete_windows(path,expect,lease,pending,remote_ready):
    """Delete by verified Windows handle, not by a race-prone later path unlink."""
    if os.name!="nt" or not _direct(path):
        return "held"
    if not path.exists():
        return "already_absent"
    import ctypes, msvcrt
    from ctypes import wintypes as wt
    k=ctypes.WinDLL("kernel32",use_last_error=True)
    k.CreateFileW.argtypes=[wt.LPCWSTR,wt.DWORD,wt.DWORD,wt.LPVOID,wt.DWORD,wt.DWORD,wt.HANDLE]
    k.CreateFileW.restype=wt.HANDLE
    k.CloseHandle.argtypes=[wt.HANDLE]; k.CloseHandle.restype=wt.BOOL
    k.GetFinalPathNameByHandleW.argtypes=[wt.HANDLE,wt.LPWSTR,wt.DWORD,wt.DWORD];k.GetFinalPathNameByHandleW.restype=wt.DWORD
    k.SetFileInformationByHandle.argtypes=[wt.HANDLE,ctypes.c_int,wt.LPVOID,wt.DWORD];k.SetFileInformationByHandle.restype=wt.BOOL
    # GENERIC_READ|DELETE, share READ only: no competing writer/deleter can open while verified.
    h=k.CreateFileW(str(path),0x80000000|0x10000,1,None,3,0x00200000,None)
    if h in (None,ctypes.c_void_p(-1).value):
        return "held"
    fd=None
    try:
        buf=ctypes.create_unicode_buffer(32768)
        n=k.GetFinalPathNameByHandleW(h,buf,len(buf),0)
        if not n or n>=len(buf) or _norm(buf.value)!=_norm(path):
            return "held"
        fd=msvcrt.open_osfhandle(h,os.O_RDONLY|os.O_BINARY)
        with os.fdopen(fd,"rb") as f:
            fd=-1
            st=os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or getattr(st,"st_file_attributes",0)&_REPARSE:
                return "held"
            digest=hashlib.file_digest(f,"sha256").hexdigest()
            end=os.fstat(f.fileno())
            if digest!=expect or (st.st_size,st.st_mtime_ns,st.st_ctime_ns)!=(end.st_size,end.st_mtime_ns,end.st_ctime_ns):
                return "held"
            if not lease() or pending() or not remote_ready(path,expect) or not lease() or pending():
                return "held"
            yes=wt.BOOL(True)
            if not k.SetFileInformationByHandle(h,4,ctypes.byref(yes),ctypes.sizeof(yes)):
                return "held"
        return "deleted"
    except (OSError,ValueError):
        return "held"
    finally:
        if fd is None:
            k.CloseHandle(h)
        elif fd!=-1:
            os.close(fd)

def cleanup(root,clip_id,entry,ledger,*,fresh_persisted_origin,lease,pending,dry_run=True,remote_ready=None):
    """No caller may set dry_run=False without existing actual job lock and no pending dependencies."""
    sha=proof(clip_id,entry,ledger,fresh_persisted_origin=fresh_persisted_origin)
    if not sha or not callable(lease) or not callable(pending) or not lease() or pending():
        return {}
    if not dry_run and not callable(remote_ready):return {}
    candidates=paths(root,clip_id,sha)
    # If final path exists but does not match, do not remove any variant.
    if candidates and candidates[0][0].exists():
        p,h=candidates[0]
        try:
            if p.lstat().st_nlink!=1:
                return {}
            with p.open("rb") as f:
                if hashlib.file_digest(f,"sha256").hexdigest()!=h:
                    return {}
        except OSError: return {}
    result={}
    for p,h in candidates:
        if "held" in result.values():
            result[p.name]="held"
            continue
        if dry_run:
            try:
                if not p.exists():
                    result[p.name]="already_absent"
                elif p.lstat().st_nlink!=1:
                    result[p.name]="held"
                else:
                    with p.open("rb") as f:
                        result[p.name]="eligible_audit_only" if hashlib.file_digest(f,"sha256").hexdigest()==h else "held"
            except OSError:
                result[p.name]="held"
        else:
            result[p.name]=_delete_windows(p,h,lease,pending,remote_ready)
    return result

def remote_library_row(clip_id,entry,ledger,package,base_url,*,fresh_persisted_origin):
    """Metadata-only panel row after safe local removal; editor cannot be used."""
    sha=proof(clip_id,entry,ledger,fresh_persisted_origin=fresh_persisted_origin)
    if not sha or not isinstance(package,dict):
        return None
    y=entry.get("yayinda") or {}; m=entry.get("metin") or {}
    name=y.get("mp4_540")
    preview=""
    if isinstance(base_url,str) and base_url.startswith("https://") and isinstance(name,str) and re.fullmatch(r"[A-Za-z0-9._-]+",name) and ".." not in name:
        preview=base_url.rstrip("/")+"/"+name
    return {"kimlik":clip_id,"video_sha256":sha,"yayinci":entry.get("yayinci") or package.get("yayinci") or "",
            "oyun":entry.get("oyun") or package.get("oyun") or "","yayin_tarihi":entry.get("yayin_tarihi") or "",
            "baslik":m.get("baslik") or package.get("baslik") or clip_id,"aciklama":m.get("aciklama") or "",
            "etiketler":m.get("etiketler") or [],"durum":"yayinda","durum_ad":"YouTube'da gizli / yerel dosya temizlendi",
            "youtube_url":entry["youtube"],"onizleme_url":preview,"yerel_medya":False,"duzenlenebilir":False,
            "silme_onerisi":False,"temiz":False,"temiz_uretilebilir":False,"uyarilar":[],"surumler":[]}

def _marker_path(root,clip_id,sha):
    c=paths(root,clip_id,sha)
    return c[0][0].with_suffix(".temizlik.json") if c else None

def _marker_write(path,doc):
    """Atomic metadata before unlink; never overwrite unrelated files."""
    import tempfile
    if not _direct(path):
        raise ValueError("unsafe marker")
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,prefix=path.name+".",suffix=".tmp",delete=False) as f:
        tmp=pathlib.Path(f.name)
        json.dump(doc,f,ensure_ascii=False,sort_keys=True)
        f.flush();os.fsync(f.fileno())
    try:
        if not _direct(path): raise ValueError("unsafe marker")
        os.replace(tmp,path)
    finally:
        if tmp.exists(): tmp.unlink()

def cleanup_after_authorization(root,clip_id,local_entry,remote_entry,ledger,library_row,*,authorize,lease,pending,expected_channel,verify_current,archive=None):
    """Production adapter entry: fresh origin receipt is read by caller, server atomically freezes queue."""
    sha=proof(clip_id,remote_entry,ledger,fresh_persisted_origin=True)
    if not sha or proof(clip_id,local_entry,ledger,fresh_persisted_origin=True)!=sha or not lease() or pending():
        return {}
    if (not isinstance(library_row,dict) or library_row.get("kimlik")!=clip_id
        or library_row.get("video_sha256")!=sha or library_row.get("durum")!="yayinda"
        or library_row.get("youtube_url")!=remote_entry.get("youtube")):
        return {}
    preflight=cleanup(root,clip_id,local_entry,ledger,fresh_persisted_origin=True,lease=lease,pending=pending,dry_run=True)
    if not preflight or "held" in preflight.values() or all(v=="already_absent" for v in preflight.values()): return {}
    marker=_marker_path(root,clip_id,sha)
    if marker is None: return {}
    row=next(r for r in ledger.values() if isinstance(r,dict) and r.get("id")==clip_id)
    if row["temizlik_kaniti"].get("channel_id")!=expected_channel: return {}
    identity={k:row["temizlik_kaniti"][k] for k in ("id","video_id","channel_id","media_sha256","generation")}
    # Past cleanup marker is not Drive proof; missing local variant is permitted
    # only with a valid archived receipt already persisted by this new gate.
    if archive is None or not verify_current(row,expected_channel) or not lease() or pending():return {}
    try:
        old=_strict_json(marker) if marker.exists() else {}
        if old and old.get("identity")!=identity:return {}
        prior=old.get("drive_archives") if old.get("surum")==2 else {}
        if not isinstance(prior,dict):return {}
        drive_archives={}
        for index,(p,h) in enumerate(paths(root,clip_id,sha)):
            role="final" if index==0 else "clean"
            if p.exists():
                record=archive.ensure(p,h,identity,role)
            else:
                record=prior.get(p.name)
                if record is None:
                    if role=="clean":continue # never existed/deleted variant; nothing to remove
                    return {}                 # historical missing final has no authoritative archive
            if record is None or not archive.verify(record,identity,h,role):return {}
            drive_archives[p.name]=record
        if not drive_archives or not lease() or pending():return {}
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return {}
    def remote_ready(p,h):
        # Called while actual Windows read/delete handle excludes writers.
        role="clean" if p.name.endswith(".temiz.mp4") else "final"
        record=drive_archives.get(p.name)
        return bool(record and verify_current(row,expected_channel) and archive.verify(record,identity,h,role))
    # Recheck actual current privacy after the original persisted receipt and before deleting.
    if not verify_current(row,expected_channel) or not lease() or pending(): return {}
    # A durable server grant is an atomic freeze, not a transient queue-count observation.
    if not authorize(identity) or not lease() or pending(): return {}
    safe_row={k:row.get(k) for k in ("id","kimlik","url","durum","gizli","platform","bicim","medya_sha256",
                                              "onay_nesil","sosyal_tur","hesap","temizlik_adayi","temizlik_kaniti")}
    snap={k:remote_entry.get(k) for k in ("tur","hesap","youtube","beklet")}
    snap["onay"]={k:remote_entry["onay"].get(k) for k in ("otomatik","gizli","nesil","medya_sha256","video_sha256")}
    snap["yayinda"]={k:remote_entry["yayinda"].get(k) for k in ("hesap","onay_nesil","medya_sha256","video_sha256")}
    snap["kalite"]={"medya_sha256":remote_entry["kalite"].get("medya_sha256")}
    snap["buyuk"]={k:remote_entry["buyuk"].get(k) for k in ("baglanti_nesil","onay_nesil")}
    doc={"surum":2,"identity":identity,"ledger":safe_row,"entry":snap,"row":library_row,"drive_archives":drive_archives}
    try:
        if marker.exists():
            old=_strict_json(marker)
            if old.get("identity")!=identity: return {}
        _marker_write(marker,doc)
    except (OSError,ValueError,TypeError,AttributeError):
        return {}
    return cleanup(root,clip_id,local_entry,ledger,fresh_persisted_origin=True,lease=lease,pending=pending,dry_run=False,remote_ready=remote_ready)

def cleaned_library_rows(root,manifest,existing_ids):
    """Keep archived private-upload rows visible using durable marker and retained metadata."""
    root=pathlib.Path(root)
    if not root.is_dir() or not _direct(root): return []
    out=[]
    for marker in root.glob("*/*.temizlik.json"):
        try:
            x=_strict_json(marker); identity=x.get("identity") or {}; clip_id=identity.get("id"); row=x.get("row")
            if clip_id in existing_ids or not isinstance(row,dict) or row.get("kimlik")!=clip_id: continue
            entry=(manifest.get("ogeler") or {}).get(clip_id)
            ledger={"receipt":x.get("ledger")}
            sha=proof(clip_id,x.get("entry"),ledger,fresh_persisted_origin=True)
            current=proof(clip_id,entry,ledger,fresh_persisted_origin=True)==sha
            if not sha or identity.get("media_sha256")!=sha or _marker_path(root,clip_id,sha)!=marker: continue
            final=paths(root,clip_id,sha)[0][0]
            if final.exists(): continue
            # Full original schema remains available; no local preview/edit actions permitted.
            row=dict(row,yerel_medya=False,duzenlenebilir=False,temiz=False,temiz_uretilebilir=False,
                     silme_onerisi=False,medya={},surumler=[],durum="yayinda",
                     durum_ad=("Gizli yükleme doğrulandı / yerel medya temizlendi" if current else "Yerel medya temizlendi / uzak kayıt değişti"))
            out.append(row)
        except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError):
            continue
    return out


