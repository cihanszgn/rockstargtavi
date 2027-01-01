"""Bounded finished Kick speech scouting. No network, no publication authority."""
import math

STEP = 300
LIMIT = 6
VERSION = 3

def finite(x):
    return type(x) in (int, float) and math.isfinite(x)

def plan(duration, candidates, examined=(), *, available=None, required=()):
    if not finite(duration) or duration <= 0:
        raise ValueError("invalid VOD duration")
    count = math.ceil(duration / STEP)
    done = set(examined)
    if any(type(i) is not int or not 0 <= i < count for i in done):
        raise ValueError("invalid examined core")
    allowed=set(range(count)) if available is None else set(available)
    if any(type(i) is not int or not 0<=i<count for i in allowed):raise ValueError("invalid available core")
    allowed-=done
    ranks = []
    for c in candidates:
        z, score = c.get("zirve_sn"), c.get("puan")
        a, b = c.get("klip_baslangic_sn"), c.get("klip_bitis_sn")
        if not all(finite(x) for x in (z, score, a, b)) or not 0 <= a <= z <= b <= duration:
            continue
        lo, hi = max(0, min(a-15, z-40)), min(duration, max(b+15,z+20))
        context = set(range(int(lo//STEP), math.ceil(hi/STEP)))
        if context and context<=allowed:
            ranks.append((-score,z,context))
    selected=set(required)
    if len(selected)>LIMIT-2 or any(type(i) is not int for i in selected) or not selected<=allowed:
        raise ValueError("pinned recovery core unavailable")
    for _,_,context in sorted(ranks,key=lambda r:(r[0],r[1])):
        if len(selected|context)<=LIMIT-2:
            selected.update(context)
    # Deterministic widest uncovered gap, selecting contiguous pairs to retain context.
    while len(selected)<LIMIT:
        remaining=allowed-selected
        if not remaining:break
        runs=[]
        for i in sorted(remaining):
            if runs and runs[-1][-1]+1==i:runs[-1].append(i)
            else:runs.append([i])
        run=min(runs,key=lambda r:(-len(r),r[0]))
        first=run[(len(run)-1)//2]
        selected.add(first)
        if len(selected)<LIMIT and first+1 in remaining:selected.add(first+1)
    return sorted(selected)

def spans(cores, duration, gaps=()):
    """Only exact actual core intervals; split at every real discontinuity."""
    out=[]
    for a,b in sorted(cores):
        if not all(finite(x) for x in (a,b,duration)) or not 0<=a<b<=duration or a%STEP!=0 or b>min(duration,a+STEP):
            raise ValueError("invalid verified core")
        if out and a<out[-1][1]:raise ValueError("overlapping verified cores")
        if out and a==out[-1][1]:out[-1][1]=b
        else:out.append([a,b])
    for gap in gaps:
        a,b=gap
        if not finite(a) or not finite(b) or a>b:raise ValueError("invalid HLS gap")
        updated=[]
        for lo,hi in out:
            if a>=hi or b<=lo:updated.append([lo,hi])
            else:
                if lo<a:updated.append([lo,a])
                if b<hi:updated.append([b,hi])
        out=updated
    return out

def contains(intervals,a,b):
    return finite(a) and finite(b) and a<b and any(lo<=a<b<=hi for lo,hi in intervals)

def covered_cores(measurements, requested, duration, load):
    """Check exact measured checkpoint identity and coverage; actual Drive verifier upstream."""
    expected=set(requested); rows=[]; seen=set()
    for m in measurements:
        p=m["parca_yolu"]; v=load(p); a,b=v["aralik"]
        i=int(a//STEP)
        if i not in expected or i in seen or a!=i*STEP or b!=min((i+1)*STEP,duration) or v.get("delikler") or not v.get("ses_drive_ref"):
            raise ValueError("unexpected or incomplete ASR receipt")
        seen.add(i);rows.append((a,b))
    # ENDLIST may shorten final rounded VOD duration; caller passes confirmed effective endpoint.
    if seen!=expected:raise ValueError("missing requested ASR receipt")
    return rows

def safe_words(words, intervals):
    return [[w for w in words if lo<=w["bas"]<w["bit"]<=hi] for lo,hi in intervals]

def strict_cores(cores,end):
    if not finite(end) or end<=0 or not isinstance(cores,list) or not 0<len(cores)<=LIMIT or any(type(i) is not int or not 0<=i<math.ceil(end/STEP) for i in cores) or cores!=sorted(set(cores)):
        raise ValueError("invalid bounded core list")
    return spans([(i*STEP,min((i+1)*STEP,end)) for i in cores],end)

def strict_slice(c,folder,*,load_checkpoint=True):
    import pathlib,hashlib,json,re
    end=c["effective_end"];cores=c["cores"];base=strict_cores(cores,end)
    intervals=c["intervals"]
    if intervals!=spans([(i*STEP,min((i+1)*STEP,end)) for i in cores],end,c["gaps"]):raise ValueError("bounded interval/gap proof mismatch")
    if not isinstance(intervals,list) or not intervals or any(not isinstance(x,list) or len(x)!=2 or not contains(base,*x) for x in intervals) or any(x[1]>y[0] for x,y in zip(intervals,intervals[1:])):
        raise ValueError("bounded intervals outside exact core union")
    rows=c["receipts"]
    if not isinstance(rows,list) or [r.get("core") for r in rows]!=cores:raise ValueError("bounded receipt/core set mismatch")
    folder=pathlib.Path(folder).resolve()
    for r in rows:
        if set(r)!={"core","path","sha256","reference"} or not re.fullmatch(r"[0-9a-f]{64}",r["sha256"]):raise ValueError("invalid bounded receipt descriptor")
        path=pathlib.Path(r["path"])
        if path.parent.parent.resolve()!=folder or path.is_symlink() or not path.is_file():raise ValueError("bounded checkpoint outside selected VOD")
        ref=r["reference"];chunk=ref["chunk"]
        i=r["core"];a=i*STEP;b=min((i+1)*STEP,end)
        if set(ref)!={"kind","chunk"} or ref["kind"]!="drive-audio-v1" or not re.fullmatch(r"[0-9a-f]{64}",chunk["key"]) or chunk["start"]!=max(0,a-15) or chunk["end"]!=min(end,b+15):
            raise ValueError("bounded receipt timeline mismatch")
        if load_checkpoint:
            raw=path.read_bytes();v=json.loads(raw)
            if hashlib.sha256(raw).hexdigest()!=r["sha256"] or v["aralik"]!=[a,b] or v.get("delikler") or v.get("ses_drive_ref")!=ref or v["ses_bas_sn"]!=chunk["start"]:
                raise ValueError("bounded checkpoint/receipt changed")
    visual=c["visual_proxy_intervals"]
    if not isinstance(visual,list) or any(not isinstance(x,list) or len(x)!=2 or not contains(intervals,*x) for x in visual):raise ValueError("visual proxy outside observed scope")
    return rows

def capture_rows(measurements,cores,end,folder,plan,imza,surum,t0):
    import pathlib,hashlib,json
    rows=[]
    for m in measurements:
        path=pathlib.Path(m["parca_yolu"]);raw=path.read_bytes();v=json.loads(raw)
        a,b=v["aralik"];ref=v["ses_drive_ref"];chunk=ref["chunk"]
        start=max(0,a-15);stop=min(end,b+15)
        tags=(["hls3"] if "-hls3" in path.parent.name else [])+(["pdt2"] if path.parent.name.endswith("-pdt2") else [])
        name=imza([surum,t0,start,stop]+tags)+".wav"
        # Existing authenticated lifecycle derives exact VOD+name+window key.
        expected=plan(folder,name,stop-start,start,stop)
        if chunk["key"]!=expected["key"]:raise ValueError("bounded receipt belongs to another VOD/window")
        rows.append({"core":int(a//STEP),"path":str(path),"sha256":hashlib.sha256(raw).hexdigest(),"reference":ref})
    rows.sort(key=lambda x:x["core"])
    return rows

def approved_clip(clip,c):
    a,b=clip.get("klip_baslangic_sn"),clip.get("klip_bitis_sn")
    if not contains(c["intervals"],a,b):return False
    for name,target,field in (("konusma_ses_referansi",a,"hedef_bas_sn"),("konusma_son_ses_referansi",b,"hedef_bitis_sn")):
        ref=clip.get(name)
        if not isinstance(ref,dict) or ref.get(field)!=target:return False
        matches=[r["reference"] for r in c["receipts"] if r["reference"]==ref.get("drive_audio")]
        if len(matches)!=1:return False
        chunk=matches[0]["chunk"]
        if ref.get("bas_sn")!=chunk["start"] or not chunk["start"]<=target<=chunk["end"]:return False
    return True

def reconcile_slice(c,folder,lifecycle,broker,imza,surum,t0):
    from komixi_audio_cache import CacheBlocked
    import pathlib,time
    try:
        rows=strict_slice(c,folder)
        for r in rows:
            ref=r["reference"];chunk=ref["chunk"];path=pathlib.Path(r["path"])
            start,stop=chunk["start"],chunk["end"]
            tags=(["hls3"] if "-hls3" in path.parent.name else [])+(["pdt2"] if path.parent.name.endswith("-pdt2") else [])
            name=imza([surum,t0,start,stop]+tags)+".wav"
            if lifecycle.plan(folder,name,stop-start,start,stop)["key"]!=chunk["key"]:raise ValueError("bounded receipt VOD mismatch")
            lifecycle.reconcile_cached(ref,broker,now=int(time.time()))
    except (OSError,ValueError,TypeError,KeyError) as e:raise CacheBlocked("bounded checkpoint proof unavailable") from e

def reconcile_pending(pending,folder,lifecycle,broker,imza,surum,t0):
    from komixi_audio_cache import CacheBlocked
    c=pending["konusma"]["bounded_coverage"]
    reconcile_slice(c,folder,lifecycle,broker,imza,surum,t0)
    if any(not approved_clip(x,c) for x in pending["klipler"]):raise CacheBlocked("bounded candidate receipt mismatch")

def _folder(path,state):
    import pathlib
    return pathlib.Path(path).parent.parent/"dokum"/state["identity"]["vod"].replace(":","-")

def preserve_family(path,num):
    # Ordinary/manual cleanup cannot move reserved bounded output families.
    # Even malformed state fails closed for this one high namespace.
    return type(num) is int and num>=100101 and (path.exists() or path.is_symlink())


def state_path(path):
    return path.with_name(path.stem+".coverage-v3.json")

def _identity(vod, cfg):
    import hashlib,json
    return {"vod":vod["anahtar"],"start":vod["t0_epoch"],"duration":vod["sure_sn"],
            "config":hashlib.sha256(json.dumps(cfg,sort_keys=True,ensure_ascii=False).encode()).hexdigest()}

def load_state(path,vod,cfg):
    import json
    from komixi_audio_cache import CacheBlocked
    expected=_identity(vod,cfg)
    if not path.exists():
        if path.is_symlink():raise CacheBlocked("bounded state symlink")
        return {"version":VERSION,"identity":expected,"examined":[],"sequence":0,"pending":None,"history":[],"model_reservations":[]}
    try:
        if path.is_symlink():raise ValueError()
        state=json.loads(path.read_text(encoding='utf8'))
        if set(state)!={"version","identity","examined","sequence","pending","history","model_reservations"} or state["version"]!=VERSION or state["identity"]!=expected:raise ValueError()
        reservations=state["model_reservations"]
        cap,cost=model_budget(vod["sure_sn"],cfg)
        if not isinstance(reservations,list) or any(type(n) is not int or n!=cost for n in reservations) or sum(reservations)>cap:raise ValueError()
        sequence=state["sequence"]
        if type(sequence) is not int or not 0<=sequence<=len(reservations) or len(state["history"])!=sequence:raise ValueError()
        count=math.ceil(vod["sure_sn"]/STEP)
        done=state["examined"]
        if not isinstance(done,list) or any(type(i) is not int or not 0<=i<count for i in done) or done!=sorted(set(done)):raise ValueError()
        recorded=[];effective=None
        for i,h in enumerate(state["history"],1):
            if set(h)!={"sequence","cores","intervals","effective_end","produced","candidate_ids","visual_proxy_intervals","receipts","scout_invocations","gaps","cached_only"} or h["sequence"]!=i or type(h["produced"]) is not bool or type(h["cached_only"]) is not bool:raise ValueError()
            if not isinstance(h["cores"],list) or not 0<len(h["cores"])<=LIMIT or any(type(x) is not int for x in h["cores"]):raise ValueError()
            if set(recorded)&set(h["cores"]):raise ValueError()
            end=h["effective_end"]
            if not finite(end) or not 0<end<=vod["sure_sn"] or (effective is not None and effective!=end):raise ValueError()
            effective=end
            if any(not 0<=x<math.ceil(end/STEP) for x in h["cores"]):raise ValueError()
            strict_slice(h,_folder(path,state))
            if type(h["scout_invocations"]) is not int or not 1<=h["scout_invocations"]<=cost:raise ValueError()
            ids=h["candidate_ids"]
            if not isinstance(ids,list) or len(ids)>=100 or ids!=[100000+i*100+j for j in range(1,len(ids)+1)] or any(type(x) is not int for x in ids) or (h["produced"] and (not ids or i!=sequence)):
                raise ValueError("bounded candidate history identity")
            recorded.extend(h["cores"])
        if sorted(recorded)!=done:raise ValueError()
        if state["pending"] is not None:
            pending=state["pending"]; c=pending["konusma"]["bounded_coverage"]
            strict_slice(c,_folder(path,state))
            if c.get("valid_scout") is not True or type(c.get("cached_only")) is not bool or set(c["cores"])&set(done) or not c["cores"] or pending.get("coverage_sequence")!=sequence+1 or (effective is not None and effective!=c["effective_end"]):raise ValueError()
            if type(c.get("scout_invocations")) is not int or not 1<=c["scout_invocations"]<=cost or len(reservations)<sequence+1:raise ValueError()
            clips=pending["klipler"]
            if any(h["produced"] for h in state["history"]) or not isinstance(clips,list) or len(clips)>=100 or any(type(x.get("no")) is not int or x["no"]!=100000+(sequence+1)*100+j or not approved_clip(x,c) for j,x in enumerate(clips,1)):raise ValueError()
        return state
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as e:
        raise CacheBlocked("bounded coverage checkpoint invalid or changed") from e

def _write(path,state):
    import json,os,uuid
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(path.name+"."+uuid.uuid4().hex+".tmp")
    try:
        with tmp.open('x',encoding='utf8') as f:
            json.dump(state,f,ensure_ascii=False,sort_keys=True);f.flush();os.fsync(f.fileno())
        tmp.replace(path)
    finally:
        if tmp.exists():tmp.unlink()

def stage_result(path,state,result):
    from komixi_audio_cache import CacheBlocked
    if state["pending"] is not None:raise CacheBlocked("bounded scout pending")
    c=result.get("konusma",{}).get("bounded_coverage") or {}
    if c.get("valid_scout") is not True or type(c.get("cached_only")) is not bool or not c.get("cores") or set(c["cores"])&set(state["examined"]) or result["konusma"].get("tam_tarama") is not False:
        raise CacheBlocked("bounded coverage result lacks actual scout proof")
    try:strict_slice(c,_folder(path,state))
    except (OSError,ValueError,TypeError,KeyError) as e:raise CacheBlocked("invalid bounded scout proof") from e
    seq=state["sequence"]+1
    if not state["model_reservations"] or len(state["model_reservations"])<seq or type(c.get("scout_invocations")) is not int or not 1<=c["scout_invocations"]<=state["model_reservations"][-1]:
        raise CacheBlocked("bounded scout invocation reservation missing")
    if seq>10000 or len(result["klipler"])>=100:raise CacheBlocked("bounded output identity exhausted")
    # Dedicated numeric namespace; original output_family_clear still rejects existing metadata/files.
    for rank,clip in enumerate(result["klipler"],1):
        if not approved_clip(clip,c):raise CacheBlocked("bounded candidate outside evidence")
        clip["no"]=100000+seq*100+rank
    result["coverage_sequence"]=seq
    state["pending"]=result
    _write(path,state)

def finish_result(path,state,result,*,produced):
    from komixi_audio_cache import CacheBlocked
    pending=state["pending"]
    if pending is None or pending["coverage_sequence"]!=result.get("coverage_sequence") or pending["konusma"]["bounded_coverage"]!=result["konusma"]["bounded_coverage"] or [x["no"] for x in pending["klipler"]]!=[x["no"] for x in result["klipler"]]:
        raise CacheBlocked("bounded pending result changed")
    c=pending["konusma"]["bounded_coverage"]
    if any(not approved_clip(x,c) for x in pending["klipler"]):raise CacheBlocked("bounded candidate proof changed")
    state["sequence"]+=1
    state["history"].append({"sequence":state["sequence"],"cores":c["cores"],
        "intervals":c["intervals"],"effective_end":c["effective_end"],"produced":bool(produced),
        "candidate_ids":[x["no"] for x in pending["klipler"]],"visual_proxy_intervals":c["visual_proxy_intervals"],"receipts":c["receipts"],"scout_invocations":c["scout_invocations"],"gaps":c["gaps"],"cached_only":c["cached_only"]})
    state["examined"]=sorted(set(state["examined"])|set(c["cores"]))
    state["pending"]=None
    _write(path,state)

def exhausted(examined,effective_end):
    if not finite(effective_end) or effective_end<=0:return False
    return set(examined)==set(range(math.ceil(effective_end/STEP)))


def model_budget(duration,cfg):
    # Same existing 15 per 2h configuration ceiling; count worst-case scout
    # invocations (provider-internal retries remain under existing provider quota).
    from komixi_audio_cache import CacheBlocked
    allowance=cfg.get("konusma_cagri_butcesi",15)
    proxies=cfg.get("konusma_zirve_proxy_adet",2) if cfg.get("konusma_zirve_proxy",True) else 0
    if not finite(duration) or duration<=0 or type(allowance) is not int or not 1<=allowance<=15 or type(proxies) is not int or not 0<=proxies<=2:
        raise CacheBlocked("unsupported bounded scout budget")
    return allowance*max(1,math.ceil(duration/7200)),1+proxies

def reserve_model(path,state,vod,cfg):
    from komixi_audio_cache import CacheBlocked
    cap,cost=model_budget(vod["sure_sn"],cfg)
    if state["pending"] is not None or sum(state["model_reservations"])+cost>cap:
        raise CacheBlocked("bounded cumulative scout cap reached")
    # Conservative charge before any external scout; never refund on failure.
    state["model_reservations"].append(cost)
    _write(path,state)
    return cap,cost


def probe_cache(path,core,core_end,expected_window,expected_key):
    import pathlib,json,hashlib
    p=pathlib.Path(path)
    if not p.exists():
        if p.is_symlink():raise ValueError("bounded checkpoint symlink")
        return None
    if p.is_symlink() or not p.is_file():raise ValueError("bounded checkpoint identity")
    raw=p.read_bytes();v=json.loads(raw)
    ref=v.get("ses_drive_ref")
    if v.get("aralik")!=[core,core_end] or v.get("delikler") or (expected_window is not None and v.get("endlist_window")!=expected_window) or not isinstance(ref,dict) or ref.get("kind")!="drive-audio-v1" or not isinstance(ref.get("chunk"),dict) or ref["chunk"].get("key")!=expected_key:
        raise ValueError("bounded cached reference changed")
    return hashlib.sha256(raw).hexdigest()


ELECTION_HOLDS=frozenset(("partial_coverage_exhausted","bounded_model_budget_exhausted","bounded_pending_hold","bounded_terminal_hold","bounded_state_hold"))

def election_state(state,cfg):
    # A completed scout slice is NOT a completed VOD or a publication receipt.
    # This version has no recurring terminal authority: any candidate-producing
    # epoch or interrupted pending result remains held, never rendered again.
    if state["pending"] is not None:return "bounded_pending_hold"
    if any(h["produced"] for h in state["history"]):return "bounded_terminal_hold"
    if state["history"] and exhausted(state["examined"],state["history"][-1]["effective_end"]):return "partial_coverage_exhausted"
    cap,cost=model_budget(state["identity"]["duration"],cfg)
    if sum(state["model_reservations"])+cost>cap:return "bounded_model_budget_exhausted"
    return "continuation" if state["history"] or state["model_reservations"] else "first"


def inspect_election(path,vod,cfg):
    # Read-only scheduling hint: metadata has no actual HLS t0 yet. Validate
    # all stored exact scope/checkpoints, but actual analysis independently
    # resolves real HLS t0 and reconciles signed receipts before any action.
    import pathlib,json
    from komixi_audio_cache import CacheBlocked
    path=pathlib.Path(path)
    if not path.exists() and not path.is_symlink():return "first"
    try:
        if path.is_symlink() or not path.is_file():raise ValueError()
        before=path.read_bytes();ident=json.loads(before)["identity"]
        start=ident["start"]
        if type(start) is not int or start<=0 or ident["vod"]!=vod["anahtar"] or ident["duration"]!=vod["sure_sn"]:raise ValueError()
        state=load_state(path,{**vod,"t0_epoch":start},cfg)
        if path.read_bytes()!=before:raise ValueError()
        return election_state(state,cfg)
    except (CacheBlocked,OSError,ValueError,TypeError,KeyError,AttributeError):return "bounded_state_hold"


def recovery_pin(vod_id,analysis_sha):
    # Explicit incident invocation, not a persisted/global opt-in or claim.
    import re
    if not isinstance(vod_id,str) or not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',vod_id) or not isinstance(analysis_sha,str) or not re.fullmatch(r'[a-fA-F0-9]{64}',analysis_sha):
        raise ValueError("invalid bounded recovery pin")
    return {'vod':'kick:'+vod_id,'analysis_sha256':analysis_sha.lower()}


def recovery_hints(path,pin,vod,surum):
    # Only historical ranges are hints; no old score, model answer, media,
    # selection or receipt is imported as new authorization.
    import pathlib,hashlib,json,re
    from komixi_audio_cache import CacheBlocked
    p=pathlib.Path(path)
    try:
        if p.is_symlink() or not p.is_file() or not 0<p.stat().st_size<=64*1024**2:raise ValueError()
        raw=p.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=pin['analysis_sha256']:raise ValueError()
        a=json.loads(raw);old=a['vod'];report=a['konusma'];clips=a['klipler']
        if pin['vod']!=vod['anahtar'] or vod['platform']!='kick' or str(vod['yayinci']).casefold()!='hype' or any(old.get(k)!=vod[k] for k in ('anahtar','vod_id','t0_epoch','sure_sn')) or old.get('platform')!='kick' or str(old.get('yayinci')).casefold()!='hype':raise ValueError()
        if a['konusma_surumu']!=surum or report['tam_tarama'] is not True or report['durum']!='açık' or not isinstance(clips,list) or not 1<=len(clips)<=3:raise ValueError()
        measurements=report['dokum_olcumleri'];end=vod['sure_sn']
        if not isinstance(measurements,list) or not measurements:raise ValueError()
        tail=measurements[-1].get('endlist_window')
        if tail is not None:
            if not isinstance(tail,list) or len(tail)!=2 or not all(finite(x) for x in tail) or not 0<=tail[0]<tail[1]<=end:raise ValueError()
            end=tail[1]
        if len(measurements)!=math.ceil(end/STEP):raise ValueError()
        folder=(p.parent.parent/'dokum'/pin['vod'].replace(':','-')).resolve()
        for i,m in enumerate(measurements):
            q=pathlib.Path(m['parca_yolu'])
            if q.parent.parent.resolve()!=folder or not re.fullmatch(rf'{i:05d}(?:-end-[a-f0-9]+)?\.json',q.name):raise ValueError()
        required=set()
        for j,c in enumerate(clips,1):
            a0,b,z=c['klip_baslangic_sn'],c['klip_bitis_sn'],c['zirve_sn']
            if type(c.get('no')) is not int or c['no']!=j or not all(finite(x) for x in (a0,b,z)) or not 0<=a0<=z<=b<=end or a0==b:raise ValueError()
            lo,hi=max(0,min(a0-15,z-40)),min(end,max(b+15,z+20))
            core=set(range(int(lo//STEP),math.ceil(hi/STEP)))
            if len(required|core)>LIMIT-2:
                if j==1:raise ValueError()
                break
            required|=core
        if not required or p.read_bytes()!=raw:raise ValueError()
        return {'analysis_sha256':pin['analysis_sha256'],'required':sorted(required),'effective_end':end}
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as e:raise CacheBlocked("pinned historical planning hint unavailable; no new scout") from e


def recovery_new_attempt(state):
    from komixi_audio_cache import CacheBlocked
    if state['sequence'] or state['pending'] is not None or state['history'] or state['examined'] or state['model_reservations']:
        raise CacheBlocked("one-time cache recovery already attempted; no retry")


def no_legacy_family_in_origin(ledger,prefix):
    from komixi_audio_cache import CacheBlocked
    if not isinstance(ledger,dict) or not isinstance(prefix,str) or not prefix.endswith('-klip-') or any((isinstance(k,str) and k.startswith(prefix)) or (isinstance(v,dict) and isinstance(v.get('id'),str) and v['id'].startswith(prefix)) for k,v in ledger.items()):
        raise CacheBlocked("prior VOD output has origin publication state; no recovery")
