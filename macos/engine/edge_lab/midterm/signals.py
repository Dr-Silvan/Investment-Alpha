"""Candidate signals, exactly as written in research/midterm/cards/*.md.

Every function returns (events, state): events = dict row -> [(col, score)]
for rows where the signal is new; state carries whatever the exit rule needs.
Only information up to the close of each row is used.
"""
import warnings

import numpy as np

STEP = 21  # one "month" = 21 sessions


def week_ends(panel, i0, i1):
    """Last session of each calendar week in [i0, i1)."""
    d = panel.dates
    wk = d.isocalendar()
    key = (wk['year'].values * 100 + wk['week'].values)
    return [i for i in range(i0, i1) if i + 1 >= len(d) or key[i + 1] != key[i]]


def liquid(panel, i, top=0.9):
    """Members whose 63-day mean dollar volume is in the top 90%."""
    with np.errstate(all='ignore'), warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)
        dv = np.nanmean(panel.close[i - 62:i + 1] * panel.volume[i - 62:i + 1], axis=0)
    mem = panel.member[i] & ~np.isnan(dv)
    cut = np.nanquantile(dv[mem], 1 - top) if mem.any() else np.inf
    return mem & (dv >= cut)


def residual_momentum(panel, i, months=36):
    """Blitz-Huij-Martens residual momentum at row i, using 21-session 'months'.
    Regress each stock's last 36 monthly returns on SPY and its sector ETF;
    score = sum of residuals over months t-12..t-2 / std of those residuals."""
    idx = [i - STEP * k for k in range(months, -1, -1)]
    if idx[0] < 0:
        return np.full(panel.close.shape[1], np.nan)
    px = panel.close[idx]
    r = px[1:] / px[:-1] - 1  # (months, m)
    spy = panel.spy['adjclose'].values[idx]
    rm = spy[1:] / spy[:-1] - 1
    sec_r = {}
    for k, e in panel.etf.items():
        v = e['adjclose'].reindex(panel.dates).values[idx]
        sec_r[k] = v[1:] / v[:-1] - 1
    out = np.full(r.shape[1], np.nan)
    for j in range(r.shape[1]):
        y = r[:, j]
        s = sec_r.get(panel.sector[j])
        X = np.column_stack([np.ones(months), rm] + ([s] if s is not None and not np.isnan(s).any() else []))
        ok = ~np.isnan(y)
        if ok.sum() < 24:
            continue
        beta, *_ = np.linalg.lstsq(X[ok], y[ok], rcond=None)
        e = y - X @ beta
        win = e[-12:-1]  # months t-12 .. t-2
        if np.isnan(win).any():
            continue
        sd = np.nanstd(e[ok], ddof=X.shape[1])
        out[j] = win.sum() / sd if sd > 0 else np.nan
    return out


def fip(panel, i):
    """Frog-in-the-pan over sessions t-252..t-21: sign(PRET) * (%neg - %pos).
    Lower = smoother path."""
    seg = panel.close[i - 252:i - 20]
    d = seg[1:] / seg[:-1] - 1
    pret = seg[-1] / seg[0] - 1
    n = (~np.isnan(d)).sum(axis=0)
    neg = (d < 0).sum(axis=0) / np.maximum(n, 1)
    pos = (d > 0).sum(axis=0) / np.maximum(n, 1)
    out = np.sign(pret) * (neg - pos)
    out[n < 200] = np.nan
    return out


def s1(panel, i0, i1, top=0.10, keep_top=0.30, use_fip=True):
    """S1: residual momentum top 10% and FIP lower half, newly qualifying this week.
    Exit flag at a week end when residual momentum leaves the top 30%."""
    events, still_ok, prev, first = {}, {}, set(), True
    for i in week_ends(panel, max(i0, 36 * STEP + 1), i1):
        ok = liquid(panel, i)
        rm = residual_momentum(panel, i)
        rm[~ok] = np.nan
        if np.isnan(rm).all():
            continue
        hi = np.nanquantile(rm, 1 - top)
        keep = np.nanquantile(rm, 1 - keep_top)
        cond = rm >= hi
        if use_fip:
            f = fip(panel, i)
            f[~ok] = np.nan
            cond &= f <= np.nanmedian(f)
        now = set(np.nonzero(cond)[0])
        new = now - prev
        if new and not first:  # the first week only sets the starting state
            events[i] = [(int(j), float(rm[j])) for j in new]
        first = False
        still_ok[i] = set(np.nonzero(rm >= keep)[0])
        prev = now
    return events, still_ok


