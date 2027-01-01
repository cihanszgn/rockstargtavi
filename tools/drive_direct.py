"""Direct transport candidate; uses same signed R2 receipt and lease checks."""
import subprocess,json,base64,time,secrets,pathlib,os
from dataclasses import asdict
from drive_lease_store import *
from drive_receipt_contract import Chunk
class DirectBroker:
    def __init__(self,command,cwd=None,synthetic=False):self.command=command;self.cwd=cwd;self.synthetic=synthetic
    def rpc(self,mode,doc=None,raw=None,*,activation=None,extension_acceptance=None):
        x={'mode':mode,'doc':doc}
        if activation is not None:x['activation']=activation
        dedicated=mode in ('final_only_archive_admission','final_only_archive_upload','final_only_archive_receipt','final_only_archive_verify')
        require(dedicated==(extension_acceptance is not None),'exact extension acceptance transport')
        if dedicated:
            require(isinstance(activation,dict) and isinstance(extension_acceptance,dict),'extension identity transport')
            x['extension_acceptance']=extension_acceptance
        if raw is not None:
            require(isinstance(raw,bytes) and 0<len(raw)<=MAX_CHUNK,'payload size')
            x.update(data=base64.b64encode(raw).decode(),synthetic=self.synthetic)
        try:
            r=subprocess.run(self.command,cwd=self.cwd,input=canonical(x),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=60)
            require(r.returncode==0 and len(r.stdout)<=2*MAX_CHUNK+META,'direct verifier hold')
            return json.loads(r.stdout)
        except (OSError,ValueError,subprocess.SubprocessError) as e:raise DriveHold('direct verifier unavailable') from e
    def capacity(self,p):return self.rpc('capacity',p)
    def admission(self,p):return self.rpc('admission',p)
    def receipt(self,p):return self.rpc('receipt',p)
    def fresh(self,r):return self.rpc('reopen',r)
class DirectLeaseStore(LeaseStore):
    def __init__(self,*,broker,**kw):super().__init__(**kw,direct_transport=True);self.broker=broker
    def publish(self,request,admission,*,now=None):
        now=int(time.time() if now is None else now)
        with self.held():
            require(read(self.state)==request,'pending identity')
            d=signed(admission,self.key,now=now,kind='admission')
            c=request['chunk']
            require(d.get('request_sha256')==digest(request) and d.get('owner')==self.owner and d.get('parent')==self.parent,'admission binding')
            require(type(d.get('quota_free')) is int and type(d.get('reserve')) is int and d['reserve']>=0 and d['quota_free']>=c['size']+d['reserve'],'authoritative quota')
            local,_,_=self._paths(c['key']);self._free(c['size']+META);matches(local,c)
            before=identity(local);raw=regular(local).read_bytes()
            require(identity(local)==before and len(raw)==c['size'],'local changed')
            proof=self.broker.rpc('upload',request,raw)
            signed(proof,self.key,now=int(time.time()),kind='receipt');return proof
    def reopen(self,chunk,fresh_receipt,*,now=None,consumer=None):
        now=int(time.time() if now is None else now);c=asdict(chunk);valid_chunk(chunk)
        with self.held():
            local,_,receipt=self._paths(chunk.key)
            require(not self.decode.exists() and not self.state.exists(),'exclusive restore lease busy')
            require(isinstance(consumer,str) and re.fullmatch(r'[a-f0-9]{64}',consumer),'consumer nonce')
            old=signature_only(read(receipt),self.key);d=signed(fresh_receipt,self.key,now=now,kind='reopen',future_skew=2)
            fields={'file_id':old.get('file_id'),'chunk_key':chunk.key,'owner':self.owner,'parent':self.parent,'private':True,'size':chunk.size,'sha256':chunk.sha256,'md5':chunk.md5}
            require(old.get('kind')=='receipt' and old.get('owner')==self.owner and old.get('parent')==self.parent and old.get('sha256')==chunk.sha256 and old.get('size')==chunk.size and old.get('md5')==chunk.md5 and all(d.get(k)==v for k,v in fields.items()),'historical/fresh receipt')
            require(not local.exists(),'untracked scratch')
            lease={'kind':'reopen','owner':self.owner,'parent':self.parent,'chunk':c,'evidence':fresh_receipt,'consumer':consumer}
            self._free(chunk.size+META);atomic(self.state,lease)
            result=self.broker.rpc('restore',{'kind':'drive-audio-v1','chunk':c});p=signed(result['proof'],self.key,now=int(time.time()),kind='reopen',future_skew=2)
            require(all(p.get(k)==v for k,v in fields.items()),'restore receipt')
            raw=base64.b64decode(result['data'],validate=True)
            require(len(raw)==chunk.size and hashlib.sha256(raw).hexdigest()==chunk.sha256,'restore data')
            with local.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
            matches(local,c);lease['local_identity']=identity(local);atomic(self.state,lease);return local


