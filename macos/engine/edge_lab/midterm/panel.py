"""Date x ticker arrays for the testable universe.

All prices are dividend- and split-adjusted (open/high/low scaled by
adjclose/close). `member[i, j]` is True when ticker j was an S&P 500 member on
date i AND its span has trustworthy prices; signals may only fire there.
"""
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from .universe import load_prices

SECTOR_ETFS = ['XLB', 'XLE', 'XLF', 'XLI', 'XLK', 'XLP', 'XLU', 'XLV', 'XLY']
GICS_TO_ETF = {
    'Materials': 'XLB', 'Energy': 'XLE', 'Financials': 'XLF', 'Industrials': 'XLI',
    'Information Technology': 'XLK', 'Consumer Staples': 'XLP', 'Utilities': 'XLU',
    'Health Care': 'XLV', 'Consumer Discretionary': 'XLY', 'Real Estate': 'XLF',
    'Communication Services': 'XLK',
}


@dataclass
class Panel:
    dates: pd.DatetimeIndex
    tickers: list
    close: np.ndarray
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    volume: np.ndarray
    member: np.ndarray
    sector: list
    spy: pd.DataFrame
    etf: dict = field(default_factory=dict)

    @property
    def dollar_volume(self):
        return self.close * self.volume

    def index_of(self, day):
        return int(self.dates.searchsorted(pd.Timestamp(day)))

    def slice(self, start, end):
        """Row range [i0, i1) for a date window (inclusive start, exclusive end)."""
        return self.index_of(start), self.index_of(end)


def _etf(etf_dir, t):
    return load_prices(etf_dir, t)


def build(spans, membership, etf_dir, gics=None, start='2002-01-01'):
    """spans: [(ticker, start, end, source_dir)]; gics: {ticker: GICS sector}."""
    spy = _etf(etf_dir, 'SPY')
    dates = spy.index[spy.index >= start]
    by_t = {}
    for t, s, e, src in spans:
        by_t.setdefault(t, []).append((s, e or '9999-12-31', src))
    tickers = sorted(by_t)
    n, m = len(dates), len(tickers)
    arr = {k: np.full((n, m), np.nan) for k in ('close', 'open', 'high', 'low', 'volume')}
    member = np.zeros((n, m), bool)
    etfs = {t: _etf(etf_dir, t) for t in SECTOR_ETFS if (Path(etf_dir) / f'{t}.csv.gz').exists()}
    etf_ret = pd.DataFrame({t: d['adjclose'] for t, d in etfs.items()}).reindex(dates).pct_change()
    sector = []
    mem_dates = membership.dates
    for j, t in enumerate(tickers):
        src = by_t[t][0][2]
        d = load_prices(src, t).reindex(dates)
        arr['close'][:, j] = d['adjclose'].values
        arr['open'][:, j] = d['aopen'].values
        arr['high'][:, j] = d['ahigh'].values
        arr['low'][:, j] = d['alow'].values
        arr['volume'][:, j] = d['volume'].values
        for s, e, _ in by_t[t]:
            member[(dates >= s) & (dates < e), j] = True
        # membership snapshots can name a ticker on days it is not in the list
        sec = (gics or {}).get(t)
        if sec in GICS_TO_ETF:
            sector.append(GICS_TO_ETF[sec])
        else:
            r = d['adjclose'].pct_change()
            ok = member[:, j] & r.notna().values
            corr = {k: np.corrcoef(r.values[ok], etf_ret[k].values[ok])[0, 1]
                    for k in etf_ret if ok.sum() > 60 and etf_ret[k].values[ok].std() > 0
                    and not np.isnan(etf_ret[k].values[ok]).any()}
            sector.append(max(corr, key=corr.get) if corr else 'XLI')
    member &= ~np.isnan(arr['close'])
    return Panel(dates, tickers, arr['close'], arr['open'], arr['high'], arr['low'], arr['volume'],
                 member, sector, spy.reindex(dates), etfs)


def save(panel, path):
    np.savez_compressed(path, dates=panel.dates.values.astype('datetime64[D]').astype(str),
                        tickers=np.array(panel.tickers), close=panel.close, open=panel.open,
                        high=panel.high, low=panel.low, volume=panel.volume, member=panel.member,
                        sector=np.array(panel.sector))


def load(path, etf_dir):
    z = np.load(path, allow_pickle=False)
    dates = pd.DatetimeIndex(z['dates'])
    spy = _etf(etf_dir, 'SPY').reindex(dates)
    etfs = {t: _etf(etf_dir, t) for t in SECTOR_ETFS if (Path(etf_dir) / f'{t}.csv.gz').exists()}
    return Panel(dates, list(z['tickers']), z['close'], z['open'], z['high'], z['low'], z['volume'],
                 z['member'], list(z['sector']), spy, etfs)
