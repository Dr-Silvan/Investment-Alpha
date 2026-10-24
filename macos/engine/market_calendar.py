"""Regular US cash-equity sessions. Calendar errors always stop delivery."""
from datetime import datetime, timedelta, timezone
import exchange_calendars as xcals
import pandas as pd

DELAY = timedelta(minutes=20)


def calendar(now=None):
    now = now or datetime.now(timezone.utc)
    return xcals.get_calendar('XNYS', start=f'{now.year-1}-01-01', end=f'{now.year+1}-12-31')


def completed(session, now=None):
    now = now or datetime.now(timezone.utc)
    c = calendar(now)
    if not c.is_session(session):
        return False
    return now >= c.session_close(session).to_pydatetime() + DELAY


def due_session(now, activated):
    c = calendar(now)
    dates = c.sessions_in_range((now-timedelta(days=10)).date().isoformat(), now.date().isoformat())
    candidates = [s for s in dates if c.session_close(s).to_pydatetime() + DELAY <= now]
    if not candidates:
        return None
    s = candidates[-1]
    close = c.session_close(s).to_pydatetime()
    # Never backfill pre-activation signals, or send stale candidates once the
    # next trading session has opened. Catch up after sleep within this window.
    if close < activated or now-close > timedelta(hours=24):
        return None
    next_open = c.session_open(c.next_session(s)).to_pydatetime()
    if now >= next_open:
        return None
    return s.date().isoformat()


def next_due(now):
    c = calendar(now)
    for s in c.sessions_in_range(now.date().isoformat(), (now+timedelta(days=10)).date().isoformat()):
        due = c.session_close(s).to_pydatetime()+DELAY
        if due > now:
            return due
    raise RuntimeError('다음 거래일을 찾을 수 없습니다.')
