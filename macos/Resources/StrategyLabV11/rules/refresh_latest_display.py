"""Replace one session's displayed signals, preserve every delivery key."""
import json,sqlite3,fcntl
from pathlib import Path
from datetime import datetime,timezone
from contextlib import closing
from rebuild_display_history import records_for
from laser_signals import evaluate,messages as laser_messages
from notification_policy import eligible
from engine import Bar

def refresh(root,backup):
    root=Path(root);backup=Path(backup)
    if backup.exists():raise FileExistsError(backup)
    with (root/'data/notifications/worker.lock').open('r') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with closing(sqlite3.connect(root/'data/notifications/delivery.sqlite3')) as db:
            day=db.execute('SELECT max(session) FROM signal_records').fetchone()[0]
            symbols=[x[0] for x in db.execute('SELECT symbol FROM stocks WHERE active=1')]
            before=db.execute('SELECT * FROM deliveries ORDER BY event_key').fetchall()
            rows=[]
            config=json.loads((root/'laser_config.json').read_text())
            for ticker in symbols:
                saved=json.loads((root/f'data/watchlist/history/{ticker}.json').read_text())
                saved['bars']=[b for b in saved['bars'] if b['date']<=day]
                if not saved['bars'] or saved['bars'][-1]['date']!=day:raise ValueError('최신 자료 없음: '+ticker)
                saved['metadata']['calendar_completed_through']=day
                rows.extend(r for r in records_for(ticker,saved,start=day) if r[2]==day)
                bars=[Bar(**b) for b in saved['bars']]
                row=dict(ticker=ticker,date=day,laser=evaluate(bars),close=bars[-1].close)
                for key,text in eligible(laser_messages({'results':[row]},day,config)):
                    rows.append((key,ticker,day,key.split('|')[-1],text,'policy_refreshed',datetime.now(timezone.utc).isoformat(),json.dumps(row)))
            rows=[tuple(list(r[:5])+['policy_refreshed',datetime.now(timezone.utc).isoformat(),r[7]]) for r in rows]
            backup.parent.mkdir(parents=True,exist_ok=True)
            with closing(sqlite3.connect(backup)) as dest:
                db.backup(dest)
                if dest.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise RuntimeError('Backup invalid')
            with db:
                db.execute('DELETE FROM signal_records WHERE session=?',(day,))
                db.executemany('INSERT INTO signal_records VALUES (?,?,?,?,?,?,?,?)',rows)
                assert before==db.execute('SELECT * FROM deliveries ORDER BY event_key').fetchall()
            return dict(session=day,records=len(rows),tickers=[r[1] for r in rows],backup=str(backup),notifications_sent=0)
if __name__=='__main__':
    import sys
    print(json.dumps(refresh(sys.argv[1],sys.argv[2]),ensure_ascii=False))
