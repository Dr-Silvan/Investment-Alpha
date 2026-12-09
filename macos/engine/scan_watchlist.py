"""Research scanner used by manual runs and the separate review-alert worker. No orders."""
import argparse,json,re
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import datetime,timezone
from dataclasses import asdict
from fetch_history import fetch
from engine import Bar,calculate
from signals import evaluate
from discount_signals import evaluate as evaluate_discount

def completed_snapshot(cache, session):
    """Reuse only an intact snapshot recorded after this exact session closed.

    Never fill individual null prices, repair invalid bars, or reuse older dates.
    """
    from market_calendar import completed
    saved=json.loads(cache.read_text())
    metadata=saved['metadata']
    received=datetime.fromisoformat(metadata['retrieved_utc'])
    if received.tzinfo is None or received>datetime.now(timezone.utc):
        raise ValueError('Invalid snapshot timestamp')
    if metadata.get('calendar_completed_through')!=session or not completed(session,now=received):
        raise ValueError('Snapshot was not collected after this session closed')
    bars=[Bar(**b) for b in saved['bars']]
    calculate(bars)
    if not bars or bars[-1].date!=session or len(bars)<300:
        raise ValueError('Snapshot incomplete or wrong session')
    return bars,dict(metadata,cached_snapshot_used=True,
                     refresh_failure='Provider returned missing OHLCV for same session',
                     snapshot_rechecked_utc=datetime.now(timezone.utc).isoformat())


def scan_one(symbol,out,refresh,through_session=None):
    folder=out/'history';folder.mkdir(parents=True,exist_ok=True)
    cache=folder/f'{symbol}.json'
    if refresh:
        try:
            saved=None
            if cache.exists():
                try:saved=json.loads(cache.read_text())
                except (OSError,ValueError):pass
            raw,bars,metadata=fetch(symbol, through_session=through_session,saved_snapshot=saved)
        except ValueError as error:
            if not through_session or f'Missing OHLCV on {through_session};' not in str(error):
                raise
            bars,metadata=completed_snapshot(cache,through_session)
            print(symbol,'공급자 누락: 동일 거래일의 장 마감 후 저장본 재검사',flush=True)
        else:
            # raw response retained for subsequent diagnosis; no credentials in request.
            (folder/f'{symbol}_raw.json').write_text(json.dumps(raw,allow_nan=False))
            if cache.exists() and metadata.get('reconciled_sessions'):
                import hashlib
                previous=cache.read_bytes();rev=folder/'revisions'/symbol
                rev.mkdir(parents=True,exist_ok=True);archive=rev/(hashlib.sha256(previous).hexdigest()+'.json')
                if not archive.exists():
                    with archive.open('xb') as f:f.write(previous)
            temp=cache.with_suffix('.json.tmp')
            temp.write_text(json.dumps({'metadata':metadata,'bars':[asdict(b) for b in bars]},allow_nan=False))
            temp.replace(cache)
    else:
        saved=json.loads(cache.read_text());bars=[Bar(**b) for b in saved['bars']];metadata=saved['metadata']
    if len(bars)<300:raise ValueError('Insufficient history (<300 bars); review required')
    states=calculate(bars);signals=evaluate(bars,states);s=states[-1];last=signals[-1]
    discount=evaluate_discount(bars)[-1]
    events=[x for x in signals if x['event']=='BUY_CANDIDATE' or x['event']=='SUSPICION_STARTED' or x.get('mechanical_suspicion',False)]
    # Keep current state distinct from a newly occurring event. Continuing
    # suspicion is visible even though a future notification need not repeat it.
    status={'SUSPICION_STARTED':'의심 시작','SUSPICION_CONTINUES':'의심 지속',
            'BUY_CANDIDATE':'매수 후보','REVIEW_NO_RETEST':'당일 재시험 없음 검토', 'REVIEW_WEAK_CLOSE':'회복 강도 검토',
            'REVIEW_EXTENDED':'추격 제한 검토','INACTIVE':'대상 선 비활성',
            'WAIT_ATR':'ATR 준비 대기','OBSERVATION_ENDED':'ATR 이탈로 관찰 종료','DISTANCE_BLOCKED':'ATR 거리 밖', 'NONE':'새 신호 없음'}[last['event']]
    row = dict(ticker=symbol,date=s.date,status=status,event=last['event'],reason=last['reason'],
                close=s.close,low=bars[-1].low,high=bars[-1].high,
                avwap_branch=last.get('branch'),avwap_near_zone_reentry=last.get('near_zone_reentry',False),
                vwap=s.vwap,direction=s.direction,anchor_label=s.anchor_label,
                anchor_date=s.anchor_date,bar_count=len(bars),last_events=events[-5:],
                discount=discount,metadata=metadata,observation_started=last.get("observation_started"),
                bars_since_observation=last.get("bars_since_observation"),atr_distance=last.get("atr_distance"),
                mechanical_suspicion=last.get("mechanical_suspicion",False))
    try:
        from laser_signals import evaluate as evaluate_laser
        row['laser']=evaluate_laser(bars)
    except Exception:
        row['laser']=dict(status='DATA_BLOCKED',session=s.date,reason='Laser 지표 계산 실패')
    try:
        from supplemental import eligible
        from live_evidence import analyze
        row['supplemental']=analyze(bars,metadata)
        from harmonic_signals import evaluate as evaluate_harmonic
        harmonic=next((x.get('harmonics') for x in row['supplemental'].get('indicators',[]) if x.get('name')=='Harmonics'),None)
        row['harmonic_signal']=evaluate_harmonic(harmonic,s.date)
    except Exception:
        row['supplemental_error']='계산 실패 — 기존 신호 유지'
        row['harmonic_signal']=dict(status='DATA_BLOCKED',session=s.date)
    return row


