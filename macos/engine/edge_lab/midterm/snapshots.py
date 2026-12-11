"""Daily snapshots for S7 (analyst EPS revisions) and S8 (option skew).

Neither has free history, so the roadmap collects them forward from P1 on.
Runs on the Mac after the US close (auto_notify starts it in the background);
the cloud cannot reach Yahoo's option/estimate endpoints.

python -m edge_lab.midterm.snapshots --root ~/Library/Application\\ Support/PulseDesk/engine
Writes <root>/data/midterm_snapshots/<session>.jsonl (one line per ticker) and
resumes where it stopped, so a later run the same day only fills the gaps.

S8 follows Xing-Zhang-Zhao (2010): expiry closest to 30 calendar days (at least
10), ATM call = strike/spot nearest 1.0 within 0.95-1.05, OTM put = nearest
0.95 within 0.80-0.95; skew = put IV - call IV.
"""
import argparse
import json
import time
from datetime import date, datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent


def tickers():
    return [t.strip() for t in (HERE / 'sp500_current.txt').read_text().splitlines()
            if t.strip() and not t.startswith('#')]


def _frame(df):
    if df is None or getattr(df, 'empty', True):
        return None
    return {str(i): {str(k): (None if v != v else float(v)) for k, v in row.items()
                     if isinstance(v, (int, float))}
            for i, row in df.iterrows()}


def skew(tk, today, spot):
    """(expiry, call_iv, put_iv) or None."""
    exps = []
    for e in tk.options or ():
        days = (date.fromisoformat(e) - today).days
        if days >= 10:
            exps.append((abs(days - 30), e))
    if not exps or not spot:
        return None
    e = min(exps)[1]
    ch = tk.option_chain(e)

    def pick(df, lo, hi, target):
        best = None
        for _, r in df.iterrows():
            m = r['strike'] / spot
            iv = r.get('impliedVolatility')
            if lo <= m <= hi and iv and iv == iv and iv > 0.01:
                d = abs(m - target)
                if best is None or d < best[0]:
                    best = (d, float(iv), float(r['strike']))
        return best

    c = pick(ch.calls, 0.95, 1.05, 1.0)
    p = pick(ch.puts, 0.80, 0.95, 0.95)
    if not c or not p:
        return dict(expiry=e, call_iv=c and c[1], put_iv=p and p[1], skew=None)
    return dict(expiry=e, call_iv=c[1], call_strike=c[2], put_iv=p[1], put_strike=p[2],
                skew=round(p[1] - c[1], 4))


def one(yf, t, today):
    tk = yf.Ticker(t.replace('.', '-'))
    row = dict(ticker=t)
    try:
        spot = float(tk.fast_info['last_price'])
        row['spot'] = spot
    except Exception:
        spot = None
    for name in ('eps_trend', 'eps_revisions'):
        try:
            row[name] = _frame(getattr(tk, name))
        except Exception as e:
            row[name + '_error'] = str(e)[:80]
    try:
        row['option'] = skew(tk, today, spot)
    except Exception as e:
        row['option_error'] = str(e)[:80]
    return row


def collect(root, session, names=None, budget=1800, pause=0.4, yf=None):
    """Append missing tickers for `session` until `budget` seconds pass."""
    if yf is None:
        import yfinance as yf
    out = Path(root) / 'data' / 'midterm_snapshots'
    out.mkdir(parents=True, exist_ok=True)
    path = out / f'{session}.jsonl'
    import fcntl
    lock = open(out / '.lock', 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return dict(session=session, added=0, total=None, skipped='another collector is running')
    done = set()
    if path.exists():
        for line in path.read_text().splitlines():
            try:
                done.add(json.loads(line)['ticker'])
            except Exception:
                pass
    t0 = time.time()
    today = date.fromisoformat(session)
    added = 0
    with open(path, 'a') as f:
        for t in names or tickers():
            if t in done:
                continue
            if time.time() - t0 > budget:
                break
            row = one(yf, t, today)
            row['utc'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
            f.flush()
            added += 1
            time.sleep(pause)
    return dict(session=session, added=added, total=len(done) + added)


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('--root', required=True)
    a.add_argument('--session', default=date.today().isoformat())
    a.add_argument('--budget', type=int, default=1800)
    x = a.parse_args(argv)
    print(json.dumps(collect(x.root, x.session, budget=x.budget)))


if __name__ == '__main__':
    main()
