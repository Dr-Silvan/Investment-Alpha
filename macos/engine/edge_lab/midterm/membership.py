"""Point-in-time S&P 500 membership.

Source: fja05680/sp500 "S&P 500 Historical Components & Changes (Updated).csv"
(Clenow/Norgate-derived list from 1996, updated from Wikipedia), extended to
today with the current Wikipedia constituents table. Each row of the source is
a date and the full ticker list in force from that date.

python -m edge_lab.midterm.membership --pit pit.csv --current sp500.html --out DIR
writes DIR/membership.csv (date,tickers) and DIR/intervals.csv
(ticker,start,end) where end is the first date the ticker is no longer listed.
"""
import argparse
import bisect
import csv
from pathlib import Path


def yahoo(t):
    return t.strip().upper().replace('.', '-')


def read_pit(path):
    rows = []
    with open(path, newline='') as f:
        for r in csv.DictReader(f):
            rows.append((r['date'][:10], frozenset(yahoo(t) for t in r['tickers'].split(',') if t.strip())))
    rows.sort()
    return rows


def extend(rows, current, asof):
    """Append today's list when it differs from the last snapshot."""
    current = frozenset(yahoo(t) for t in current)
    if rows and rows[-1][1] != current and asof > rows[-1][0]:
        rows = rows + [(asof, current)]
    return rows


def intervals(rows, end_date):
    """Membership spans per ticker: [(ticker, start, end_exclusive_or_None)]."""
    open_, out = {}, []
    prev = frozenset()
    for d, members in rows:
        for t in members - prev:
            open_[t] = d
        for t in prev - members:
            out.append((t, open_.pop(t), d))
        prev = members
    out += [(t, s, None) for t, s in open_.items()]
    return sorted(out)


class Membership:
    def __init__(self, rows):
        self.rows = rows
        self.dates = [d for d, _ in rows]

    def on(self, day):
        i = bisect.bisect_right(self.dates, day) - 1
        return self.rows[i][1] if i >= 0 else frozenset()

    @classmethod
    def load(cls, path):
        return cls(read_pit(path))


def current_from_wikipedia(html_path):
    import pandas as pd
    return list(pd.read_html(html_path)[0]['Symbol'])


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--pit', required=True)
    p.add_argument('--current', help='saved Wikipedia List_of_S&P_500_companies html')
    p.add_argument('--asof', default=None)
    p.add_argument('--out', required=True, type=Path)
    a = p.parse_args(argv)
    rows = read_pit(a.pit)
    if a.current:
        rows = extend(rows, current_from_wikipedia(a.current), a.asof or rows[-1][0])
    a.out.mkdir(parents=True, exist_ok=True)
    with open(a.out / 'membership.csv', 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['date', 'tickers'])
        for d, m in rows:
            w.writerow([d, ','.join(sorted(m))])
    with open(a.out / 'intervals.csv', 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ticker', 'start', 'end'])
        for t, s, e in intervals(rows, rows[-1][0]):
            w.writerow([t, s, e or ''])
    sizes = [len(m) for _, m in rows]
    print(f'{len(rows)} snapshots {rows[0][0]}..{rows[-1][0]}, size {min(sizes)}-{max(sizes)}')


if __name__ == '__main__':
    main()
