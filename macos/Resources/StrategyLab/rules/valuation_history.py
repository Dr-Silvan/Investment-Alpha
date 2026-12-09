"""Append-only observations: retrieval dates are never backdated to market dates."""
import hashlib,json,sqlite3
from contextlib import closing
from datetime import datetime,timedelta

class History:
    def __init__(self,folder):
        self.path=folder/'history.sqlite3'
        with closing(self.connect()) as db,db:
            db.execute('CREATE TABLE IF NOT EXISTS observations (id TEXT PRIMARY KEY, session TEXT NOT NULL, symbol TEXT NOT NULL, retrieved_at TEXT NOT NULL, complete INTEGER NOT NULL, payload TEXT NOT NULL)')
            db.execute('CREATE INDEX IF NOT EXISTS observations_lookup ON observations(session,symbol,retrieved_at)')
            db.execute('CREATE TABLE IF NOT EXISTS imports (name TEXT PRIMARY KEY)')
            db.execute('PRAGMA user_version=1')
    def connect(self):return sqlite3.connect(self.path,timeout=30)
    def add(self,session,row):
        payload=json.dumps(row,ensure_ascii=False,sort_keys=True)
        identity=hashlib.sha256((session+payload).encode()).hexdigest()
        raw=row.get('raw',{})
        # Complete means transport/data coverage, never accounting validation.
        complete=bool(raw.get('info',{}).get('currentPrice') and raw.get('earnings_estimate') and raw.get('eps_trend') and raw.get('earnings_periods') and not raw.get('errors'))
        with closing(self.connect()) as db,db:
            db.execute('INSERT OR IGNORE INTO observations VALUES (?,?,?,?,?,?)',(identity,session,row['symbol'],row['retrieved_at'],int(complete),payload))
    def import_legacy(self,folder):
        with closing(self.connect()) as db:
            imported={r[0] for r in db.execute('SELECT name FROM imports')}
        for path in sorted(folder.glob('????-??-??.json')):
            if path.name in imported:continue
            report=json.loads(path.read_text())
            for row in report.get('rows',[]):self.add(report['latest_closed_session'],row)
            with closing(self.connect()) as db,db:db.execute('INSERT OR IGNORE INTO imports VALUES (?)',(path.name,))
    def due(self,session,symbol,now):
        with closing(self.connect()) as db:
            rows=db.execute('SELECT retrieved_at,complete FROM observations WHERE session=? AND symbol=? ORDER BY retrieved_at DESC',(session,symbol)).fetchall()
        if any(r[1] for r in rows):return False
        today=[r for r in rows if datetime.fromisoformat(r[0]).date()==now.date()]
        return len(today)<3 and (not rows or now-datetime.fromisoformat(rows[0][0])>=timedelta(hours=1))
    def rows(self,session,names):
        with closing(self.connect()) as db:
            rows=db.execute('SELECT symbol,payload FROM observations WHERE session=? ORDER BY retrieved_at,id',(session,)).fetchall()
        latest={s:json.loads(p) for s,p in rows if s in names}
        return list(latest.values())
