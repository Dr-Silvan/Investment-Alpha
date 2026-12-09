"""Build a larger replay universe: download daily history for a ticker list.

python -m edge_lab.universe --tickers sp500.csv --history DIR --asof YYYY-MM-DD

Accepts a plain list (one ticker per line) or a CSV with a Symbol column.
Resumable: tickers already saved through `asof` are skipped. Writes
<history>/watchlist.json (tickers that downloaded cleanly) and
<history>/download_log.json (every exclusion and why), so the replay
universe and its gaps are on record.
"""
import argparse
import csv
import json
import time
from dataclasses import asdict
from pathlib import Path


def read_tickers(path):
    text = Path(path).read_text().strip().splitlines()
    if text and 'Symbol' in text[0].split(','):
        rows = csv.DictReader(text)
        tickers = [r['Symbol'] for r in rows]
    else:
        tickers = [line.split(',')[0] for line in text if line.strip() and not line.startswith('#')]
    # Yahoo spells share classes with a dash (BRK.B -> BRK-B).
    return sorted({t.strip().upper().replace('.', '-') for t in tickers if t.strip()})


def download(tickers, history, asof, delay=0.5, fetch=None):
    if fetch is None:
        from fetch_history import fetch
    history = Path(history)
    history.mkdir(parents=True, exist_ok=True)
    log_path = history / 'download_log.json'
    log = json.loads(log_path.read_text()) if log_path.exists() else {}
    ok = []
    for n, ticker in enumerate(tickers, 1):
        path = history / f'{ticker}.json'
        if path.exists():
            saved = json.loads(path.read_text())
            if saved['bars'] and saved['bars'][-1]['date'] >= asof:
                ok.append(ticker)
                continue
        try:
            _, bars, metadata = fetch(ticker, through_session=asof)
            path.write_text(json.dumps({'metadata': metadata, 'bars': [asdict(b) for b in bars]}))
            log[ticker] = dict(status='ok', bars=len(bars), first=bars[0].date)
            ok.append(ticker)
        except Exception as error:  # one bad symbol must not stop the batch
            log[ticker] = dict(status='excluded', reason=f'{type(error).__name__}: {error}'[:300])
        print(f'{n}/{len(tickers)} {ticker} {log.get(ticker, {}).get("status", "cached")}', flush=True)
        log_path.write_text(json.dumps(log, indent=1, sort_keys=True))
        time.sleep(delay)
    (history / 'watchlist.json').write_text(json.dumps({'tickers': ok, 'asof': asof}, indent=1))
    return ok, log


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--tickers', required=True, type=Path)
    p.add_argument('--history', required=True, type=Path)
    p.add_argument('--asof', required=True, help='last completed session to include')
    p.add_argument('--delay', type=float, default=0.5, help='seconds between requests')
    a = p.parse_args(argv)
    ok, log = download(read_tickers(a.tickers), a.history, a.asof, a.delay)
    excluded = [t for t, v in log.items() if v['status'] == 'excluded']
    print(f'{len(ok)} ready, {len(excluded)} excluded. Next: historical_replay.py '
          f'--history {a.history} --watchlist {a.history}/watchlist.json')


if __name__ == '__main__':
    main()