def s1_exit(still_ok):
    weeks = sorted(still_ok)

    def fn(i, pos):
        return i in still_ok and pos.j not in still_ok[i]
    return fn


def to_arrays(events):
    ii = [i for i, lst in events.items() for _ in lst]
    jj = [j for lst in events.values() for j, _ in lst]
    return np.array(ii, int), np.array(jj, int)


# ---------------------------------------------------------------- S2
def earnings_rows(panel, earnings_csv):
    """ticker col -> sorted list of reaction-day rows (t0).
    8-K accepted after 16:00 New York time -> next session; otherwise that day."""
    import csv
    from datetime import datetime
    from zoneinfo import ZoneInfo
    ny = ZoneInfo('America/New_York')
    col = {t: j for j, t in enumerate(panel.tickers)}
    out = {}
    for r in csv.DictReader(open(earnings_csv)):
        j = col.get(r['ticker'])
        if j is None or not r['accepted']:
            continue
        ts = datetime.fromisoformat(r['accepted'].replace('Z', '+00:00')).astimezone(ny)
        day = ts.date().isoformat()
        i = panel.index_of(day)
        if i >= len(panel.dates):
            continue
        same_day = panel.dates[i].date().isoformat() == day
        if same_day and (ts.hour, ts.minute) >= (16, 0):
            i += 1
        out.setdefault(j, set()).add(i)
    return {j: sorted(v) for j, v in out.items()}


def quarterly_growth(panel, facts_csv):
    """ticker col -> list of (filed_row, rev_yoy, eps_yoy) known from that row on."""
    import pandas as pd
    f = pd.read_csv(facts_csv).dropna(subset=['period_end'])
    col = {t: j for j, t in enumerate(panel.tickers)}
    out = {}
    for t, g in f.groupby('ticker'):
        j = col.get(t)
        if j is None:
            continue
        piv = {}
        for item, h in g.groupby('item'):
            s = h.assign(pe=pd.to_datetime(h.period_end)).set_index('pe').sort_index()
            piv[item] = s
        if 'revenue' not in piv or 'eps' not in piv:
            continue
        rows = []
        for pe, r in piv['revenue'].iterrows():
            def yoy(s):
                prev = s[(s.index >= pe - pd.Timedelta(days=380)) & (s.index <= pe - pd.Timedelta(days=350))]
                if pe not in s.index or not len(prev):
                    return None, None
                now = s.loc[pe]
                now = now.iloc[0] if isinstance(now, pd.DataFrame) else now
                p = prev.iloc[-1]
                base = abs(float(p['value']))
                return ((float(now['value']) - float(p['value'])) / base if base > 0 else None,
                        max(now['filed'], p['filed']))
            rg, rf = yoy(piv['revenue'])
            eg, ef = yoy(piv['eps'])
            if rg is None or eg is None:
                continue
            rows.append((panel.index_of(max(rf, ef)), rg, eg))
        out[j] = sorted(rows)
    return out


