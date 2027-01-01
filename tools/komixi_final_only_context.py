"""Isolated client-side final-only context; not wired to production.
Requires separately authorized future exact RPC modes. Existing broker denies
these modes now. Never escapes the original caller or creates local media.
"""
import time,secrets,re
from drive_lease_store import digest,require,signature_only,signed
from komixi_prepost_claim import VOD,ANALYSIS,readiness,build_from_owner_state,verify_acceptance,validate_claim,PAIR,RESERVE,READY_BYTES,BASE,EXTRA

class FinalOnlyContext:
    def __init__(self,*,broker,server_key,sender_key,activation,owner,parent,recovery_pin,authorization_sha256,clock=time.time):
        require(recovery_pin=={'vod':VOD,'analysis_sha256':ANALYSIS},'exact one-time Hype cache-only recovery')
        require(broker.activation==activation and isinstance(owner,str) and owner and isinstance(parent,str) and parent,'same owner transport activation')
        self.broker=broker;self.server_key=server_key;self.sender_key=sender_key;self.a=activation;self.owner=owner;self.parent=parent;self.clock=clock;self.authorization_sha256=authorization_sha256;self.scope=None
        self.ready=None;self.claim=None;self.accepted=None;self._post_check_started=False
    def _identity(self):
        env=self.broker.rpc('identity');p=signature_only(env,self.server_key)
        require(p['kind']=='direct_identity' and p['owner']==self.owner and p['parent']==self.parent and p['mode']=='temporary' and p['grant_kind']=='testing' and all(p.get(k)==v for k,v in self.a.items()) and type(p['issued']) is int and type(p['expires']) is int and p['issued']<=int(self.clock())<p['expires']<=self.a['valid_until'],'actual same owner signed identity')
        return p
    def ready_for_cache_only_render(self,*,actual_origin_gate,lease):
        """Read-only pre-render gate. No claim or upload; exact R6 cache-only
        renderer must already reject missing core and use protected render claim."""
        require(self.claim is None and self.accepted is None and lease() is True and actual_origin_gate() is True,'actual exclusive current recovery gate')
        self._identity()
        nonce=secrets.token_hex(32);doc={'kind':'komixi-final-only-ready-v1','nonce':nonce}
        scope={'owner':self.owner,'parent':self.parent,'nonce':nonce,'authorization_sha256':self.authorization_sha256}
        env=self.broker.rpc('final_only_ready',doc)
        p=readiness(env,self.server_key,self.a,int(self.clock()),scope)
        require(actual_origin_gate() is True and lease() is True and int(self.clock())<p['expires'],'fresh exact cache-only render readiness')
        self.ready=env;self.scope=scope
        return True
    def before_render_effect(self,*,actual_origin_gate,lease):
        require(self.ready is not None and self.claim is None and self.accepted is None and lease() is True and actual_origin_gate() is True,'one current cache-only render')
        readiness(self.ready,self.server_key,self.a,int(self.clock()),self.scope)
        return True
    def claim_exact_pair(self,*,social,work,actual_origin_gate,lease):
        """Refresh read-only readiness after legitimate render; then sign actual
        owner DPAPI pair and reserve exactly one immutable server slot. No POST."""
        require(self.claim is None and self.accepted is None and actual_origin_gate() is True and lease() is True,'one exact pre-POST claim')
        self.ready_for_cache_only_render(actual_origin_gate=actual_origin_gate,lease=lease)
        claim=build_from_owner_state(social=social,work=work,ready=self.ready,server_key=self.server_key,scope=self.scope,lease=lease,clock=self.clock)
        p=validate_claim(claim,ready=self.ready,server_key=self.server_key,sender_key=self.sender_key,a=self.a,now=int(self.clock()),scope=self.scope)
        require(actual_origin_gate() is True and lease() is True,'actual origin/lease changed before server claim')
        # Set local in-memory uncertainty BEFORE RPC. Never issue a second claim
        # on lost response. Server separately has exclusive durable slot.
        self.claim=claim
        ack=self.broker.rpc('final_only_prepost',{'ready':self.ready,'claim':claim})
        verify_acceptance(ack,claim,self.ready,server_key=self.server_key,sender_key=self.sender_key,a=self.a,now=int(self.clock()),scope=self.scope)
        require(actual_origin_gate() is True and lease() is True,'actual origin/lease changed after server claim')
        self.accepted=ack
        return p['candidate_id']
    def historical_claim(self):
        # Only the acceptance received and verified in this SAME in-memory claim
        # attempt can authorize POST. Archive restart never instantiates this state.
        require(self.claim is not None and self.accepted is not None,'actual accepted claim missing')
        q=signature_only(self.accepted,self.server_key);now=int(self.clock())
        require(type(q.get('issued')) is int and q['issued']<=now and now+120<self.a['valid_until'],'active historic one-pair acceptance')
        verify_acceptance(self.accepted,self.claim,self.ready,server_key=self.server_key,sender_key=self.sender_key,a=self.a,now=q['issued'],scope=self.scope)
        return validate_claim(self.claim,ready=self.ready,server_key=self.server_key,sender_key=self.sender_key,a=self.a,now=q['issued'],scope=self.scope)
    def _status(self,env,p,nonce,current_proof):
        now=int(self.clock());q=signed(env,self.server_key,now=now,kind='komixi_final_only_prepost_status_v1')
        old=signature_only(self.accepted,self.server_key);r=signature_only(self.ready,self.server_key);current=signature_only(current_proof,self.sender_key)
        expected=dict(kind='komixi_final_only_prepost_status_v1',activation=self.a,owner=self.owner,parent=self.parent,authorization_sha256=self.authorization_sha256,claim_sha256=old['claim_sha256'],acceptance_sha256=digest(self.accepted),candidate_id=p['candidate_id'],generation=p['generation'],variants_sha256=digest(p['variants']),pair_bytes=sum(v['size'] for v in p['variants'].values()),release_revision=p['release_revision'],origin_revision=current['origin_revision'],origin_ledger_sha256=current['origin_ledger_sha256'],current_proof_sha256=digest(current_proof),aggregate_used=r['aggregate_used'],reserve=RESERVE,nonce=nonce)
        require(set(q)==set(expected)|{'quota_free','issued','expires'} and all(q.get(k)==v for k,v in expected.items()),'exact current accepted-claim status')
        require(type(q['quota_free']) is int and q['quota_free']>=RESERVE+READY_BYTES and q['aggregate_used']+READY_BYTES<=BASE+EXTRA and type(q['issued']) is int and type(q['expires']) is int and old['issued']<=q['issued']<=now<q['expires']<=min(q['issued']+60,current['expires'],self.a['valid_until']-120),'fresh same accepted claim status')
        return q
    def require_before_youtube_post(self,*,current_candidate,actual_pair,actual_origin_gate,lease,sign_current):
        """Exactly one read-only status, after accepted durable claim and current
        pair/ledger proof. No new pair, retry, or status refresh on uncertainty."""
        require(not self._post_check_started and callable(actual_pair) and callable(sign_current),'one irreversible POST check only')
        self._post_check_started=True
        p=self.historical_claim()
        require(current_candidate==p['candidate_id'] and actual_pair()==p['variants'] and lease() is True,'current candidate/pair/lease changed')
        current=actual_origin_gate()
        require(isinstance(current,dict) and set(current)=={'origin_revision','origin_ledger_sha256'} and all(isinstance(current[k],str) and re.fullmatch(rx,current[k]) for k,rx in (('origin_revision',r'[a-f0-9]{40}'),('origin_ledger_sha256',r'[a-f0-9]{64}'))),'actual current origin observation')
        nonce=secrets.token_hex(32);now=int(self.clock())
        doc=dict(kind='komixi_final_only_prepost_status_request_v1',activation=self.a,acceptance_sha256=digest(self.accepted),candidate_id=p['candidate_id'],generation=p['generation'],release_revision=p['release_revision'],**current,render_sha256=p['render_sha256'],selection_sha256=p['selection_sha256'],variants_sha256=digest(p['variants']),nonce=nonce,issued=now,expires=min(now+60,self.a['valid_until']-120))
        proof=sign_current(doc)
        require(signature_only(proof,self.sender_key)==doc and lease() is True and int(self.clock())<doc['expires'],'fresh exact owner-signed current proof')
        env=self.broker.rpc('final_only_prepost_status',{'kind':'komixi-final-only-prepost-status-v1','nonce':nonce,'extension_acceptance':self.accepted,'current_proof':proof})
        self._status(env,p,nonce,proof)
        require(actual_origin_gate()==current and actual_pair()==p['variants'] and lease() is True,'current candidate/pair/lease changed after status')
        self._status(env,p,nonce,proof)
        return True


