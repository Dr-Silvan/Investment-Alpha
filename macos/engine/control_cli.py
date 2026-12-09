"""Local JSON bridge for the native control panel; never starts the scheduler."""
import argparse,contextlib,io,json,subprocess,os
from pathlib import Path
from datetime import datetime,timedelta,timezone
import control_store as store
from notification_policy import is_recommendation
from market_calendar import calendar,DELAY,next_due
from scan_watchlist import scan_one

ROOT=Path(__file__).resolve().parent
LABEL='local.investing.signal-alerts'

def load(path,default):
    try:return json.loads(path.read_text())
    except (FileNotFoundError,json.JSONDecodeError):return default

def snapshot():
    store.sync_watchlist()
    report=load(ROOT/'data/watchlist/latest_scan.json',{})
    laser_config=load(ROOT/'laser_config.json',{})
    status={}
    for row in report.get('results',[]):
        buys=[];near=[]
        for event in row.get('discount',{}).get('events',[]):
            (buys if event.get('kind')=='BUY_CANDIDATE' else near).append(str(event['period'])+'일')
        if row.get('event')=='BUY_CANDIDATE':buys.append('AVWAP')
        if laser_config.get('enabled') and row.get('date','')>laser_config.get('effective_after_session','9999') and row.get('laser',{}).get('status')=='BUY_CANDIDATE':buys.append('Laser 종목 조건')
        from harmonic_signals import EFFECTIVE_AFTER_SESSION
        if row.get('date','')>EFFECTIVE_AFTER_SESSION and row.get('harmonic_signal',{}).get('status')=='BUY_CANDIDATE':buys.append('Harmonics 새 상승 패턴')
        if row.get('event')=='SUSPICION_STARTED' or row.get('mechanical_suspicion'):near.append('AVWAP')
        if buys:label='매수 후보 · '+', '.join(buys)
        elif near:label='의심 · '+', '.join(near)
        elif any(x.get('status')=='SUSPICION_CONTINUES' for x in row.get('discount',{}).get('layers',[])):label='Discount 근접 관찰 중'
        elif row.get('event')=='SUSPICION_CONTINUES':label='AVWAP 관찰 중'
        else:label='새 신호 없음'
        status[row['ticker']]=label
    errors=report.get('errors',{})
    with store.connection() as db:
        stocks=[]
        for r in db.execute('SELECT * FROM stocks ORDER BY active DESC,added_utc,symbol'):
            stocks.append(dict(symbol=r['symbol'],active=bool(r['active']),addedAt=r['added_utc'],removedAt=r['removed_utc'] or '',
                               status='자료 확인 필요' if r['symbol'] in errors else status.get(r['symbol'],'새 종목 · 다음 거래일부터 검사'),
                               error=errors.get(r['symbol'],'')))
        try:events=[dict(r) for r in db.execute('''SELECT s.*,d.status AS delivery_status FROM signal_records s LEFT JOIN deliveries d ON s.event_key=d.event_key ORDER BY s.session DESC,s.event_key LIMIT 1500''')]
        except Exception:events=[dict(r) for r in db.execute('SELECT *,NULL AS delivery_status FROM signal_records ORDER BY session DESC,event_key LIMIT 1500')]
        history=[dict(r) for r in db.execute('SELECT * FROM stock_history ORDER BY id DESC LIMIT 500')]
    state=load(ROOT/'data/notifications/auto_state.json',{})
    result=subprocess.run(['/bin/launchctl','print',f'gui/{os.getuid()}/{LABEL}'],capture_output=True)
    config=load(ROOT/'auto_config.json',{})
    if result.returncode:registered=False
    else:registered=True
    try:due=next_due(datetime.now(timezone.utc)).isoformat()
    except Exception:due=''
    event_list=[]
    for e in events:
        if not is_recommendation(e['kind']):continue
        event_list.append(dict(id=e['event_key'],ticker=e['ticker'],session=e['session'],kind=e['kind'],body=e['body'],origin=e['origin'],observedAt=e['observed_utc'] or '',delivery=e.get('delivery_status') or 'not_sent'))
    evidence={}
    try:
        from evidence_store import read_all
        evidence=read_all(ROOT)
        for event in event_list:
            payload=evidence.get(event['id'])
            if payload and payload.get('schema_version')!='evidence-v2':
                details=['판단 거래일: '+payload.get('session',''), '규칙: '+payload.get('version','')]
                for item in payload.get('indicators',[]):
                    values=' · '.join(f'{k}={v:.4f}' for k,v in item.get('values',{}).items() if isinstance(v,(int,float)))
                    details.append(item['name']+': '+item['reason']+ ('\n'+values if values else ''))
                    for divergence in item.get('divergences',[]):
                        details.append('극점 '+divergence['first']+' → '+divergence['second']+' / 확인 '+divergence['confirmed'])
                market=payload.get('market',{})
                if market.get('retrieved_utc'):details.append('시장 수신: '+market['retrieved_utc'])
                for name,component in market.get('components',{}).items():
                    details.append(name+': '+component.get('source',component.get('reason','자료 없음'))+' / '+component.get('date','기준일 없음'))
                event['supplementalDetails']='\n\n'.join(details)
                context=payload.get('context',{})
                event['supplementalContext']=' · '.join(f'{k} {v:.2f}' for k,v in context.items() if isinstance(v,(int,float)))
    except Exception:
        pass
    manual=load(ROOT/'data/supplemental/v2_display.json',{})
    try:
        from display_evidence import project
        event_list=project(event_list,evidence,manual)
    except Exception as error:
        for event in event_list:
            event['supplementalSummary']='보조 화면 연결 실패 · '+type(error).__name__
    if not manual:
        from evidence_store import display_reanalysis
        display_reanalysis(event_list,load(ROOT/'data/supplemental/manual_display.json',{}))
    latest_market=None
    from harmonic_display import project as project_harmonics
    project_harmonics(event_list,load(ROOT/'data/supplemental/harmonics_display.json',{}))
    from harmonic_display import readable
    readable(event_list,evidence,load(ROOT/'data/supplemental/manual_display.json',{}),load(ROOT/'data/supplemental/harmonics_display.json',{}))
    from refinement_display import project as refine_display
    refine_display(event_list,load(ROOT/'data/supplemental/refinement_display.json',{}))
    candidate=load(ROOT/'data/supplemental/market_v2/latest.json',{})
    if candidate:
        try:
            from market_model import presentation
            latest_market=presentation(candidate)
            from market_outlook import observed_history
            latest_market['history']=observed_history(candidate,ROOT/'data/supplemental/market')
        except (ValueError,KeyError,TypeError):
            latest_market=None
    return dict(ok=True,notificationsEnabled=store.notifications_enabled(),engineRegistered=registered,engineEnabled=config.get('enabled',False),
                nextDue=due,lastSession=state.get('last_checked_session',''),lastCompleted=state.get('completed_session',''),
                lastCompletedAt=state.get('completed_utc',''),failedTickers=list(state.get('failed_tickers',{})),
                stocks=stocks,events=event_list,history=history,generatedAt=store.utc(),
                companyIntelligence=__import__('company_intelligence').overview(ROOT),performance=__import__('watchlist_actions').performance_view(ROOT),valuations=__import__('valuation_light').view(ROOT),marketSummary=None,latestMarket=latest_market,briefing=None)

