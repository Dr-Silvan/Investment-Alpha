"""Append-only supplemental snapshots in an independent DB; no delivery changes."""
import json, sqlite3
from contextlib import closing
from pathlib import Path
from datetime import datetime, timezone


def freeze(root, key, payload):
    path=Path(root)/'data/supplemental/evidence.sqlite3';path.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(path,timeout=2)) as db:
        db.execute('CREATE TABLE IF NOT EXISTS evidence(event_key TEXT PRIMARY KEY,version TEXT NOT NULL,observed_utc TEXT NOT NULL,payload TEXT NOT NULL)')
        db.execute('INSERT OR IGNORE INTO evidence VALUES (?,?,?,?)',(key,payload['version'],datetime.now(timezone.utc).isoformat(),json.dumps(payload,ensure_ascii=False,allow_nan=False)))
        db.commit()
        return json.loads(db.execute('SELECT payload FROM evidence WHERE event_key=?',(key,)).fetchone()[0])


def read_all(root):
    path=Path(root)/'data/supplemental/evidence.sqlite3'
    if not path.exists():return {}
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
        return {key:json.loads(value) for key,value in db.execute('SELECT event_key,payload FROM evidence')}


def enrich(report, items, root, persist=False):
    """No extra event, no different key, no retrospective filling of old events."""
    from supplemental import summary, missing
    rows={r['ticker']:r for r in report['results']};result=[]
    for key,text in items:
        try:
            row=rows[key.split('|')[0]]
            evidence=row.get('supplemental')
            if not evidence and row.get('supplemental_error'):
                evidence=missing(row['supplemental_error'],row.get('date',''))
            if not evidence:
                result.append((key,text));continue
            market=report.get('market',{})
            payload=dict(evidence,market=market.get('market_v2',market))
            if persist:
                # Existing legacy detected/delivered events are deliberately left alone.
                existing=read_all(root).get(key)
                old=Path(root)/'data/notifications/delivery.sqlite3'
                if not existing and old.exists():
                    with closing(sqlite3.connect(old.as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
                        tables={x[0] for x in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                        known=any(db.execute('SELECT 1 FROM '+table+' WHERE event_key=?',(key,)).fetchone() for table in ('signal_records','deliveries') if table in tables)
                    if known:
                        result.append((key,text));continue
                payload=existing or freeze(root,key,payload)
            if payload.get('schema_version')=='evidence-v2':
                # Full evidence lives in the app; the primary text stays concise.
                result.append((key,text));continue
            addition=summary(payload,detail=True)
            if payload.get('market',{}).get('summary'):addition+='\n'+payload['market']['summary']
            result.append((key,text+'\n\n'+addition))
        except Exception:
            result.append((key,text+'\n\n⚪ 보조 분석 저장·표시 실패 — 기존 신호 유지'))
    return result


def display_reanalysis(events, report):
    """UI-only projection. Never writes signal records or delivery evidence."""
    from supplemental import summary
    session=report.get('newest_peer_date')
    rows={r['ticker']:r for r in report.get('results',[]) if r.get('date')==session}
    for event in events:
        if event.get('session')!=session or event.get('supplementalDetails'):
            continue
        row=rows.get(event['ticker'],{});payload=row.get('supplemental')
        if not payload or payload.get('session')!=session:continue
        if payload.get('schema_version')=='evidence-v2':continue
        label='보조 분석 재계산 · 당시까지의 일봉 사용 · 알림 미발송'
        event['body']+='\n\n'+label+'\n'+summary(payload,detail=True)
        details=[label,'규칙: '+payload['version'],'계산 시각: '+report.get('generated_utc','')]
        for item in payload['indicators']:
            values=' · '.join(f'{k}={v:.4f}' for k,v in item['values'].items() if isinstance(v,(int,float)))
            details.append(item['name']+': '+item['reason']+'\n'+values)
            for div in item.get('divergences',[]):
                details.append('극점 '+div['first']+' → '+div['second']+' / 확인 '+div['confirmed'])
        market=report.get('market',{})
        details.append(market.get('summary','시장 자료 없음'))
        details.append('시장 수신: '+market.get('retrieved_utc',''))
        event['supplementalDetails']='\n\n'.join(details)
        event['supplementalContext']=' · '.join(f'{k} {v:.2f}' for k,v in payload.get('context',{}).items() if isinstance(v,(int,float)))
    return events
