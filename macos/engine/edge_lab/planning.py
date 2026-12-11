"""Strategy evidence and plans shared by the research rescore and the app's stage-v3 (2026-12-10).

extras(): each strategy's own price levels for the evidence engine (edge_lab.levels).
blocked(): per-strategy limits checked at the reaction bar.
plan_at(): the agreed plan (edge_lab.plans) for a signal at the close of session d.
plan_trade(): a plan traded with exit A (stop on a close -> next open, T1 limit, 60-session cap),
returned in stage_stats' (ret, gain, draw, how) shape.
"""
from . import plans
from .candidates import NAMES as NEW
from .levels import Evidence, cluster


class Context:
    """Discount layers per session (for the 'toward premium' levels)."""

    def __init__(self, data):
        from discount_signals import evaluate
        self.data = data
        self.layers = [{l['period']: l for l in day['layers']} for day in evaluate(data.objs)]

    def toward_premium(self, d, period, share):
        l = self.layers[d].get(period) if d < len(self.layers) else None
        if not l or l.get('top') is None or l.get('premium_bottom') is None or not l['premium_bottom'] > l['top']:
            return None
        return l['top'] + share * (l['premium_bottom'] - l['top'])


def context(data):
    if getattr(data, '_plan_ctx', None) is None:
        data._plan_ctx = Context(data)
    return data._plan_ctx


def evidence(data, patterns=True):
    key = '_evidence' if patterns else '_evidence_np'
    if getattr(data, key, None) is None:
        setattr(data, key, Evidence(data, patterns=patterns))
    return getattr(data, key)


def extras(ctx, sig, r):
    """(levels, required family) for the strategy of sig at session r."""
    s, bars = sig['strategy'], ctx.data.bars
    if s == 'Swing AVWAP':
        out = [('avwap', 'AVWAP', sig.get('vwap'))]
        p = ctx.toward_premium(r, 50, 0.75)
        if p:
            out.append(('range', '75% to premium', p))
        return out, None
    if s.startswith('Discount'):
        out = [('discount', 'zone top', sig.get('top')), ('discount', 'zone bottom', sig.get('bottom'))]
        i = sig['index']
        hi_k = max(range(max(0, i - 60), i + 1), key=lambda k: bars[k]['high'])
        out += [('gap', 'before gap down', bars[k - 1]['close']) for k in range(hi_k + 1, r + 1)
                if bars[k]['open'] < bars[k - 1]['low']]
        period = int(s.split()[1])
        for share in (0.5, 0.7):
            p = ctx.toward_premium(r, period, share)
            if p:
                out.append(('range', f'{int(share * 100)}% to premium', p))
        return out, None
    if s == 'Harmonics':
        out = [('harmonic', 'PRZ low', sig.get('prz_low')), ('harmonic', 'PRZ high', sig.get('prz_high'))]
        if sig.get('xad'):
            out.append(('harmonic', 'X', sig['xad'][0]))
        return out, None
    if s in NEW:
        return [('anchor', n, p) for n, p in sig['anchors']], 'anchor'
    return [], None


def blocked(data, sig, r, f):
    """Name of the first limit the signal fails at reaction bar r, or None."""
    i, bars = sig['index'], data.bars
    ret60 = bars[i]['close'] / bars[i - 60]['close'] - 1 if i >= 60 else None
    if 'ret60_min' in f and (ret60 is None or ret60 < f['ret60_min']):
        return 'filter:ret60_min'
    if 'ret60_max' in f and (ret60 is None or ret60 > f['ret60_max']):
        return 'filter:ret60_max'
    rsi = data.rsi(i)
    if 'rsi_max' in f and (rsi is None or rsi > f['rsi_max']):
        return 'filter:rsi_max'
    if 'rsi_min' in f and (rsi is None or rsi < f['rsi_min']):
        return 'filter:rsi_min'
    if 'atr_pct_min' in f:
        atr = data.atr(r)
        if not atr or atr / bars[r]['close'] < f['atr_pct_min']:
            return 'filter:atr_pct_min'
    avg = data.vol_avg[r]
    if 'reaction_volume_max' in f and (not avg or bars[r]['volume'] >= f['reaction_volume_max'] * avg):
        return 'filter:reaction_volume_max'
    return None


