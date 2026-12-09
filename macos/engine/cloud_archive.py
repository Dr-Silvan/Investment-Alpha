"""Immutable local snapshots under PulseDesk/archives; never copy an active SQLite WAL.

All archives live in ~/Library/Application Support/PulseDesk/archives (user decision
2026-12-09: no iCloud). Each record keeps only its newest KEEP snapshots (the ledger keeps 30).
"""
from pathlib import Path
from contextlib import closing
from datetime import datetime,timezone
import hashlib,json,sqlite3,uuid,os,gzip

LOCAL=Path.home()/'Library/Application Support/PulseDesk/archives'
# Former iCloud location: read-only fallback for restore, never written.
LEGACY_CLOUD=Path.home()/'Library/Mobile Documents/com~apple~CloudDocs/주식 관측소/기록 보관'
CLOUD=LOCAL  # kept for callers that import the old name
KEEP=3
# The ledger is tiny (~100 KB) and snapshots on every edit, so keep a longer history.
KEEP_BY_NAME={'투자 장부':30}
STRATEGY='전략 성과 기록'

def _manifests(folder):
    found=[]
    for p in Path(folder).glob('*.json'):
        try:
            m=json.loads(p.read_text());sha=m['sha256']
            if len(sha)!=64 or any(c not in '0123456789abcdef' for c in sha):continue
            found.append((m['created_at'],sha,p))
        except (OSError,ValueError,KeyError,TypeError):continue
    return sorted(found,reverse=True)

def prune(folder,keep=KEEP):
    """Delete all but the newest `keep` snapshots (database file + manifest)."""
    removed=0
    for _,sha,manifest in _manifests(folder)[keep:]:
        for suffix in ('.sqlite3','.sqlite3.gz'):(manifest.parent/(sha+suffix)).unlink(missing_ok=True)
        manifest.unlink(missing_ok=True);removed+=1
    return removed

def archive(db_path,name,cloud=LOCAL,keep=None):
    if keep is None:keep=KEEP_BY_NAME.get(name,KEEP)
    db_path=Path(db_path);folder=Path(cloud)/name
    if not db_path.exists():return {'status':'empty'}
    folder.mkdir(parents=True,exist_ok=True)
    local=db_path.parent/('.archive-'+uuid.uuid4().hex+'.sqlite3')
    try:
        with closing(sqlite3.connect(db_path.as_uri()+'?mode=ro',uri=True)) as source,closing(sqlite3.connect(local)) as dest:
            source.backup(dest)
            if dest.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('기록 무결성 오류')
        data=local.read_bytes();sha=hashlib.sha256(data).hexdigest()
        # Content-addressed and immutable: an unchanged database adds nothing.
        target=folder/(sha+'.sqlite3.gz')
        if not target.exists():
            temp=folder/('.'+uuid.uuid4().hex+'.tmp');temp.write_bytes(gzip.compress(data,compresslevel=6));os.chmod(temp,0o600);temp.replace(target)
        manifest=folder/(sha+'.json')
        if not manifest.exists():
            temp=folder/('.'+uuid.uuid4().hex+'.tmp')
            temp.write_text(json.dumps({'sha256':sha,'created_at':datetime.now(timezone.utc).isoformat(),'database':target.name},ensure_ascii=False));temp.replace(manifest)
        removed=prune(folder,keep)
        return {'status':'saved','path':str(folder),'sha256':sha,'removed':removed,'message':'로컬 압축 보관 완료'}
    finally:local.unlink(missing_ok=True)

def restore_if_missing(db_path,name,cloud=LOCAL):
    db_path=Path(db_path)
    if db_path.exists():return False
    folders=[Path(cloud)/name]
    if Path(cloud)==LOCAL:folders.append(LEGACY_CLOUD/name)
    candidates=[]
    for folder in folders:
        for created,sha,p in _manifests(folder):
            source=p.parent/(sha+'.sqlite3')
            if not source.exists(): source=p.parent/(sha+'.sqlite3.gz')
            candidates.append((created,source,sha))
        if candidates:break
    if not candidates:return False
    _,source,sha=max(candidates)
    data=gzip.decompress(source.read_bytes()) if source.suffix == '.gz' else source.read_bytes()
    if hashlib.sha256(data).hexdigest()!=sha:raise ValueError('보관본 검증 실패')
    db_path.parent.mkdir(parents=True,exist_ok=True);temp=db_path.with_suffix('.restore.tmp');temp.write_bytes(data)
    try:
        with closing(sqlite3.connect(temp)) as db:
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('복구 검증 실패')
        temp.replace(db_path)
    finally:temp.unlink(missing_ok=True)
    return True

def archive_observatory(root,base=LOCAL):
    root=Path(root)
    results={}
    for rel,name in [('data/performance/outcomes.sqlite3','전략 성과 기록'),('data/notifications/delivery.sqlite3','관측 기록'),('data/supplemental/evidence.sqlite3','보조 분석'),('data/valuation/history.sqlite3','가치평가 이력')]:
        results[name]=archive(root/rel,name,base)
    # Evidence archives are incremental batch chains (no full copies), so they are not pruned.
    from official_filings import archive_incremental
    if (root/'data/valuation/official.sqlite3').exists():
        results['공식 실적 근거']=archive_incremental(root/'data/valuation/official.sqlite3',Path(base)/'공식 실적 근거')
    if (root/'data/valuation/public-reference.sqlite3').exists():
        results['공개 가격 비교 근거']=archive_incremental(root/'data/valuation/public-reference.sqlite3',Path(base)/'공개 가격 비교 근거')
    return results
