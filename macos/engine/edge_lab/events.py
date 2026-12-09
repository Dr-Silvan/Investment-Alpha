"""Load strategy buy candidates from a historical_replay output directory."""
from dataclasses import dataclass
from pathlib import Path
import json
import sqlite3


@dataclass(frozen=True)
class Event:
    ticker: str
    session: str
    strategy: str
    kind: str


def load_events(replay_dir, kinds=('BUY_CANDIDATE',)):
    """Read events from replay.sqlite3. Discount 50 and Discount 200 stay separate."""
    path = Path(replay_dir) / 'replay.sqlite3'
    if not path.exists():
        raise FileNotFoundError(f'{path} not found; run historical_replay.py first')
    marks = ','.join('?' * len(kinds))
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
        rows = db.execute(
            f'SELECT ticker, session, strategy, kind FROM signals WHERE kind IN ({marks}) '
            'ORDER BY ticker, strategy, session', tuple(kinds)).fetchall()
    return [Event(*row) for row in rows]


def load_bars(price_dir, tickers):
    """Bars per ticker as lists of dicts, from the replay's archived price snapshots."""
    out = {}
    for ticker in sorted(set(tickers)):
        saved = json.loads((Path(price_dir) / f'{ticker}.json').read_text())
        out[ticker] = saved['bars']
    return out


def drop_overlapping(events, bars, horizon):
    """Keep an event only when the previous kept event of the same ticker/strategy
    has finished its holding window, so overlapping holds are not counted twice."""
    index = {t: {b['date']: i for i, b in enumerate(rows)} for t, rows in bars.items()}
    kept, last = [], {}
    for event in sorted(events, key=lambda e: (e.ticker, e.strategy, e.session)):
        i = index[event.ticker][event.session]
        key = (event.ticker, event.strategy)
        if key in last and i < last[key] + horizon:
            continue
        last[key] = i
        kept.append(event)
    return kept
