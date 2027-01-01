"""Exact old unresolved clip quarantine, not retirement; local-exclusive authorization only."""
import hashlib,json,re,datetime,dataclasses,os
OLD_ID='jahrein-20261116-82e22279-klip-02'
OLD_KEY=OLD_ID+'|klip|youtube|short'
OLD_ROW_SHA='9fd7b1b9215814727568c4ed587935c35ef50a524e815f46525449253bdee81e'
OLD_TIME='2026-11-23T18:59:26+00:00'
def row_hash(row):return hashlib.sha256(json.dumps(row,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
@dataclasses.dataclass(frozen=True)
class LocalAuthority:
    """Must be constructed only by verified live preflight, never from mere approval or environment."""
    epoch:str
    candidate_id:str
    origin_revision:str
    quarantine_sha:str
    def valid(self,candidate):
        return (os.name=='nt' and not os.environ.get('GITHUB_ACTIONS') and isinstance(self.epoch,str) and bool(re.fullmatch(r'[a-f0-9]{32}',self.epoch))
          and self.candidate_id==candidate and candidate!=OLD_ID and bool(re.fullmatch(r'[a-f0-9]{40}',self.origin_revision))
          and self.quarantine_sha==OLD_ROW_SHA)
def pending(row):
    return isinstance(row,dict) and row.get('durum') in ('niyet','elle_bak') and row.get('gizli') is True and row.get('platform')=='youtube' and row.get('hesap',row.get('dil'))=='klip'
def exact_old(key,row,now):
    if key!=OLD_KEY or row.get('id')!=OLD_ID or row.get('durum')!='elle_bak' or row.get('niyet_zamani')!=OLD_TIME or row_hash(row)!=OLD_ROW_SHA:return False
    if any(row.get(x) for x in ('oturum','oturum_ref','kimlik','medya_sha256','onay_nesil','bekleyen_url')):return False
    try:return now.tzinfo is not None and now-datetime.datetime.fromisoformat(OLD_TIME)>datetime.timedelta(days=1)
    except (TypeError,ValueError):return False
def blocks(ledger,candidate,authority,now):
    if not isinstance(ledger,dict) or not isinstance(candidate,str) or not candidate:return True
    # The outstanding legacy clip stays permanently blocked, even under alias/generation.
    if candidate==OLD_ID:return True
    allow=isinstance(authority,LocalAuthority) and authority.valid(candidate)
    if authority is not None:
        old=ledger.get(OLD_KEY)
        if not allow or not isinstance(old,dict) or not exact_old(OLD_KEY,old,now):return True
    for k,row in ledger.items():
        if not pending(row):continue
        if row.get('id')==candidate:return True
        if not (allow and exact_old(k,row,now)):return True
    return False