def plan_at(data, sig, d, f=None, window=(plans.STOP_MIN, plans.STOP_MAX), patterns=True, mode='zone'):
    """(plan, None) or (None, reason) at the close of session d. mode 'structure' = structural_plan."""
    if mode == 'structure':
        return structural_plan(data, sig, d)
    atr = data.atr(d)
    if not atr:
        return None, 'no_atr'
    extra, require = extras(context(data), sig, d)
    zl = cluster(evidence(data, patterns).levels(d, atr, [x for x in extra if x[2]]), atr)
    ref = data.bars[d]['close']
    if sig['strategy'] == 'Harmonics':
        if not sig.get('xad'):
            return None, 'bad_points'
        return plans.harmonic_plan(zl, ref, atr, *sig['xad'], window=window)
    return plans.make_plan(zl, ref, atr, require, window, (f or {}).get('rr_max'))


# ---- structural plan (2026-12-11, agreed with the user; edge_lab.plan_study 'new') ----
RETRACE = (0.382, 0.5, 0.618, 0.786)
NUDGE = 0.5          # a swing low / pattern level / round number this close under the base moves the stop under it
LIMIT_BELOW = 0.1    # target limits sit this many ATR under their zone
T1_MAX_ATR = 15.0


def round_step(p):
    import math
    return 10 ** math.floor(math.log10(p)) / 2 if p > 0 else None


def structural_levels(data, sig, d, atr):
    """Evidence at the close of d with the reduced Fibonacci set (last 20-bar down leg and last 8-bar
    rebound leg, retracements only), round numbers and the AVWAP anchored at the big leg's high."""
    import math
    ev = evidence(data)
    extra, _ = extras(context(data), sig, d)
    out = [x for x in ev.levels(d, atr, [x for x in extra if x[2]]) if x[0] != 'fib']
    z20 = ev.zigzag(20, d, atr)
    downs = [(a, b) for a, b in zip(z20, z20[1:]) if a[0] == 'H']
    if downs:
        (_, k0, hi), (_, _, lo) = downs[-1]
        out += [('fib', f'Fib big {r}', lo + r * (hi - lo), 'big') for r in RETRACE]
        seg = data.bars[k0:d + 1]
        vol = sum(b['volume'] for b in seg)
        if vol > 0:
            out.append(('avwap_hi', 'AVWAP from high', sum((b['high'] + b['low'] + b['close']) / 3 * b['volume']
                                                             for b in seg) / vol, 'avwap_hi'))
    z8 = ev.zigzag(8, d, atr)
    ups = [(a, b) for a, b in zip(z8, z8[1:]) if a[0] == 'L']
    if ups:
        lo, hi = ups[-1][0][2], ups[-1][1][2]
        out += [('fib', f'Fib rebound {r}', hi - r * (hi - lo), 'reb') for r in RETRACE]
    close = data.bars[d]['close']
    step = round_step(close)
    if step:
        k = math.floor((close - 20 * atr) / step)
        while k * step <= close + 20 * atr:
            if k > 0:
                out.append(('round', f'round {k * step:g}', k * step, 'round'))
            k += 1
    return out


def structure_base(data, sig):
    """The level whose break voids the setup: the Discount zone bottom, or the swing low anchoring
    the Swing AVWAP (else the 20-session low)."""
    s, i = sig['strategy'], sig['index']
    if s.startswith('Discount'):
        return sig.get('bottom')
    if s == 'Swing AVWAP':
        if getattr(data, '_states', None) is None:
            from engine import calculate
            data._states = calculate(data.objs)
        a = data._states[i].anchor_price
        low20 = min(b['low'] for b in data.bars[max(0, i - 20):i + 1])
        return a if a is not None and a < data.bars[i]['close'] else low20
    return None


