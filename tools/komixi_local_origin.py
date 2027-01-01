"""Exact single local private sender origin-claim protocol. No network at import."""
import copy,json,re,datetime,base64,subprocess,shutil
from komixi_local_private_policy import OLD_ROW_SHA,OLD_ID,OLD_KEY,blocks,row_hash,LocalAuthority,exact_old,pending
class LocalHold(RuntimeError):pass
REPO='cihanszgn/rockstargtavi'; CHANNEL='UCzVytZKWyxzVWQnNyyhHk1Q'
def sender_mode(ayar):
    v=(ayar.get('klip') or {}).get('private_sender')
    if v is None:return 'hosted',None
    if not isinstance(v,dict) or set(v)!={'mode','epoch','quarantine_sha'} or v.get('mode')!='windows-local' or not isinstance(v.get('epoch'),str) or not re.fullmatch(r'[a-f0-9]{32}',v['epoch']) or v.get('quarantine_sha')!=OLD_ROW_SHA:return 'hold',None
    return 'windows-local',v['epoch']
def exact_row(rec,candidate):
    return isinstance(rec,dict) and rec.get('id')==candidate and candidate!=OLD_ID and rec.get('sosyal_tur')=='klip' and rec.get('gizli') is True and rec.get('platform')=='youtube' and rec.get('hesap')=='klip' and rec.get('bicim')=='short' and rec.get('durum') in ('niyet','elle_bak','tamam') and type(rec.get('onay_nesil')) is int and rec['onay_nesil']>0 and isinstance(rec.get('medya_sha256'),str) and bool(re.fullmatch(r'[a-f0-9]{64}',rec['medya_sha256'])) and type(rec.get('boyut')) is int and rec['boyut']>0 and not rec.get('oturum') and 'publishAt' not in rec and (rec.get('oturum_ref') is None or (isinstance(rec['oturum_ref'],str) and bool(re.fullmatch(r'[a-f0-9]{64}',rec['oturum_ref']))))
