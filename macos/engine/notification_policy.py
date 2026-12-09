"""Shared recommendation policy for the app and Telegram; retain raw detections."""
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
import sqlite3
from notify_signals import deliver, DeliveryPaused


def is_recommendation(kind):
    return kind != 'LASER_SUSPICION_STARTED'


def eligible(items):
    return [(k,t) for k,t in items if is_recommendation(k.split('|')[-1])]


def digest(items, session):
    stocks=defaultdict(lambda: {'buy':False,'causes':[]})
    for key,text in items:
        ticker,_,kind=key.split('|')
        stock=stocks[ticker];stock['buy'] |= kind in ('BUY_CANDIDATE','LASER_BUY_CANDIDATE','HARMONIC_BUY_CANDIDATE')
        causes=[s[2:].strip().replace('상단 근접 · 1ATR/가격구간 10% 중 좁은 범위','상단 근접') for s in text.splitlines() if s.startswith('▸ ')]
        if kind=='LASER_BUY_CANDIDATE':
            causes=['Laser 네 조건 일치 · 새 회복 신호']
            if '시장 확인 불완전' in text:causes.append('시장 확인 불완전')
        for cause in causes or ['조건 충족 · 앱에서 근거 확인']:
            if cause not in stock['causes']:stock['causes'].append(cause)
    lines=[f'📬 미국 {session} · 장 마감 신호',f'매수 후보 {sum(s["buy"] for s in stocks.values())}종목 · 의심 {sum(not s["buy"] for s in stocks.values())}종목']
    for buy,label in ((True,'🟢 매수 후보'),(False,'🟡 의심 · 관찰')):
        rows=[(t,s) for t,s in sorted(stocks.items()) if s['buy']==buy]
        if rows:
            lines.extend(['',label])
            lines.extend(t+' — '+' / '.join(s['causes']) for t,s in rows)
    lines.extend(['','상세 근거·차트는 주식 관측소에서 확인하세요.'])
    return '\n'.join(lines)


def deliver_digest(items, path, send, allowed=None):
    """Reserve original keys before sending; ambiguous delivery never auto-retries.

    Worker lock serializes runs. Same original keys remain the source of truth,
    including already-sent legacy individual messages. No retrospective resend.
    """
    items=eligible(items)
    deliver([],path,send,allowed=allowed)  # schema only
    with closing(sqlite3.connect(path)) as db:
        pending=[]
        for key,text in items:
            row=db.execute('SELECT status FROM deliveries WHERE event_key=?',(key,)).fetchone()
            if row and row[0]!='sent':raise RuntimeError('전송 결과 확인 대기 건이 있습니다. 자동 재발송하지 않습니다.')
            if not row:pending.append((key,text))
        # Small bounded batches; a ticker and all of its strategies stay together.
        groups=defaultdict(list)
        for item in pending:groups[item[0].split('|')[1]].append(item)
        batches=[]
        for session,records in groups.items():
            part=[]
            for ticker in sorted({k.split('|')[0] for k,_ in records}):
                stock=[item for item in records if item[0].split('|')[0]==ticker]
                if part and len(digest(part+stock,session).encode('utf-16-le'))//2>3500:
                    batches.append((session,part));part=[]
                part+=stock
            if part:batches.append((session,part))
        for session,part in batches:
            if allowed is not None and not allowed():raise DeliveryPaused('제어판에서 알림 발송을 껐습니다.')
            now=datetime.now(timezone.utc).isoformat()
            db.executemany('INSERT INTO deliveries(event_key,status,reserved_utc) VALUES (?, ?, ?)',[(k,'pending',now) for k,_ in part]);db.commit()
            try:response=send(digest(part,session))
            except Exception:
                db.executemany('UPDATE deliveries SET status=? WHERE event_key=?',[('uncertain',k) for k,_ in part]);db.commit()
                raise RuntimeError('묶음 알림 전송 결과 확인이 필요합니다. 자동 재발송하지 않습니다.') from None
            telegram=None
            if isinstance(response,dict) and isinstance(response.get('date'),int):telegram=datetime.fromtimestamp(response['date'],timezone.utc).isoformat()
            db.executemany('UPDATE deliveries SET status=?,sent_utc=?,telegram_utc=? WHERE event_key=?',[('sent',datetime.now(timezone.utc).isoformat(),telegram,k) for k,_ in part]);db.commit()
