"""Forward record for observation-grade (C) candidates — roadmap P8/P9.

C grade = hidden in the app, forward record only: signals are written down the
day they happen so they can be judged later on prices nobody has seen. No
Telegram message is sent for them.

S3 (insider cluster buying), same rule as the research card: open-market
purchases (code P, not 10b5-1), >= 3 distinct insiders within 30 calendar days
and >= $100k, or >= 2 insiders including the CEO/CFO; one signal per stock per
~3 months (90 calendar days); current S&P 500 members only.

State: <root>/data/midterm_forward.json
  purchases: buffer of recent purchase rows (45 days)
  seen:      processed Form 4 accessions (45 days)
  signals:   every signal ever recorded (never edited)
"""
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import live_insider
from .snapshots import tickers as sp500

VERSION = 'midterm-forward-1'


def load(path):
    if path.exists():
        return json.loads(path.read_text())
    return dict(version=VERSION, purchases=[], seen={}, signals=[])


def s3_clusters(purchases, today, members, last_signal, window=30, cooldown_days=90):
    """New S3 signals from the purchase buffer as of `today` (ISO date)."""
    t = date.fromisoformat(today)
    by = {}
    for r in purchases:
        if r.get('plan') or r['value'] <= 0 or r['ticker'] not in members:
            continue
        try:
            trade = date.fromisoformat(r['trade'][:10])
        except ValueError:
            continue
        if trade < t - timedelta(days=window):
            continue
        by.setdefault(r['ticker'], []).append(r)
    out = []
    for tk, rows in sorted(by.items()):
        people = {r['owner_cik'] for r in rows}
        value = sum(r['value'] for r in rows)
        chief = {r['owner_cik'] for r in rows
                 if any(k in (r.get('title') or '').upper() for k in ('CEO', 'CHIEF EXECUTIVE', 'CFO', 'CHIEF FINANCIAL'))}
        if not ((len(people) >= 3 and value >= 1e5) or (len(people) >= 2 and chief)):
            continue
        prev = last_signal.get(tk)
        if prev and date.fromisoformat(prev) > t - timedelta(days=cooldown_days):
            continue
        out.append(dict(ticker=tk, candidate='S3', grade='C', people=len(people), value=round(value),
                        chief=bool(chief), why=f'내부자 {len(people)}명 ${value / 1e6:.2f}M 매수'))
    return out


def run(root, session, fetch=None, members=None):
    """Update the forward record for `session` (US trading date). Returns new signals."""
    path = Path(root) / 'data' / 'midterm_forward.json'
    state = load(path)
    members = set(members or sp500())
    if fetch is None:
        def fetch(seen):
            filings = live_insider.recent_filings()
            rows = []
            done = []
            for acc, filed, url in filings:
                if acc in seen:
                    continue
                raw = live_insider.get(url)
                done.append((acc, filed))
                if raw:
                    rows += live_insider.parse(raw.decode('utf-8', errors='replace'), acc, filed)
            return rows, done
    rows, done = fetch(state['seen'])
    for acc, filed in done:
        state['seen'][acc] = filed
    state['purchases'] += rows
    cut = (date.fromisoformat(session) - timedelta(days=45)).isoformat()
    state['purchases'] = [r for r in state['purchases'] if (r.get('trade') or r.get('filed', '')) >= cut]
    state['seen'] = {a: f for a, f in state['seen'].items() if f >= cut}
    last = {}
    for s in state['signals']:
        last[s['ticker']] = max(last.get(s['ticker'], ''), s['session'])
    new = s3_clusters(state['purchases'], session, members, last)
    stamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
    for s in new:
        s.update(session=session, entry='다음 거래일 시가', hold_sessions=63, recorded_utc=stamp)
    state['signals'] += new
    state.update(updated_utc=stamp, session=session)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1))
    tmp.replace(path)
    return new
