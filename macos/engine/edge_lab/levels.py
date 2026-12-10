"""Evidence engine (research, 2026-12-10): price levels known at a session's close, grouped
into zones with a strength count. Agreed with the user in words before any code:

Sources (families)
- fib      retracements 0.382/0.5/0.618/0.786 and extensions 1.272/1.618 of the recent legs
           (last 3 up legs and 2 down legs) at three swing scales (3/8/20-bar pivots, legs
           of at least 1.5 ATR). Overlaps of different legs count, up to 2.
- hl       recent swing highs and lows (3- and 8-bar pivots).
- flip     an old swing high now below the close (resistance turned support).
- vp       Volume Profile, pivot anchored (price_map.volume_levels: last completed + live).
- pattern  chart-pattern lines at today's price and the measured target after a breakout
           (edge_lab.patterns). A breakout on 1.5x volume adds family 'volume' at the target.
- strategy families passed in by the caller (avwap, discount, gap, range, harmonic, anchor).
           AVWAP is only ever one source.

Zones: levels sorted by price are grouped greedily while they stay within ZONE_ATR x ATR of
the group's lowest level (so a zone is at most 0.5 ATR thick). Strength = distinct families,
where fib counts once per distinct leg up to 2. Valid zone >= 2, strong zone >= 3.
Every value uses only bars up to and including the session asked about.
"""
from bisect import bisect_right

from .price_map import pivots

SCALES = (3, 8, 20)
LEG_ATR = 1.5
RETRACE = (0.382, 0.5, 0.618, 0.786)
EXTEND = (1.272, 1.618)
ZONE_ATR = 0.5
UP_LEGS, DOWN_LEGS = 3, 2


class Evidence:
    def __init__(self, data, patterns=True):
        self.data = data
        m = data.map
        self.high, self.low, self.volume = m.high, m.low, m.volume
        self.close = [b['close'] for b in data.bars]
        self.piv = {}
        for n in SCALES:
            p = m.small if n == 3 else m.big if n == 20 else pivots(self.high, self.low, n)
            self.piv[n] = (p, [x[3] for x in p])
        self.use_patterns = patterns

    def known(self, n, i, last=60):
        p, conf = self.piv[n]
        return p[max(0, bisect_right(conf, i) - last):bisect_right(conf, i)]

    def zigzag(self, n, i, atr):
        """Alternating confirmed pivots at scale n; swings under LEG_ATR x ATR are skipped."""
        out = []
        for kind, idx, price, _ in sorted(self.known(n, i), key=lambda p: p[1]):
            if out and out[-1][0] == kind:
                if (kind == 'H' and price > out[-1][2]) or (kind == 'L' and price < out[-1][2]):
                    out[-1] = (kind, idx, price)
                continue
            if out and abs(price - out[-1][2]) < LEG_ATR * atr:
                continue
            out.append((kind, idx, price))
        return out

    def legs(self, i, atr):
        """Distinct recent legs over all scales: [('up'|'down', start_idx, end_idx, low, high)]."""
        seen, out = set(), []
        for n in SCALES:
            z = self.zigzag(n, i, atr)
            ups = [(a, b) for a, b in zip(z, z[1:]) if a[0] == 'L'][-UP_LEGS:]
            downs = [(a, b) for a, b in zip(z, z[1:]) if a[0] == 'H'][-DOWN_LEGS:]
            for a, b in ups + downs:
                key = (a[1], b[1])
                if key in seen:
                    continue
                seen.add(key)
                lo, hi = min(a[2], b[2]), max(a[2], b[2])
                out.append(('up' if a[0] == 'L' else 'down', a[1], b[1], lo, hi))
        return out

    def levels(self, i, atr, extra=()):
        """[(family, name, price, tag)] known at the close of session i."""
        out = []
        close = self.close[i]
        for kind, a, b, lo, hi in self.legs(i, atr):
            tag = f'{a}-{b}'
            size = hi - lo
            if kind == 'up':
                out += [('fib', f'Fib {r} ({tag})', hi - r * size, tag) for r in RETRACE]
                out += [('fib', f'Fib ext {e} ({tag})', lo + e * size, tag) for e in EXTEND]
            else:
                out += [('fib', f'Fib {r} down ({tag})', lo + r * size, tag) for r in RETRACE]
                out += [('fib', f'Fib ext {e} down ({tag})', hi - e * size, tag) for e in EXTEND]
        seen = set()
        for n, last in ((3, 12), (8, 8)):
            for kind, idx, price, _ in self.known(n, i, last):
                if idx in seen:
                    continue
                seen.add(idx)
                if kind == 'H' and price < close:
                    out.append(('flip', 'old high (now support)', price, idx))
                else:
                    out.append(('hl', 'swing high' if kind == 'H' else 'swing low', price, idx))
        out += [(f, n, p, n) for f, n, p in self.data.map.volume_levels(i)]
        if self.use_patterns:
            from .patterns import find
            out += [(f, n, p, n) for f, n, p in find(self, i, atr)]
        out += [(f, n, p, n) for f, n, p in extra]
        return [x for x in out if x[2] is not None and x[2] > 0]


def strength(members):
    fams = {m[0] for m in members}
    legs = {m[3] for m in members if m[0] == 'fib'}
    return len(fams - {'fib'}) + min(2, len(legs))


def cluster(levels, atr, width=ZONE_ATR):
    """Greedy zones: each zone spans at most width x ATR. Returns zones sorted by price."""
    out, group = [], []
    for lv in sorted(levels, key=lambda x: x[2]):
        if group and lv[2] - group[0][2] > width * atr:
            out.append(group)
            group = []
        group.append(lv)
    if group:
        out.append(group)
    return [dict(bottom=g[0][2], top=g[-1][2], strength=strength(g),
                 families=sorted({m[0] for m in g}), sources=[m[1] for m in g],
                 members=[(m[0], m[1], m[2]) for m in g]) for g in out]
