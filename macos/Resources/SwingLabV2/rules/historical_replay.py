"""Offline fixed-rule replay. Writes only a new research directory, never live state."""
from pathlib import Path
from datetime import date, timedelta
from dataclasses import asdict
import hashlib,json,sqlite3,argparse
from engine import Bar,calculate
from signals import evaluate as swing
from discount_signals import evaluate as discount
from laser_signals import decide,VERSION as LASER_VERSION
from supplemental import series,ema
from supplemental_v2 import stochastic_events
from history_reconcile import sessions_between
from performance_tracking import evaluate,layers

VERSION='historical-replay-v1'

def laser_series(bars):
    s=series(bars); e=ema([b.close for b in bars],50)
    st=stochastic_events(s['Stochastic'],s['D']);out=[]
    for i,b in enumerate(bars):
        events=[]
        if i and s['RSI'][i-1] is not None and s['RSI'][i] is not None and s['RSI'][i-1]<=30<s['RSI'][i]:events.append('RSI_RECOVER30')
        if any(x['code']=='RECOVER20' for x in st[i]):events.append('STOCH_RECOVER20')
        if i and s['MACD'][i-1]<=s['MACD_signal'][i-1] and s['MACD'][i]>s['MACD_signal'][i]:events.append('MACD_CROSS_UP')
        values=dict(close=b.close,ema50=e[i],rsi=s['RSI'][i],k=s['Stochastic'][i],d=s['D'][i],macd=s['MACD'][i],macd_signal=s['MACD_signal'][i])
        out.append(dict(version=LASER_VERSION,**decide(values,events)) if i>=199 else dict(status='DATA_BLOCKED',version=LASER_VERSION,values={}))
    return out

def replay(history, tickers, output, asof):
    output=Path(output)
    if output.exists():raise ValueError('Use a new output directory; prior evidence is immutable')
    end=date.fromisoformat(asof);start=end.replace(year=end.year-5).isoformat()
    code=Path(__file__).parent
    names=('engine.py','signals.py','discount_signals.py','laser_signals.py','supplemental.py','stochastic_rules.py','historical_replay.py','performance_tracking.py')
    hashes={n:hashlib.sha256((code/n).read_bytes()).hexdigest() for n in names}
    rule_hash=hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()[:16]
    manifest=dict(version=VERSION,start=start,asof=asof,universe=tickers,code_hashes=hashes,rule_hash=rule_hash,coverage=[],limitations=['Current watchlist: survivorship/selection bias','Retrospectively supplied OHLCV; not point-in-time vendor snapshots','Gross price return; fees and dividends excluded','Market and uncomputed supplemental filters remain unknown','Overlapping trades are independent observations, not portfolio returns'])
    output.mkdir(parents=True);(output/'prices').mkdir();(output/'rules').mkdir()
    for n in names:(output/'rules'/n).write_bytes((code/n).read_bytes())
    db=sqlite3.connect(output/'replay.sqlite3')
    db.execute('CREATE TABLE signals(id TEXT PRIMARY KEY,ticker TEXT,session TEXT,strategy TEXT,kind TEXT,cohort TEXT,rule TEXT,payload TEXT,outcome TEXT)')
    try:
        for ticker in tickers:
            try:
                raw=(Path(history)/f'{ticker}.json').read_bytes();saved=json.loads(raw)
                bars=[Bar(**b) for b in saved['bars'] if b['date']<=asof]
                if not bars or bars[-1].date!=asof:raise ValueError('Latest completed session missing')
                if tuple(b.date for b in bars)!=sessions_between(bars[0].date,asof):raise ValueError('Missing or duplicate exchange sessions')
                first=next(i for i,b in enumerate(bars) if b.date>=start)
                if first<200:raise ValueError('Five-year window lacks 200-session warmup')
                states=calculate(bars);sw=swing(bars,states);di=discount(bars);la=laser_series(bars)
                # Exact prefix checks: future observations must not alter earlier signals.
                from laser_signals import evaluate as laser
                checks=sorted(set([first,len(bars)//2,len(bars)-1]))
                for i in checks:
                    prefix=bars[:i+1]
                    assert calculate(prefix)[-1]==states[i]
                    assert swing(prefix,calculate(prefix))[-1]==sw[i]
                    assert discount(prefix)[-1]==di[i]
                    actual=laser(prefix)
                    for k in ('status','values','events','conditions'):
                        assert actual[k]==la[i][k],(ticker,i,k)
                digest=hashlib.sha256(raw).hexdigest();(output/'prices'/f'{ticker}.json').write_bytes(raw)
                calendar=list(sessions_between(bars[0].date,(end+timedelta(days=50)).isoformat()))
                index={d:i for i,d in enumerate(calendar)};count=0
                for i in range(first,len(bars)):
                    b=bars[i];row=dict(sw[i],close=b.close,discount=di[i],laser=la[i])
                    for strategy,kind,horizons,rule in layers(row):
                        payload=dict(close=b.close,horizons=horizons,source=row,market={},engine_hash=rule_hash,price_hash=digest)
                        following=calendar[index[b.date]+1:index[b.date]+25]
                        # Only nearby outcomes needed; full input snapshot remains archived.
                        outcome=evaluate(payload,[asdict(x) for x in bars[i+1:i+25]],following,asof)
                        key='|'.join((VERSION,rule_hash,ticker,b.date,strategy,kind))
                        db.execute('INSERT INTO signals VALUES (?,?,?,?,?,?,?,?,?)',(key,ticker,b.date,strategy,kind,'backtest',rule+'/'+rule_hash,json.dumps(payload),json.dumps(outcome)))
                        count+=1
                db.commit();manifest['coverage'].append(dict(ticker=ticker,status='ok',first=bars[0].date,last=bars[-1].date,warmup=first,signals=count,prefix_checks=len(checks),price_hash=digest))
                print(ticker,count,flush=True)
            except (ValueError,KeyError,OSError) as error:
                manifest['coverage'].append(dict(ticker=ticker,status='excluded',reason=str(error)));print(ticker,'excluded',str(error),flush=True)
        manifest['complete']=all(x['status']=='ok' for x in manifest['coverage'])
        (output/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
    finally:db.close()
    return manifest

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--history',required=True);p.add_argument('--watchlist',required=True);p.add_argument('--output',required=True);p.add_argument('--asof',required=True);a=p.parse_args()
    replay(a.history,json.loads(Path(a.watchlist).read_text())['tickers'],a.output,a.asof)