def s2(panel, i0, i1, earnings, growth=None, top=0.20, lookback=63):
    """S2: 3-day earnings-announcement return (t0-1..t0+1 vs SPY) in the top 20%
    of announcers over the previous `lookback` sessions, plus (if `growth` given)
    latest filed quarter with revenue and EPS YoY both > 0 and one >= 10%.
    Signal row = t0+1. Exit: 63 sessions or 5 sessions before the expected next
    report (t0 + last gap)."""
    c = panel.close
    spy = panel.spy['adjclose'].values
    ears = []  # (signal_row, j, ear, expected_next)
    for j, days in earnings.items():
        for k, t0 in enumerate(days):
            s = t0 + 1
            if s < max(i0, 2) or s >= i1 or s >= len(c) or not panel.member[s, j]:
                continue
            a, b = c[t0 - 2, j], c[t0 + 1, j]
            if np.isnan(a) or np.isnan(b):
                continue
            ear = b / a - 1 - (spy[t0 + 1] / spy[t0 - 2] - 1)
            gap = t0 - days[k - 1] if k > 0 and 40 <= t0 - days[k - 1] <= 90 else 63
            ears.append((s, j, ear, t0 + gap))
    ears.sort()
    events, exits, hist = {}, {}, []
    for s, j, ear, nxt in ears:
        hist = [h for h in hist if h[0] > s - lookback]
        ok = len(hist) >= 30 and ear >= np.quantile([h[1] for h in hist], 1 - top)
        hist.append((s, ear))
        if not ok:
            continue
        if growth is not None:
            g = [x for x in growth.get(j, []) if x[0] <= s]
            if not g:
                continue
            _, rg, eg = g[-1]
            if not (rg > 0 and eg > 0 and max(rg, eg) >= 0.10):
                continue
        events.setdefault(s, []).append((j, float(ear)))
        exits[(s, j)] = nxt - 5
    return events, exits


def s2_exit(exits):
    def fn(i, pos):
        stop = exits.get((pos.entry_i - 1, pos.j))
        return stop is not None and i >= stop
    return fn


# ---------------------------------------------------------------- S3
def _col_of_cik(cik_of):
    """cik_of: column -> CIK or list of CIKs (a stock can change CIK, e.g. a new holding company)."""
    out = {}
    for j, c in cik_of.items():
        for x in (c if isinstance(c, (list, tuple)) else [c]):
            out[int(x)] = j
    return out


def s3(panel, i0, i1, purchases_csv, cik_of, min_people=3, min_value=1e5, window=30, cooldown=63):
    """S3: insider cluster buying. Open-market purchases (code P, not 10b5-1),
    >= 3 distinct insiders within 30 calendar days and >= $100k in total, or
    >= 2 insiders including the CEO or CFO. Signal row = first session on or
    after the filing date that completes the cluster. Score = cluster value /
    63-day mean dollar volume (market cap is not in the data)."""
    import pandas as pd
    df = pd.read_csv(purchases_csv, dtype={'issuer_cik': str, 'owner_cik': str, 'plan': str})
    df = df[(df['plan'].fillna('').str.strip().str.lower().isin(['', '0', 'false', 'n']))]
    df['filed'] = pd.to_datetime(df['filed'], format='mixed', errors='coerce')
    df['trade'] = pd.to_datetime(df['trade'], format='mixed', errors='coerce')
    df = df.dropna(subset=['filed', 'trade'])
    df = df[(df['value'] > 0) & (df['trade'] >= df['filed'] - pd.Timedelta(days=60))]
    col_of_cik = _col_of_cik(cik_of)
    df['j'] = df['issuer_cik'].astype(int).map(col_of_cik)
    df = df.dropna(subset=['j'])
    title = (df['title'].fillna('').str.upper())
    df['chief'] = title.str.contains('CEO|CHIEF EXECUTIVE|CFO|CHIEF FINANCIAL')
    events, last = {}, {}
    dv = panel.close * panel.volume
    for j, g in df.sort_values('filed').groupby('j'):
        j = int(j)
        g = g.reset_index(drop=True)
        for k in range(len(g)):
            now = g.loc[k, 'filed']
            win = g[(g['filed'] <= now) & (g['trade'] >= now - pd.Timedelta(days=window))]
            people = win['owner_cik'].nunique()
            value = win['value'].sum()
            chief = win.groupby('owner_cik')['chief'].any().sum()
            if not ((people >= min_people and value >= min_value) or (people >= 2 and chief >= 1)):
                continue
            s = panel.index_of(now)
            if s < i0 or s >= i1 or s >= len(panel.dates) or not panel.member[s, j]:
                continue
            if j in last and s - last[j] < cooldown:
                continue
            last[j] = s
            liq = np.nanmean(dv[max(0, s - 63):s, j])
            events.setdefault(s, []).append((j, float(value / liq) if liq > 0 else 0.0))
    return events


# ---------------------------------------------------------------- C0
def _sma(x, n):
    c = np.nancumsum(np.nan_to_num(x), axis=0)
    out = np.full(x.shape, np.nan)
    out[n - 1:] = (c[n - 1:] - np.vstack([np.zeros((1, x.shape[1])), c[:-n]])) / n
    return out


