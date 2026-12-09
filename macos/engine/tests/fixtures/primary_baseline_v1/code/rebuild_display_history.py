"""Rebuild display records using current rules; never sends or alters delivery keys."""
import json,sqlite3,fcntl
from pathlib import Path
from datetime import datetime,timezone
from engine import Bar,calculate
from signals import evaluate as avwap
from discount_signals import evaluate as discount,VERSION
from notify_signals import messages

def records_for(symbol,saved,start='2026-01-01'):
    cutoff=saved['metadata']['calendar_completed_through']
    bars=[Bar(**x) for x in saved['bars'] if x['date']<=cutoff]
    states=calculate(bars);a=avwap(bars,states);d=discount(bars)
    result=[]
    for i,b in enumerate(bars):
        if b.date<start:continue
        row=dict(ticker=symbol,date=b.date,event=a[i]['event'],reason=a[i]['reason'],low=b.low,close=b.close,
                 vwap=states[i].vwap,discount=d[i],avwap_branch=a[i].get('branch'),
                 avwap_near_zone_reentry=a[i].get('near_zone_reentry',False),
                 mechanical_suspicion=a[i].get('mechanical_suspicion',False),metadata=saved['metadata'])
        for key,text in messages({'results':[row]},b.date,calendar_checked=True,discount_enabled=True):
            result.append((key,symbol,b.date,key.split('|')[2],text,'rule_recalculated',None,json.dumps(row,ensure_ascii=False)))
    return result

def rebuild(root,backup):
    root=Path(root);backup=Path(backup).resolve()
    if backup.exists():raise FileExistsError('기존 백업을 덮어쓰지 않습니다: '+str(backup))
    db_path=root/'data/notifications/delivery.sqlite3'
    with (root/'data/notifications/worker.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        db=sqlite3.connect(db_path,timeout=15)
        try:
            symbols=[r[0] for r in db.execute('SELECT symbol FROM stocks UNION SELECT DISTINCT ticker FROM signal_records')]
            start=db.execute('SELECT MIN(session) FROM signal_records').fetchone()[0] or '2026-01-01'
            rows=[]
            for symbol in symbols:
                saved=json.loads((root/f'data/watchlist/history/{symbol}.json').read_text())
                rows.extend(records_for(symbol,saved,start))
            if not rows:raise ValueError('Rebuild produced no records; original display retained')
            backup=Path(backup);backup.parent.mkdir(parents=True,exist_ok=True)
            with sqlite3.connect(backup) as target:db.backup(target)
            delivery_before=db.execute('SELECT * FROM deliveries ORDER BY event_key').fetchall()
            stocks_before=db.execute('SELECT * FROM stocks ORDER BY symbol').fetchall()
            with db:
                db.execute('DELETE FROM signal_records')
                db.executemany('INSERT INTO signal_records VALUES (?,?,?,?,?,?,?,?)',rows)
                marker=dict(version=VERSION,rebuilt_utc=datetime.now(timezone.utc).isoformat(),records=len(rows),start=start,backup=str(backup))
                db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',('display_history_rebuild',json.dumps(marker)))
                assert delivery_before==db.execute('SELECT * FROM deliveries ORDER BY event_key').fetchall()
                assert stocks_before==db.execute('SELECT * FROM stocks ORDER BY symbol').fetchall()
            tgt=[r for r in rows if r[1]=='TGT' and r[2]=='2026-10-21']
            print(json.dumps(dict(records=len(rows),stocks=len(symbols),backup=str(backup),TGT=[r[4] for r in tgt]),ensure_ascii=False))
        finally:db.close()
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('backup',type=Path);a=p.parse_args();rebuild(a.root,a.backup)
