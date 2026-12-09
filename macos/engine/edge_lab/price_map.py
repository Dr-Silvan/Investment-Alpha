"""Price map for the Stage study: support/resistance zones known at a session's close.

Sources (each is one "family" of evidence):
- vp:       Volume Profile, Pivot Anchored (port of dgtrd's Pine study, MPL-2.0 idea,
            default 20/20 pivots, 25 rows, 68% value area). The last completed
            pivot-to-pivot profile is usable only from the second pivot's
            confirmation session (pivot + 20); the developing profile runs from
            the last confirmed pivot to the previous session.
- fib:      retracements of the last confirmed 20/20 swing low -> high.
- ema:      EMA21/50/89 of the previous session.
- swing:    confirmed 3/3 swing highs and lows.
- strategy: the signal's own level (Discount box, AVWAP, Harmonics PRZ).

Zones (plan "F"): levels sorted by price are chained while neighbours sit within
0.5 x ATR and the chain stays within 1.5 x ATR; a chain becomes a zone only when
it holds two or more different families. Everything here uses only bars up to
and including the session it is asked about.
"""
from bisect import bisect_right
import numpy as np

PIVOT = 20
ROWS = 25
VALUE_AREA = 0.68
SWING = 3
RETRACE = (0.382, 0.5, 0.618, 0.786)
EXTEND = (1.272, 1.618)
MERGE_ATR = 0.5
MAX_WIDTH_ATR = 1.5


def pivots(high, low, n):
    """Strict n/n pivots as (kind, index, price, confirm_index), ordered by confirmation.

    A pivot at i is known at the close of i + n. Ties are not pivots.
    """
    out = []
    size = len(high)
    for i in range(n, size - n):
        h = high[i]
        if h > max(high[i - n:i]) and h > max(high[i + 1:i + n + 1]):
            out.append(('H', i, float(h), i + n))
        lo = low[i]
        if lo < min(low[i - n:i]) and lo < min(low[i + 1:i + n + 1]):
            out.append(('L', i, float(lo), i + n))
    out.sort(key=lambda p: (p[3], p[1]))
    return out


def profile(high, low, volume, vol_from, vol_to, range_from, range_to, rows=ROWS, va=VALUE_AREA):
    """POC/VAH/VAL of bars vol_from..vol_to (inclusive), price range over range_from..range_to.

    Mirrors the Pine loop: rows + 1 price buckets starting at the range low, each
    bar's volume spread evenly over the buckets its high-low range touches.
    """
    if vol_to < vol_from:
        return None
    top = float(np.max(high[range_from:range_to + 1]))
    bottom = float(np.min(low[range_from:range_to + 1]))
    step = (top - bottom) / rows
    if not step > 0:
        return None
    h = high[vol_from:vol_to + 1, None]
    lo = low[vol_from:vol_to + 1, None]
    v = volume[vol_from:vol_to + 1, None]
    if not np.any(v > 0):
        return None
    levels = bottom + step * np.arange(rows + 1)[None, :]
    span = h - lo
    weight = np.where(span == 0, 1.0, step / np.where(span == 0, 1.0, span))
    touched = (h >= levels) & (lo < levels + step)
    store = (touched * v * weight).sum(axis=0)
    poc = int(np.argmax(store))
    target = store.sum() * va
    area = store[poc]
    above = below = poc
    while area < target:
        if below == 0 and above == rows - 1:
            break
        up = store[above + 1] if above < rows - 1 else 0.0
        down = store[below - 1] if below > 0 else 0.0
        if up == 0 and down == 0:
            break
        if up >= down:
            area += up
            above += 1
        else:
            area += down
            below -= 1
    return dict(poc=bottom + (poc + 0.5) * step, vah=bottom + (above + 1) * step,
                val=bottom + below * step, high=top, low=bottom)