def c0(panel, i0, i1):
    """C0 control: trend template + three shrinking pullbacks + 40-day closing
    breakout on 1.5x volume. Exit: close 8% below entry, close below SMA50, or 63 sessions."""
    c, h, l, v = panel.close, panel.high, panel.low, panel.volume
    s50, s150, s200 = _sma(c, 50), _sma(c, 150), _sma(c, 200)
    v50 = _sma(v, 50)
    v10 = _sma(v, 10)
    events = {}
    for i in range(max(i0, 260), i1):
        trend = (c[i] > s50[i]) & (s50[i] > s150[i]) & (s150[i] > s200[i]) & (s200[i] > s200[i - 21]) \
            & (c[i] >= 0.75 * np.nanmax(h[i - 251:i + 1], axis=0))
        prior_max = np.nanmax(c[i - 40:i], axis=0)
        brk = (c[i] > prior_max) & (v[i] >= 1.5 * v50[i - 1])
        cand = np.nonzero(trend & brk & panel.member[i] & (v10[i - 1] < v50[i - 1]))[0]
        out = []
        for j in cand:
            d = []
            for a in (i - 39, i - 26, i - 13):
                hh, ll = np.nanmax(h[a:a + 13, j]), np.nanmin(l[a:a + 13, j])
                d.append((hh - ll) / hh)
            if d[0] > d[1] > d[2]:
                out.append((int(j), float(v[i, j] / v50[i - 1, j])))
        if out:
            events[i] = out
    return events, s50


def c0_exit(panel, s50):
    def fn(i, pos):
        c = panel.close[i, pos.j]
        return c < pos.entry_px * 0.92 or c < s50[i, pos.j]
    return fn


def s3b(panel, i0, i1, purchases_csv, cik_of, window=30, cooldown=63):
    """S3b: opportunistic insiders only (drop anyone who bought in the same
    calendar month in each of the previous 3 years), >= 2 insiders in 30 days."""
    import pandas as pd
    df = pd.read_csv(purchases_csv, dtype={'issuer_cik': str, 'owner_cik': str, 'plan': str})
    df = df[(df['plan'].fillna('').str.strip().str.lower().isin(['', '0', 'false', 'n']))]
    df['filed'] = pd.to_datetime(df['filed'], format='mixed', errors='coerce')
    df['trade'] = pd.to_datetime(df['trade'], format='mixed', errors='coerce')
    df = df.dropna(subset=['filed', 'trade'])
    df = df[(df['value'] > 0) & (df['trade'] >= df['filed'] - pd.Timedelta(days=60))]
    months = set(zip(df['owner_cik'], df['trade'].dt.year, df['trade'].dt.month))
    y, m = df['trade'].dt.year, df['trade'].dt.month
    routine = [all((o, yy - k, mm) in months for k in (1, 2, 3)) for o, yy, mm in zip(df['owner_cik'], y, m)]
    df = df[~np.array(routine)]
    col_of_cik = _col_of_cik(cik_of)
    df['j'] = df['issuer_cik'].astype(int).map(col_of_cik)
    df = df.dropna(subset=['j'])
    events, last = {}, {}
    dv = panel.close * panel.volume
    for j, g in df.sort_values('filed').groupby('j'):
        j = int(j)
        g = g.reset_index(drop=True)
        for k in range(len(g)):
            now = g.loc[k, 'filed']
            win = g[(g['filed'] <= now) & (g['trade'] >= now - pd.Timedelta(days=window))]
            if win['owner_cik'].nunique() < 2:
                continue
            s = panel.index_of(now)
            if s < i0 or s >= i1 or s >= len(panel.dates) or not panel.member[s, j]:
                continue
            if j in last and s - last[j] < cooldown:
                continue
            last[j] = s
            liq = np.nanmean(dv[max(0, s - 63):s, j])
            events.setdefault(s, []).append((j, float(win['value'].sum() / liq) if liq > 0 else 0.0))
    return events


