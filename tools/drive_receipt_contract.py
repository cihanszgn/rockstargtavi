"""Isolated proposal; no Google credentials, network, file writes or deletion."""
from dataclasses import dataclass
from typing import Protocol, Mapping
import hashlib, re, time

class DriveHold(RuntimeError): pass

@dataclass(frozen=True)
class Chunk:
    key:str
    size:int
    sha256:str
    md5:str
    pcm_sha256:str
    start:float
    end:float

@dataclass(frozen=True)
class Receipt:
    chunk:Chunk
    file_id:str
    parent_id:str
    owner_id:str
    verified_at:int

class RemoteMetadata(Protocol):
    def account(self)->Mapping: ...
    def metadata(self,file_id:str)->Mapping: ...

def require(condition, message):
    if not condition:raise DriveHold(message)

def valid_chunk(c:Chunk):
    require(bool(re.fullmatch(r'[a-f0-9]{64}',c.key)),'chunk key')
    require(type(c.size) is int and 0<c.size<=16*1024**2,'chunk size')
    for d,n in [(c.sha256,64),(c.md5,32),(c.pcm_sha256,64)]:
        require(bool(re.fullmatch(r'[a-f0-9]{'+str(n)+'}',d)),'digest')
    require(0<=c.start<c.end and c.end-c.start<=330,'timeline')

def private_owned(row,owner,parent=None):
    require(row.get('shared') is False and not row.get('driveId') and row.get('trashed') is False,'visibility unknown')
    require(row.get('ownerId')==owner,'owner mismatch')
    perms=row.get('permissions')
    require(isinstance(perms,list) and len(perms)==1 and perms[0].get('type')=='user' and perms[0].get('role')=='owner' and perms[0].get('id')==owner,'permissions unknown')
    if parent is not None:require(row.get('parents')==[parent],'wrong parent')

def admit(remote:RemoteMetadata, parent:str, owner:str, *, bytes_needed:int,reserve:int):
    account=remote.account()
    require(account.get('ownerId')==owner,'account mismatch')
    quota=account.get('storageQuota') or {}
    limit,used=quota.get('limit'),quota.get('usage')
    require(type(limit) is int and type(used) is int and 0<=used<=limit,'authoritative quota unavailable')
    require(type(bytes_needed) is int and bytes_needed>0 and type(reserve) is int and reserve>=0,'invalid budget')
    require(limit-used>=bytes_needed+reserve,'Drive reserve insufficient')
    folder=remote.metadata(parent)
    private_owned(folder,owner)
    require(folder.get('id')==parent and folder.get('mimeType')=='application/vnd.google-apps.folder' and folder.get('canAddChildren') is True,'folder unavailable')

def verify(remote:RemoteMetadata, chunk:Chunk, file_id:str, parent:str,owner:str, *, now=None):
    valid_chunk(chunk)
    require(bool(file_id) and remote.account().get('ownerId')==owner,'account/file mismatch')
    folder=remote.metadata(parent);private_owned(folder,owner)
    require(folder.get('id')==parent and folder.get('mimeType')=='application/vnd.google-apps.folder','folder identity')
    row=remote.metadata(file_id);private_owned(row,owner,parent)
    require(row.get('id')==file_id and row.get('name')==chunk.key+'.wav' and row.get('mimeType')=='audio/wav' and row.get('canDownload') is True,'file identity or access')
    require(row.get('size')==chunk.size and row.get('sha256Checksum')==chunk.sha256 and row.get('md5Checksum')==chunk.md5,'remote content mismatch or checksum absent')
    return Receipt(chunk,file_id,parent,owner,int(time.time() if now is None else now))

def can_release(receipt:Receipt, *, persisted_receipt:Receipt|None, lease_refs:int, queued_local_consumers:int, bytes_sha256:str):
    # This is a predicate only. Actual deletion requires canonical path/hash and
    # shared lease lock, fresh remote verification; callers cannot pass guessed counters.
    return (isinstance(receipt,Receipt) and persisted_receipt==receipt and type(lease_refs) is int and lease_refs==0
            and type(queued_local_consumers) is int and queued_local_consumers==0 and bytes_sha256==receipt.chunk.sha256)
