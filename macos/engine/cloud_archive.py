"""Immutable iCloud snapshots; never put an active SQLite WAL in a sync folder."""
from pathlib import Path
from contextlib import closing
from datetime import datetime,timezone
import hashlib,json,sqlite3,uuid,os,gzip

CLOUD=Path.home()/'Library/Mobile Documents/com~apple~CloudDocs/주식 관측소/기록 보관'

LOCAL=Path.home()/'Library/Application Support/PulseDesk/archives'
STRATEGY='전략 성과 기록'

def archive(db_path,name,cloud=CLOUD):
    compressed = name == STRATEGY
    if compressed and cloud == CLOUD: cloud = LOCAL
    db_path=Path(db_path);folder=Path(cloud)/name
    if not db_path.exists():return {'status':'empty'}
    # Missing iCloud root must be explicit; don't silently create a fake cloud.
    if cloud==CLOUD and not CLOUD.parents[1].is_dir():raise RuntimeError('iCloud Drive를 사용할 수 없습니다.')
    folder.mkdir(parents=True,exist_ok=True)
    local=db_path.parent/('.archive-'+uuid.uuid4().hex+'.sqlite3')
    try:
        with closing(sqlite3.connect(db_path.as_uri()+'?mode=ro',uri=True)) as source,closing(sqlite3.connect(local)) as dest:
            source.backup(dest)
            if dest.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('기록 무결성 오류')
        data=local.read_bytes();sha=hashlib.sha256(data).hexdigest()
        # Content-addressed, immutable; concurrent devices never overwrite one another.
        target=folder/(sha+('.sqlite3.gz' if compressed else '.sqlite3'))
        if not target.exists():
            temp=folder/('.'+uuid.uuid4().hex+'.tmp');temp.write_bytes(gzip.compress(data,compresslevel=6) if compressed else data);os.chmod(temp,0o600);temp.replace(target)
        manifest=folder/(sha+'.json')
        if not manifest.exists():
            temp=folder/('.'+uuid.uuid4().hex+'.tmp')
            temp.write_text(json.dumps({'sha256':sha,'created_at':datetime.now(timezone.utc).isoformat(),'database':target.name},ensure_ascii=False));temp.replace(manifest)
        return {'status':'saved','path':str(folder),'sha256':sha,'message':('로컬 압축 보관 완료' if compressed else 'iCloud 폴더 저장 완료 · 서버 동기화는 macOS가 처리')}
    finally:local.unlink(missing_ok=True)

def restore_if_missing(db_path,name,cloud=CLOUD):
    if name == STRATEGY and cloud == CLOUD: cloud = LOCAL
    db_path=Path(db_path)
    if db_path.exists():return False
    candidates=[]
    for p in (Path(cloud)/name).glob('*.json'):
        try:
            m=json.loads(p.read_text());sha=m['sha256']
            if len(sha)!=64 or any(c not in '0123456789abcdef' for c in sha):continue
            source=p.parent/(sha+'.sqlite3')
            if not source.exists(): source=p.parent/(sha+'.sqlite3.gz')
            candidates.append((m['created_at'],source,sha))
        except (OSError,ValueError,KeyError):continue
    if not candidates:return False
    _,source,sha=max(candidates)
    data=gzip.decompress(source.read_bytes()) if source.suffix == '.gz' else source.read_bytes()
    if hashlib.sha256(data).hexdigest()!=sha:raise ValueError('iCloud 저장본 검증 실패')
    db_path.parent.mkdir(parents=True,exist_ok=True);temp=db_path.with_suffix('.restore.tmp');temp.write_bytes(data)
    try:
        with closing(sqlite3.connect(temp)) as db:
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('복구 검증 실패')
        temp.replace(db_path)
    finally:temp.unlink(missing_ok=True)
    return True

def archive_observatory(root):
    root=Path(root)
    results={}
    for rel,name in [('data/performance/outcomes.sqlite3','전략 성과 기록'),('data/notifications/delivery.sqlite3','관측 기록'),('data/supplemental/evidence.sqlite3','보조 분석'),('data/valuation/history.sqlite3','가치평가 이력')]:
        results[name]=archive(root/rel,name)
    if (root/'data/valuation/official.sqlite3').exists():
        if not CLOUD.parents[1].is_dir():raise RuntimeError('iCloud Drive를 사용할 수 없습니다.')
        from official_filings import archive_incremental
        results['공식 실적 근거']=archive_incremental(root/'data/valuation/official.sqlite3',CLOUD/'공식 실적 근거')
    if (root/'data/valuation/public-reference.sqlite3').exists():
        from official_filings import archive_incremental
        results['공개 가격 비교 근거']=archive_incremental(root/'data/valuation/public-reference.sqlite3',CLOUD/'공개 가격 비교 근거')
    return results