class TickerMap:
    """Precomputed per-ticker arrays; zones(i) answers for the close of session i."""

    def __init__(self, bars, ema21, ema50, ema89):
        self.high = np.array([b['high'] for b in bars], dtype=float)
        self.low = np.array([b['low'] for b in bars], dtype=float)
        self.volume = np.array([b['volume'] for b in bars], dtype=float)
        self.ema = dict(EMA21=ema21, EMA50=ema50, EMA89=ema89)
        self.big = pivots(self.high, self.low, PIVOT)
        self.big_confirm = [p[3] for p in self.big]
        self.small = pivots(self.high, self.low, SWING)
        self.small_confirm = [p[3] for p in self.small]
        self._completed = {}

    def known_pivots(self, i):
        return self.big[:bisect_right(self.big_confirm, i)]

    def volume_levels(self, i):
        known = self.known_pivots(i)
        out = []
        if len(known) >= 2:
            a, b = known[-2][1], known[-1][1]
            key = (a, b)
            if key not in self._completed:
                self._completed[key] = profile(self.high, self.low, self.volume, a, b - 1, a, b)
            done = self._completed[key]
            if done:
                out += [('vp', 'VP POC', done['poc']), ('vp', 'VP VAH', done['vah']),
                        ('vp', 'VP VAL', done['val'])]
        if known:
            start = known[-1][1]
            live = profile(self.high, self.low, self.volume, start, i - 1, start, i)
            if live:
                out += [('vp', 'VP live POC', live['poc']), ('vp', 'VP live VAH', live['vah']),
                        ('vp', 'VP live VAL', live['val'])]
        return out

    def last_swing(self, i):
        """Last confirmed low followed by a later confirmed high (by pivot index)."""
        known = self.known_pivots(i)
        for k in range(len(known) - 1, -1, -1):
            if known[k][0] != 'H':
                continue
            lows = [p for p in known if p[0] == 'L' and p[1] < known[k][1]]
            if lows:
                return lows[-1][2], known[k][2]
        return None

    def levels(self, i, strategy_levels=()):
        out = self.volume_levels(i)
        swing = self.last_swing(i)
        if swing:
            lo, hi = swing
            out += [('fib', f'Fib {r}', hi - r * (hi - lo)) for r in RETRACE]
        if i >= 1:
            out += [('ema', name, values[i - 1]) for name, values in self.ema.items()
                    if values[i - 1] is not None]
        recent = self.small[:bisect_right(self.small_confirm, i)][-12:]
        out += [('swing', 'swing high' if k == 'H' else 'swing low', price) for k, _, price, _ in recent]
        out += [('strategy', name, price) for name, price in strategy_levels]
        return [(f, n, float(p)) for f, n, p in out if p is not None and np.isfinite(p) and p > 0]

    def extensions(self, i):
        swing = self.last_swing(i)
        if not swing:
            return []
        lo, hi = swing
        return [lo + e * (hi - lo) for e in EXTEND]


def zones(levels, atr, merge=MERGE_ATR, max_width=MAX_WIDTH_ATR, min_families=2):
    """Chain nearby levels; keep chains that hold at least `min_families` families."""
    out = []
    group = []
    for level in sorted(levels, key=lambda x: x[2]):
        if group and (level[2] - group[-1][2] > merge * atr or level[2] - group[0][2] > max_width * atr):
            out.append(group)
            group = []
        group.append(level)
    if group:
        out.append(group)
    result = []
    for g in out:
        families = sorted({x[0] for x in g})
        if len(families) >= min_families:
            result.append(dict(bottom=g[0][2], top=g[-1][2], families=families,
                               sources=[x[1] for x in g], members=[(x[0], x[1], x[2]) for x in g]))
    return result


def containing(zone_list, price, atr, pad=MERGE_ATR):
    """Zones whose span, widened by pad x ATR, includes price."""
    return [z for z in zone_list if z['bottom'] - pad * atr <= price <= z['top'] + pad * atr]
