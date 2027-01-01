"""Explicit recovery only: no automatic delete/retry. Requires genuine outer producer lease,
sealed temporary verifier signed no-operation proof, and exact independently examined evidence.
No local fallback or reservation refund. The incomplete source is retired, not ASR input.
"""
import pathlib,hashlib,time,os,re
from drive_lease_store import direct,regular,identity,media,read,canonical,digest,signed,signature_only,exact_unlink,DriveHold,require,META
from komixi_audio_cache import TourLedger,MARKER,MAX_ENTRIES,CacheBlocked
def _plan(life,doc):
    require(isinstance(doc,dict) and set(doc) in ({'plan','state','nonce'},{'plan','state','nonce','failure'}) and doc['state']=='reserved' and isinstance(doc['nonce'],str) and re.fullmatch(r'[a-f0-9]{64}',doc['nonce']),'reserved decode only')
    p=doc['plan'];require(p==life._plan(p['folder'],p['name'],p['seconds'],p['start'],p['end']),'exact plan')
    return p
def _marker(life,p):
    return direct(life.store.control/'abandoned-decodes'/ (digest({'source':p['folder']})+'.json'))
def blocked_source(life,p):
    # A corrupt/unknown tombstone also holds; never fallback/retry that source.
    return _marker(life,p).exists()
def _idle(life,p):
    local,remote,receipt=life.store._paths(p['key'])
    require(getattr(life.store,'direct_transport',False) and remote is None and not life.store.state.exists() and not local.exists() and not receipt.exists() and not (life.store.control/'pending-local.identity.json').exists() and not any(life.store.scratch.iterdir()),'pending or remote lease evidence')
    legacy=direct(pathlib.Path(p['folder'])/'ses'/p['name'])
    target=direct(life.policy.root/pathlib.Path(p['folder']).name/'ses'/p['name'])
    require(not legacy.exists() and not target.exists() and not target.with_suffix(target.suffix+'.receipt.json').exists(),'complete/legacy target exists')
    require(read(life.policy.root/MARKER)=={'version':1,'owner':'komixi-audio-cache'},'managed root owner')
    return target
def _ledger(life,p,rid=None,tour=None,allow_completed=False):
    target=pathlib.Path(p['folder']).name+'/'+p['name'];found=[]
    rows_dir=direct(life.policy.root/'.rounds')
    require(rows_dir.is_dir(),'reservation ledger unavailable')
    for count,path in enumerate(rows_dir.glob('*.json')):
        require(count<MAX_ENTRIES and re.fullmatch(r'[a-f0-9]{32}',path.stem),'reservation ledger inventory')
        rows,limit=TourLedger.read_path(path)
        for k,v in rows.items():
            if v['target']==target:found.append((path.stem,k,v,limit))
    require(len(found)==1,'sole exact reservation required')
    t,r,row,limit=found[0]
    require((rid is None or rid==r) and (tour is None or tour==t) and (row['complete'] is False or allow_completed),'reservation identity/state')
    return t,r,row,limit
def inspect_reserved(life,activation):
    """Read only; returns a candidate for separate approval, never deletes."""
    require(not life.operation.exists() and not life.store.lock.exists(),'existing lease/operation')
    require(isinstance(activation,dict) and set(activation)=={'activation_id','valid_until','runtime_seal_sha256','archive_allowed','sender_public_key_sha256'} and activation.get('archive_allowed') is True,'incident activation evidence')
    doc=read(life.journal);p=_plan(life,doc);target=_idle(life,p)
    t,r,row,limit=_ledger(life,p)
    require(row['actual']==0,'incomplete reservation accounting')
    partial=direct(target.with_suffix(f'.delikli-{r}.wav'))
    matches=list(target.parent.glob(target.stem+'*'));require(matches==[partial] or len(matches)==1 and matches[0]==partial,'sole partial, no marker or temp')
    m=media(partial);ident=identity(partial)
    require(m['size']==ident[2] and 0<m['size']<=row['bytes'],'partial bytes/reserve')
    if 'failure' in doc:
        f=doc['failure'];require(f.get('kind')=='incomplete-source' and f.get('partial')==str(partial) and f.get('partial_sha256')==m['sha256'] and f.get('partial_identity')==ident and f.get('reservation')==r and type(f.get('gap_count')) is int and f['gap_count']>0,'recorded failure mismatch')
    return {'version':1,'activation':dict(activation),'journal':doc,'journal_identity':identity(life.journal),'partial':str(partial),'partial_identity':ident,'partial_sha256':m['sha256'],'partial_pcm_sha256':m['pcm_sha256'],'partial_size':m['size'],'tour':t,'reservation':r,'reservation_row':row,'tour_limit':limit}
def _absence(life,broker,doc,activation):
    require(isinstance(activation,dict) and broker.activation==activation and activation.get('archive_allowed') is True,'exact temporary activation')
    p=doc['plan'];q={'kind':'decode-absence-v1','plan':p,'nonce':doc['nonce']}
    e=broker.rpc('decode_absence',q)
    s=signed(e,life.store.key,now=int(time.time()),kind='decode_absence')
    want={'request_sha256':digest(q),'plan_sha256':digest(p),'chunk_key':p['key'],'nonce':doc['nonce'],'remote_op_absent':True,'unresolved':0,'owner':life.store.owner,'parent':life.store.parent,**activation}
    require(all(s.get(k)==v for k,v in want.items()) and type(s.get('unresolved')) is int and s.get('remote_op_absent') is True,'signed exact remote absence')
    return e
