"""Versioned observational performance ledger. Never trades or sends notifications."""
from pathlib import Path
from datetime import datetime, timezone, timedelta
from contextlib import closing
import json, sqlite3, hashlib, statistics, math

VERSION='signal-outcomes-v2'

def read(path,default=None):
    try:return json.loads(Path(path).read_text())
    except (OSError,ValueError):return default

def evaluate(signal,bars,sessions,asof,benchmark=None):
    """Sessions are exchange sessions AFTER signal date. Entry day is holding day 0.
    Strict penetration required for intraday fills; exact touch stays ambiguous.
    Zero costs are gross returns, not net profitability. Missing bars never skip days.
    """
    by={b['date']:b for b in bars}; limit=signal['close']; benchmark=benchmark or {}
    if any(not all(isinstance(b.get(k),(int,float)) and math.isfinite(b[k]) and b[k]>0 for k in ('open','high','low','close')) for b in bars):
        return {'status':'data_pending','results':[],'signal_returns':[]}
    out={'version':VERSION,'status':'waiting','entry':None,'results':[],'signal_returns':[]}
    horizons=signal['horizons']
    for h in horizons:
        if len(sessions)>=h and sessions[h-1]<=asof and sessions[h-1] in by:
            out['signal_returns'].append({'days':h,'return':by[sessions[h-1]]['close']/limit-1})
    touched=False
    for day in sessions[:2]:
        if day>asof:break
        b=by.get(day)
        if not b:return dict(out,status='data_pending')
        if b['open']<=limit:
            out['entry']={'date':day,'price':b['open'],'method':'open_at_or_below_limit'};break
        if b['low']<limit:
            out['entry']={'date':day,'price':limit,'method':'intraday_limit_estimate'};break
        if b['low']==limit:return dict(out,status='touch_uncertain')
    if not out['entry']:
        out['status']='touch_uncertain' if touched else ('unfilled' if len(sessions)>=2 and sessions[1]<=asof else 'waiting')
        return out
    out['status']='filled';entry=out['entry'];start=sessions.index(entry['date'])
    for h in horizons:
        # h complete trading sessions after entry; intraday entry bar extrema excluded.
        target=start+h
        if target>=len(sessions) or sessions[target]>asof:continue
        period=sessions[start+1:target+1]
        excursion=([entry['date']] if entry['method']=='open_at_or_below_limit' else [])+period
        if any(d not in by for d in period):continue
        end=sessions[target];ret=by[end]['close']/entry['price']-1
        result={'days':h,'end':end,'return':ret,'win':ret>0,'notional':1000,'pnl':1000*ret,'entry_day_extrema_excluded':entry['method']!='open_at_or_below_limit','max_gain':max(0.0,max(by[d]['high'] for d in excursion)/entry['price']-1),'max_loss':min(0.0,min(by[d]['low'] for d in excursion)/entry['price']-1)}
        if entry['method']=='open_at_or_below_limit' and entry['date'] in benchmark and end in benchmark:
            result['market_return']=benchmark[end]['close']/benchmark[entry['date']]['open']-1
            result['excess_return']=ret-result['market_return']
        out['results'].append(result)
    return out

def layers(row):
    out=[]
    for event in row.get('discount',{}).get('events',[]):
        kind=event.get('kind','BUY_CANDIDATE')
        if kind in ('BUY_CANDIDATE','SUSPICION_STARTED'):
            out.append(('Discount '+str(event['period']),kind,[2,10,20],row.get('discount',{}).get('version','unknown')))
    if row.get('event') in ('BUY_CANDIDATE','SUSPICION_STARTED') or row.get('mechanical_suspicion'):
        out.append(('Swing AVWAP','BUY_CANDIDATE' if row.get('event')=='BUY_CANDIDATE' else 'SUSPICION_STARTED',[2,10,20],'stored-rule'))
    laser=row.get('laser',{})
    if laser.get('status') in ('BUY_CANDIDATE','SUSPICION_STARTED'):
        out.append(('Laser',laser['status'],[21],laser.get('version','unknown')))
    harmonic=row.get('harmonic_signal',{})
    if harmonic.get('status')=='BUY_CANDIDATE':
        out.append(('Harmonics','BUY_CANDIDATE',[2,10,20],harmonic.get('version','unknown')))
    return out