def s4(panel, i0, i1, cooldown=21):
    """S4: close >= 95% of the prior 252-session high and volume >= 2x its 50-day mean."""
    c, h, v = panel.close, panel.high, panel.volume
    v50 = _sma(v, 50)
    s20 = _sma(c, 20)
    events, last = {}, {}
    for i in range(max(i0, 260), i1):
        ok = liquid(panel, i)
        hi = np.nanmax(h[i - 252:i], axis=0)
        cand = np.nonzero(ok & (c[i] >= 0.95 * hi) & (v[i] >= 2 * v50[i - 1]))[0]
        out = []
        for j in cand:
            if j in last and i - last[j] < cooldown:
                continue
            last[j] = i
            out.append((int(j), float(v[i, j] / v50[i - 1, j])))
        if out:
            events[i] = out
    return events, s20


def s4_exit(panel, s20):
    def fn(i, pos):
        c = panel.close[i, pos.j]
        return c < pos.entry_px * 0.92 or c < s20[i, pos.j]
    return fn


# ---------------------------------------------------------------- S5
def s5(panel, i0, i1, tenk_csv, top=0.20, lookback=252):
    """S5 Lazy Prices: 10-K cosine similarity to last year's 10-K in the top 20%
    of similarities filed during the previous 252 sessions."""
    import csv
    from datetime import datetime
    from zoneinfo import ZoneInfo
    ny = ZoneInfo('America/New_York')
    col = {t: j for j, t in enumerate(panel.tickers)}
    rows = []
    for r in csv.DictReader(open(tenk_csv)):
        j = col.get(r['ticker'])
        if j is None or not r['similarity']:
            continue
        n, p = float(r['words']), float(r['prev_words'])
        if max(n, p) / max(min(n, p), 1) > 3:
            continue
        ts = datetime.fromisoformat(r['accepted'].replace('Z', '+00:00')).astimezone(ny)
        day = ts.date().isoformat()
        s = panel.index_of(day)
        if s >= len(panel.dates):
            continue
        if panel.dates[s].date().isoformat() == day and (ts.hour, ts.minute) >= (16, 0):
            s += 1
        rows.append((s, j, float(r['similarity'])))
    rows.sort()
    events, hist = {}, []
    for s, j, sim in rows:
        hist = [h for h in hist if h[0] > s - lookback]
        ok = len(hist) >= 50 and sim >= np.quantile([h[1] for h in hist], 1 - top)
        hist.append((s, sim))
        if ok and i0 <= s < i1 and s < len(panel.dates) and panel.member[s, j]:
            events.setdefault(s, []).append((j, sim))
    return events


def tenk_rank(panel, tenk_csv, lookback=252):
    """fn(i, j) -> percentile of the latest 10-K similarity of stock j filed in
    the 252 sessions before row i, ranked against all 10-Ks of that window."""
    ev = s5(panel, 0, len(panel.dates), tenk_csv, top=1.0, lookback=lookback)
    by_j = {}
    allv = []
    for s, lst in ev.items():
        for j, sim in lst:
            by_j.setdefault(j, []).append((s, sim))
            allv.append((s, sim))
    allv.sort()

    def fn(i, j):
        mine = [(s, v) for s, v in by_j.get(j, []) if i - lookback <= s <= i]
        if not mine:
            return -1.0
        v = mine[-1][1]
        pool = [x for s, x in allv if i - lookback <= s <= i]
        return float(np.mean(np.array(pool) <= v))
    return fn


def month_ends(panel, i0, i1):
    d = panel.dates
    return [i for i in range(i0, i1) if i + 1 >= len(d) or d[i + 1].month != d[i].month]


