"""Chart patterns as evidence only (research, 2026-12-10, agreed with the user).

A pattern never makes a signal; it only adds levels to the zone count.
- Pivots: the Evidence zigzag at three scales (3/8/20 bars, swings >= 1.5 ATR).
- Lines: the upper line passes through two pivot highs, the lower through two pivot lows.
  A pivot within TOUCH_ATR of a line touches it; the two lines together need >= MIN_TOUCHES.
  A pivot beyond a line by more than BREAK_ATR, or more than one close beyond it, voids the line.
- Length 15-120 sessions; the last touching pivot within ALIVE sessions (plus its scale).
- Shape by slopes (ATR per 20 sessions, flat under 0.5) and width (converging <= 70%):
  channel, symmetric / ascending / descending triangle, rising / falling wedge.
- Alive: price inside, or an upward breakout (close beyond the upper line by 0.25 ATR) in the
  last 5 sessions. A breakout after 75% of the way to the apex is weak: no measured target.
- Levels: upper and lower line at today's price; after a breakout the measured target
  (line at the breakout + the widest height). Breakout volume >= 1.5x the 20-day average adds
  family 'volume' at the target. At most two families per pattern.
"""
import numpy as np

TOUCH_ATR = 0.25
BREAK_ATR = 0.5
MIN_TOUCHES = 5
MIN_LEN, MAX_LEN = 15, 120
ALIVE = 20
FLAT = 0.5
CONVERGE = 0.7
BREAKOUT_ATR = 0.25
RECENT = 5
WEAK_APEX = 0.75
VOLUME = 1.5
POINTS = 8


def best_line(points, closes, i, atr, side):
    """points: [(idx, price)] oldest first. side +1 = upper line, -1 = lower line.
    Returns (touches, start_idx, slope, intercept_at_start, last_touch_idx) or None."""
    best = None
    for a in range(len(points)):
        ia, pa = points[a]
        for b in range(a + 1, len(points)):
            ib, pb = points[b]
            if ib - ia < 3:
                continue
            slope = (pb - pa) / (ib - ia)
            later = points[a:]
            gaps = [side * (p - (pa + slope * (k - ia))) for k, p in later]
            if max(gaps) > BREAK_ATR * atr:
                continue
            xs = np.arange(ia, i + 1)
            line = pa + slope * (xs - ia)
            beyond = side * (closes[ia:i + 1] - line) > BREAK_ATR * atr
            # closes after the last pivot may be a breakout: judged separately
            last_pivot = later[-1][0]
            if int(beyond[:last_pivot - ia + 1].sum()) > 1:
                continue
            touch = [k for (k, p), g in zip(later, gaps) if abs(g) <= TOUCH_ATR * atr]
            key = (len(touch), -ia)
            if best is None or key > best[0]:
                best = (key, (len(touch), ia, slope, pa, max(touch)))
    return best[1] if best else None


def classify(su, sl, w0, w1):
    flat = lambda s: abs(s) < FLAT
    if w0 <= 0 or w1 <= 0:
        return None
    if w1 <= CONVERGE * w0:
        if su < -FLAT and sl > FLAT:
            return 'symmetric triangle'
        if flat(su) and sl > FLAT:
            return 'ascending triangle'
        if su < -FLAT and flat(sl):
            return 'descending triangle'
        if su > FLAT and sl > FLAT:
            return 'rising wedge'
        if su < -FLAT and sl < -FLAT:
            return 'falling wedge'
        return None
    if abs(w1 / w0 - 1) <= 0.3:
        return 'channel'
    return None


def detect(ev, i, atr, scale):
    pts = [(k, idx, p) for k, idx, p in ev.zigzag(scale, i, atr) if idx >= i - MAX_LEN]
    highs = [(idx, p) for k, idx, p in pts if k == 'H'][-POINTS:]
    lows = [(idx, p) for k, idx, p in pts if k == 'L'][-POINTS:]
    if len(highs) < 2 or len(lows) < 2 or len(highs) + len(lows) < MIN_TOUCHES:
        return None
    closes = np.asarray(ev.close, dtype=float)
    up = best_line(highs, closes, i, atr, +1)
    lo = best_line(lows, closes, i, atr, -1)
    if not up or not lo or up[0] + lo[0] < MIN_TOUCHES:
        return None
    start = min(up[1], lo[1])
    if i - start < MIN_LEN or max(up[4], lo[4]) < i - ALIVE - scale:
        return None
    U = lambda x: up[3] + up[2] * (x - up[1])
    L = lambda x: lo[3] + lo[2] * (x - lo[1])
    w0, w1 = U(start) - L(start), U(i) - L(i)
    kind = classify(up[2] * 20 / atr, lo[2] * 20 / atr, w0, w1)
    if kind is None:
        return None
    if closes[i] < L(i) - BREAKOUT_ATR * atr:
        return None  # broken down: not useful for a long plan
    breakout = None
    for k in range(max(start, i - RECENT + 1), i + 1):
        if closes[k] > U(k) + BREAKOUT_ATR * atr:
            breakout = k
            break
    if breakout is None and closes[i] > U(i) + BREAKOUT_ATR * atr:
        return None  # broken out earlier than RECENT sessions ago
    out = dict(kind=kind, scale=scale, upper=U(i), lower=L(i), start=start, breakout=breakout,
               touches=up[0] + lo[0], measured=None, volume=False, weak=False)
    if breakout is not None:
        if kind != 'channel' and w0 > w1:
            apex = start + w0 * (i - start) / (w0 - w1)
            out['weak'] = (breakout - start) / (apex - start) > WEAK_APEX
        if not out['weak']:
            out['measured'] = U(breakout) + (w1 if kind == 'channel' else max(w0, w1))
            avg = ev.data.vol_avg[breakout]
            out['volume'] = bool(avg and ev.volume[breakout] >= VOLUME * avg)
    return out


def find_all(ev, i, atr):
    found = []
    for scale in (3, 8, 20):
        p = detect(ev, i, atr, scale)
        if p:
            found.append(p)
    return found


def find(ev, i, atr):
    """[(family, name, price)] for every live pattern at session i."""
    out = []
    for p in find_all(ev, i, atr):
        out += [('pattern', f"{p['kind']} upper", p['upper']), ('pattern', f"{p['kind']} lower", p['lower'])]
        if p['measured']:
            out.append(('pattern', f"{p['kind']} measured target", p['measured']))
            if p['volume']:
                out.append(('volume', 'breakout volume', p['measured']))
    return out
