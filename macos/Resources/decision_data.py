"""Read-only market input adapter for optional native research document."""
import sys,json,re
from datetime import datetime,timezone,timedelta
from pathlib import Path
runtime=Path(sys.argv[1]);symbol=sys.argv[2]
event_id=sys.argv[3] if len(sys.argv)>3 else None
event_session=sys.argv[4] if len(sys.argv)>4 else None
if not re.fullmatch(r'[A-Z0-9.^=-]{1,20}',symbol):raise SystemExit('Invalid symbol')
sys.path.insert(0,str(runtime));sys.path.insert(0,str(Path(__file__).parent/'DecisionSupport'))
from engine import Bar
from history_reconcile import sessions_between
from decision_support.analyzer import replay, attach_latest_outputs
from decision_support.core import Config
from decision_support.adapter import read_records
try:
    saved=json.loads((runtime/'data/watchlist/history'/f'{symbol}.json').read_text())
    bars=[Bar(**b) for b in saved['bars']]
    metadata=dict(saved['metadata'])
    if event_session:
        bars=[b for b in bars if b.date<=event_session]
        if not bars or bars[-1].date!=event_session:raise ValueError('감지 거래일 가격 자료가 없습니다.')
        metadata['source_completed_through']=metadata.get('calendar_completed_through')
        metadata['calendar_completed_through']=event_session
    record_warning=None
    try:records=read_records(runtime/'data/notifications/delivery.sqlite3',symbol)
    except Exception:
        records={}
        if event_id:raise ValueError('원본 감지 기록을 읽지 못했습니다. 잠시 후 다시 열어 주세요.')
        record_warning='원본 감지 기록 읽기 보류 · 현재 화면은 저장 일봉 재구성'

    rows=replay(symbol,bars,sessions_between(bars[0].date,bars[-1].date),metadata,Config(enabled=True),recorded_events=records)
    if not rows:raise ValueError('분석에 필요한 과거 자료 부족')
    # Consume existing scanner's harmonic result only when the session matches.
    harmonic=None
    scan_path=runtime/'data/watchlist/latest_scan.json'
    if scan_path.exists():
        scan=json.loads(scan_path.read_text())
        row=next((r for r in scan.get('results',[]) if r.get('ticker')==symbol and r.get('date')==bars[-1].date),None)
        if row: harmonic=row.get('harmonic_signal')
    attach_latest_outputs(rows[-1],bars,laser=None,harmonic=harmonic,config=Config(enabled=True))
    if event_id:
        from decision_support.selection import select_event_document
        select_event_document(rows[-1],event_id)
    # Stage v2 (edge_lab) replaces the earlier research stage and plan in every strategy document.
    item=rows[-1]
    try:
        from edge_lab.live import stage_view,app_document
        spy=runtime/'data/watchlist/history/SPY.json'
        view=stage_view([dict(date=b.date,open=b.open,high=b.high,low=b.low,close=b.close,volume=b.volume) for b in bars],
                        spy if spy.exists() else None,with_stats=True)
        for doc in [item]+item.get('strategy_documents',[]):
            doc['stage'],doc['plan']=app_document(view,doc['source_strategy']['strategy_id'],bars[-1].close)
        item['stage_v2_stats']=view.get('stats')
        item['divergences']=view.get('divergences')
        # Last six sessions for the gauge's short-term reads (today's MACD turn, 5-day divergence).
        from supplemental import series
        sr=series(bars);tail=slice(-6,None)
        item['recent']=dict(close=[b.close for b in bars][tail],
                            **{k:sr[k][tail] for k in ('MACD','MACD_signal','RSI','Stochastic')})
    except Exception as e:
        item['stage_v2_error']=f'Stage v2 계산 실패 · {type(e).__name__}: {e}'
    from market_calendar import calendar,DELAY
    now=datetime.now(timezone.utc);cal=calendar(now)
    completed=[s for s in cal.sessions_in_range((now-timedelta(days=10)).date().isoformat(),now.date().isoformat()) if cal.session_close(s).to_pydatetime()+DELAY<=now]
    expected=completed[-1].date().isoformat() if completed else None
    rows[-1]['freshness_note']=('자료 갱신 필요 · 최신 완료 거래일 '+expected) if expected and bars[-1].date<expected else '최신 완료 거래일 자료'
    if event_session:rows[-1]['freshness_note']='감지 거래일 기준 분석'
    if record_warning:rows[-1]['freshness_note']+=' · '+record_warning
    from decision_support.ruleset import manifest
    rows[-1]['performance_ruleset']=manifest(Config(enabled=True))['id']
    print(json.dumps({'ok':True,'item':rows[-1]},ensure_ascii=False,allow_nan=False))
except Exception as e:print(json.dumps({'ok':False,'error':str(e)},ensure_ascii=False))
