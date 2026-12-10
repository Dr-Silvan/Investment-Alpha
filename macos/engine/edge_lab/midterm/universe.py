"""Testable universe: membership spans that have trustworthy Yahoo prices.

A span is usable when (1) Yahoo bars cover it (prices.coverage) and (2) the
series looks like an S&P 500 company during the span: median dollar volume
>= $5M and fewer than 3 daily moves over 40%, except real crisis moves listed
in KEEP. The second test catches recycled symbols (e.g. EP, WEN, BBT now
belong to other or tiny issuers).
"""
import csv
import json
from pathlib import Path

import pandas as pd

from .prices import coverage

KEEP = {'AIG', 'HIG', 'FITB', 'CBRE', 'GNW'}  # 2008-09 moves verified as real
MIN_DOLLAR_VOLUME = 5e6


def load_prices(prices_dir, ticker):
    d = pd.read_csv(Path(prices_dir) / f'{ticker}.csv.gz', parse_dates=['date'], index_col='date')
    f = d['adjclose'] / d['close']
    d['aopen'], d['ahigh'], d['alow'] = d['open'] * f, d['high'] * f, d['low'] * f
    return d


def check(d, t, start, end):
    rows = [(str(d.index[0].date()),), (str(d.index[-1].date()),)]
    why = coverage(rows, start, end)
    if why == 'ok':
        seg = d[(d.index >= start) & (d.index < (end or '9999'))]
        if len(seg) >= 20 and t not in KEEP:
            dv = (seg['close'] * seg['volume']).median()
            jumps = int((seg['adjclose'].pct_change().abs() > 0.4).sum())
            if dv < MIN_DOLLAR_VOLUME or jumps >= 3:
                why = f'recycled symbol? median $vol {dv / 1e6:.1f}M, {jumps} jumps'
    return why


def build(intervals_csv, prices_dirs, since='2003-01-01'):
    """prices_dirs: list tried in order (Yahoo first, then Tiingo).
    Returns spans [(ticker, start, end, source_dir)] and the excluded log."""
    if isinstance(prices_dirs, (str, Path)):
        prices_dirs = [prices_dirs]
    spans, log = [], []
    for r in csv.DictReader(open(intervals_csv)):
        t, start, end = r['ticker'], max(r['start'], since), r['end'] or None
        if end and end < since:
            continue
        reasons = []
        for src in prices_dirs:
            if not (Path(src) / f'{t}.csv.gz').exists():
                reasons.append(f'{Path(src).name}: no data')
                continue
            why = check(load_prices(src, t), t, start, end)
            if why == 'ok':
                spans.append((t, start, end, str(src)))
                break
            reasons.append(f'{Path(src).name}: {why}')
        else:
            log.append((t, start, end, '; '.join(reasons)))
    return spans, log


def members_with_prices(membership, spans, day):
    have = {}
    for t, s, e, *_ in spans:
        have.setdefault(t, []).append((s, e or '9999'))
    return {t for t in membership.on(day) if any(s <= day < e for s, e in have.get(t, ()))}


def save(spans, log, out):
    out = Path(out)
    with open(out / 'usable_spans.csv', 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ticker', 'start', 'end', 'source'])
        w.writerows([(t, s, e or '', Path(src).name) for t, s, e, src in spans])
    (out / 'excluded_spans.json').write_text(json.dumps(log, indent=0, ensure_ascii=False))
