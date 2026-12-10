"""Fill delisted S&P 500 members from Tiingo (free key, ~50 requests/hour).

The key is read from $TIINGO_KEY or ~/.tiingo_key and never written to the
repository. Output matches prices.py: DIR/<TICKER>.csv.gz with raw OHLC and
adjclose. Tiingo reuses symbols for today's issuers too, so every series goes
through the same span and dollar-volume checks as Yahoo data (universe.py).
"""
import argparse
import csv
import gzip
import io
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = 'https://api.tiingo.com/tiingo/daily/{t}/prices?startDate={s}&endDate={e}&format=csv'


def key():
    k = os.environ.get('TIINGO_KEY')
    if not k:
        p = Path.home() / '.tiingo_key'
        k = p.read_text().strip() if p.exists() else ''
    if not k:
        raise SystemExit('set TIINGO_KEY or ~/.tiingo_key')
    return k


def fetch(ticker, start, end, token):
    url = BASE.format(t=ticker.replace('-', '.').lower().replace('.', '-'), s=start, e=end)
    req = urllib.request.Request(url, headers={'Authorization': f'Token {token}'})
    with urllib.request.urlopen(req, timeout=60) as r:
        text = r.read().decode()
    if text.lstrip().startswith(('{', '[', 'Error')):
        return None, text[:200]
    rows = list(csv.DictReader(io.StringIO(text)))
    return rows, ''


def save(path, rows):
    with gzip.open(path, 'wt', newline='') as f:
        w = csv.writer(f)
        w.writerow(['date', 'open', 'high', 'low', 'close', 'adjclose', 'volume'])
        for r in rows:
            close, adj = float(r['close']), float(r['adjClose'])
            if close <= 0:
                continue
            w.writerow([r['date'][:10], r['open'], r['high'], r['low'], r['close'], f'{adj:.6g}',
                        int(float(r['volume'] or 0))])


def run(spans, out, per_hour=48):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    log_path = out / 'tiingo_log.json'
    log = json.loads(log_path.read_text()) if log_path.exists() else {}
    token = key()
    gap = 3600 / per_hour
    for t, s, e in spans:
        if t in log:
            continue
        start = f'{int(s[:4]) - 1}-01-01'
        while True:
            t0 = time.time()
            try:
                rows, err = fetch(t, start, e or '2026-12-31', token)
                break
            except urllib.error.HTTPError as x:
                if x.code == 429:
                    print('rate limited, sleeping 10 min', flush=True)
                    time.sleep(600)
                    continue
                rows, err = None, f'HTTP {x.code}'
                break
            except OSError as x:
                rows, err = None, str(x)[:100]
                time.sleep(30)
                break
        if rows:
            save(out / f'{t}.csv.gz', rows)
            log[t] = f'ok {len(rows)} {rows[0]["date"][:10]}..{rows[-1]["date"][:10]}'
        else:
            log[t] = f'missing {err}'
        log_path.write_text(json.dumps(log, indent=0))
        print(t, log[t], flush=True)
        time.sleep(max(0, gap - (time.time() - t0)))
    return log


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--excluded', required=True, help='excluded_spans.json from universe.save')
    p.add_argument('--out', required=True)
    p.add_argument('--per-hour', type=int, default=48)
    a = p.parse_args(argv)
    spans = [(t, s, e) for t, s, e, why in json.load(open(a.excluded))]
    spans.sort(key=lambda x: (x[1] > '2015', x[1]))  # development period first
    seen, todo = set(), []
    for t, s, e in spans:
        if t not in seen:
            seen.add(t)
            todo.append((t, s, e))
    run(todo, a.out, a.per_hour)


if __name__ == '__main__':
    main()