def _delete_partial(path,sha,lease,pending,remote_ready):
    from komixi_yukleme_temizlik import _delete_windows
    return _delete_windows(path,sha,lease,pending,remote_ready)
def recover_reserved(life,broker,expected,*,activation,lease):
    """Explicit, resumable exact retirement; caller owns actual producer lease.
    Never called automatically. Returns durable tombstone, or holds all evidence.
    """
    try:
        require(callable(lease) and lease() is True,'exclusive producer lease required')
        with life.store.guard(life.operation):
            with life.store.held():
                doc=read(life.journal);p=_plan(life,doc);target=_idle(life,p)
                require(isinstance(expected,dict) and set(expected)=={'version','activation','journal','journal_identity','partial','partial_identity','partial_sha256','partial_pcm_sha256','partial_size','tour','reservation','reservation_row','tour_limit'} and expected['version']==1 and expected['activation']==activation and expected['journal']==doc and expected['journal_identity']==identity(life.journal),'approved exact journal evidence')
                partial=direct(target.with_suffix(f".delikli-{expected['reservation']}.wav"))
                require(str(partial)==expected['partial'] and type(expected['partial_size']) is int and 0<expected['partial_size']<=expected['reservation_row']['bytes'],'approved partial path/size')
                tomb=_marker(life,p);prior=tomb.exists()
                t,r,row,limit=_ledger(life,p,expected['reservation'],expected['tour'],allow_completed=prior)
                final={**expected['reservation_row'],'complete':True,'actual':expected['partial_size']}
                require(limit==expected['tour_limit'] and (row==expected['reservation_row'] or prior and row==final),'approved reservation ledger drift')
                siblings=list(target.parent.glob(target.stem+'*'))
                require(all(x==partial for x in siblings) and len(siblings)<=1,'unexpected partial sibling')
                if partial.exists():
                    m=media(partial)
                    require(identity(partial)==expected['partial_identity'] and (m['sha256'],m['pcm_sha256'],m['size'])==(expected['partial_sha256'],expected['partial_pcm_sha256'],expected['partial_size']),'partial bytes changed')
                else:require(prior and row==final,'unproven missing partial')
                if 'failure' in doc:
                    f=doc['failure'];require(f.get('partial')==str(partial) and f.get('partial_sha256')==expected['partial_sha256'] and f.get('partial_identity')==expected['partial_identity'] and f.get('reservation')==r,'failure identity')
                e=_absence(life,broker,doc,activation)
                require(lease() is True and read(life.journal)==doc and identity(life.journal)==expected['journal_identity'],'owner/journal drift')
                core={'version':1,'kind':'abandoned-incomplete-source','evidence':expected,'activation':activation}
                if prior:
                    old=read(tomb);require({k:v for k,v in old.items() if k!='absence'}==core,'tombstone mismatch')
                    historical=signature_only(old['absence'],life.store.key)
                    require(historical.get('kind')=='decode_absence' and historical.get('request_sha256')==digest({'kind':'decode-absence-v1','plan':p,'nonce':doc['nonce']}) and historical.get('remote_op_absent') is True and all(historical.get(k)==v for k,v in activation.items()),'historical absence mismatch')
                else:
                    tomb.parent.mkdir(exist_ok=True);require(not tomb.exists() and lease() is True,'tombstone collision')
                    payload=canonical({**core,'absence':e});require(len(payload)<=META,'tombstone size')
                    with tomb.open('xb') as stream:stream.write(payload);stream.flush();os.fsync(stream.fileno())
                    require(read(tomb)=={**core,'absence':e},'durable tombstone')
                # Keep full original cumulative charge. Only outstanding peak reservation is retired.
                TourLedger(life.policy.root,t,limit).abandon_exact(r,expected['reservation_row'],expected['partial_size'])
                require(lease() is True and read(life.journal)==doc and identity(life.journal)==expected['journal_identity'],'owner/journal drift')
                if partial.exists():
                    def pending():
                        return not lease() or life.store.state.exists() or read(life.journal)!=doc or identity(life.journal)!=expected['journal_identity']
                    def remote_ready(path,sha):
                        require(path==partial and sha==expected['partial_sha256'] and identity(partial)==expected['partial_identity'],'partial handle identity')
                        _absence(life,broker,doc,activation)
                        return lease() is True and not pending()
                    # Actual Windows exclusive read/delete handle, same SHA; no broad unlink.
                    require(_delete_partial(partial,expected['partial_sha256'],lease,pending,remote_ready)=='deleted' and not partial.exists(),'partial deletion held')
                _absence(life,broker,doc,activation)
                require(lease() is True and not life.store.state.exists() and read(life.journal)==doc and identity(life.journal)==expected['journal_identity'] and not partial.exists(),'final release drift')
                exact_unlink(life.journal,expected['journal_identity'])
                return read(tomb)
    except (DriveHold,CacheBlocked,OSError,ValueError,TypeError,KeyError,AttributeError) as e:raise CacheBlocked('reserved incomplete recovery held; preserve evidence') from e