def refresh_prices(root,tickers,asof,now,max_symbols=4):
    """Refresh price-only snapshots, including archived symbols. No strategy scan."""
    from fetch_history import fetch
    from dataclasses import asdict
    folder=root/'data/performance';attempts=read(folder/'fetch-state.json',{}) or {}
    for ticker in sorted(set(tickers),key=lambda x:(x!='SPY',attempts.get(x,{}).get('at',''))):
        path=root/f'data/watchlist/history/{ticker}.json';saved=read(path,{}) or {}
        if saved.get('bars') and saved['bars'][-1]['date']>=asof:continue
        prior=attempts.get(ticker,{})
        if prior.get('session')==asof:
            if prior.get('count',0)>=3 or (now-datetime.fromisoformat(prior['at'])).total_seconds()<3600:continue
        if max_symbols<=0:break
        max_symbols-=1
        attempts[ticker]={'session':asof,'at':now.isoformat(),'count':prior.get('count',0)+1 if prior.get('session')==asof else 1}
        try:
            _,bars,metadata=fetch(ticker,through_session=asof,saved_snapshot=saved or None)
            if not bars or bars[-1].date!=asof:raise ValueError('stale')
            path.parent.mkdir(parents=True,exist_ok=True)
            temp=path.with_suffix('.performance.tmp');temp.write_text(json.dumps({'metadata':metadata,'bars':[asdict(b) for b in bars]}));temp.replace(path)
        except Exception as error:attempts[ticker]['error']=type(error).__name__
    temp=folder/'fetch-state.tmp';temp.write_text(json.dumps(attempts));temp.replace(folder/'fetch-state.json')

