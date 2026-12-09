"""1.2 application-only updater. Original engine, ledger and scheduler stay intact."""
from pathlib import Path
from contextlib import closing
from datetime import datetime,timezone
import hashlib,json,os,shutil,sqlite3,subprocess,sys,fcntl
PACKAGE=Path(__file__).resolve().parent
BASE=Path.home()/'Library/Application Support/PulseDesk'
APP=Path('/Applications/주식 관측소.app')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def validate():
    for name,value in json.loads((PACKAGE/'SHA256.json').read_text()).items():
        relative=Path(name)
        if relative.is_absolute() or '..' in relative.parts:raise ValueError('Invalid package path')
        if sha(PACKAGE/relative)!=value:raise ValueError('Package checksum failed: '+name)
    subprocess.run(['codesign','--verify','--deep','--strict',str(PACKAGE/APP.name)],check=True)
KEEP_BACKUPS=3
def prune_backups(folder,keep=KEEP_BACKUPS):
    """Keep only the newest `keep` update backups (folder names are UTC timestamps)."""
    folder=Path(folder)
    if not folder.is_dir():return 0
    backups=sorted((p for p in folder.iterdir() if p.is_dir() and not p.is_symlink() and p.name[:8].isdigit()),key=lambda p:p.name,reverse=True)
    for old in backups[keep:]:shutil.rmtree(old)
    return len(backups[keep:])
def main():
    validate()
    if '--check' in sys.argv:print('Package checksums and signature: OK');return
    if sys.platform!='darwin' or os.geteuid()==0:raise RuntimeError('Run as the logged-in Mac user, not sudo.')
    if subprocess.run(['pgrep','-x','PulseDesk'],capture_output=True).returncode==0:raise RuntimeError('주식 관측소와 분석 검토 앱을 ⌘Q로 종료해 주세요.')
    engine=BASE/'engine'
    if not APP.is_dir():raise RuntimeError('기존 PulseDesk 설치본이 필요합니다.')
    for name,value in json.loads((PACKAGE/'BASELINE.json').read_text()).items():
        path=engine/name
        if not path.is_file() or sha(path)!=value:raise RuntimeError('운영 엔진 버전이 다릅니다. 기존 전략 보존을 위해 업데이트를 중단합니다: '+name)
    for name in ('company_intelligence.py','history_reconcile.py','supplemental.py'):
        if not (engine/name).exists():raise RuntimeError('호환 엔진 파일 없음: '+name)
    stage=APP.with_name('.PulseDesk-1.2-stage.app');old=APP.with_name('.PulseDesk-1.2-previous.app')
    if stage.exists() or old.exists():raise RuntimeError('이전 업데이트 임시 경로를 확인해 주세요.')
    backup=BASE/'update-backups'/datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')
    with (engine/'data/notifications/worker.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError('자동 검사가 실행 중입니다. 완료 후 다시 실행해 주세요.')
        backup.mkdir(parents=True)
        for db in list((engine/'data').rglob('*.sqlite3'))+list((BASE/'investment-data').glob('*.db')):
            dest=backup/'databases'/db.relative_to(BASE);dest.parent.mkdir(parents=True,exist_ok=True)
            with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as src,closing(sqlite3.connect(dest)) as dst:
                src.backup(dst)
                if dst.execute('pragma integrity_check').fetchone()[0]!='ok':raise RuntimeError('Backup integrity failed')
        shutil.copytree(APP,backup/'app',symlinks=True)
        swapped=False
        try:
            shutil.copytree(PACKAGE/APP.name,stage,symlinks=True)
            # Private/frozen research datasets are retained locally, never distributed.
            resources=APP/'Contents/Resources'
            # Data of labs still shipped stays beside them; data of retired labs moves to
            # PulseDesk/research/lab-data so nothing personal is left only inside the app.
            for data in resources.glob('*/data'):
                if not data.is_dir():continue
                if (PACKAGE/APP.name/'Contents/Resources'/data.parent.name).is_dir():
                    shutil.copytree(data,stage/'Contents/Resources'/data.relative_to(resources),dirs_exist_ok=True)
                else:
                    shutil.copytree(data,BASE/'research/lab-data'/data.parent.name,dirs_exist_ok=True)
            subprocess.run(['codesign','--force','--deep','--sign','-',str(stage)],check=True)
            subprocess.run(['codesign','--verify','--deep','--strict',str(stage)],check=True)
            APP.rename(old);swapped=True;stage.rename(APP)
            subprocess.run(['codesign','--verify','--deep','--strict',str(APP)],check=True)
            (backup/'receipt.json').write_text(json.dumps(dict(version=(PACKAGE/'VERSION').read_text().strip() if (PACKAGE/'VERSION').exists() else 'unknown',engine_modified=False,database_modified=False,notifications_sent=0,scheduler_modified=False)))
        except Exception:
            if swapped and old.exists():
                if APP.exists():shutil.rmtree(APP)
                old.rename(APP)
            raise
        finally:
            if stage.exists():shutil.rmtree(stage)
        if old.exists():shutil.rmtree(old)
    removed=prune_backups(BASE/'update-backups')
    print('업데이트 완료 · 백업: '+str(backup)+(f' · 오래된 백업 {removed}개 정리' if removed else ''))
if __name__=='__main__':
    try:main()
    except Exception as e:print('업데이트 중단: '+str(e),file=sys.stderr);sys.exit(1)