def validate(symbol):
    symbol=symbol.strip().upper();store._symbols(symbol)
    now=datetime.now(timezone.utc);c=calendar(now)
    days=c.sessions_in_range((now-timedelta(days=10)).date().isoformat(),now.date().isoformat())
    sessions=[d for d in days if c.session_close(d).to_pydatetime()+DELAY<=now]
    if not sessions:raise ValueError('완료된 거래일을 찾지 못했습니다.')
    session=sessions[-1].date().isoformat()
    with contextlib.redirect_stdout(io.StringIO()):
        row=scan_one(symbol,ROOT/'data/watchlist',True,through_session=session)
    if row['date']!=session:raise ValueError('최신 완료 거래일의 자료가 없습니다. 종목은 추가하지 않았습니다.')
    return row

def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=['screening-analyze','company-preview','company-import','screening-preview','screening-apply','company-calendar','company-note','company-export','bulk-add','bulk-remove','manual-scan','performance-register','snapshot','add','remove','notifications','briefing','briefing-key-check','briefing-refresh']);p.add_argument('value',nargs='?');a=p.parse_args()
    if a.action=='snapshot':return snapshot()
    if a.action.startswith(('company-','screening-')):
        from company_intelligence import command
        with contextlib.redirect_stdout(io.StringIO()):return command(a.action,a.value,ROOT)
    if a.action in ('bulk-add','bulk-remove','manual-scan','performance-register'):
        from watchlist_actions import execute
        with contextlib.redirect_stdout(io.StringIO()):
            return execute(a.action,a.value,ROOT)
    if a.action.startswith('briefing'):
        return dict(ok=False,error='시장 편지 기능은 종료되었습니다. 기존 기록은 보관됩니다.')
    if a.action=='notifications':
        if a.value not in ('on','off'):raise ValueError('알림 설정을 확인해 주세요.')
        store.set_notifications(a.value=='on');return dict(ok=True)
    if a.action=='remove':store.set_stock(a.value,False);return dict(ok=True)
    if a.action=='add':
        row=validate(a.value);store.set_stock(row['ticker'],True,validated=True)
        return dict(ok=True,message=f"{row['ticker']} · {row['bar_count']:,}개 일봉과 두 지표 계산 확인 완료. 다음 거래일부터 감시합니다.")

if __name__=='__main__':
    try:result=main()
    except Exception as e:result=dict(ok=False,error=str(e))
    print(json.dumps(result,ensure_ascii=False))