def run(root,now=None,refresh=False):
    root=Path(root).resolve();now=now or datetime.now(timezone.utc)
    from valuation_light import latest_session
    from history_reconcile import sessions_between
    asof=latest_session(now)
    if not asof:return
    folder=root/'data/performance';folder.mkdir(parents=True,exist_ok=True)
    path=folder/'outcomes.sqlite3'
    with closing(sqlite3.connect(path)) as db:
        db.execute('CREATE TABLE IF NOT EXISTS price_evidence(hash TEXT PRIMARY KEY,ticker TEXT,collected TEXT,payload TEXT)')
        db.execute('CREATE TABLE IF NOT EXISTS revisions(id TEXT,asof TEXT,hash TEXT,payload TEXT,PRIMARY KEY(id,hash))')
        db.execute('CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT)')
        db.execute('INSERT OR IGNORE INTO settings VALUES (?,?)',('activated',now.isoformat()))
        activated=db.execute("SELECT value FROM settings WHERE key='activated'").fetchone()[0]
        db.execute('CREATE TABLE IF NOT EXISTS signals(id TEXT PRIMARY KEY,ticker TEXT,session TEXT,strategy TEXT,kind TEXT,cohort TEXT,rule TEXT,payload TEXT,outcome TEXT)')
        from evidence_store import read_all
        evidence=read_all(root)
        rule_hash=hashlib.sha256(b''.join((root/n).read_bytes() for n in ('signals.py','discount_signals.py','laser_signals.py') if (root/n).exists())).hexdigest()[:12]
        source=root/'data/notifications/delivery.sqlite3'
        if source.exists():
            with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as src:
                src.row_factory=sqlite3.Row
                for record in src.execute("SELECT * FROM signal_records WHERE origin='detected' ORDER BY session,event_key"):
                    row=json.loads(record['details_json'])
                    if not isinstance(row.get('close'),(int,float)) or row['close']<=0:continue
                    for strategy,kind,horizons,rule in layers(row):
                        key='|'.join((record['ticker'],record['session'],strategy,kind))
                        cohort='live' if (record['observed_utc'] or '')>=activated else 'legacy'
                        # Preserve original signal inputs; never attach today's market to old signals.
                        market=evidence.get(record['event_key'],{}).get('market',{})
                        if market.get('session')!=record['session']:market={}
                        payload=dict(close=row['close'],horizons=horizons,observed=record['observed_utc'],source=row,market=market,engine_hash=rule_hash if cohort=='live' else 'historical-unknown')
                        rule=str(rule)+'/'+payload['engine_hash']
                        db.execute('INSERT OR IGNORE INTO signals VALUES (?,?,?,?,?,?,?,?,?)',(key,record['ticker'],record['session'],strategy,kind,cohort,rule,json.dumps(payload,ensure_ascii=False),'{}'))
        db.commit()
        if refresh:
            outstanding=[r[0] for r in db.execute("SELECT DISTINCT ticker FROM signals WHERE session>=?",((now.date()-timedelta(days=90)).isoformat(),))]
            refresh_prices(root,['SPY']+outstanding,asof,now)
        benchmark={b['date']:b for b in (read(root/'data/watchlist/history/SPY.json',{}) or {}).get('bars',[])}
        records=db.execute('SELECT id,ticker,session,payload,strategy FROM signals').fetchall()
        for key,ticker,session,payload,strategy in records:
            saved=read(root/f'data/watchlist/history/{ticker}.json',{}) or {}
            bars=saved.get('bars',[])
            if not bars:continue
            encoded=json.dumps(saved,sort_keys=True)
            db.execute('INSERT OR IGNORE INTO price_evidence VALUES (?,?,?,?)',(hashlib.sha256(encoded.encode()).hexdigest(),ticker,now.isoformat(),encoded))
            # Calendar, never list offsets, prevents missing days being counted as trading days.
            dates=list(sessions_between(session,(now.date()+timedelta(days=45)).isoformat()))[1:]
            original=json.loads(payload)
            if strategy.startswith('Discount'):
                original['horizons']=[2,10,20]
                db.execute('UPDATE signals SET payload=? WHERE id=?',(json.dumps(original,ensure_ascii=False),key))
            signal_bar=next((b for b in bars if b['date']==session),None)
            if signal_bar and not math.isclose(signal_bar['close'],original['close'],rel_tol=1e-5,abs_tol=.005):
                result={'status':'data_pending','results':[],'signal_returns':[],'reason':'signal_price_revision_or_corporate_action'}
            else:result=evaluate(original,bars,dates,asof,benchmark)
            # A late detection cannot simulate a live order before it was known.
            p=json.loads(payload)
            if p.get('observed') and dates:
                import exchange_calendars as xcals
                first_open=xcals.get_calendar('XNYS',start=session,end=dates[-1]).session_open(dates[0]).to_pydatetime()
                if datetime.fromisoformat(p['observed'])>first_open:
                    result['late_detection']=True
            encoded=json.dumps(result,sort_keys=True)
            digest=hashlib.sha256(encoded.encode()).hexdigest()
            db.execute('INSERT OR IGNORE INTO revisions VALUES (?,?,?,?)',(key,asof,digest,encoded))
            db.execute('UPDATE signals SET outcome=? WHERE id=?',(encoded,key))
        db.commit()
        summary=render(db,asof,activated)
    tmp=folder/'summary.tmp';tmp.write_text(json.dumps(summary,ensure_ascii=False,indent=2));tmp.replace(folder/'summary.json')
    return summary

def render(db,asof,activated):
    from performance_view import records
    return {'asof':asof,'activated':activated,'records':records(db),'groups':[],'text':'',
            'note':'신호일 종가 지정가 · 다음 2거래일 대기 · 체결일 0일차 · 종료일 종가 평가. 거래당 $1,000·소수점 수량 허용. 비용·배당 제외 모의 성과이며 총자산 수익률이 아닙니다.'}

def view(root):
    root=Path(root)
    summary=read(root/'data/performance/summary.json')
    replay=read(root/'data/performance/backtest/summary.json')
    if summary and replay:
        from performance_integration import integrate
        observed=summary.get('records',[]);historical=replay.get('records',[])
        unified=integrate(observed,historical,read(root/'data/performance/backtest/manifest.json',{}),root)
        summary['records']=unified+observed+historical
    if summary:
        from harmonic_performance import project
        summary['records']+=project(summary['records'],read(root/'data/performance/harmonics/summary.json'),root)
    return summary