def s9(panel, i0, i1, max_years=10, min_years=3, top=0.10):
    """S9: same-calendar-month seasonality (Heston-Sadka). At each month end,
    rank liquid members by their mean return in the coming calendar month over
    up to `max_years` past years (>= `min_years`); top decile signals.
    Monthly returns use month-end adjusted closes."""
    ends_all = month_ends(panel, 0, len(panel.dates))
    c = panel.close
    mret = {}  # (year, month) -> return vector for that calendar month
    for a, b in zip(ends_all, ends_all[1:]):
        d = panel.dates[b]
        with np.errstate(all='ignore'):
            mret[(d.year, d.month)] = c[b] / c[a] - 1
    events = {}
    for i in month_ends(panel, i0, i1):
        d = panel.dates[i]
        nm, ny = (d.month % 12) + 1, d.year + (1 if d.month == 12 else 0)
        past = [mret[(ny - k, nm)] for k in range(1, max_years + 1) if (ny - k, nm) in mret]
        if len(past) < min_years:
            continue
        P = np.vstack(past)
        n_ok = np.sum(~np.isnan(P), axis=0)
        with np.errstate(all='ignore'), warnings.catch_warnings():
            warnings.simplefilter('ignore', RuntimeWarning)
            avg = np.nanmean(P, axis=0)
        ok = liquid(panel, i) & (n_ok >= min_years) & ~np.isnan(avg)
        if ok.sum() < 50:
            continue
        cut = np.quantile(avg[ok], 1 - top)
        js = np.nonzero(ok & (avg >= cut))[0]
        events[i] = [(int(j), float(avg[j])) for j in js]
    return events


def gp_assets(panel, quality_csv):
    """ticker col -> DataFrame indexed by availability date with column gpa:
    trailing-4-quarter gross profit (or revenue - cost) / latest total assets,
    each input usable only from its first filing date."""
    import pandas as pd
    q = pd.read_csv(quality_csv).dropna(subset=['period_end', 'value', 'filed'])
    col = {t: j for j, t in enumerate(panel.tickers)}
    out = {}
    for t, g in q.groupby('ticker'):
        j = col.get(t)
        if j is None:
            continue
        g = g.drop_duplicates(['item', 'period_end'])
        piv = g.pivot(index='period_end', columns='item', values='value')
        fil = g.pivot(index='period_end', columns='item', values='filed')
        if 'assets' not in piv:
            continue
        gp = piv.get('gross_profit')
        gpf = fil.get('gross_profit')
        if 'revenue' in piv and 'cost' in piv:
            alt = piv['revenue'] - piv['cost']
            altf = fil[['revenue', 'cost']].max(axis=1)
            gp = alt if gp is None else gp.fillna(alt)
            gpf = altf if gpf is None else gpf.fillna(altf)
        if gp is None:
            continue
        flow = pd.DataFrame({'v': gp, 'f': gpf}).dropna()
        flow.index = pd.to_datetime(flow.index)
        flow = flow.sort_index()
        assets = pd.DataFrame({'v': piv['assets'], 'f': fil['assets']}).dropna()
        assets.index = pd.to_datetime(assets.index)
        assets = assets.sort_index()
        rows = []
        for k in range(3, len(flow)):
            last4 = flow.iloc[k - 3:k + 1]
            # four consecutive quarters (~1 year span)
            if (last4.index[-1] - last4.index[0]).days > 300:
                continue
            a = assets[assets.index <= last4.index[-1]]
            if not len(a) or a['v'].iloc[-1] <= 0:
                continue
            avail = max(last4['f'].max(), a['f'].iloc[-1])
            rows.append((pd.Timestamp(avail), float(last4['v'].sum() / a['v'].iloc[-1])))
        if rows:
            df = pd.DataFrame(rows, columns=['avail', 'gpa']).sort_values('avail')
            out[j] = df
    return out


def s10(panel, i0, i1, quality_csv, top=0.10):
    """S10: gross profitability (Novy-Marx). Month ends; liquid non-financial
    members ranked by the latest GP/A known that day; top `top` signal."""
    import pandas as pd
    gpa = gp_assets(panel, quality_csv)
    events = {}
    for i in month_ends(panel, i0, i1):
        day = panel.dates[i]
        ok = liquid(panel, i)
        vals = np.full(len(panel.tickers), np.nan)
        for j, df in gpa.items():
            if not ok[j] or panel.sector[j] == 'XLF':
                continue
            known = df[(df['avail'] < day) & (df['avail'] >= day - pd.Timedelta(days=456))]
            if len(known):
                vals[j] = known['gpa'].iloc[-1]
        m = ~np.isnan(vals)
        if m.sum() < 50:
            continue
        cut = np.quantile(vals[m], 1 - top)
        js = np.nonzero(m & (vals >= cut))[0]
        events[i] = [(int(j), float(vals[j])) for j in js]
    return events
