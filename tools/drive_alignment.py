"""One exact production alignment seam, still isolated and not enabled."""
from contextlib import contextmanager
import secrets,hashlib,pathlib,math
from dataclasses import asdict
from drive_lease_store import direct,regular,identity,media,digest,canonical,read,atomic,signature_only,META
from drive_receipt_contract import Chunk, DriveHold, valid_chunk, require
from komixi_audio_cache import CacheBlocked, TourLedger

class AlignmentResolver:
    def __init__(self,store,fresh,clock,policy=None):
        self.store=store;self.fresh=fresh;self.clock=clock;self.policy=policy
    def _progress_path(self,reference,scope):
        require(reference.get('kind')=='drive-audio-v1','progress reference')
        c=Chunk(**reference['chunk']);valid_chunk(c)
        _,_,receipt=self.store._paths(c.key);old=signature_only(read(receipt),self.store.key)
        require(old.get('kind')=='receipt' and old.get('owner')==self.store.owner and old.get('parent')==self.store.parent and old.get('private') is True and old.get('size')==c.size and old.get('sha256')==c.sha256 and old.get('md5')==c.md5 and old.get('file_id'),'derived receipt binding')
        key=digest({'version':1,'owner':self.store.owner,'parent':self.store.parent,'file_id':old['file_id'],'reference':reference,'scope':scope})
        root=direct(self.store.control/'derived-progress')
        return root,direct(root/(key+'.json')),key
    def progress_get(self,reference,scope):
        try:
            _,path,key=self._progress_path(reference,scope)
            if not path.exists():return None
            row=read(path)
            require(set(row)=={'key','result','digest'} and row['key']==key and row['digest']==digest(row['result']),'derived progress identity')
            return row['result']
        except (DriveHold,OSError,ValueError,TypeError,KeyError) as e:raise CacheBlocked('derived progress held') from e
    def progress_put(self,reference,scope,result):
        try:
            root,path,key=self._progress_path(reference,scope)
            with self.store.guard(self.store.control/'derived-progress.lock'):
                if path.exists():
                    require(self.progress_get(reference,scope)==result,'derived progress changed');return
                self.store._free(META)
                root.mkdir(exist_ok=True)
                total=0
                for i,x in enumerate(root.iterdir()):
                    require(i<4096,'derived progress count cap')
                    total+=regular(x).stat().st_size
                    require(total<=16*1024**2,'derived progress byte cap')
                row={'key':key,'result':result,'digest':digest(result)}
                require(total+len(canonical(row))<=16*1024**2,'derived progress byte cap')
                atomic(path,row)
        except (DriveHold,OSError,ValueError,TypeError,KeyError) as e:raise CacheBlocked('derived progress write held') from e
    @contextmanager
    def open(self,reference):
        # Only explicit managed Drive refs, never accept a raw mount/local path.
        if not isinstance(reference,dict) or reference.get('kind')!='drive-audio-v1':
            raise CacheBlocked('unknown managed Drive audio reference')
        try:
            chunk=Chunk(**reference['chunk']);consumer=secrets.token_hex(32);proof=self.fresh(reference)
            if proof is None:raise DriveHold('remote receipt not ready')
            if self.policy is not None:
                self.policy._ensure_root()
                TourLedger(self.policy.root,self.policy.tour,self.policy.max_tour).charge_transfer(self.policy,chunk.key,chunk.size)
            p=self.store.reopen(chunk,proof,now=self.clock(),consumer=consumer)
        except (DriveHold,OSError,ValueError,TypeError,KeyError) as e:
            raise CacheBlocked('Drive audio restore held; retain references') from e
        try:yield p
        finally:
            try:self.store.release_reopen(lease_refs=0,queued_local_consumers=0,now=self.clock(),consumer=consumer)
            except (DriveHold,OSError,ValueError,TypeError,KeyError) as e:
                raise CacheBlocked('Drive audio lease release held; retain bytes') from e

def aligned(align,reference,clip,expected,*,resolver=None,**kw):
    if not isinstance(reference,dict):
        return align(reference,clip,expected,**kw)  # legacy unchanged
    if resolver is None:raise CacheBlocked('Drive verifier unavailable; hold')
    # Hash exact clip bytes, not its transient filename. Derived numbers
    # can be reused without reusing the signed remote-open authorization.
    try:
        before=identity(clip);m=media(clip)
        require(identity(clip)==before,'alignment clip changed')
        scope={'kind':'waveform-alignment-v1','clip_sha256':m['sha256'],'clip_pcm':m['pcm_sha256'],'expected':expected,'parameters':kw}
        old=resolver.progress_get(reference,scope)
        if old is not None:return old
        with resolver.open(reference) as local:
            result=align(local,clip,expected,**kw)
        require(identity(clip)==before,'alignment clip changed')
        resolver.progress_put(reference,scope,result)
        return result
    except (DriveHold,OSError,ValueError,TypeError,KeyError) as e:raise CacheBlocked('alignment progress held') from e
