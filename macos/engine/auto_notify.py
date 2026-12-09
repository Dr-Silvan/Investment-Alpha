"""launchd worker: closed-session scan and review-only Telegram notifications."""
from contextlib import closing
from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path
from market_calendar import due_session, next_due
from notify_signals import ROOT, load_watchlist, credentials, messages, deliver, DeliveryPaused
from scan_watchlist import run
from setup_telegram import api
import control_store

DATA = ROOT / 'data/notifications'
CONFIG = ROOT / 'auto_config.json'


def work():
    config = json.loads(CONFIG.read_text())
    if not config.get('enabled'):
        return
    control = config.get('control_store_enabled', False)
    delivery_enabled = control_store.notifications_enabled() if control else True
    now = datetime.now(timezone.utc)
    session = due_session(now, datetime.fromisoformat(config['activated_utc']))
    if session is None:
        print(now.isoformat(), '대기 / 다음 확인:', next_due(now).isoformat(), flush=True)
        return
    discount_config = json.loads((ROOT/'discount_config.json').read_text())
    discount_enabled = discount_config.get('delivery_enabled', False)
    rule_revision = 'AVWAP+'+discount_config['version'] if discount_enabled else 'AVWAP'
    laser_path=ROOT/'laser_config.json'
    laser_config=json.loads(laser_path.read_text()) if laser_path.exists() else {'enabled':False}
    laser_enabled=laser_config.get('enabled') and session>laser_config['effective_after_session']
    if laser_enabled:rule_revision+='+'+laser_config['version']
    state_path = DATA / 'auto_state.json'
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    # A tightening applies to future sessions; do not re-alert a completed legacy session.
    revision_complete = state.get('completed_rules', 'AVWAP') == rule_revision
    if discount_enabled and session <= discount_config.get('effective_after_session', ''):
        revision_complete = revision_complete or state.get('completed_rules') == 'AVWAP+'+discount_config.get('previous_version', '')
    if (session <= discount_config.get('effective_after_session', '')
        and state.get('completed_rules') == discount_config.get('previous_completed_rules')
        and discount_config.get('previous_completed_rules')):
        revision_complete = True  # Preserve already-completed legacy delivery, including Laser.
    if state.get('completed_session') == session and revision_complete and (not delivery_enabled or state.get('notifications_sent', True)):
        return
    watchlist = {'tickers':control_store.active_tickers()} if control else load_watchlist(ROOT / '종목목록.txt')
    if not watchlist['tickers']:
        print('감시 종목 없음 · 다음 예약까지 대기',flush=True)
        return
    report = run(watchlist, ROOT / 'data/watchlist', refresh=True, through_session=session)
    failed = dict(report['errors'])
    valid = []
    for row in report['results']:
        ticker = row.get('ticker', '')
        if row['date'] != session:
            failed[ticker] = '거래일 불일치'
        elif ticker not in failed:
            try:
                if report.get('chart_cache_required'):
                    from scan_watchlist import verify_chart_cache
                    verify_chart_cache(row,ROOT/'data/watchlist')
                valid.append(dict(row, behind_peer_latest=False))
            except Exception as error:
                failed[ticker]='차트 자료 검증 보류: '+str(error)
    items = messages(dict(report, results=valid), session, calendar_checked=True,
                     discount_enabled=discount_enabled)
    if laser_enabled:
        from laser_signals import messages as laser_messages
        items+=laser_messages(dict(report,results=valid),session,laser_config)
    from harmonic_signals import messages as harmonic_messages, EFFECTIVE_AFTER_SESSION
    items+=harmonic_messages(dict(report,results=valid),session)
    harmonic_hold={r['ticker']: 'Harmonics 판정 보류' for r in valid if session>EFFECTIVE_AFTER_SESSION and r.get('harmonic_signal',{}).get('status','DATA_BLOCKED')=='DATA_BLOCKED'}
    failed.update(harmonic_hold)
    try:
        from evidence_store import enrich
        items=enrich(dict(report,results=valid),items,ROOT,persist=True)
    except Exception:
        pass  # Supplemental failure must never block primary delivery.
    laser_hold={r['ticker']:'Laser 지표 판정 보류' for r in valid
                if laser_enabled and r.get('laser',{}).get('status','DATA_BLOCKED')=='DATA_BLOCKED'}
    if control:
        control_store.record_signals(dict(report,results=valid),items)
        control_store.record_run(session,report,delivery_enabled)
    stage_digest = None
    try:
        # Stage v2 tracking (app list + one digest of new episodes, stage changes and
        # endings). Research only; a failure never blocks or changes primary alerts.
        from edge_lab.tracker import run as track_stages
        _, stage_digest = track_stages(ROOT, [t for t in watchlist['tickers'] if t not in failed], session)
    except Exception as error:
        print('Stage 추적 보류:', str(error), flush=True)
    if not delivery_enabled:
        if not failed and not laser_hold:
            state.update(completed_session=session,completed_rules=rule_revision,notifications_sent=False,completed_utc=datetime.now(timezone.utc).isoformat())
        state.update(last_checked_session=session,last_checked_utc=now.isoformat(),failed_tickers=dict(failed,**laser_hold))
        tmp=state_path.with_suffix('.tmp');tmp.write_text(json.dumps(state,ensure_ascii=False,indent=2));tmp.replace(state_path)
        print('검사 기록 저장 · 알림 발송 꺼짐:',session,flush=True)
        return
    from notification_policy import eligible, deliver_digest
    items=eligible(items)
    candidate_count=len({key.split("|")[0] for key,_ in items})
    c = credentials()
    send = lambda text: api(c['token'], 'sendMessage', chat_id=c['chat_id'], text=text, disable_notification=False)
    # Verify stored status on subsequent runs; uncertain delivery is never silently
    # treated as success. Every session has a brief completion summary, even zero.
    import sqlite3
    deliver_digest(items, DATA / 'delivery.sqlite3', send, allowed=control_store.notifications_enabled if control else None)
    with closing(sqlite3.connect(DATA / 'delivery.sqlite3')) as db:
        for key, _ in items:
            if db.execute('SELECT status FROM deliveries WHERE event_key=?',(key,)).fetchone()[0] != 'sent':
                raise RuntimeError('전송 결과 확인 대기 건이 있습니다. 실행 기록을 확인해 주세요.')
    if failed:
        summary_key = f'partial|{session}|' + ','.join(sorted(failed)) + ('|'+rule_revision if discount_enabled else '')
        summary = (f'⚠️ 미국 {session} 일부 종목 검사 보류\n'
                   f'정상 {len(valid)}/{len(watchlist["tickers"])}종목 · 정상 종목 알림 대상 {candidate_count}종목\n'
                   '보류: ' + ', '.join(sorted(failed)) +
                   '\n보류 종목은 신호 없음으로 판단하지 않습니다. 자동 재조회합니다.')
    else:
        summary_key = f'summary|{session}' + ('|'+rule_revision if discount_enabled else '')
        summary = (f'✅ 미국 {session} 장 마감 검사 완료\n'
                   f'등록 {len(watchlist["tickers"])}종목 · 알림 대상 {candidate_count}종목\n'
                   + ('적용 조건: AVWAP + Discount 50일·200일' if discount_enabled else '적용 조건: AVWAP') + (' + Laser\n' if laser_enabled else '\n') +
                   'Harmonics 새 상승 패턴 확정 포함 · 앱과 텔레그램은 같은 알림 대상 기준을 사용합니다.')
    if laser_hold:summary+='\nLaser 지표 판정 보류: '+', '.join(sorted(laser_hold))+' · 신호 없음이 아니며 자동 재조회합니다.'
    deliver([(summary_key, summary)], DATA / 'delivery.sqlite3', send, allowed=control_store.notifications_enabled if control else None)
    with closing(sqlite3.connect(DATA / 'delivery.sqlite3')) as db:
        if db.execute('SELECT status FROM deliveries WHERE event_key=?', (summary_key,)).fetchone()[0] != 'sent':
            raise RuntimeError('완료 알림 전송 결과 확인이 필요합니다.')
    if stage_digest:
        try:
            deliver([(f'stage|{session}', stage_digest)], DATA / 'delivery.sqlite3', send,
                    allowed=control_store.notifications_enabled if control else None)
        except DeliveryPaused:
            raise
        except Exception as error:
            print('Stage 추적 알림 보류:', str(error), flush=True)
    if not failed and not laser_hold:
        state.update(completed_session=session, completed_rules=rule_revision, notifications_sent=True, completed_utc=datetime.now(timezone.utc).isoformat(), tickers=watchlist['tickers'])
    state.update(last_checked_session=session, last_checked_utc=now.isoformat(), failed_tickers=dict(failed,**laser_hold))
    tmp = state_path.with_suffix('.tmp');tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2));tmp.replace(state_path)
    print('일부 보류:' if failed else '검사 완료:', session, ', '.join(sorted(failed)), flush=True)