class OriginPublisher:
    """Transport must be verified current main + exact guard pins. CAS only one row."""
    def __init__(self,adapter,authority,selection=None):
        self.adapter=adapter;self.authority=authority;self.expected=None;self.started=False;self.selection=selection
    def selected(self,record):
        return (self.selection is None or (record.get('id')==self.selection['candidate_id'] and all(record.get(k)==v for k,v in self.selection['identity'].items())))
    def verify(self):
        a=self.authority
        if not a.valid(a.candidate_id) or self.adapter.mode()!=('windows-local',a.epoch):raise LocalHold('local sender authority changed')
    @property
    def key(self):return self.authority.candidate_id+'|klip|youtube|short'
    def claim(self,record,now):
        self.verify()
        if self.adapter.active_hosted():raise LocalHold('hosted sender still active')
        if self.started or not exact_row(record,self.authority.candidate_id) or not self.selected(record) or record['durum']!='niyet':raise LocalHold('new local private claim invalid')
        ledger,sha=self.adapter.read_ledger()
        if self.key in ledger or any(isinstance(r,dict) and r.get('id')==self.authority.candidate_id for r in ledger.values()) or blocks(ledger,self.authority.candidate_id,self.authority,now):raise LocalHold('origin private intent held')
        nextdoc={**ledger,self.key:copy.deepcopy(record)}
        # No optimistic resend on CAS failure; caller retains local unresolved intent.
        if not self.adapter.cas_ledger(sha,nextdoc):raise LocalHold('origin claim not persisted')
        self.verify()
        fresh,_=self.adapter.read_ledger()
        if fresh.get(self.key)!=record:raise LocalHold('origin claim readback mismatch')
        self.expected=copy.deepcopy(record);self.started=True
    def confirm(self,record):
        self.verify()
        if self.adapter.active_hosted():raise LocalHold('hosted sender still active')
        if not self.started or not exact_row(record,self.authority.candidate_id) or not self.selected(record) or self.expected!=record:raise LocalHold('local private intent differs')
        ledger,_=self.adapter.read_ledger()
        if ledger.get(self.key)!=self.expected or blocks({k:r for k,r in ledger.items() if k!=self.key},self.authority.candidate_id,self.authority,datetime.datetime.now(datetime.timezone.utc)):raise LocalHold('origin intent differs')
    def resume(self,record):
        # Read-only adoption of this activation's existing exact row. Never creates or reissues a claim.
        self.verify()
        if self.started or not exact_row(record,self.authority.candidate_id) or not self.selected(record):raise LocalHold('existing origin intent invalid')
        ledger,_=self.adapter.read_ledger()
        if ledger.get(self.key)!=record or blocks({k:r for k,r in ledger.items() if k!=self.key},self.authority.candidate_id,self.authority,datetime.datetime.now(datetime.timezone.utc)):
            raise LocalHold('existing origin intent changed')
        self.expected=copy.deepcopy(record);self.started=True
        self.confirm(record)
    def fresh_origin(self,clip_id):
        if clip_id!=self.authority.candidate_id or not self.started:raise LocalHold('unclaimed local identity')
        self.confirm(self.expected)
        return copy.deepcopy(self.expected)
    def update(self,record):
        self.verify()
        if not self.started or not exact_row(record,self.authority.candidate_id) or not self.selected(record):raise LocalHold('local private progress invalid')
        fields=('id','onay_nesil','medya_sha256','boyut','metin_ozeti','platform','bicim','hesap','gizli')
        if any(record.get(k)!=self.expected.get(k) for k in fields):raise LocalHold('local private generation changed')
        if self.expected.get('durum')=='tamam' and record!=self.expected:raise LocalHold('completed local private intent cannot change')
        if record.get('durum')=='tamam':
            q=record.get('temizlik_kaniti')
            if not isinstance(q,dict) or q.get('source')!='youtube.videos.list' or q.get('id')!=self.authority.candidate_id or q.get('privacy')!='private' or q.get('upload_status')!='processed' or q.get('channel_id')!=CHANNEL or q.get('generation')!=record['onay_nesil'] or q.get('media_sha256')!=record['medya_sha256'] or q.get('video_id')!=record.get('kimlik'):raise LocalHold('actual processed private receipt missing')
        old,sha=self.adapter.read_ledger()
        if old.get(self.key)!=self.expected or blocks({k:r for k,r in old.items() if k!=self.key},self.authority.candidate_id,self.authority,datetime.datetime.now(datetime.timezone.utc)):raise LocalHold('origin record changed')
        if record==self.expected:return
        nxt={**old,self.key:copy.deepcopy(record)}
        if not self.adapter.cas_ledger(sha,nxt):raise LocalHold('origin private progress not persisted')
        self.verify()
        fresh,_=self.adapter.read_ledger()
        if fresh.get(self.key)!=record:raise LocalHold('origin progress readback mismatch')
        self.expected=copy.deepcopy(record)
