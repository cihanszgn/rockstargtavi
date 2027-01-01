"""Staged decoder handoff. R4 Policy provides shared cumulative peak/temp cap.
The caller must persist ASR result with immutable reference before final release."""
from dataclasses import asdict
import pathlib,hashlib,math
from drive_lease_store import *
from drive_receipt_contract import Chunk
from komixi_audio_cache import CacheBlocked, _audio_receipt, _wav_ok, TourLedger

class DecodeLifecycle:
    def __init__(self,store,policy,clock=None):
        self.store=store;self.policy=policy;self.journal=store.decode;self.operation=store.control/'decode-operation.lock';self.clock=clock
    def _now(self,now):return int(self.clock()) if self.clock is not None else now
    def _plan(self,folder,name,seconds,start,end):
        require(type(start) in (int,float) and type(end) in (int,float) and 0<=start<end and abs(end-start-seconds)<.001 and seconds<=330,'timeline')
        folder=direct(folder)
        require(folder.parent==self.policy.work/'dokum' and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*',folder.name) and '..' not in folder.name and re.fullmatch(r'[a-f0-9]{20}\.wav',name),'plan path identity')
        key=hashlib.sha256(canonical({'vod':pathlib.Path(folder).name,'name':name,'start':start,'end':end,'version':'drive-audio-v1'})).hexdigest()
        return {'kind':'decode-plan','key':key,'folder':str(pathlib.Path(folder).absolute()),'name':name,'seconds':seconds,'start':start,'end':end,'owner':self.store.owner,'parent':self.store.parent}
    def plan(self,folder,name,seconds,start,end):
        return self._plan(folder,name,seconds,start,end)
    def existing(self,plan):
        require(plan==self._plan(plan['folder'],plan['name'],plan['seconds'],plan['start'],plan['end']),'plan identity')
        folder=pathlib.Path(plan['folder']);old=direct(folder/'ses'/plan['name'])
        managed=direct(self.policy.root/folder.name/'ses'/plan['name'])
        if old.exists() or managed.exists():
            path,budget=self.policy.path(folder,plan['name'],plan['seconds'])
            require(budget is None and path in (old,managed),'existing audio path identity')
            return {'legacy':str(path)}
        return None
    def inspect_stale(self):
        """Read-only recovery classifier; never break a crash lock or remove bytes."""
        try:
            if self.operation.exists() or self.store.lock.exists():return 'lock-held-or-crashed'
            state=read(self.store.state) if self.store.state.exists() else None
            doc=read(self.journal) if self.journal.exists() else None
            if doc is None:return 'idle' if state is None else 'restore-or-orphan-lease-held'
            if doc.get('state')=='reserved':return 'reserved-incomplete-hold'
            if doc.get('state')!='decoded' or not doc.get('nonce'):return 'invalid-intent-hold'
            if doc.get('consumer'):return 'consumer-or-crash-held'
            return 'decoded-awaiting-proof' if state else 'decoded-release-checkpoint-required'
        except (DriveHold,OSError,ValueError,TypeError,KeyError):return 'invalid-intent-hold'
    def abandon(self,doc):
        """Only the exact same live ASR consumer may give up its own claim.
        Keep pending payload/proof; crash without this transition stays held."""
        try:
            with self.store.guard(self.operation):
                if not self.journal.exists() or not self.store.state.exists():return
                require(read(self.journal)==doc and doc.get('consumer'),'consumer identity')
                atomic(self.journal,{k:v for k,v in doc.items() if k!='consumer'})
        except (DriveHold,OSError,ValueError,TypeError,KeyError) as e:raise CacheBlocked('ASR claim retained; reconcile') from e
    def _record_gap(self,plan,nonce,dl,budget):
        """Persist only normalized exact gap facts; never log playlist URLs or raw error text."""
        partial=direct(dl.get('yol') or budget.target)
        expected=budget.target.with_suffix(f'.delikli-{budget.rid}.wav')
        require(partial==expected and not self.store.state.exists() and read(self.journal)=={'plan':plan,'state':'reserved','nonce':nonce},'incomplete local identity')
        holes=dl.get('delikler');require(isinstance(holes,list) and 0<len(holes)<=4096,'incomplete source gaps')
        normalized=[]
        for h in holes:
            require(isinstance(h,(list,tuple)) and len(h)==3 and type(h[0]) in (int,float) and type(h[1]) in (int,float) and math.isfinite(h[0]) and math.isfinite(h[1]) and h[0]<h[1],'source gap coordinates')
            a,b=max(plan['start'],h[0]),min(plan['end'],h[1]);text=str(h[2]).lower()
            kind='coverage' if 'hls listesi' in text else 'decode' if 'ses ' in text else 'segment'
            if a<b:normalized.append([a,b,kind])
        require(normalized,'source gap outside requested plan')
        got=media(partial);file_identity=identity(partial)
        atomic(self.journal,{'plan':plan,'state':'reserved','nonce':nonce,'failure':{'kind':'incomplete-source','gap_count':len(normalized),'ranges':normalized[:32],'partial':str(partial),'partial_sha256':got['sha256'],'partial_identity':file_identity,'reservation':budget.rid}})

    def prepare(self,plan,capacity,decode,*,now):
        """No decoder until signed quota admission, exact R4 budget and journal.
        A legacy C hit stays untouched; missing new data needs independent receipt."""
        try:
            existing=self.existing(plan)
            if existing is not None:return existing
            from drive_reserved_recovery import blocked_source
            require(not blocked_source(self,plan),'abandoned incomplete source; no automatic retry')
            require(not self.policy.hold,'Drive acquisition paused; retain existing refs')
            self.store.verify_mapping()
            d=signed(capacity,self.store.key,now=self._now(now),kind='decode_admission')
            require(d.get('plan_sha256')==digest(plan) and d.get('owner')==self.store.owner and d.get('parent')==self.store.parent,'decode admission binding')
            required=int(plan['seconds']*32000)+65536
            require(type(d.get('quota_free')) is int and type(d.get('reserve')) is int and d['reserve']>=0 and d['quota_free']>=required+d['reserve'],'Drive quota')
            require(plan==self._plan(plan['folder'],plan['name'],plan['seconds'],plan['start'],plan['end']),'plan identity')
            nonce=secrets.token_hex(32)
            with self.store.held():
                require(not self.journal.exists(),'prior decode pending; reconcile without new decode')
                require(not self.store.state.exists(),'prior lease pending')
                self.store._free(min(required,MAX_CHUNK)+META)
                atomic(self.journal,{'plan':plan,'state':'reserved','nonce':nonce})
            self.policy._ensure_root()
            TourLedger(self.policy.root,self.policy.tour,self.policy.max_tour).charge_transfer(self.policy,plan['key'],2*required)
            path,budget=self.policy.path(pathlib.Path(plan['folder']),plan['name'],plan['seconds'])
            if budget is None:
                # Only exact original C path may be returned as legacy; unbound
                # scratch cache from interrupted work remains held for recovery.
                legacy=pathlib.Path(plan['folder'])/'ses'/plan['name']
                require(path==legacy,'unbound transient audio')
                self.journal.unlink();return {'legacy':str(path)}
            self.store.verify_mapping()
            dl=decode(path,budget)
            if dl.get('delikler'):
                self._record_gap(plan,nonce,dl,budget)
                raise DriveHold('incomplete source audio retained')
            actual=pathlib.Path(dl.get('yol') or path);budget.complete(actual)
            require(actual==path,'unexpected managed result')
            got=media(actual);c=Chunk(plan['key'],got['size'],got['sha256'],got['md5'],got['pcm_sha256'],plan['start'],plan['end'])
            req=self.store.request(c,now=now,decode_nonce=nonce);copy_exact(actual,self.store.pending_path(req),req['chunk']);self.store.bind_pending(req)
            marker=actual.with_suffix(actual.suffix+'.receipt.json')
            doc={'plan':plan,'state':'decoded','nonce':nonce,'generated':str(actual),'generated_identity':identity(actual),'marker_identity':identity(marker),'transfer_tour':self.policy.tour,'request':req};atomic(self.journal,doc)
            return doc
        except (DriveHold,OSError,ValueError,TypeError,KeyError) as e:raise CacheBlocked('Drive decode held; preserve checkpoint') from e
    def acquire(self,plan,broker,decode,*,now):
        try:
            with self.store.guard(self.operation):
                return self._acquire(plan,broker,decode,now=now)
        except (DriveHold,OSError,ValueError,TypeError,KeyError) as e:raise CacheBlocked('Drive acquisition busy; hold') from e
    def _acquire(self,plan,broker,decode,*,now):
        """One owner may acquire ASR bytes; no lock across ASR."""
        try:
            if not self.journal.exists():
                existing=self.existing(plan)
                if existing is not None:return existing,None
            require(not self.policy.hold,'Drive acquisition paused; retain existing refs')
            self.store.verify_mapping()
            if self.journal.exists():
                doc=read(self.journal);require(doc.get('plan')==plan and doc.get('state')=='decoded' and not doc.get('consumer'),'different or incomplete/owned pending decode')
            else:
                doc=self.prepare(plan,broker.capacity(plan),decode,now=now)
                if 'legacy' in doc:return doc,None
            req=doc['request']
            if getattr(self.store,'direct_transport',False):
                receipt=broker.receipt(req)
                if receipt is None:
                    admission=broker.admission(req)
                    if admission is None:raise DriveHold('awaiting signed transfer admission')
                    if doc.get('transfer_tour')!=self.policy.tour:
                        TourLedger(self.policy.root,self.policy.tour,self.policy.max_tour).charge_transfer(self.policy,req['chunk']['key'],req['chunk']['size'])
                    receipt=self.store.publish(req,admission,now=self._now(now))
                if receipt is None:raise DriveHold('awaiting verified private remote receipt')
                self.store.accept(req,receipt,now=self._now(now))
                doc={**doc,'consumer':secrets.token_hex(32)};atomic(self.journal,doc)
                return doc,receipt
            _,remote,_=self.store._paths(req['chunk']['key'])
            if remote.exists():
                # Lost response after upload: verify exact existing remote first;
                # a full quota must not strand a previously committed upload.
                matches(remote,req['chunk'])
            else:
                admission=broker.admission(req)
                if admission is None:raise DriveHold('awaiting signed transfer admission')
                if doc.get('transfer_tour')!=self.policy.tour:
                    TourLedger(self.policy.root,self.policy.tour,self.policy.max_tour).charge_transfer(self.policy,req['chunk']['key'],req['chunk']['size'])
                self.store.publish(req,admission,now=self._now(now))
            receipt=broker.receipt(req)
            if receipt is None:raise DriveHold('awaiting verified private remote receipt')
            self.store.accept(req,receipt,now=self._now(now))
            doc={**doc,'consumer':secrets.token_hex(32)};atomic(self.journal,doc)
            return doc,receipt
        except (DriveHold,OSError,ValueError,TypeError,KeyError) as e:raise CacheBlocked('Drive handoff deferred; resume next round') from e
    def reconcile_cached(self,reference,broker,*,now):
        try:
            require(reference.get('kind')=='drive-audio-v1','reference type')
            c=reference['chunk'];valid_chunk(Chunk(**c))
            _,_,receipt=self.store._paths(c['key']);old=signature_only(read(receipt),self.store.key)
            require(old.get('kind')=='receipt' and old.get('owner')==self.store.owner and old.get('parent')==self.store.parent and old.get('private') is True and old.get('sha256')==c['sha256'] and old.get('md5')==c['md5'] and old.get('size')==c['size'],'reference receipt binding')
            if not self.journal.exists():return
            doc=read(self.journal)
            if doc.get('request',{}).get('chunk')!=c:return # another pending chunk; it is handled at its own boundary
            proof=broker.receipt(doc['request'])
            if proof is None:raise DriveHold('awaiting refreshed remote receipt')
            self.complete(doc,proof,lambda ref:ref==reference,now=now,lease_refs=0,queued_local_consumers=0)
        except (DriveHold,OSError,ValueError,TypeError,KeyError) as e:raise CacheBlocked('Drive cached checkpoint held; retain references') from e
    def complete(self,doc,receipt,checkpoint,*,now,lease_refs,queued_local_consumers):
        try:
            with self.store.guard(self.operation):
                return self._complete(doc,receipt,checkpoint,now=now,lease_refs=lease_refs,queued_local_consumers=queued_local_consumers)
        except (DriveHold,OSError,ValueError,TypeError,KeyError) as e:raise CacheBlocked('Drive completion busy; hold') from e
    def _complete(self,doc,receipt,checkpoint,*,now,lease_refs,queued_local_consumers):
        """Idempotent exact release after durable checkpoint and remote proof."""
        try:
            require(read(self.journal)==doc and doc['state']=='decoded','decode identity')
            require(type(lease_refs) is int and lease_refs==0 and type(queued_local_consumers) is int and queued_local_consumers==0,'active references')
            req=doc['request'];c=req['chunk'];path=direct(doc['generated'])
            plan=doc['plan'];require(plan==self._plan(plan['folder'],plan['name'],plan['seconds'],plan['start'],plan['end']),'plan identity')
            expected=direct(self.policy.root/pathlib.Path(plan['folder']).name/'ses'/plan['name'])
            require(path==expected,'generated path identity')
            d=signed(receipt,self.store.key,now=self._now(now),kind='receipt')
            require(d.get('request_sha256')==digest(req) and d.get('owner')==self.store.owner and d.get('parent')==self.store.parent and d.get('private') is True and d.get('size')==c['size'] and d.get('sha256')==c['sha256'] and d.get('md5')==c['md5'],'receipt binding')
            marker=direct(path.with_suffix(path.suffix+'.receipt.json'))
            if path.exists():
                require(identity(path)==doc['generated_identity'],'generated file identity changed');matches(path,c);_wav_ok(path,doc['plan']['seconds']);_audio_receipt(path)
            if marker.exists():require(identity(marker)==doc['marker_identity'],'marker identity changed')
            if self.store.state.exists():self.store.accept(req,receipt,now=self._now(now))
            else:
                # Crash after local lease release; durable exact prior receipt required.
                _,_,saved=self.store._paths(c['key']);old=signature_only(read(saved),self.store.key);require(all(old.get(k)==d.get(k) for k in ('kind','request_sha256','owner','parent','private','file_id','size','sha256','md5')),'released receipt mismatch')
            reference={'kind':'drive-audio-v1','chunk':c}
            require(checkpoint(reference) is True,'durable ASR checkpoint not confirmed')
            if self.store.state.exists():self.store.release(req,lease_refs=lease_refs,queued_local_consumers=queued_local_consumers,now=self._now(now))
            if path.exists():
                matches(path,c);_audio_receipt(path);exact_unlink(path,doc['generated_identity'])
            if marker.exists():
                rec=read(marker);require(rec.get('sha256')==c['sha256'] and rec.get('bytes')==c['size'],'local marker mismatch')
                exact_unlink(marker,doc['marker_identity'])
            self.journal.unlink()
            return reference
        except (DriveHold,OSError,ValueError,TypeError,KeyError) as e:raise CacheBlocked('Drive checkpoint/release held') from e


