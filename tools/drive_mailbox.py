"""Nonblocking local mailbox and independent verifier contract.
No network, credentials, or private key provisioning. Verifier runs in a
separate trusted boundary; worker only holds pinned public key."""
from __future__ import annotations
import base64,time,pathlib,secrets,re,contextlib,os
from drive_lease_store import atomic,read,direct,digest,canonical,regular,identity,exact_unlink
from drive_receipt_contract import Chunk,admit,verify,DriveHold,require

class Mailbox:
    def __init__(self,root,clock=time.time,response_wait=0):
        self.root=direct(root);require(self.root.is_dir(),'mailbox root');self.clock=clock
        require(type(response_wait) in (int,float) and 0<=response_wait<=3,'mailbox wait cap');self.response_wait=response_wait
    @contextlib.contextmanager
    def _held(self,key):
        lock=direct(self.root/(key+'.lock'));token=secrets.token_hex(32).encode('ascii')
        try:f=lock.open('xb')
        except FileExistsError as e:raise DriveHold('mailbox busy or crashed; reconcile') from e
        with f:f.write(token);f.flush();os.fsync(f.fileno())
        ident=identity(lock)
        try:yield
        finally:
            require(regular(lock).read_bytes()==token,'mailbox lock changed');exact_unlink(lock,ident)
    def exchange(self,kind,body):
        require(kind in ('decode_admission','admission','receipt','reopen'),'request kind')
        stable={'kind':kind,'body':body};key=digest(stable);now=int(self.clock())
        pointer=self.root/(key+'.current.json')
        with self._held(key):
            doc=read(pointer) if pointer.exists() else None
            if doc is not None:
                require(doc.get('kind')==kind and doc.get('body')==body and re.fullmatch(r'[a-f0-9]{64}',doc.get('nonce','')),'mailbox pointer identity')
                require(type(doc.get('created')) is int and doc['created']<=now,'mailbox time')
                if doc.get('consumed') or now-doc['created']>=900:doc=None
            if doc is None:
                doc={**stable,'nonce':secrets.token_hex(32),'created':now}
                atomic(pointer,doc)
            request=self.root/(digest(doc)+'.request.json');answer=request.with_name(request.name.replace('.request.json','.answer.json'))
            if request.exists():require(read(request)==doc,'request collision')
            else:atomic(request,doc)
            deadline=time.monotonic()+self.response_wait
            while not answer.exists() and time.monotonic()<deadline:time.sleep(min(.1,max(0,deadline-time.monotonic())))
            if not answer.exists():return None
            now=int(self.clock())
            envelope=read(answer);payload=envelope.get('payload',{})
            require(payload.get('exchange_nonce')==doc['nonce'] and payload.get('exchange_sha256')==digest(doc),'mailbox response identity')
            if type(payload.get('expires')) is not int or payload['expires']<now:
                # Rotate pointer; never reuse stale answer and never overwrite its request.
                atomic(pointer,{**doc,'consumed':True});return None
            if kind=='reopen':atomic(pointer,{**doc,'consumed':True})
            return envelope  # consumer still verifies signature and request binding
    def capacity(self,plan):return self.exchange('decode_admission',plan)
    def admission(self,request):return self.exchange('admission',request)
    def receipt(self,request):return self.exchange('receipt',request)
    def fresh(self,ref):return self.exchange('reopen',ref)

class Verifier:
    def __init__(self,remote,private_key,owner,parent,*,reserve):
        self.remote=remote;self.key=private_key;self.owner=owner;self.parent=parent;self.reserve=reserve
    def process(self,doc,*,now=None):
        """Trusted side only. Reject unknown metadata/quota, no upload, sharing,
        delete, or mounted local inference; remote adapter must supply exact API."""
        now=int(time.time() if now is None else now)
        require(isinstance(doc,dict) and set(doc)=={'kind','body','nonce','created'} and re.fullmatch(r'[a-f0-9]{64}',doc.get('nonce','')) and type(doc.get('created')) is int and doc['created']<=now<doc['created']+900,'request envelope')
        kind,body=doc['kind'],doc['body']
        require(isinstance(body,dict),'request body')
        if kind in ('decode_admission','admission'):
            require(body.get('owner')==self.owner and body.get('parent')==self.parent,'request owner/parent')
            need=int(body['seconds']*32000)+65536 if kind=='decode_admission' else Chunk(**body['chunk']).size
            require(0<need<=16*1024**2,'request size')
            admit(self.remote,self.parent,self.owner,bytes_needed=need,reserve=self.reserve)
            quota=self.remote.account()['storageQuota']
            payload={'kind':kind,'owner':self.owner,'parent':self.parent,'quota_free':quota['limit']-quota['usage'],'reserve':self.reserve,
                     ('plan_sha256' if kind=='decode_admission' else 'request_sha256'):digest(body)}
        elif kind in ('receipt','reopen'):
            if kind=='receipt':require(body.get('owner')==self.owner and body.get('parent')==self.parent,'request owner/parent')
            else:require(body.get('kind')=='drive-audio-v1','reopen ref')
            chunk=Chunk(**body['chunk'])
            ids=self.remote.resolve(self.parent,chunk.key+'.wav')
            require(isinstance(ids,list) and len(ids)==1,'remote file missing or ambiguous')
            r=verify(self.remote,chunk,ids[0],self.parent,self.owner,now=now)
            payload={'kind':kind,'owner':self.owner,'parent':self.parent,'private':True,'file_id':r.file_id,'size':chunk.size,'sha256':chunk.sha256,'md5':chunk.md5,
                     ('request_sha256' if kind=='receipt' else 'chunk_key'):(digest(body) if kind=='receipt' else chunk.key)}
        else:raise DriveHold('request kind')
        payload.update(issued=now,expires=now+900,exchange_nonce=doc['nonce'],exchange_sha256=digest(doc))
        return {'payload':payload,'signature':base64.b64encode(self.key.sign(canonical(payload))).decode('ascii')}

def serve_request(mailbox,request_path,verifier,*,now=None):
    """Trusted verifier process seam: one exact current request, no scan, no
    mutation of any remote files, and no duplicate/expired reply replacement."""
    root=direct(mailbox);p=direct(request_path);require(p.parent==root and re.fullmatch(r'[a-f0-9]{64}\.request\.json',p.name),'mailbox request path')
    doc=read(p);require(p.name==digest(doc)+'.request.json','mailbox request digest')
    key=digest({'kind':doc['kind'],'body':doc['body']});pointer=root/(key+'.current.json')
    require(read(pointer)==doc,'request no longer current')
    answer=p.with_name(p.name.replace('.request.json','.answer.json'))
    lock=root/(digest(doc)+'.verify.lock')
    token=secrets.token_hex(32).encode('ascii')
    try:f=lock.open('xb')
    except FileExistsError as e:raise DriveHold('verifier busy or crashed') from e
    with f:f.write(token);f.flush();os.fsync(f.fileno())
    ident=identity(lock)
    try:
        require(read(pointer)==doc,'request no longer current')
        if answer.exists():return False
        envelope=verifier.process(doc,now=now)
        require(read(pointer)==doc,'request changed during verification')
        atomic(answer,envelope);return True
    finally:
        require(regular(lock).read_bytes()==token,'verifier lock changed');exact_unlink(lock,ident)
