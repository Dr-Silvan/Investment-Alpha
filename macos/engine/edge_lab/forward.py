"""Forward record of live signals (the clean check: data no rule was fitted on).

Each daily tracker run (edge_lab.tracker) adds the watchlist's episodes that passed Stage 3 (a
reaction bar with a plan) and fills in what happened: bought or not, then the exit and return.
The operating rule each episode used (edge_lab.operating) is kept, so the app can score rules apart.
Closed rows are frozen. File: <engine>/data/forward_log.json.
"""
import json
from pathlib import Path

from .operating import STRATEGIES

FIELDS = ('stage', 'outcome', 'stop', 't1', 'max_entry', 'entry', 'entry_session', 'ret', 'exit_reason',
          'exit_session', 'grade')
DONE = ('entered', 'missed')


def update(root, items, session, path=None):
    path = Path(path or Path(root) / 'data/forward_log.json')
    try:
        log = json.loads(path.read_text())
    except (OSError, ValueError):
        log = dict(version='forward-1', started=session, rows={})
    rows = log.setdefault('rows', {})
    for it in items:
        if it['strategy'] not in STRATEGIES or (it.get('stage') or 0) < 3 and it['outcome'] not in DONE:
            continue
        key = f"{it['ticker']}|{it['strategy']}|{it['signal_session']}"
        row = rows.get(key)
        if row is None:
            if it['signal_session'] < log['started']:
                continue  # began before logging started: not a forward record
            row = rows[key] = dict(ticker=it['ticker'], strategy=it['strategy'], signal_session=it['signal_session'],
                                   first_seen=session, config=it.get('config'))
        if row.get('outcome') in DONE:
            continue
        row.update({k: it.get(k) for k in FIELDS})
        row['updated'] = session
    log['session'] = session
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(log, ensure_ascii=False, indent=1, allow_nan=False))
    tmp.replace(path)
    return log
