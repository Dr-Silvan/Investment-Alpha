"""Daily medium-term signals for the app and Telegram (roadmap P8).

Runs after the US close inside auto_notify: reads new Form 4 purchases,
evaluates the candidates that passed the research gates (LIVE below), keeps
a forward record and returns one Telegram digest (or None).

State: <root>/data/midterm_live.json
  positions: open signal slots with entry date and planned exit date
  history:   every signal and exit, never edited (forward record)
Nothing here places orders; it reports research signals with their grade.
"""
import json
from datetime import date, datetime, timezone
from pathlib import Path

LIVE = {}  # filled after P7: {'S3': dict(grade='B', hold=63, slots=5)}


def load(path):
    if path.exists():
        return json.loads(path.read_text())
    return dict(version='midterm-live-1', positions=[], history=[], seen_accessions=[])


def plan_exit(session, hold, calendar):
    """Session `hold` trading days after the entry session (next open)."""
    days = [d for d in calendar if d > session]
    return days[min(hold, len(days) - 1)] if days else None


def message(session, new, exits, positions, slots):
    if not new and not exits:
        return None
    lines = [f'🧭 중기 신호 · 미국 {session}',
             f'보유 {len(positions)}/{slots}슬롯 · 새 신호 {len(new)} · 청산 예정 {len(exits)}', '']
    for s in new:
        lines.append(f"🆕 {s['ticker']} {s['candidate']}({s['grade']}) · {s['why']} · "
                     f"다음 날 시가 진입 · {s['exit']} 시가 청산 예정")
    for x in exits:
        lines.append(f"⏹ {x['ticker']} {x['candidate']} · {x['reason']} · 다음 날 시가 매도")
    lines.append('\n연구 등급 신호 · 전진 기록 중 · 주문이 아닙니다.')
    return '\n'.join(lines)


def run(root, session, signals_today, calendar, slots=5):
    """signals_today: [{'ticker', 'candidate', 'grade', 'why', 'score', 'hold'}] already
    computed by the research functions for `session`. Returns (state, digest)."""
    root = Path(root)
    path = root / 'data' / 'midterm_live.json'
    state = load(path)
    if state.get('session') == session:
        return state, state.get('digest')
    exits = []
    for p in list(state['positions']):
        if p['exit'] <= session:
            exits.append(dict(p, reason='보유 기간 끝'))
            state['positions'].remove(p)
            state['history'].append(dict(kind='exit', session=session, **p))
    held = {p['ticker'] for p in state['positions']}
    free = slots - len(state['positions'])
    new = []
    for s in sorted(signals_today, key=lambda x: -x['score']):
        if s['ticker'] in held:
            continue
        s = dict(s, exit=plan_exit(session, s['hold'], calendar), signal=session)
        state['history'].append(dict(kind='signal', session=session, taken=free > 0, **s))
        if free > 0:
            state['positions'].append(s)
            held.add(s['ticker'])
            new.append(s)
            free -= 1
    digest = message(session, new, exits, state['positions'], slots)
    state.update(session=session, updated_utc=datetime.now(timezone.utc).isoformat(), digest=digest)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1))
    tmp.replace(path)
    return state, digest
