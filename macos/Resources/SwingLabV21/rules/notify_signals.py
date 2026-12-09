"""Manual preview/delivery. Requires an explicit completed session; no scheduling."""
import argparse
from contextlib import closing
from datetime import date, datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import subprocess
from zoneinfo import ZoneInfo
from scan_watchlist import run
from setup_telegram import SERVICE, api
from notification_text import format_signal

ROOT = Path(__file__).resolve().parent


def load_watchlist(path):
    symbols = []
    for line in path.read_text().splitlines():
        symbol = line.split('#', 1)[0].strip().upper()
        if not symbol:
            continue
        if not re.fullmatch(r'[A-Z][A-Z0-9.-]{0,19}', symbol):
            raise ValueError('종목 목록에는 한 줄에 미국 주식 티커 하나만 입력해 주세요: ' + symbol)
        if symbol not in symbols:
            symbols.append(symbol)
    if not symbols:
        raise ValueError('종목 목록이 비어 있습니다.')
    return {'tickers': symbols}


def messages(report, session, calendar_checked=False, discount_enabled=False):
    if calendar_checked:
        from market_calendar import completed
        if not completed(session):
            raise ValueError('장 마감 확인 전입니다.')
    elif date.fromisoformat(session) >= datetime.now(ZoneInfo('America/New_York')).date():
        raise ValueError('현재 수동 연결은 뉴욕 기준 오늘 이전의 완료된 거래일만 지원합니다.')
    output = []
    for row in report['results']:
        if row['date'] != session or row.get('behind_peer_latest'):
            continue
        kind = ('BUY_CANDIDATE' if row['event'] == 'BUY_CANDIDATE' else
                'SUSPICION_STARTED' if row['event'] == 'SUSPICION_STARTED'
                or row.get('mechanical_suspicion') else None)
        discount_events = row.get('discount', {}).get('events', []) if discount_enabled else []
        if any(e.get('kind','BUY_CANDIDATE')=='BUY_CANDIDATE' for e in discount_events):
            kind = 'BUY_CANDIDATE'
        elif discount_events and kind is None:
            kind = 'SUSPICION_STARTED'
        if kind is None:
            continue
        text = format_signal(row,session,kind,discount_events)
        # Rule revisions or ticker removal/re-addition do not resend the same event.
        output.append((f"{row['ticker']}|{session}|{kind}", text))
    return output


def credentials():
    r = subprocess.run(['/usr/bin/security', 'find-generic-password',
                        '-s', SERVICE, '-a', 'personal-bot', '-w'], capture_output=True)
    if r.returncode:
        raise RuntimeError('텔레그램 연결 정보가 없습니다. 연결 도구를 먼저 실행해 주세요.')
    return json.loads(r.stdout)


class DeliveryPaused(RuntimeError):
    pass

def deliver(items, db_path, send, allowed=None):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path)) as db:
        db.execute('CREATE TABLE IF NOT EXISTS deliveries (event_key TEXT PRIMARY KEY, status TEXT NOT NULL)')
        columns={r[1] for r in db.execute('PRAGMA table_info(deliveries)')}
        for name in ('reserved_utc','sent_utc','telegram_utc'):
            if name not in columns:
                db.execute(f'ALTER TABLE deliveries ADD COLUMN {name} TEXT')
        db.commit()
        for key, text in items:
            if allowed is not None and not allowed():
                raise DeliveryPaused('제어판에서 알림 발송을 껐습니다.')
            # Commit reservation before network call. Ambiguous outcomes require
            # manual review rather than an automatic duplicate notification.
            try:
                db.execute('INSERT INTO deliveries (event_key,status,reserved_utc) VALUES (?, ?, ?)', (key, 'pending', datetime.now(timezone.utc).isoformat()))
                db.commit()
            except sqlite3.IntegrityError:
                # A failed INSERT still owns a write transaction. Release it
                # before the next allowed() call opens the shared control DB.
                db.rollback()
                print('중복 또는 전송 확인 대기 건 건너뜀:', key)
                continue
            try:
                response=send(text)
            except Exception:
                db.execute('UPDATE deliveries SET status=? WHERE event_key=?', ('uncertain', key))
                db.commit()
                raise RuntimeError('전송 결과 확인이 필요합니다. 중복 방지를 위해 자동 재전송하지 않습니다.') from None
            telegram_utc=None
            if isinstance(response,dict) and isinstance(response.get('date'),int):
                telegram_utc=datetime.fromtimestamp(response['date'],timezone.utc).isoformat()
            db.execute('UPDATE deliveries SET status=?,sent_utc=?,telegram_utc=? WHERE event_key=?',
                       ('sent',datetime.now(timezone.utc).isoformat(),telegram_utc,key))
            db.commit()
            print('전송 완료:', key)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--session', required=True, help='확인할 완료 거래일 YYYY-MM-DD')
    p.add_argument('--send', action='store_true', help='명시한 거래일의 실제 텔레그램 발송')
    a = p.parse_args()
    # Reject unsupported dates before downloading.
    if date.fromisoformat(a.session) >= datetime.now(ZoneInfo('America/New_York')).date():
        raise ValueError('현재는 뉴욕 기준 오늘 이전 날짜만 지원합니다.')
    watchlist = load_watchlist(ROOT / '종목목록.txt')
    report = run(watchlist, ROOT / 'data/watchlist', refresh=True)
    items = messages(report, a.session)
    print(f'검토용 초안 알림 {len(items)}건 / 데이터 오류 {len(report["errors"])}건')
    for key, text in items:
        print('\n' + text)
    if not a.send:
        print('\n미리보기만 완료. 메시지는 보내지 않았습니다.')
        return
    if report['errors'] or any(r['date'] != a.session for r in report['results']):
        raise RuntimeError('누락 또는 거래일 불일치가 있어 발송을 중단했습니다.')
    if items:
        c = credentials()
        deliver(items, ROOT / 'data/notifications/delivery.sqlite3',
                lambda text: api(c['token'], 'sendMessage', chat_id=c['chat_id'],
                                 text=text, disable_notification=False))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print('중단:', str(error))
        raise SystemExit(1)
