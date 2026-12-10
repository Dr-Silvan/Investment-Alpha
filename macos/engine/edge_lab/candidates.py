"""New buy candidates (research, 2026-12-10, conditions agreed with the user in words).

Each candidate is a signal day; the trade then needs a reaction bar (stages.is_reaction)
within 10 sessions and is bought at the next open, like every other strategy. Each carries
'anchors': its key price, which must be part of the stop zone (family 'anchor').

1 POC 재지지        the close crossed above the pivot-anchored POC within the previous 10
                    sessions; today the low comes back to POC + 0.5 ATR and the close holds above.
2 상대강도 눌림     3-month return in the top 30% of the universe that day, EMA21 > EMA50 and
                    the close above EMA50, the low touches EMA21, pullback from the 20-day high
                    <= 3 ATR. Anchors EMA21 and EMA50.
3 52주 신고가 첫 눌림 a close above the prior 52-week high H; 3-30 sessions later the first low back
                    to H + 0.5 ATR with the close above H. Void if a close ends 1 ATR below H.
4 실적 갭 AVWAP     a gap up >= 3% on >= 2x the 20-day volume (earnings dates are not in the data,
                    so the volume stands in for them); AVWAP from the gap day; within 30 sessions
                    the first low at or under the AVWAP with the close above it. Void once a close
                    fills the gap (under the pre-gap high - 0.5 ATR). Anchors AVWAP and pre-gap high.
Signals of one candidate within DEDUPE sessions of the previous are one episode.
"""
NAMES = ('POC 재지지', '상대강도 눌림', '52주 신고가 첫 눌림', '실적 갭 AVWAP')
DEDUPE = 10
RS_LOOKBACK = 63
RS_TOP = 0.7
YEAR = 252


def poc_at(data, i):
    levels = {n: p for f, n, p in data.map.volume_levels(i)}
    return levels.get('VP POC') or levels.get('VP live POC')


def new_signals(data, rs=None, since=200):
    bars = data.bars
    n = len(bars)
    close = [b['close'] for b in bars]
    e21, e50 = data.s['EMA21'], data.s['EMA50']
    found, last = [], {}

    def add(name, i, anchors):
        if i - last.get(name, -10**9) <= DEDUPE:
            return
        last[name] = i
        found.append(dict(strategy=name, index=i, anchors=anchors))

    breakout = None   # (index, old high)
    gap = None        # (index, pre-gap high, cum pv, cum v)
    for i in range(max(1, since - 40), n):
        b = bars[i]
        atr = data.atr(i)
        tp = (b['high'] + b['low'] + b['close']) / 3
        if gap is not None:
            g, edge, pv, vv = gap
            gap = (g, edge, pv + tp * b['volume'], vv + b['volume'])
        avg = data.vol_avg[i]
        new_gap = bool(b['open'] >= close[i - 1] * 1.03 and avg and b['volume'] >= 2 * avg)
        prior = max(x['high'] for x in bars[i - YEAR:i]) if i >= YEAR else None
        new_high = prior is not None and close[i] > prior and close[i - 1] <= prior
        if i >= since and atr:
            # 1 POC re-support
            poc = poc_at(data, i)
            if poc and close[i] > poc and b['low'] <= poc + 0.5 * atr and close[i - 1] > poc:
                if any(close[k - 1] <= poc < close[k] for k in range(max(1, i - 10), i)):
                    add(NAMES[0], i, [('POC', poc)])
            # 2 relative-strength pullback
            pct = rs.get(b['date']) if rs else None
            if (pct is not None and pct >= RS_TOP and e21[i] is not None and e50[i] is not None
                    and e21[i] > e50[i] and close[i] > e50[i] and b['low'] <= e21[i]
                    and max(x['high'] for x in bars[i - 20:i + 1]) - b['low'] <= 3 * atr):
                add(NAMES[1], i, [('EMA21', e21[i]), ('EMA50', e50[i])])
            # 3 52-week-high breakout, first pullback
            if breakout is not None:
                k, h = breakout
                if i - k > 30 or close[i] < h - atr:
                    breakout = None
                elif i - k >= 3 and b['low'] <= h + 0.5 * atr and close[i] > h:
                    add(NAMES[2], i, [('old 52w high', h)])
                    breakout = None
            # 4 earnings-gap AVWAP, first pullback (not on the gap day itself)
            if gap is not None and not new_gap:
                g, edge, pv, vv = gap
                vwap = pv / vv if vv else None
                if i - g > 30 or close[i] < edge - 0.5 * atr:
                    gap = None
                elif vwap and b['low'] <= vwap < close[i]:
                    add(NAMES[3], i, [('earnings-gap AVWAP', vwap), ('pre-gap high', edge)])
                    gap = None
        if new_gap:
            gap = (i, bars[i - 1]['high'], tp * b['volume'], b['volume'])
        if breakout is None and new_high:
            breakout = (i, prior)
    return found


def rs_percentiles(closes_by_ticker, lookback=RS_LOOKBACK):
    """{ticker: {date: percentile of the lookback return among tickers that day}}."""
    by_date = {}
    for t, rows in closes_by_ticker.items():
        for k in range(lookback, len(rows)):
            d, c = rows[k]
            c0 = rows[k - lookback][1]
            if c0 > 0:
                by_date.setdefault(d, []).append((c / c0 - 1, t))
    out = {}
    for d, xs in by_date.items():
        if len(xs) < 20:
            continue
        xs.sort()
        m = len(xs) - 1
        for rank, (_, t) in enumerate(xs):
            out.setdefault(t, {})[d] = rank / m
    return out
