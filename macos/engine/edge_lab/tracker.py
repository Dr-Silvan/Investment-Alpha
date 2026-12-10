"""Daily Stage tracking of the watchlist (research display; never changes primary alerts).

After each completed session, every watched ticker is run through edge_lab.live.
Live episodes (stage 2-5, 'watching' / 'holding') are written to
data/stage_tracker.json for the app, and the difference from the previous run
(new episodes, stage changes, episodes that ended) becomes one Telegram digest.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

from .live import STATUS, stage_view

STRATEGIES = ('Discount 50', 'Discount 200', 'Discount 50 터치', 'Discount 200 터치', 'Swing AVWAP', 'Harmonics')
STAGE_NAME = {1: '신호', 2: '자리·손익비', 3: '반응 봉', 4: '진입', 5: '관리'}


def _key(item):
    return f"{item['ticker']}|{item['strategy']}|{item['signal_session']}"


def snapshot(root, tickers, session):
    """Live episodes for the watchlist as of `session` (bars after it are ignored)."""
    root = Path(root)
    history = root / 'data/watchlist/history'
    spy = history / 'SPY.json'
    items, errors = [], {}
    for ticker in tickers:
        try:
            bars = [b for b in json.loads((history / f'{ticker}.json').read_text())['bars'] if b['date'] <= session]
            if not bars or bars[-1]['date'] != session:
                errors[ticker] = '거래일 자료 없음'
                continue
            view = stage_view(bars, spy if spy.exists() else None)
            for row in view['items']:
                if row['strategy'] not in STRATEGIES:
                    continue
                live = row['outcome'] in ('watching', 'holding')
                ended_today = row['outcome'] in ('invalidated', 'expired', 'missed', 'entered', 'reaction_fail') and \
                    (row.get('exit_session') == session or row['outcome'] != 'entered')
                items.append(dict(ticker=ticker, strategy=row['strategy'], signal_session=row['session'],
                                  stage=5 if row['outcome'] == 'holding' else row['stage'], outcome=row['outcome'],
                                  live=live, status=row['status_text'], stop=row.get('stop'), t1=row.get('t1'),
                                  trigger=row.get('trigger'), entry=row.get('entry'), ret=row.get('ret'),
                                  unrealized=row.get('unrealized'), score=view.get('score'), grade=view.get('grade'),
                                  ended_today=ended_today, config=row.get('config'), max_entry=row.get('max_entry'),
                                  entry_session=row.get('entry_session'), exit_session=row.get('exit_session'),
                                  exit_reason=row.get('exit_reason')))
        except Exception as e:
            errors[ticker] = f'{type(e).__name__}: {e}'
    return items, errors


def diff(previous, items, session):
    """Changes between the previous tracker state and today's items."""
    before = dict((previous or {}).get('tracked', {}))
    now = {_key(i): i for i in items}
    # A repeated buy candidate restarts the episode for the same ticker and strategy;
    # compare by ticker+strategy so a renewal is not reported as "ended" + "new".
    prior = {f"{v['ticker']}|{v['strategy']}": v for v in before.values()}
    current = {f"{v['ticker']}|{v['strategy']}": v for v in now.values()}
    changes = []
    for pair, item in current.items():
        old = prior.get(pair)
        if item['live'] and old is None:
            changes.append(dict(kind='new', **item))
        elif item['live'] and old['stage'] != item['stage']:
            changes.append(dict(kind='up' if item['stage'] > old['stage'] else 'down', previous=old['stage'], **item))
        elif not item['live'] and old is not None:
            changes.append(dict(kind='ended', previous=old['stage'], **item))
    for pair, old in prior.items():
        if pair not in current:
            changes.append(dict(kind='ended', previous=old['stage'], **dict(old, status='추적 범위를 벗어남', live=False)))
    order = {'up': 0, 'new': 1, 'down': 2, 'ended': 3}
    changes.sort(key=lambda c: (order[c['kind']], -c['stage'], c['ticker']))
    return changes


def _money(x):
    return '—' if x is None else f'${x:,.2f}'


def message(session, changes, tracked):
    if not changes:
        return None
    icon = {'new': '🆕', 'up': '⬆️', 'down': '⬇️', 'ended': '⏹'}
    lines = [f'📈 Stage 추적 · 미국 {session}',
             f"추적 중 {len(tracked)}건 · 새 추적 {sum(c['kind'] == 'new' for c in changes)} · "
             f"단계 변화 {sum(c['kind'] in ('up', 'down') for c in changes)} · 종료 {sum(c['kind'] == 'ended' for c in changes)}", '']
    for c in changes[:40]:
        head = f"{icon[c['kind']]} {c['ticker']} {c['strategy']}"
        if c['kind'] == 'new':
            lines.append(f"{head} · {c['stage']}단계 {STAGE_NAME.get(c['stage'], '')} · 손절 {_money(c['stop'])} · 목표 {_money(c['t1'])}")
        elif c['kind'] in ('up', 'down'):
            lines.append(f"{head} · {c['previous']}→{c['stage']}단계 · {c['status']}")
        else:
            extra = f" · {c['ret'] * 100:+.1f}%" if c.get('ret') is not None else ''
            lines.append(f"{head} · {STATUS.get(c['outcome'], c['status'])}{extra}")
    if len(changes) > 40:
        lines.append(f'… 외 {len(changes) - 40}건은 앱에서 확인')
    lines.append('\nStage v3 연구용 규칙 · 실시간 기록으로 확인 중 · 주문이 아닙니다.')
    return '\n'.join(lines)


def run(root, tickers, session):
    """Update data/stage_tracker.json and return (state, digest text or None)."""
    root = Path(root)
    path = root / 'data/stage_tracker.json'
    previous = json.loads(path.read_text()) if path.exists() else None
    if previous and previous.get('session') == session:
        return previous, previous.get('digest')  # already tracked; delivery dedups by key
    items, errors = snapshot(root, tickers, session)
    try:
        from .forward import update
        update(root, items, session)
    except Exception as e:  # the forward record never blocks the digest
        errors['forward_log'] = f'{type(e).__name__}: {e}'
    changes = diff(previous, items, session)
    tracked = {_key(i): i for i in items if i['live']}
    seen = (previous or {}).get('first_seen', {})
    first_seen = {}
    for item in tracked.values():
        pair = f"{item['ticker']}|{item['strategy']}"
        first_seen[pair] = item['first_seen'] = seen.get(pair, session)
    digest = message(session, changes, tracked)
    state = dict(version='stage-tracker-1', session=session, updated_utc=datetime.now(timezone.utc).isoformat(),
                 tracked=tracked, first_seen=first_seen, changes=changes, errors=errors, digest=digest)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1, allow_nan=False))
    tmp.replace(path)
    return state, digest
