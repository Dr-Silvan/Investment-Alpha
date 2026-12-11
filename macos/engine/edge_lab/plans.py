"""Common trade plan and order simulation (research, 2026-12-10, agreed with the user).

Plan at the reaction bar's close (ref = that close):
- stop candidates: zones below ref, bottom within STOP_ATR x ATR, strength >= 2 (and, when a
  strategy names one, holding its required family). Stop price = zone bottom - BUFFER x ATR,
  which must lie STOP_MIN-STOP_MAX ATR below ref (rescore-3; earlier runs had no window).
- target candidates: zones above ref within TARGET_ATR x ATR, strength >= 2, up to and
  including the first strong zone (>= 3); nothing beyond it. Target price = zone bottom.
- pair: reward/risk >= RR; pick the pair whose weaker side has the most strength; ties go to
  the closer target. No pair -> skip the signal. T2 = the next valid zone above T1.

Orders (Mirae Asset: no stop orders):
- entry 'open': reserved market buy at the next open; skipped when the open is at or below
  the stop. 'limit1' / 'limit3': buy at the open when it is at or under the max entry
  (T1 + RR x stop) / (1 + RR), otherwise a limit at the max entry valid 1 or 3 sessions
  (cancelled when a close ends below the stop).
- stop: a close below the stop (CONFIRM closes in a row) -> sell at the next open (MOO).
- exits: 'A' limit-sell everything at T1. 'B' runner: no limit at T1; once T1 is reached, a
  close above the T1 zone with reward/risk to T2 >= RR from that close (stop raised to the T1
  zone bottom - BUFFER) keeps the position with a T2 limit; otherwise sell at the next open.
  'C' half at the T1 limit, the other half as in B. Without a T2 at plan time B and C equal A.
- safety: sell at the close after MAX_HOLD sessions. Costs COST per side.
"""
STOP_ATR = 3.0
STOP_MIN, STOP_MAX = 0.5, 2.0  # 2026-12-10 (user): stop price 0.5-2 ATR below the reference
TARGET_ATR = 6.0
T2_ATR = 12.0
RR = 1.5
BUFFER = 0.25
MAX_HOLD = 60
COST = 10 / 10000


def make_plan(zone_list, ref, atr, require=None, window=(STOP_MIN, STOP_MAX), rr_max=None):
    stops = [z for z in zone_list if z['top'] < ref and z['bottom'] >= ref - STOP_ATR * atr
             and z['strength'] >= 2 and (require is None or require in z['families'])
             and window[0] * atr <= ref - (z['bottom'] - BUFFER * atr) <= window[1] * atr]
    above = sorted((z for z in zone_list if z['bottom'] > ref and z['strength'] >= 2), key=lambda z: z['bottom'])
    targets = []
    for z in above:
        if z['bottom'] > ref + TARGET_ATR * atr:
            break
        targets.append(z)
        if z['strength'] >= 3:
            break
    if not stops:
        return None, 'no_stop_zone'
    if not targets:
        return None, 'no_target_zone'
    best = None
    for s in stops:
        sp = s['bottom'] - BUFFER * atr
        for t in targets:
            rr = (t['bottom'] - ref) / (ref - sp)
            if rr < RR or (rr_max is not None and rr > rr_max):
                continue
            key = (min(s['strength'], t['strength']), -t['bottom'], rr)
            if best is None or key > best[0]:
                best = (key, s, t, sp, rr)
    if best is None:
        return None, 'rr_below_1.5'
    _, s, t, sp, rr = best
    later = [z for z in above if z['bottom'] > t['top'] and z['bottom'] <= ref + T2_ATR * atr]
    t2 = later[0] if later else None
    return dict(stop=sp, stop_zone=s, t1=t['bottom'], t1_zone=t, t2=t2['bottom'] if t2 else None,
                t2_zone=t2, rr=rr, strength=min(s['strength'], t['strength']), atr=atr, ref=ref), None


def harmonic_plan(zone_list, ref, atr, x, a, d, window=(STOP_MIN, STOP_MAX)):
    """Textbook Harmonics inside the common frame: T1 = 38.2% of AD from D, T2 = 61.8%.
    Stop = the strongest >= 2 zone between X and the entry, else X; reward/risk >= RR."""
    if not (x < ref and a > d):
        return None, 'bad_points'
    t1, t2 = d + 0.382 * (a - d), d + 0.618 * (a - d)
    if not t1 > ref:
        return None, 'no_target_zone'
    ok = lambda sp: window[0] * atr <= ref - sp <= window[1] * atr
    stops = [z for z in zone_list if z['bottom'] >= x and z['top'] < ref and z['strength'] >= 2
             and ok(z['bottom'] - BUFFER * atr)]
    if stops:
        s = max(stops, key=lambda z: (z['strength'], z['bottom']))
        sp = s['bottom'] - BUFFER * atr
    else:
        s, sp = dict(bottom=x, top=x, strength=1, families=['harmonic'], sources=['X']), x - BUFFER * atr
        if not ok(sp):
            return None, 'no_stop_zone'
    rr = (t1 - ref) / (ref - sp)
    if rr < RR:
        return None, 'rr_below_1.5'
    zone = lambda p: dict(bottom=p, top=p, strength=1, families=['harmonic'], sources=['AD'])
    return dict(stop=sp, stop_zone=s, t1=t1, t1_zone=zone(t1), t2=t2, t2_zone=zone(t2), rr=rr,
                strength=s['strength'], atr=atr, ref=ref), None