def main():
    deployment=ROOT.parent/'DEPLOYMENT.json'
    if deployment.exists():
        live=Path(json.loads(deployment.read_text())['live_engine']).resolve()
        if live!=ROOT.resolve():
            print('이 폴더는 개발 사본입니다. 독립 자동 검사는 설치된 엔진에서 수행합니다:',live,flush=True)
            return
    DATA.mkdir(parents=True, exist_ok=True)
    with (DATA / 'worker.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        try:
            work()
        except DeliveryPaused:
            print('알림 발송 중지 · 자동 검사는 유지됩니다.',flush=True)
            return
        except Exception as error:
            # No exception URLs or credentials are logged by the Telegram layer.
            print(datetime.now(timezone.utc).isoformat(), '실행 실패:', str(error), flush=True)
            status = {'last_failure_utc':datetime.now(timezone.utc).isoformat(),'message':str(error)}
            (DATA/'last_failure.json').write_text(json.dumps(status,ensure_ascii=False,indent=2))
            try:
                if json.loads(CONFIG.read_text()).get('control_store_enabled',False) and not control_store.notifications_enabled():
                    return
                c = credentials()
                day = datetime.now(timezone.utc).date().isoformat()
                deliver([(f'failure|{day}', '⚠️ 주식 알림 자동 실행 오류\n' + str(error) + '\n신호가 없는 날이라는 뜻이 아닙니다. 이 채팅에 실행 상태 점검을 요청해 주세요.')],
                        DATA/'delivery.sqlite3',
                        lambda text: api(c['token'], 'sendMessage', chat_id=c['chat_id'], text=text))
            except Exception:
                print('오류 알림도 전송하지 못했습니다. 로컬 실행 기록을 확인해 주세요.', flush=True)
            raise SystemExit(1)
        finally:
            try:
                from company_intelligence import refresh_calendar_unlocked
                refresh_calendar_unlocked(ROOT)
            except Exception as error:
                print('기업 실적 일정 확인 보류:',type(error).__name__,flush=True)
            try:
                from performance_tracking import run as track_performance
                track_performance(ROOT,refresh=True)
            except Exception as error:
                print("성과 추적 보류:",type(error).__name__,flush=True)
            try:
                if json.loads(CONFIG.read_text()).get('enabled'):
                    from market_retry import run as retry_market
                    retry_market(ROOT)
            except Exception as error:
                print('시장 자료 재확인 보류:',type(error).__name__,flush=True)
            try:
                if json.loads(CONFIG.read_text()).get('enabled'):
                    from valuation_data import run as collect_valuation
                    collect_valuation(ROOT)
            except Exception as error:
                print('가치평가 자료 수집 보류:',type(error).__name__,flush=True)
            try:
                if json.loads(CONFIG.read_text()).get('enabled'):
                    from official_filings import run as check_official_filings
                    check_official_filings(ROOT)
            except Exception as error:
                print('공식 실적 자료 확인 보류:',type(error).__name__,flush=True)
            try:
                if json.loads(CONFIG.read_text()).get('enabled'):
                    from valuation_light import run as collect_price_levels
                    collect_price_levels(ROOT)
            except Exception as error:
                print('가격 수준 자료 수집 보류:',type(error).__name__,flush=True)
            try:
                if ROOT.name=='engine':
                    from cloud_archive import archive_observatory
                    archive_observatory(ROOT)
            except Exception as error:
                print('iCloud 기록 보관 대기:',type(error).__name__,flush=True)


if __name__ == '__main__':
    main()