class FinalOnlyArchiveBroker:
    """Dedicated exact-pair adapter for existing TemporaryDriveArchive.
    Existing broker currently denies extension RPC/keyword; not live wired.
    Fresh processed-private/current owner evidence remains mandatory in
    TemporaryDriveArchive and server. Historic acceptance is only immutable
    pair identity, not permission to insert/retry or delete.
    """
    MODES={'archive_admission','archive_upload','archive_receipt','archive_verify'}
    def __init__(self,*,broker,server_key,sender_key,activation,ready,claim,accepted,scope,clock=time.time):
        self.broker=broker;self.server_key=server_key;self.sender_key=sender_key;self.activation=activation
        self.ready=ready;self.claim=claim;self.accepted=accepted;self.scope=scope;self.clock=clock
        require(broker.activation==activation,'same final-only transport activation')
        self._historical()
    def _historical(self):
        # Verify the actual acceptance signature before trusting its historical time.
        p=signature_only(self.accepted,self.server_key);now=int(self.clock())
        require(type(p.get('issued')) is int and p['issued']<=now and now+120<self.activation['valid_until'],'same active extension deadline')
        verify_acceptance(self.accepted,self.claim,self.ready,server_key=self.server_key,sender_key=self.sender_key,a=self.activation,now=p['issued'],scope=self.scope)
        return validate_claim(self.claim,ready=self.ready,server_key=self.server_key,sender_key=self.sender_key,a=self.activation,now=p['issued'],scope=self.scope)
    def rpc(self,mode,doc=None,raw=None):
        from drive_mp4_archive import validate_descriptor
        require(mode in self.MODES and isinstance(doc,dict),'dedicated final-only archive operation')
        p=self._historical();req=doc['descriptor'];validate_descriptor(req);i=req['clip'];role=req['role'];v=p['variants'][role]
        require(i['id']==p['candidate_id'] and i['generation']==p['generation'] and i['media_sha256']==p['variants']['final']['sha256'] and req['owner']==self.scope['owner'] and req['parent']==self.scope['parent'] and all(req.get(k)==q for k,q in v.items()),'exact claimed owner variant')
        if mode=='archive_upload':
            import hashlib
            require(isinstance(raw,bytes) and len(raw)==v['size'] and hashlib.sha256(raw).hexdigest()==v['sha256'] and hashlib.md5(raw,usedforsecurity=False).hexdigest()==v['md5'],'exact claimed raw variant')
        else:require(raw is None,'no raw bytes for read/admission')
        # Top-level acceptance is exact stored immutable server receipt; server
        # independently revalidates current owner/private processed proof.
        return self.broker.rpc('final_only_'+mode,doc,raw,extension_acceptance=self.accepted)