def max_entry(plan):
    return (plan['t1'] + RR * plan['stop']) / (1 + RR)


def enter(bars, r, plan, mode):
    """Fill for an entry mode after reaction bar r: (index, price) or (None, reason)."""
    e = r + 1
    if e >= len(bars):
        return None, 'no_data'
    o = bars[e]['open']
    if o <= plan['stop']:
        return None, 'gap_below_stop'
    if mode == 'open':
        return (e, o), None
    cap = max_entry(plan)
    if o <= cap:
        return (e, o), None
    days = 1 if mode == 'limit1' else 3
    for d in range(e, min(len(bars), e + days)):
        b = bars[d]
        if d > e and b['open'] <= cap:
            return (d, b['open']), None
        if b['low'] <= cap:
            return (d, cap), None
        if b['close'] < plan['stop']:
            break
    return None, 'unfilled'


def simulate(bars, e, entry, plan, exit_mode, confirm=1, max_hold=MAX_HOLD):
    """Walk from fill bar e. Returns dict(ret, how, held, first, capped) or None (history ends)."""
    if exit_mode == 'H':
        return simulate_half(bars, e, entry, plan, max_hold)
    t2 = plan['t2']
    runner_ok = exit_mode in ('B', 'C') and t2 is not None
    if not runner_ok:
        legs = [dict(w=1.0, target=plan['t1'], runner=False)]
    elif exit_mode == 'B':
        legs = [dict(w=1.0, target=None, runner=True)]
    else:
        legs = [dict(w=0.5, target=plan['t1'], runner=False), dict(w=0.5, target=None, runner=True)]
    for leg in legs:
        leg.update(stop=plan['stop'], below=0, sell_open=None, done=None)
    fills, first = [], None
    last = e + max_hold
    if last >= len(bars):
        return None
    top1 = plan['t1_zone']['top']
    for d in range(e, last + 1):
        b = bars[d]
        for leg in legs:
            if leg['done']:
                continue
            if leg['sell_open'] and d > e:
                fills.append((leg['w'], b['open']))
                leg['done'] = leg['sell_open']
                first = first or leg['done']
                continue
            t = leg['target']
            if t is not None:
                price = b['open'] if d > e and b['open'] >= t else t if b['high'] >= t else None
                if price is not None:
                    fills.append((leg['w'], price))
                    leg['done'] = 'target2' if leg.get('raised') else 'target'
                    first = first or leg['done']
                    continue
            if leg['sell_open']:
                continue
            leg['below'] = leg['below'] + 1 if b['close'] < leg['stop'] else 0
            if leg['below'] >= confirm:
                leg['sell_open'] = 'stop' if not leg.get('raised') else 'raised_stop'
                continue
            if leg['runner'] and b['high'] >= plan['t1']:
                leg['runner'] = False
                new_stop = plan['t1_zone']['bottom'] - BUFFER * plan['atr']
                c = b['close']
                if c > top1 and c < t2 and (t2 - c) >= RR * (c - new_stop):
                    leg.update(stop=new_stop, target=t2, raised=True, below=0)
                else:
                    leg['sell_open'] = 'runner_sell'
        if all(leg['done'] for leg in legs):
            break
    capped = False
    for leg in legs:
        if not leg['done']:
            fills.append((leg['w'], bars[d]['close']))
            leg['done'] = 'time'
            first = first or 'time'
            capped = True
    gross = sum(w * p * (1 - COST) for w, p in fills)
    return dict(ret=gross / (entry * (1 + COST)) - 1, held=d - e, first=first, capped=capped,
                how='/'.join(leg['done'] for leg in legs))


def simulate_half(bars, e, entry, plan, max_hold=MAX_HOLD):
    """Exit H (2026-12-11): half at the T1 limit, half at the T2 limit (T1 when there is no T2); after
    the T1 fill the rest's stop moves up to the entry price. A close below the stop sells what is left
    at the next open; the close after max_hold sessions sells the rest. Same result shape as simulate."""
    last = e + max_hold
    if last >= len(bars):
        return None
    t2 = plan['t2'] if plan.get('t2') is not None else plan['t1']
    legs = [dict(w=0.5, t=plan['t1'], done=None), dict(w=0.5, t=t2, done=None)]
    stop, sell_open, fills, first, hit1 = plan['stop'], False, [], None, False
    for d in range(e, last + 1):
        b = bars[d]
        if sell_open:
            for leg in legs:
                if not leg['done']:
                    fills.append((leg['w'], b['open']))
                    leg['done'] = 'raised_stop' if hit1 else 'stop'
            first = first or ('raised_stop' if hit1 else 'stop')
            break
        for k, leg in enumerate(legs):
            if leg['done']:
                continue
            price = b['open'] if d > e and b['open'] >= leg['t'] else leg['t'] if b['high'] >= leg['t'] else None
            if price is not None:
                fills.append((leg['w'], price))
                leg['done'] = 'target' if k == 0 else 'target2'
                first = first or 'target'
        if legs[0]['done'] and not hit1:
            hit1 = True
            stop = max(stop, entry)
        if all(leg['done'] for leg in legs):
            break
        if b['close'] < stop:
            sell_open = True
    capped = False
    for leg in legs:
        if not leg['done']:
            fills.append((leg['w'], bars[d]['close']))
            leg['done'] = 'time'
            first = first or 'time'
            capped = True
    gross = sum(w * p * (1 - COST) for w, p in fills)
    return dict(ret=gross / (entry * (1 + COST)) - 1, held=d - e, first=first, capped=capped,
                how='/'.join(leg['done'] for leg in legs))
