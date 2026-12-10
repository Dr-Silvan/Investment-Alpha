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


def plan_at(data, sig, d, f=None, window=(plans.STOP_MIN, plans.STOP_MAX), patterns=True):
    """(plan, None) or (None, reason) at the close of session d."""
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
