"""Reference-only valuation snapshots. No signal, order or notification writes."""
from pathlib import Path
from datetime import datetime,timezone,timedelta
import json,sqlite3,subprocess,sys,math,re,fcntl
ROOT=Path(__file__).resolve().parent

def universe(root):
    from control_store import active_tickers
    names={s:{'watchlist'} for s in active_tickers(root)}
    ledger=root.parent/'investment-data/workstation.db'
    status='장부 없음'
    if ledger.exists():
        try:
            with sqlite3.connect(ledger.as_uri()+'?mode=ro',uri=True) as db:
                for (symbol,) in db.execute("SELECT DISTINCT ticker FROM positions WHERE status='active' AND quantity>0"):
                    names.setdefault(symbol.upper(),set()).add('holding')
            status='보유 종목 조회 완료'
        except sqlite3.Error:status='장부 조회 실패 · 보유 종목 포함 여부 미확인'
    return {s:sorted(v) for s,v in names.items() if re.fullmatch(r'[A-Z][A-Z0-9.-]{0,19}',s)},status

def classify(raw):
    info=raw.get('info',{})
    issues=['예상 EPS 회계기준·공급원 갱신시각 미확인','과거 예상 P/E·비교 경쟁사 검증 대기']
    def positive(name):
        x=info.get(name)
        return isinstance(x,(int,float)) and math.isfinite(x) and x>0
    if not positive('trailingEps'):issues.append('실적 EPS 부재 또는 비양수 · 실적 P/E 평가 보류')
    if not positive('forwardEps'):issues.append('예상 EPS 부재 또는 비양수')
    if not raw.get('eps_trend'):issues.append('EPS 전망 변화 자료 없음')
    level='보완 필요' if positive('forwardEps') and positive('currentPrice') else '평가 보류'
    return dict(status=level,reasons=issues,valuation_signal=None)

def fetch(symbol):
    import yfinance as yf
    yf.set_tz_cache_location('/tmp/pulsedesk-valuation-cache')
    t=yf.Ticker(symbol);raw={'symbol':symbol,'errors':[],'provider_version':yf.__version__,'accounting_basis':'unverified'}
    try:
        info=t.get_info()
        keys=['currentPrice','regularMarketPrice','regularMarketTime','currency','trailingPE','forwardPE','trailingEps','forwardEps','sector','industry','lastFiscalYearEnd','nextFiscalYearEnd','mostRecentQuarter']
        raw['info']={k:info.get(k) for k in keys}
        if not raw['info']['currentPrice']:raw['info']['currentPrice']=info.get('regularMarketPrice')
    except Exception as e:raw['errors'].append('info:'+type(e).__name__)
    for name in ['earnings_estimate','eps_trend','eps_revisions']:
        try:
            frame=getattr(t,name)
            raw[name]=json.loads(frame.to_json(orient='index'))
        except Exception as e:raw['errors'].append(name+':'+type(e).__name__)
    # Preserve explicit fiscal dates discarded by yfinance's tabular projection.
    try:
        raw['earnings_periods']=[{k:x.get(k) for k in ('period','endDate','growth')} for x in (t._analysis._earnings_trend or [])]
    except Exception:
        raw['earnings_periods']=[]
    return raw

def run(root=ROOT,now=None):
    from market_calendar import calendar
    now=now or datetime.now(timezone.utc)
    cal=calendar(now)
    days=cal.sessions_in_range((now-timedelta(days=10)).date().isoformat(),now.date().isoformat())
    closed=[d for d in days if cal.session_close(d).to_pydatetime()+timedelta(minutes=20)<=now]
    if not closed:return
    session=closed[-1].date().isoformat()
    folder=root/'data/valuation';folder.mkdir(parents=True,exist_ok=True)
    with (folder/'collection.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return
        # Collection date, not retroactive valuation date. Never fabricate missed days.
        day=now.date().isoformat();dest=folder/(day+'.json')
        from valuation_history import History
        history=History(folder)
        history.import_legacy(folder)
        interpreter=root.parent/'investment/.venv/bin/python'
        names,ledger_status=universe(root)
        report=dict(version='valuation-data-v1',retrieved_at=now.isoformat(),latest_closed_session=session,
                    date_basis='retrieval time; quote timestamp may differ from session',provider='Yahoo via yfinance',
                    ledger_status=ledger_status,rows=[])
        collected=0
        for symbol,sources in sorted(names.items()):
            if not history.due(session,symbol,now):continue
            try:
                proc=subprocess.run([str(interpreter),'-B',str(Path(__file__).resolve()),'fetch',symbol],
                                    capture_output=True,timeout=35)
                raw=json.loads(proc.stdout) if proc.returncode==0 else {'errors':['provider process failed']}
            except (OSError,ValueError,subprocess.TimeoutExpired):raw={'errors':['provider unavailable or timeout']}
            from valuation_validation import validate
            raw['validation']=validate(raw,session)
            row=dict(symbol=symbol,sources=sources,retrieved_at=now.isoformat(),raw=raw,quality=classify(raw))
            history.add(session,row)
            collected+=1
        report['rows']=history.rows(session,names)
        report['version']='valuation-data-v2'
        report['expected_symbols']=sorted(names)
        report['collection_status']='reference_only; accounting basis unverified'
        if not collected:return
        # Atomic complete daily snapshot; existing daily files are never overwritten.
        if not dest.exists():
            temp=folder/(day+'.tmp');temp.write_text(json.dumps(report,ensure_ascii=False,indent=2));temp.replace(dest)
        latest=folder/'latest.tmp';latest.write_text(json.dumps(report,ensure_ascii=False,indent=2));latest.replace(folder/'latest.json')
        return report

if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='fetch':
        print(json.dumps(fetch(sys.argv[2]),ensure_ascii=False))
    else:
        result=run()
        print(json.dumps({'collected':len(result['rows']) if result else 0}))