def run(watchlist,out,refresh=False,through_session=None):
    symbols=watchlist['tickers']
    if not symbols or len(symbols)!=len(set(symbols)) or any(not re.fullmatch(r'[A-Z0-9.^=-]{1,20}',s) for s in symbols):
        raise ValueError('Invalid or duplicate tickers')
    out.mkdir(parents=True,exist_ok=True);results={};errors={}
    with ThreadPoolExecutor(max_workers=3) as pool:
        tasks={(pool.submit(scan_one,s,out,refresh,through_session) if through_session else pool.submit(scan_one,s,out,refresh)):s for s in symbols}
        for task in as_completed(tasks):
            symbol=tasks[task]
            try:results[symbol]=task.result()
            except Exception as e:errors[symbol]=f'{type(e).__name__}: {e}'
            print(symbol,results[symbol]['status'] if symbol in results else errors[symbol],flush=True)
    newest=max((x['date'] for x in results.values()),default=None)
    for row in results.values():
        row['behind_peer_latest']=row['date']!=newest
    rules_status=json.loads(Path(__file__).with_name('rule_status.json').read_text())
    report=dict(chart_cache_required=True,status='RESEARCH_RULES_SUSPENDED' if rules_status['status'].startswith('SUSPENDED') else 'RESEARCH_DRAFT_NOT_LIVE',rules_status=rules_status,generated_utc=datetime.now(timezone.utc).isoformat(),
                newest_peer_date=newest,calendar_validated=through_session is not None,provisional_extension_pct=1,
                warnings=[('Regular-session calendar and 20-minute buffer checked' if through_session else 'Current New York date excluded conservatively; not an after-close scheduler'),
                          ('Data requested through calendar-completed session '+through_session if through_session else 'Newest date is compared across peers, NOT certified against an exchange calendar'),
                          'Data source and price adjustments are not certified equal to TradingView',
                          'All thresholds provisional; selected examples reviewed, broad operating validation incomplete'],
                results=[results[s] for s in symbols if s in results],errors=errors)
    try:
        from market_runtime import collect
        report['market']=collect(through_session or newest,out.parent/'supplemental/market',refresh=refresh)
    except Exception:
        report['market']={'summary':'시장 분석 자료 없음 — 기존 신호 유지','session':through_session or newest}
    try:
        from priority_observation import record
        report['priority_observation']=record(report,out,refresh)
    except Exception as error:
        report['priority_observation']={'mode':'shadow_only','error':type(error).__name__+': '+str(error)}
    (out/'latest_scan.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False))
    lines=['# 등록 종목 수동 검사 — 연구용 초안 (규칙 재평가 중)' ,'','검토용 초안의 진단 출력. 자동 작업은 별도 발송 이력에서 확인. 데이터 일치와 임계값 운영 검증 중이며 실거래 주문 없음.','',f'성공 {len(results)}/{len(symbols)}, 오류 {len(errors)}. 공통 비교 최신 날짜: {newest}.', '', '| 종목 | 거래일 | 상태 | 종가 | 당시 VWAP | 방향/라벨 |','|---|---|---|---:|---:|---|']
    for row in report['results']:
        v='없음' if row['vwap'] is None else f"{row['vwap']:.5f}"
        state=row['status']+(' / 날짜 지연 확인' if row['behind_peer_latest'] else '')
        lines.append(f"| {row['ticker']} | {row['date']} | {state} | {row['close']:.4f} | {v} | {row['direction']:+d} {row['anchor_label']} |")
    if errors:lines+=['','## 수집 실패']+[f'- {s}: {err}' for s,err in errors.items()]
    (out/'latest_scan.md').write_text('\n'.join(lines)+'\n')
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--watchlist',type=Path,default=Path('watchlist.json'))
    p.add_argument('--output',type=Path,default=Path('data/watchlist'));p.add_argument('--refresh',action='store_true')
    a=p.parse_args();run(json.loads(a.watchlist.read_text()),a.output,a.refresh)


def verify_chart_cache(row,out):
    """The same validated closing bar must exist before any signal is delivered."""
    import math
    saved=json.loads((Path(out)/'history'/(row['ticker']+'.json')).read_text())
    bars=[Bar(**b) for b in saved['bars']];calculate(bars)
    if not bars or saved['metadata'].get('calendar_completed_through')!=row['date'] or bars[-1].date!=row['date']:
        raise ValueError('차트 최신 거래일과 신호 계산일 불일치')
    for k in ('close','low','high'):
        if not math.isclose(getattr(bars[-1],k),row[k],rel_tol=1e-10,abs_tol=1e-6):
            raise ValueError('차트 종가/고가/저가와 신호 계산 자료 불일치')
    return True
