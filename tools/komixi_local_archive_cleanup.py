"""Explicit single local sender temporary archive. Never selects historical media."""
from __future__ import annotations
from komixi_local_origin import LocalHold,OriginPublisher,local_ready_preflight,CHANNEL
def prospective_capacity(work,cfg):
    from drive_mp4_archive import temporary_archive
    def no_sender(_):raise LocalHold('prospective capacity is not archive authority')
    a=temporary_archive(work,cfg,verified_identity=no_sender)
    if a is None or a.preflight() is not True:raise LocalHold('prospective aggregate private archive capacity unavailable')
    return True

def temporary_context(social,work,cfg,lease):
    """Only exact current completed local candidate, actual protected sender attestation."""
    from drive_mp4_archive import temporary_archive
    from komixi_sender_attestation import verify_and_sign
    import copy
    if not callable(lease) or lease() is not True:raise LocalHold('cleanup lease missing')
    descriptor,authority,origin=local_ready_preflight(social,allow_existing=True)
    if authority is None:raise LocalHold('no bound candidate')
    sender=OriginPublisher(origin,authority,descriptor.get('selection'))
    ledger,_=origin.read_ledger()
    row=ledger.get(sender.key)
    if not isinstance(row,dict) or row.get('durum')!='tamam':raise LocalHold('no current completed local candidate')
    sender.resume(row)
    def sign(i):return verify_and_sign(i,activation=descriptor['activation'],lease=lease,fresh_origin=sender.fresh_origin)
    def current(rec,channel):
        try:
            if channel!=CHANNEL or rec!=sender.fresh_origin(authority.candidate_id) or lease() is not True:return False
            q=rec['temizlik_kaniti'];identity={k:q[k] for k in ('id','video_id','channel_id','media_sha256','generation')}
            result=sign(identity)
            return isinstance(result,dict) and set(result)=={'payload','signature'} and result['payload'].get('clip')==identity and bool(result['signature'])
        except (OSError,ValueError,TypeError,KeyError,RuntimeError):return False
    archive=temporary_archive(work,cfg,verified_identity=sign)
    if archive is None:raise LocalHold('temporary archive unavailable')
    from komixi_final_only_route import archive_for_cleanup
    archive=archive_for_cleanup(archive,descriptor)
    return authority.candidate_id,archive,current