def structural_plan(data, sig, d):
    """Stop = the structure base - 0.25 ATR (under a swing low, pattern level or round number within
    0.5 ATR below it). T1 = the first 2+ zone above the close with reward/risk >= 1.5 at its bottom
    - 0.1 ATR (within 15 ATR); T2 = the next 2+ zone holding a big-leg 0.382/0.5 retracement, a gap
    origin, the high AVWAP or a pattern target. Exit H sells half at each."""
    atr = data.atr(d)
    if not atr:
        return None, 'no_atr'
    base = structure_base(data, sig)
    if base is None:
        return None, 'no_base'
    lv = structural_levels(data, sig, d, atr)
    ref = data.bars[d]['close']
    under = [p for f, n, p, _ in lv if base - NUDGE * atr <= p < base
             and (f in ('round', 'pattern') or (f == 'hl' and n == 'swing low'))]
    low = min(under) if under else base
    stop = low - plans.BUFFER * atr
    if not stop < ref:
        return None, 'stop_above_close'
    risk = ref - stop
    zones = cluster(lv, atr)
    above = sorted((z for z in zones if z['bottom'] > ref and z['strength'] >= 2), key=lambda z: z['bottom'])
    t1z = next((z for z in above if z['bottom'] - LIMIT_BELOW * atr - ref >= plans.RR * risk
                and z['bottom'] <= ref + T1_MAX_ATR * atr), None)
    if t1z is None:
        return None, 'no_target'

    def t2_ok(z):
        return any(f in ('gap', 'avwap_hi') or n.startswith(('Fib big 0.382', 'Fib big 0.5'))
                   or (f == 'pattern' and 'target' in n) for f, n, _ in z['members'])
    t2z = next((z for z in above if z['bottom'] > t1z['top'] and t2_ok(z)), None)
    # Shown support: the strongest 2+ zone between the stop and the close, else the structure itself.
    sup = [z for z in zones if z['strength'] >= 2 and z['top'] < ref and z['bottom'] > stop]
    names = [n for f, n, p, _ in lv if low <= p <= base] or ['structure']
    stop_zone = (max(sup, key=lambda z: (z['strength'], z['bottom'])) if sup else
                 dict(bottom=low, top=base, strength=1, families=['structure'], sources=names, members=[]))
    t1 = t1z['bottom'] - LIMIT_BELOW * atr
    t2 = t2z['bottom'] - LIMIT_BELOW * atr if t2z else None
    return dict(stop=stop, stop_zone=stop_zone, t1=t1, t1_zone=t1z, t2=t2, t2_zone=t2z, rr=(t1 - ref) / risk,
                strength=t1z['strength'], atr=atr, ref=ref, structure=dict(base=base, low=low)), None


def zone_map(data, sig, d, patterns=True):
    """Reference levels at the close of session d even when no plan passes (app display, Stage 1-2):
    support = the strongest zone with 2+ sources within 3 ATR below (closer wins a tie), target = the
    first strong zone (3+) within 6 ATR above or else the first valid one, resistance = the next valid
    zone above the target. Returns a plan-shaped dict (stop = support bottom - 0.25 ATR) or None."""
    atr = data.atr(d)
    if not atr:
        return None
    extra, _ = extras(context(data), sig, d)
    zl = cluster(evidence(data, patterns).levels(d, atr, [x for x in extra if x[2]]), atr)
    ref = data.bars[d]['close']
    below = [z for z in zl if z['top'] < ref and z['bottom'] >= ref - plans.STOP_ATR * atr and z['strength'] >= 2]
    above = sorted((z for z in zl if z['bottom'] > ref and z['strength'] >= 2), key=lambda z: z['bottom'])
    if not below or not above:
        return None
    support = max(below, key=lambda z: (z['strength'], z['bottom']))
    near = [z for z in above if z['bottom'] <= ref + plans.TARGET_ATR * atr]
    target = next((z for z in near if z['strength'] >= 3), near[0] if near else above[0])
    later = [z for z in above if z['bottom'] > target['top']]
    stop = support['bottom'] - plans.BUFFER * atr
    return dict(stop=stop, stop_zone=support, t1=target['bottom'], t1_zone=target,
                t2=later[0]['bottom'] if later else None, t2_zone=later[0] if later else None,
                rr=(target['bottom'] - ref) / (ref - stop), strength=min(support['strength'], target['strength']),
                atr=atr, ref=ref, reference=True)


def plan_trade(bars, e, entry, plan, exit_mode='A'):
    """(ret, gain, draw, how) for the plan bought at `entry` on bar e, or None (history too short)."""
    if plan is None or entry is None or e is None or e >= len(bars) or not entry > plan['stop']:
        return None
    res = plans.simulate(bars, e, entry, plan, exit_mode)
    if res is None:
        return None
    window = bars[e:e + res['held'] + 1]
    buy = entry * (1 + plans.COST)
    how = 'target' if res['how'].startswith('target') else 'stop' if res['first'] in ('stop', 'raised_stop') else 'time'
    return (res['ret'], max(b['high'] for b in window) / buy - 1, min(b['low'] for b in window) / buy - 1, how)
