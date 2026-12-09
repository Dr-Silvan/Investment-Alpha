"""Shared state for the independent worker and its macOS control panel."""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib,json,sqlite3
from pathlib import Path

ROOT=Path(__file__).resolve().parent

def utc():return datetime.now(timezone.utc).isoformat()

@contextmanager
def connection(root=ROOT):
    path=Path(root)/'data/notifications/delivery.sqlite3';path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path,timeout=15);db.row_factory=sqlite3.Row
    try:
        db.execute('PRAGMA journal_mode=WAL');db.execute('PRAGMA busy_timeout=15000')
        db.executescript('''
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS stocks(symbol TEXT PRIMARY KEY,active INTEGER NOT NULL,added_utc TEXT NOT NULL,removed_utc TEXT,validated_utc TEXT);
        CREATE TABLE IF NOT EXISTS stock_history(id INTEGER PRIMARY KEY,symbol TEXT NOT NULL,action TEXT NOT NULL,occurred_utc TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS signal_records(event_key TEXT PRIMARY KEY,ticker TEXT NOT NULL,session TEXT NOT NULL,kind TEXT NOT NULL,body TEXT NOT NULL,origin TEXT NOT NULL,observed_utc TEXT,details_json TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS run_history(id INTEGER PRIMARY KEY,session TEXT,started_utc TEXT NOT NULL,finished_utc TEXT,success_count INTEGER,error_count INTEGER,delivery_enabled INTEGER,errors_json TEXT);
        ''')
        db.execute("INSERT OR IGNORE INTO settings VALUES ('notifications_enabled','true')")
        db.commit()
        yield db
        db.commit()
    except Exception:
        db.rollback();raise
    finally:db.close()

def notifications_enabled(root=ROOT):
    with connection(root) as db:return json.loads(db.execute("SELECT value FROM settings WHERE key='notifications_enabled'").fetchone()[0])

def set_notifications(enabled,root=ROOT):
    with connection(root) as db:
        db.execute("UPDATE settings SET value=? WHERE key='notifications_enabled'",(json.dumps(bool(enabled)),))

def _symbols(text):
    import re
    result=[]
    for line in text.splitlines():
        symbol=line.split('#',1)[0].strip().upper()
        if not symbol:continue
        if not re.fullmatch(r'[A-Z][A-Z0-9.-]{0,19}',symbol):raise ValueError('유효하지 않은 티커: '+symbol)
        if symbol not in result:result.append(symbol)
    return result

def sync_watchlist(root=ROOT):
    path=Path(root)/'종목목록.txt';text=path.read_text() if path.exists() else ''
    digest=hashlib.sha256(text.encode()).hexdigest()
    with connection(root) as db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute("SELECT value FROM settings WHERE key='watchlist_hash'").fetchone()
        if row and row[0]==digest:return
        symbols=_symbols(text);now=utc()
        for symbol in symbols:
            old=db.execute('SELECT active FROM stocks WHERE symbol=?',(symbol,)).fetchone()
            if old is None:
                db.execute('INSERT INTO stocks VALUES (?,1,?,NULL,NULL)',(symbol,now))
                db.execute('INSERT INTO stock_history(symbol,action,occurred_utc) VALUES (?,?,?)',(symbol,'imported',now))
            elif not old['active']:
                db.execute('UPDATE stocks SET active=1,removed_utc=NULL WHERE symbol=?',(symbol,))
                db.execute('INSERT INTO stock_history(symbol,action,occurred_utc) VALUES (?,?,?)',(symbol,'restored',now))
        for row in db.execute('SELECT symbol FROM stocks WHERE active=1').fetchall():
            if row['symbol'] not in symbols:
                db.execute('UPDATE stocks SET active=0,removed_utc=? WHERE symbol=?',(now,row['symbol']))
                db.execute('INSERT INTO stock_history(symbol,action,occurred_utc) VALUES (?,?,?)',(row['symbol'],'removed',now))
        db.execute("INSERT OR REPLACE INTO settings VALUES ('watchlist_hash',?)",(digest,))

def active_tickers(root=ROOT):
    sync_watchlist(root)
    with connection(root) as db:return [r['symbol'] for r in db.execute('SELECT symbol FROM stocks WHERE active=1 ORDER BY added_utc,symbol')]

def set_stock(symbol,active,root=ROOT,validated=False):
    # Called only AFTER validation on add/restore; removal never deletes records.
    import re
    symbol=symbol.strip().upper()
    if not re.fullmatch(r'[A-Z][A-Z0-9.-]{0,19}',symbol):raise ValueError('티커 형식을 확인해 주세요.')
    if active and not validated:raise ValueError('추가 전 가격 자료와 지표 계산 확인이 필요합니다.')
    sync_watchlist(root)
    with connection(root) as db:
        db.execute('BEGIN IMMEDIATE');now=utc()
        old=db.execute('SELECT active FROM stocks WHERE symbol=?',(symbol,)).fetchone()
        if old and bool(old['active'])==bool(active):return
        if old is None:
            if not active:return
            db.execute('INSERT INTO stocks VALUES (?,1,?,NULL,?)',(symbol,now,now))
            action='added'
        else:
            db.execute('UPDATE stocks SET active=?,removed_utc=?,validated_utc=CASE WHEN ? THEN ? ELSE validated_utc END WHERE symbol=?',(int(active),None if active else now,int(active),now,symbol))
            action='restored' if active else 'removed'
        db.execute('INSERT INTO stock_history(symbol,action,occurred_utc) VALUES (?,?,?)',(symbol,action,now))
        symbols=[r['symbol'] for r in db.execute('SELECT symbol FROM stocks WHERE active=1 ORDER BY added_utc,symbol')]
        text='# 제어판과 자동 검사가 공유하는 종목 목록\n'+'\n'.join(symbols)+'\n'
        path=Path(root)/'종목목록.txt';tmp=path.with_suffix('.tmp');tmp.write_text(text);tmp.replace(path)
        db.execute("INSERT OR REPLACE INTO settings VALUES ('watchlist_hash',?)",(hashlib.sha256(text.encode()).hexdigest(),))

def record_signals(report,items,origin='detected',root=ROOT):
    rows={r['ticker']:r for r in report['results']}
    with connection(root) as db:
        for key,text in items:
            ticker,session,kind=key.split('|');row=rows[ticker]
            old=db.execute('SELECT origin FROM signal_records WHERE event_key=?',(key,)).fetchone()
            if old and old['origin']=='detected':continue
            observed=utc() if origin=='detected' else None
            # For imported historical deliveries retain a genuine timestamp, if present.
            if origin=='imported_delivery':
                try:
                    delivery=db.execute('SELECT sent_utc FROM deliveries WHERE event_key=?',(key,)).fetchone()
                    observed=delivery[0] if delivery else None
                except sqlite3.OperationalError:observed=None
            db.execute('INSERT OR REPLACE INTO signal_records VALUES (?,?,?,?,?,?,?,?)',(key,ticker,session,kind,text,origin,observed,json.dumps(row,ensure_ascii=False)))

def record_run(session,report,enabled,root=ROOT):
    with connection(root) as db:
        db.execute('INSERT INTO run_history(session,started_utc,finished_utc,success_count,error_count,delivery_enabled,errors_json) VALUES (?,?,?,?,?,?,?)',(session,report.get('generated_utc',utc()),utc(),len(report['results']),len(report['errors']),int(enabled),json.dumps(report['errors'],ensure_ascii=False)))
