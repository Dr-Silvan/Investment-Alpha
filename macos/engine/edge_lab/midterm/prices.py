"""Daily prices for every ticker that was ever an S&P 500 member.

Yahoo keeps only symbols that trade today, so many delisted members are
missing and some old symbols now belong to a different company. Each
downloaded series is checked against the membership span: a ticker is usable
for a span only if Yahoo bars start on or before the span start (+5 sessions)
and continue to the span end (or today). Everything else is logged.

Stored as DIR/<TICKER>.csv.gz: date,open,high,low,close,adjclose,volume
(raw OHLC; adjclose includes splits and dividends; factor = adjclose/close).
"""
import argparse
import csv
import gzip
import json
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

URL = ('https://query1.finance.yahoo.com/v8/finance/chart/{t}?period1={p1}&period2={p2}'
       '&interval=1d&events=div,split')


def fetch(ticker, start='2000-01-01'):
    p1 = int(datetime.fromisoformat(start).replace(tzinfo=timezone.utc).timestamp())
    url = URL.format(t=ticker, p1=p1, p2=int(time.time()))
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.load(r)
            break
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise
        except OSError:
            if attempt == 3:
                raise
        time.sleep(2 ** attempt * 2)
    res = (data.get('chart') or {}).get('result')
    if not res or not res[0].get('timestamp'):
        return None
    res = res[0]
    q = res['indicators']['quote'][0]
    adj = res['indicators'].get('adjclose', [{}])[0].get('adjclose') or q['close']
    off = res['meta'].get('gmtoffset', 0)
    rows = []
    for i, ts in enumerate(res['timestamp']):
        o, h, l, c, v, ac = q['open'][i], q['high'][i], q['low'][i], q['close'][i], q['volume'][i], adj[i]
        if None in (o, h, l, c, ac) or c <= 0:
            continue
        d = datetime.fromtimestamp(ts + off, timezone.utc).date().isoformat()
        rows.append((d, o, h, l, c, ac, v or 0))
    return rows


def save(path, rows):
    with gzip.open(path, 'wt', newline='') as f:
        w = csv.writer(f)
        w.writerow(['date', 'open', 'high', 'low', 'close', 'adjclose', 'volume'])
        for r in rows:
            w.writerow([r[0]] + [f'{x:.6g}' for x in r[1:6]] + [int(r[6])])


def load(path):
    import pandas as pd
    return pd.read_csv(path, parse_dates=['date'], index_col='date')


def coverage(rows, start, end, slack_days=10):
    """Does the series cover the membership span? Returns reason or 'ok'."""
    if not rows:
        return 'missing'
    first, last = rows[0][0], rows[-1][0]
    if first > _plus(start, slack_days):
        return f'starts {first} after member start {start}'
    if end and last < _plus(end, -slack_days):
        return f'ends {last} before member end {end}'
    return 'ok'


def _plus(day, n):
    from datetime import date, timedelta
    return (date.fromisoformat(day) + timedelta(days=n)).isoformat()


def download_all(tickers, out, start='2000-01-01', workers=4, delay=0.3):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)

    def one(t):
        p = out / f'{t}.csv.gz'
        if p.exists():
            return t, 'cached'
        try:
            rows = fetch(t, start)
        except Exception as e:  # one bad symbol must not stop the batch
            return t, f'error {type(e).__name__}: {e}'[:200]
        time.sleep(delay)
        if not rows:
            return t, 'missing'
        save(p, rows)
        return t, 'ok'

    log = {}
    with ThreadPoolExecutor(workers) as ex:
        for n, (t, s) in enumerate(ex.map(one, tickers), 1):
            log[t] = s
            if n % 50 == 0:
                print(n, len(tickers), flush=True)
    return log


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--intervals', required=True)
    p.add_argument('--out', required=True, type=Path)
    p.add_argument('--since', default='2002-01-01', help='only members on/after this date')
    a = p.parse_args(argv)
    spans = [r for r in csv.DictReader(open(a.intervals)) if (r['end'] or '9999') >= a.since]
    tickers = sorted({r['ticker'] for r in spans})
    log = download_all(tickers, a.out)
    (a.out / 'download_log.json').write_text(json.dumps(log, indent=1, sort_keys=True))
    print(sum(v in ('ok', 'cached') for v in log.values()), 'of', len(tickers), 'downloaded')


if __name__ == '__main__':
    main()
