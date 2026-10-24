"""Existing PulseDesk Mac update. No scans, messages, data resets or job registration."""
from pathlib import Path
from contextlib import closing
from datetime import datetime, timezone
import fcntl, hashlib, json, os, shutil, sqlite3, subprocess, sys

PACKAGE=Path(__file__).resolve().parent
BASE=Path.home()/'Library/Application Support/PulseDesk'
APP=Path('/Applications/주식 관측소.app')

def validate_package():
    manifest=json.loads((PACKAGE/'SHA256.json').read_text())
    for name,digest in manifest.items():
        p=PACKAGE/name
        if '..' in Path(name).parts or Path(name).is_absolute() or not p.is_file():raise RuntimeError('Invalid package path')
        if hashlib.sha256(p.read_bytes()).hexdigest()!=digest:raise RuntimeError('Package checksum failed: '+name)
    subprocess.run(['/usr/bin/codesign','--verify','--deep','--strict',str(PACKAGE/'주식 관측소.app')],check=True)

def main():
    validate_package()
    if '--check' in sys.argv:
        print('Package checksums and app signature: OK');return
    if sys.platform!='darwin' or os.geteuid()==0:raise RuntimeError('Run as the logged-in Mac user, not sudo.')
    if subprocess.run(['/usr/bin/pgrep','-x','PulseDesk'],capture_output=True).returncode==0:raise RuntimeError('주식 관측소를 ⌘Q로 종료한 다음 다시 실행해주세요.')
    engine=BASE/'engine';ledger=BASE/'investment'
    python=engine/'.venv/bin/python'
    if not APP.is_dir() or not python.exists() or not (engine/'data/notifications/delivery.sqlite3').exists():
        raise RuntimeError('이 패키지는 기존 주식 관측소 Mac 설치본의 업데이트용입니다. 신규 설치는 지원하지 않습니다.')
    if not (ledger/'.venv/bin/python').exists():
        raise RuntimeError('투자 장부 런타임이 없는 이전 설치본입니다. 통합 설치를 먼저 진행해주세요.')
    subprocess.run([str(ledger/'.venv/bin/python'),'-B','-c','import yfinance; from keyring.backends.macOS import Keyring'],check=True)
    timestamp=datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')
    backup=BASE/'update-backups'/timestamp
    stage=APP.with_name('.PulseDesk-release-stage.app')
    old=APP.with_name('.PulseDesk-release-previous.app')
    if stage.exists() or old.exists():raise RuntimeError('이전 업데이트의 임시 폴더를 먼저 점검해주세요.')
    # Prepare only after obtaining the same lock as the scheduled worker.
    with (engine/'data/notifications/worker.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        backup.mkdir(parents=True)
        for dbpath in list((engine/'data').rglob('*.sqlite3'))+list((BASE/'investment-data').glob('*.db')):
            dest=backup/'databases'/dbpath.relative_to(BASE);dest.parent.mkdir(parents=True,exist_ok=True)
            with closing(sqlite3.connect(dbpath.as_uri()+'?mode=ro',uri=True)) as src,closing(sqlite3.connect(dest)) as dst:
                src.backup(dst)
                if dst.execute('pragma integrity_check').fetchone()[0]!='ok':raise RuntimeError('Backup integrity failed')
        shutil.copytree(APP,backup/'app',symlinks=True)
        shutil.copytree(PACKAGE/'주식 관측소.app',stage,symlinks=True)
        targets=[(p,engine/p.name) for p in (PACKAGE/'engine').glob('*.py')]
        targets.extend((p,ledger/p.relative_to(PACKAGE/'ledger')) for p in (PACKAGE/'ledger').rglob('*') if p.is_file())
        changed=[];swapped=False
        try:
            for src,dst in targets:
                saved=backup/'files'/dst.relative_to(BASE)
                if dst.exists():saved.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(dst,saved)
                changed.append((dst,saved if saved.exists() else None))
                dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dst)
            subprocess.run([str(python),'-B','-c','import auto_notify, control_cli, cloud_archive'],cwd=engine,check=True)
            APP.rename(old);swapped=True;stage.rename(APP)
            subprocess.run(['/usr/bin/codesign','--verify','--deep','--strict',str(APP)],check=True)
            (backup/'receipt.json').write_text(json.dumps({'version':'0.10.0-beta','database_modified':False,'notifications_sent':0,'scheduler_modified':False}))
        except Exception:
            for dst,saved in reversed(changed):
                if saved:shutil.copy2(saved,dst)
                else:dst.unlink(missing_ok=True)
            if swapped and old.exists():
                if APP.exists():shutil.rmtree(APP)
                old.rename(APP)
            raise
        finally:
            if stage.exists():shutil.rmtree(stage)
        if old.exists():shutil.rmtree(old)
    print('업데이트 완료. 응용프로그램에서 주식 관측소를 여세요.\n백업: '+str(backup))

if __name__=='__main__':
    try:main()
    except Exception as error:print('업데이트 중단: '+str(error),file=sys.stderr);sys.exit(1)