class GhOrigin:
    """Exact repo/paths, current main, ordinary Contents CAS. Not invoked by tests."""
    GUARDS={'tools/sosyal_yayinla.py','tools/klip_yayin.py','tools/komixi_local_origin.py','tools/komixi_local_private_policy.py','tools/yt_private_session.py','tools/komixi_sender_attestation.py','tools/komixi_local_archive_cleanup.py','tools/drive_mp4_archive.py','tools/drive_runtime.py','tools/drive_direct.py','tools/drive_lease_store.py','tools/komixi_audio_cache.py','tools/drive_decode_lifecycle.py','tools/drive_alignment.py','tools/drive_mailbox.py','tools/drive_mount_mapping.py','tools/drive_reserved_recovery.py','tools/drive_receipt_contract.py','tools/klip_kilit.py','tools/komixi_yukleme_temizlik.py','tools/klip_sosyal.py','tools/klip_kanit_oku.py','tools/sosyal_kurulum.py','tools/bm_depo.py','tools/komixi_prepost_claim.py','tools/komixi_final_only_context.py','tools/komixi_final_only_route.py','tools/panel_ajan.py','tools/yayin_klip.py','tools/klip_otomatik.py','tools/klip_canli.py','tools/komixi_render_scratch.py','tools/klip_konusma.py','tools/klip_coverage.py','tools/klip_ses_olay.py','tools/klip_kurgu.py','tools/klip_kamera.py','tools/bm_anlik.py','tools/klip_buyuk_hat.py','tools/klip_kanit.py','tools/buyuk_model.py','.github/workflows/sosyal.yml'}
    def __init__(self,pins):
        import pathlib,hashlib
        self.command=shutil.which('gh')
        self.pins=pins
        if not isinstance(pins,dict) or set(pins)!=self.GUARDS:raise LocalHold('exact complete local guard pins required')
        root=pathlib.Path(__file__).resolve().parent.parent
        for name,expected in pins.items():
            data=(root/name).read_bytes()
            actual=hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
            if actual!=expected:raise LocalHold('local sender guard bytes differ')
        if not self.command or any(not isinstance(x,str) or not re.fullmatch(r'[a-f0-9]{40}',x) for x in self.pins.values()):raise LocalHold('exact current source guard pins required')
    def api(self,path,*,body=None):
        args=[self.command,'api','repos/'+REPO+'/'+path]
        if body is not None:args+=['--method','PUT','--input','-']
        try:
            r=subprocess.run(args,input=None if body is None else json.dumps(body,separators=(',',':')).encode(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=30)
            if r.returncode or len(r.stdout)>8*1024*1024:raise LocalHold('origin operation held')
            return json.loads(r.stdout)
        except (OSError,ValueError,subprocess.SubprocessError):raise LocalHold('origin operation unavailable') from None
    def head(self):
        h=self.api('branches/main')['commit']['sha']
        if not isinstance(h,str) or not re.fullmatch(r'[a-f0-9]{40}',h):raise LocalHold('origin main unavailable')
        return h
    def content(self,path,head):
        if path not in {*self.pins,'sosyal/ayarlar.json','sosyal/gonderilenler.json'}:raise LocalHold('origin path outside scope')
        x=self.api('contents/'+path+'?ref='+head)
        if x.get('type')!='file' or not re.fullmatch(r'[a-f0-9]{40}',str(x.get('sha'))):raise LocalHold('origin exact blob unavailable')
        return x
    def release_head(self,release,head):
        if not all(isinstance(v,str) and re.fullmatch(r'[a-f0-9]{40}',v) for v in (release,head)):raise LocalHold('exact release/head revision')
        if release!=head:
            x=self.api('compare/'+release+'...'+head)
            if x.get('status')!='ahead' or x.get('merge_base_commit',{}).get('sha')!=release:raise LocalHold('unknown release ancestry')
        for revision in {release,head}:self.guard_tree(revision)
        if self.head()!=head:raise LocalHold('origin HEAD advanced during proof')
        return head
    def guard_tree(self,revision):
        commit=self.api('git/commits/'+revision)
        sha=commit.get('tree',{}).get('sha')
        if commit.get('sha')!=revision or not isinstance(sha,str) or not re.fullmatch(r'[a-f0-9]{40}',sha):raise LocalHold('exact origin commit/tree unavailable')
        tree=self.api('git/trees/'+sha+'?recursive=1')
        if tree.get('sha')!=sha or tree.get('truncated') is not False or not isinstance(tree.get('tree'),list):raise LocalHold('complete source guard tree unavailable')
        entries={v.get('path'):v for v in tree['tree'] if isinstance(v,dict)}
        if len(entries)!=len(tree['tree']) or any(entries.get(p,{}).get('sha')!=v or entries.get(p,{}).get('type')!='blob' or entries.get(p,{}).get('mode') not in ('100644','100755') for p,v in self.pins.items()):raise LocalHold('release/current guard tree differs')
    def mode(self):
        head=self.head()
        from komixi_final_only_route import active_scope
        if active_scope() is not None:self.guard_tree(head)
        elif any(self.content(p,head)['sha']!=h for p,h in self.pins.items()):raise LocalHold('hosted or local guard changed')
        x=self.content('sosyal/ayarlar.json',head)
        return sender_mode(json.loads(base64.b64decode(x['content']).decode()))
    def active_hosted(self):
        # An old pre-cutover runner cannot be made safe by a new source pin.
        active=[]
        for status in ('queued','in_progress','requested','waiting','pending'):
            v=self.api('actions/workflows/sosyal.yml/runs?per_page=100&status='+status)
            if type(v.get('total_count')) is not int or not isinstance(v.get('workflow_runs'),list):raise LocalHold('hosted sender status unavailable')
            if v['total_count'] or v['workflow_runs']:active.append(status)
        return active
    def read_ledger(self):
        x=self.content('sosyal/gonderilenler.json',self.head());v=json.loads(base64.b64decode(x['content']).decode())
        if not isinstance(v,dict):raise LocalHold('origin ledger invalid')
        return v,x['sha']
    def cas_ledger(self,sha,doc):
        try:self.api('contents/sosyal/gonderilenler.json',body={'message':'komixi: exact local private intent receipt','content':base64.b64encode((json.dumps(doc,ensure_ascii=False,indent=1,sort_keys=True)+'\n').encode()).decode(),'sha':sha,'branch':'main'});return True
        except LocalHold:return False

def protected_local_descriptor(ayar):
    """Single-candidate activation, provisioned separately; never create or repair here."""
    import yt_private_session as protected
    import os,pathlib,stat,hashlib,time
    # Each existing Windows owner task has no session env by default. Scope the
    # exact owner-only directory to this process only, never machine/user settings.
    if os.name!='nt' or sender_mode(ayar)[0]!='windows-local':raise LocalHold('explicit local owner mode required')
    if not os.environ.get('KOMIXI_PRIVATE_SESSION_DIR'):
        os.environ['KOMIXI_PRIVATE_SESSION_DIR']=str(protected._local_expected())
    protected.require_local_owner_storage()
    path=protected._directory()/'local-sender-activation.json'
    try:
        st=path.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or getattr(st,'st_file_attributes',0)&0x400 or not 0<st.st_size<=16384:raise LocalHold('protected local activation file')
        protected._owner_acl(path,directory=False)
        raw=path.read_bytes()
        end=path.lstat()
        if (st.st_ino,st.st_size,st.st_mtime_ns)!=(end.st_ino,end.st_size,end.st_mtime_ns):raise LocalHold('local activation changed')
        d=json.loads(raw)
    except (OSError,ValueError,TypeError,KeyError):raise LocalHold('local activation unavailable') from None
    if not isinstance(d,dict) or set(d)!={'version','epoch','candidate_id','origin_revision','quarantine_sha','guard_blobs','activation'} or d['version']!=1 or sender_mode(ayar)!=('windows-local',d['epoch']):raise LocalHold('local activation binding')
    if d['candidate_id'] is not None:raise LocalHold('activation must start unbound')
    from komixi_sender_attestation import _key
    _key(d['activation'])
    selection=_selection_read(d,'selection')
    d['selection']=selection
    a=LocalAuthority(d['epoch'],selection['candidate_id'],d['origin_revision'],d['quarantine_sha']) if selection else None
    if a is not None and not a.valid(a.candidate_id):raise LocalHold('local activation authority')
    return d,a

def _selection_path(d,kind):
    import yt_private_session as protected
    return protected._directory()/('local-'+d['epoch']+'-'+kind+'.dpapi')

def _selection_read(d,kind):
    import yt_private_session as protected,stat
    p=_selection_path(d,kind)
    if not p.exists():return None
    st=p.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or getattr(st,'st_file_attributes',0)&0x400 or not 0<st.st_size<=32768:raise LocalHold('selection hold')
    protected._owner_acl(p,directory=False)
    raw=p.read_bytes();end=p.lstat()
    if (st.st_ino,st.st_size,st.st_mtime_ns)!=(end.st_ino,end.st_size,end.st_mtime_ns):raise LocalHold('selection changed')
    v=json.loads(protected._open(raw))
    if not isinstance(v,dict) or v.get('epoch')!=d['epoch'] or v.get('activation_id')!=d['activation']['activation_id'] or not isinstance(v.get('candidate_id'),str) or v['candidate_id']==OLD_ID:raise LocalHold('selection binding')
    if kind=='selection' and (set(v)!={'epoch','activation_id','candidate_id','identity'} or not isinstance(v['identity'],dict) or set(v['identity'])!={'platform','bicim','hesap','gizli','onay_nesil','medya_sha256','metin_ozeti','boyut'}):raise LocalHold('selection identity')
    if kind=='render':
        from klip_coverage import is_reserved_recovery_id,valid_recovery_record
        base={'epoch','activation_id','candidate_id'}
        reserved=is_reserved_recovery_id(v['candidate_id'])
        if set(v)==base|{'bounded_recovery'}:
            try:
                if not reserved or not valid_recovery_record(v['bounded_recovery'],v['candidate_id']):raise ValueError()
            except (ValueError,TypeError,KeyError,AttributeError) as e:raise LocalHold('recovery render binding') from e
        elif set(v)!=base or reserved:raise LocalHold('reserved recovery missing exact render binding')
    return v

def _selection_write(d,kind,doc):
    import yt_private_session as protected,os
    p=_selection_path(d,kind)
    raw=protected._seal(json.dumps(doc,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode())
    with p.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
    protected._owner_acl(p,directory=False)
    if _selection_read(d,kind)!=doc:raise LocalHold('selection readback mismatch')

def local_ready_preflight(ayar,*,allow_existing=False):
    d,a=protected_local_descriptor(ayar)
    origin=GhOrigin(d['guard_blobs'])
    if origin.mode()!=('windows-local',d['epoch']) or origin.active_hosted():raise LocalHold('exclusive hosted cutover not quiescent')
    ledger,_=origin.read_ledger();now=datetime.datetime.now(datetime.timezone.utc)
    old=ledger.get(OLD_KEY)
    if not isinstance(old,dict) or not exact_old(OLD_KEY,old,now):raise LocalHold('immutable legacy quarantine changed')
    if a is None:
        if any(pending(row) for k,row in ledger.items() if k!=OLD_KEY):raise LocalHold('unbound account private intent held')
        return d,None,origin
    key=a.candidate_id+'|klip|youtube|short'
    matches=[k for k,r in ledger.items() if isinstance(r,dict) and r.get('id')==a.candidate_id]
    if matches and (not allow_existing or matches!=[key] or not exact_row(ledger[key],a.candidate_id)):
        raise LocalHold('local activation candidate already attempted')
    if blocks({k:r for k,r in ledger.items() if k!=key},a.candidate_id,a,now):raise LocalHold('local account held')
    return d,a,origin

def output_family_clear(target,*,allow_final=False):
    import pathlib
    from komixi_audio_cache import _direct
    target=pathlib.Path(target).absolute()
    _direct(target.parent)
    # Only this exact output stem; preserve old media and all companion metadata.
    for q in target.parent.glob(target.stem+'.*') if target.parent.exists() else []:
        if allow_final and q==target:
            _direct(q)
            if not q.is_file():raise LocalHold('new final path changed')
            continue
        raise LocalHold('historical output family already exists')
    return True

def confirm_render_claim(ayar,work,target,*,allow_final=False):
    import pathlib
    import klip_sosyal as ks
    d,a,_=local_ready_preflight(ayar)
    v=_selection_read(d,'render');target=pathlib.Path(target);work=pathlib.Path(work)
    if a is not None or not v or v['candidate_id']!=ks.klip_id(target.with_suffix('.json')) or target.parent.parent!=work/'cikti':
        raise LocalHold('exact pending render claim changed')
    return output_family_clear(target,allow_final=allow_final)

def render_claim(ayar,work,target,*,recovery_pin=None):
    """One new output attempt per activation. Existing outputs/media never overwritten or substituted."""
    import pathlib,re
    from komixi_local_archive_cleanup import prospective_capacity
    import klip_yayin as ky,klip_sosyal as ks
    d,a,origin=local_ready_preflight(ayar)
    if a is not None or _selection_read(d,'render') is not None:raise LocalHold('one candidate already generated or selected')
    target=pathlib.Path(target);work=pathlib.Path(work)
    if target.parent.parent!=work/'cikti' or not re.fullmatch(r'(?:klip|canli)-[0-9]+',target.stem):raise LocalHold('new bounded output required')
    output_family_clear(target)
    cid=ks.klip_id(target.with_suffix('.json'))
    if not isinstance(cid,str) or cid==OLD_ID:raise LocalHold('invalid new output id')
    from klip_coverage import is_reserved_recovery_id
    if is_reserved_recovery_id(cid)!=(recovery_pin is not None):raise LocalHold('reserved recovery requires exact pending claim')
    record={'epoch':d['epoch'],'activation_id':d['activation']['activation_id'],'candidate_id':cid}
    if recovery_pin is not None:
        from klip_coverage import recovery_claim_record,recovery_claim_context
        try:
            recovery=recovery_claim_record(recovery_pin,cid)
            record['bounded_recovery']=recovery_claim_context(work,cid,recovery,target=target)
        except (OSError,ValueError,TypeError,RuntimeError) as e:raise LocalHold('reserved recovery render proof held') from e
    from komixi_final_only_route import active_scope,prepare_render
    if active_scope() is not None:
        if recovery_pin is None:raise LocalHold('final-only exact recovery required')
        prepare_render(ayar,work,(ky.ayar_oku().get('ayar') or {}),recovery_pin)
    else:prospective_capacity(work,(ky.ayar_oku().get('ayar') or {}))
    _selection_write(d,'render',record)
    return cid

def pending_render(ayar):
    d,a,_=local_ready_preflight(ayar,allow_existing=True)
    v=_selection_read(d,'render')
    return v['candidate_id'] if v else None

def bind_selected(ayar,manifest,work,clip_id):
    """Only existing normal approved-quality selection; exact local bytes before any private insert."""
    import pathlib,hashlib
    import klip_sosyal as ks,klip_kanit_oku as ko,komixi_yukleme_temizlik as kt
    from drive_lease_store import regular,identity,MAX_CHUNK
    d,a,origin=local_ready_preflight(ayar)
    render=_selection_read(d,'render')
    if not render or render['candidate_id']!=clip_id:raise LocalHold('selected clip is not this activation output')
    from klip_coverage import is_reserved_recovery_id
    if is_reserved_recovery_id(clip_id)!=('bounded_recovery' in render):raise LocalHold('reserved recovery claim missing or changed')
    if 'bounded_recovery' in render:
        from klip_coverage import recovery_claim_context
        recovery_claim_context(work,clip_id,render['bounded_recovery'])
    entry=(manifest.get('ogeler') or {}).get(clip_id)
    if not isinstance(entry,dict) or entry.get('tur')!='klip' or entry.get('otomatik') is not True or not ks.onay_gecerli(entry) or not ks.kalite_gecerli(entry,ayar):raise LocalHold('actual eligible quality selection missing')
    niyet=ko.niyet_kimligi(entry)
    if niyet.get('gizli') is not True or niyet.get('hesap')!='klip' or type(niyet.get('onay_nesil')) is not int or niyet['onay_nesil']<=0:raise LocalHold('approved private generation missing')
    paths=kt.paths(pathlib.Path(work)/'cikti',clip_id,niyet.get('medya_sha256'))
    if not paths:raise LocalHold('canonical approved local media unavailable')
    sizes=[]
    for index,(f,sha) in enumerate(paths):
        if index and not f.exists():continue
        q=regular(f);st=identity(q);size=q.stat().st_size
        if not 12<=size<=MAX_CHUNK:raise LocalHold('bounded final/clean media size')
        with q.open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
        if actual!=sha or identity(q)!=st:raise LocalHold('approved local media changed')
        sizes.append(size)
    if not sizes:raise LocalHold('approved final absent')
    if niyet.get('boyut') not in (None,sizes[0]):raise LocalHold('approved byte count changed')
    niyet['boyut']=sizes[0]
    doc={'epoch':d['epoch'],'activation_id':d['activation']['activation_id'],'candidate_id':clip_id,'identity':niyet}
    if a is None:_selection_write(d,'selection',doc)
    elif d['selection']!=doc:raise LocalHold('selected generation cannot change')
    return doc

def run_local_ready(ayar,hazir,klip_yolu,*,work,cfg):
    """Actual scheduler seam, one exact ready approved clip, no hosted dispatch.
    Any journal surviving a lost response holds for reconciliation; no reconstruction/retry.
    """
    import hashlib,pathlib,os
    import yt_private_session as protected
    import sosyal_yayinla as sy
    from sosyal_kurulum import yt_oku
    d,a,origin=local_ready_preflight(ayar)
    if a is None or list(hazir)!=[a.candidate_id]:raise LocalHold('exact approved single candidate required')
    import klip_sosyal as ks,klip_kanit_oku as ko
    observed=ko.niyet_kimligi(ks.yukle_siki(pathlib.Path(klip_yolu))['ogeler'][a.candidate_id])
    if d.get('selection') is None or observed!=d['selection']['identity']:raise LocalHold('server media binding differs from sealed approved generation')
    # Recheck after audio/media production and before any new YouTube claim/POST.
    from komixi_local_archive_cleanup import prospective_capacity
    from komixi_final_only_route import active_scope,sender_context
    extension=active_scope()
    from klip_coverage import is_reserved_recovery_id
    if is_reserved_recovery_id(a.candidate_id)!=(extension is not None):raise LocalHold('reserved recovery requires exact explicit final-only authorization')
    if extension is None:prospective_capacity(work,cfg)
    ledger,_=origin.read_ledger()
    if blocks(ledger,a.candidate_id,a,datetime.datetime.now(datetime.timezone.utc)):raise LocalHold('current origin private hold')
    journal=protected._directory()/('sender-'+hashlib.sha256((a.epoch+'|'+a.candidate_id).encode()).hexdigest()+'.json')
    # Separate owner-only journal; never overwrite origin-worktree user files or a previous intent.
    if journal.exists():raise LocalHold('existing local sender journal requires reconciliation')
    sir=yt_oku('klip')
    if not isinstance(sir,dict) or any(not isinstance(sir.get(k),str) or not sir[k] for k in ('CLIENT_ID','CLIENT_SECRET','REFRESH_TOKEN')):raise LocalHold('existing owner authorization unavailable')
    with journal.open('x',encoding='utf-8') as f:json.dump(ledger,f,ensure_ascii=False);f.flush();os.fsync(f.fileno())
    protected._owner_acl(journal,directory=False)
    now=datetime.datetime.now(datetime.timezone.utc)
    sender=OriginPublisher(origin,a,d.get('selection'))
    kwargs=dict(kayit_yolu=journal,manifest_yolu=sy.vs.MANIFEST_YOLU,tum={'YT_KLIP_'+k:sir[k] for k in ('CLIENT_ID','CLIENT_SECRET','REFRESH_TOKEN')},ag=sy.Ag(),dry_run=False,bugun=now.date(),simdi=now,kuyruk=[],klip_yolu=pathlib.Path(klip_yolu),zamanlanmis=True,local_authority=a,local_publisher=sender,local_activation=d['activation'])
    if extension is not None:
        import klip_kilit as kk
        with kk.Kilit(pathlib.Path(work),'exact final-only sender') as k:
            ctx=sender_context(ayar,work,cfg,k)
            count,errors,_=sy.calistir(ayar,[],**kwargs,local_final_only=ctx)
    else:count,errors,_=sy.calistir(ayar,[],**kwargs)
    if count!=1 or errors:raise LocalHold('local intent held; no resend')
    return 1

def recover_local_existing(ayar,klip_yolu):
    """Status-only exact pending intent recovery; no POST, no video bytes, no old retry."""
    import hashlib,pathlib,stat
    import yt_private_session as protected
    import sosyal_yayinla as sy
    from sosyal_kurulum import yt_oku
    from komixi_sender_attestation import persist_processed
    d,a,origin=local_ready_preflight(ayar,allow_existing=True)
    if a is None:return False
    sender=OriginPublisher(origin,a,d.get('selection'))
    current,_=origin.read_ledger()
    row=current.get(sender.key)
    if row is None:return False
    if not exact_row(row,a.candidate_id):raise LocalHold('existing private origin held')
    journal=protected._directory()/('sender-'+hashlib.sha256((a.epoch+'|'+a.candidate_id).encode()).hexdigest()+'.json')
    if not journal.exists():raise LocalHold('protected local intent missing')
    st=journal.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or getattr(st,'st_file_attributes',0)&0x400:raise LocalHold('protected journal identity')
    protected._owner_acl(journal,directory=False)
    lock=pathlib.Path(str(journal)+'.gonderici.lock')
    with sy.bm_depo.kilit(lock,0.05):
        live=[True]
        try:
            local=json.loads(journal.read_text(encoding='utf-8'))
            if local.get(sender.key)!=row:raise LocalHold('protected journal exact row differs')
            sender.resume(row)
            now=datetime.datetime.now(datetime.timezone.utc)
            sir=yt_oku('klip')
            if not sir:raise LocalHold('private owner authorization unavailable')
            ag=sy.Ag()
            if row['durum']!='tamam':
                if row['durum']!='niyet':raise LocalHold('manual pending remains held')
                url=row.get('bekleyen_url')
                vid=None
                if isinstance(url,str):
                    m=re.fullmatch(r'https://www.youtube.com/shorts/([A-Za-z0-9_-]{11})',url)
                    if m:vid=m.group(1)
                if vid is None:
                    if not row.get('oturum_ref'):raise LocalHold('no durable existing session')
                    status,result=sy._yt_oturum(ag,row)
                    if not isinstance(status,dict) or status.get('durum')!='tamam' or not isinstance(result,dict):raise LocalHold('existing private result pending')
                    vid=result.get('kimlik');url=result.get('url')
                if not isinstance(vid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{11}',vid) or url!=f'https://www.youtube.com/shorts/{vid}' or not sy.yt_private_owner_verified(ag,sir,row,vid,now,expected_channel=CHANNEL):
                    raise LocalHold('existing result is not current private processed owner')
                sender.confirm(row)
                nextrow=copy.deepcopy(row)
                if not sy._buyuk_bagla(pathlib.Path(klip_yolu),nextrow,url,now)[0]:raise LocalHold('existing private manifest binding held')
                sy._tamamla(nextrow,{'kimlik':vid,'url':url},now)
                if not sy.komixi_temizlik_dogrula(ag,sir,nextrow,now,expected_channel=CHANNEL):raise LocalHold('current processed receipt unavailable')
                sender.update(nextrow)
                local[sender.key]=nextrow
                sy.kayit_yaz(journal,local)
                row=nextrow
            if persist_processed(row,authority=a,activation=d['activation'],lease=lambda:live[0],fresh_origin=sender.fresh_origin) is not True:raise LocalHold('protected processed receipt unavailable')
            return True
        finally:live[0]=False

def automatic_route(social,work,cfg):
    """Real scheduled entry gate: no producer scan until owner/capacity/current sender state verified."""
    mode,_=sender_mode(social)
    if mode=='hosted':return 'hosted'
    if mode!='windows-local':raise LocalHold('exclusive local mode held')
    d,a,_=local_ready_preflight(social,allow_existing=True)
    if a is not None or _selection_read(d,'render') is not None:return 'recover'
    from komixi_local_archive_cleanup import prospective_capacity
    from komixi_final_only_route import active_scope,readiness_hint
    if active_scope() is not None:readiness_hint(social,work,cfg)
    else:prospective_capacity(work,cfg)
    return 'scan'
