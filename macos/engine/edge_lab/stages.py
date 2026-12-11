"""Stage study: run every buy candidate through Stage 0-5 and manage the trade.

Design: claude.ai Stage design doc (2026-12-09). All thresholds are fixed in RULES
before any result is seen; changing them after a run starts a new study.

Stage 0 context grade (never gates) -> 1 signal -> 2 location + reward/risk ->
3 reaction bar -> 4 entry on a break of the reaction bar's high -> 5 management.
Decisions use the session's close; actions happen in later sessions.
"""
from dataclasses import dataclass, field, asdict
import math

from .price_map import TickerMap, zones, containing

RULES = dict(
    # stage-v3 (2026-12-10, user decision after the S&P 500 rescore and the S&P 600 check):
    # plan = edge_lab.planning (evidence zones, stop 0.5-2 ATR, first strong target, R:R >= 1.5),
    # entry = the session after the reaction bar (open if <= max entry, else a 1-day limit there),
    # exit = a close below the stop sells at the next open, T1 limit sells everything, 60-session cap.
    # Per-strategy limits, entry and exit modes come from edge_lab.operating (defaults, or the
    # combination applied on the app's III page for signals from that day on).
    # stage-v3.1 (2026-12-10, user decision after edge_lab.more_trades): Discount 50/200 and their touch
    # variants wait 15 sessions for the reaction bar (more trades, same or better per trade); Swing keeps 10.
    # stage-v3.2 (2026-12-11, user decision after edge_lab.plan_study): Discount 200 and Swing AVWAP use the
    # structural stop (planning.structural_plan) and exit H by default (operating.DEFAULTS).
    version='stage-v3.2', plan='v3',
    # stage-v2 (2026-12-09, the one development revision): exit = initial stop or 20 sessions.
    exit_mode='stop_20d', hold_days=60,
    stop_buffer_atr=0.5, required_rr=1.5,  # 2026-12-10: relaxed from 2.0 (user decision)
    reaction_window=10, trigger_window=3,
    reaction_windows={'Discount 50': 15, 'Discount 200': 15, 'Discount 50 터치': 15, 'Discount 200 터치': 15},
    reaction_volume=1.2, reaction_close_position=0.6, volume_average=20,
    rsi_floor=30.0,
    t1_time_stop=20, max_hold=40,
    cost_bps=10,
    score_lookback=10, adx_floor=20.0,
)
# stage-v2.1 as it ran in the app until 2026-12-10 (comparison rows in edge_lab.rescore).
REVERSAL = ('Discount 50', 'Discount 200', 'Discount 50 터치', 'Discount 200 터치', 'Harmonics')
TREND = ('Swing AVWAP',)
V2 = dict(RULES, version='stage-v2.1', plan='v2', hold_days=20, reaction_windows={})
MAX_REACTION = max([RULES['reaction_window'], *RULES['reaction_windows'].values()])


def reaction_window(strategy, rules=RULES):
    """Sessions a signal of `strategy` waits for its reaction bar."""
    return (rules.get('reaction_windows') or {}).get(strategy, rules['reaction_window'])


@dataclass
class Episode:
    ticker: str
    strategy: str
    signal: int
    session: str
    grade: str = None
    outcome: str = 'signal'          # how far it got, or why it ended
    stage: int = 1
    strong: bool = False
    stop: float = None
    t1: float = None
    t2: float = None
    rr: float = None
    reaction: int = None
    trigger: float = None
    zone_low: float = None
    zone_high: float = None
    deadline: int = None
    entry_index: int = None
    entry_session: str = None
    entry: float = None
    max_entry: float = None
    exit_session: str = None
    ret: float = None
    r_multiple: float = None
    hold: int = None
    exit_reason: str = None
    score: int = None
    families: list = field(default_factory=list)
    support_sources: list = field(default_factory=list)
    target_sources: list = field(default_factory=list)
    note: str = None                 # stage-v3: why no plan / why the entry did not fill


class TickerData:
    """Everything the stage engine reads for one ticker, computed once and causally."""

    def __init__(self, ticker, bars, market=None, harmonic_states=None):
        from engine import Bar
        from supplemental import series, ema
        self.ticker = ticker
        self.bars = bars
        self.dates = [b['date'] for b in bars]
        self.index = {d: i for i, d in enumerate(self.dates)}
        objs = [Bar(**{k: b[k] for k in ('date', 'open', 'high', 'low', 'close', 'volume')}) for b in bars]
        self.objs = objs
        s = series(objs)
        closes = [b['close'] for b in bars]
        s['EMA50'] = ema(closes, 50)
        s['EMA89'] = ema(closes, 89)
        self.s = s
        vols = [b['volume'] for b in bars]
        n = RULES['volume_average']
        self.vol_avg = [None if i < n else sum(vols[i - n:i]) / n for i in range(len(vols))]
        self.map = TickerMap(bars, s['EMA21'], s['EMA50'], s['EMA89'])
        self.market = market or {}
        self.harmonic_states = harmonic_states or {}

    # ---- Stage 0 ----
    def trend(self, i):
        a, b, c = self.s['EMA21'][i], self.s['EMA50'][i], self.s['EMA89'][i]
        if None in (a, b, c):
            return 'unknown'
        return 'up' if a > b > c else 'down' if a < b < c else 'mixed'

    def grade(self, i):
        market = self.market.get(self.dates[i], 'neutral')
        trend = self.trend(i)
        if market == 'favorable' and trend == 'up':
            return 'A'
        if market == 'hostile' and trend == 'down':
            return 'C'
        return 'B'

    # ---- supplementary score (never gates) ----
    def score(self, i):
        s = self.s
        def val(name, k=i):
            return s[name][k] if 0 <= k < len(s[name]) else None
        fam = []
        votes = 0
        if val('RSI') is not None and val('RSI') > 50:
            votes += 1
        if val('Stochastic') is not None and val('D') is not None and val('Stochastic') > val('D'):
            votes += 1
        if val('MACD') is not None and val('MACD_signal') is not None and val('MACD') > val('MACD_signal'):
            votes += 1
        if votes >= 2:
            fam.append('momentum')
        cmf, cmf3 = val('CMF'), val('CMF', i - 3)
        obv, obv_ema = val('OBV'), val('OBV_ema')
        if (cmf is not None and cmf3 is not None and cmf > 0 and cmf > cmf3) or \
                (obv is not None and obv_ema is not None and obv > obv_ema):
            fam.append('money_flow')
        adx = val('ADX')
        if adx is not None and adx >= RULES['adx_floor'] and None not in (val('EMA21'), val('EMA50')) \
                and val('EMA21') > val('EMA50'):
            fam.append('trend')
        if self.harmonic_states.get(self.dates[i]) == 'bullish':
            fam.append('pattern')
        if self.bullish_divergence(i):
            fam.append('divergence')
        return len(fam), fam

    def bullish_divergence(self, i):
        from supplemental import divergence
        start = max(0, i - 90)
        window = self.objs[start:i + 1]
        for name in ('RSI', 'Stochastic', 'MACD', 'CMF', 'OBV'):
            values = self.s[name][start:i + 1]
            if any(d['vote'] == 'buy' for d in divergence(window, values)):
                return True
        return False

    # ---- helpers ----
    def atr(self, i):
        v = self.s['ATR'][i - 1] if i >= 1 else None
        return v if v is not None and v > 0 else None

    def rsi(self, i):
        return self.s['RSI'][i]


def strategy_zone(data, signal, i, atr):
    """Support zone and its strategy levels for one signal, or None."""
    b = data.bars[i]
    strategy = signal['strategy']
    if strategy.startswith('Discount'):
        top = signal.get('top')
        if top is None:
            return None
        # Undercut zone: from the signal bar's low up to the broken N-day low.
        return dict(bottom=b['low'], top=max(top, b['low']), levels=[('Discount top', top)],
                    kind='reversal')
    if strategy == 'Harmonics':
        lo, hi = signal.get('prz_low'), signal.get('prz_high')
        if lo is None or hi is None:
            return None
        return dict(bottom=lo, top=hi, levels=[('PRZ low', lo), ('PRZ high', hi)], kind='reversal')
    if strategy == 'Swing AVWAP':
        vwap = signal.get('vwap')
        if vwap is None:
            return None
        return dict(bottom=None, top=None, levels=[('AVWAP', vwap)], kind='trend')
    return None


def locate(data, signal, i, rules=RULES):
    """Stage 2 at the close of session i. Returns a plan dict or (None, reason)."""
    atr = data.atr(i)
    if atr is None:
        return None, 'no_atr'
    sz = strategy_zone(data, signal, i, atr)
    if sz is None:
        return None, 'no_strategy_level'
    close = data.bars[i]['close']
    levels = data.map.levels(i, sz['levels'])
    zone_list = zones(levels, atr)
    if sz['kind'] == 'trend':
        if data.trend(i) == 'down':
            return None, 'trend_down'
        hits = containing([z for z in zone_list if 'strategy' in z['families']], sz['levels'][0][1], atr, pad=0)
        if not hits:
            return None, 'no_confluence'
        support = hits[0]
        bottom, top, strong = support['bottom'], support['top'], True
        sources = support['sources']
    else:
        bottom, top = sz['bottom'], sz['top']
        others = [z for z in zone_list if z['bottom'] - rules['stop_buffer_atr'] * atr <= top
                  and z['top'] + rules['stop_buffer_atr'] * atr >= bottom]
        others = [z for z in others if set(z['families']) - {'strategy'}]
        strong = bool(others)
        sources = [n for n, _ in sz['levels']] + [s for z in others for s in z['sources']]
    stop = bottom - rules['stop_buffer_atr'] * atr
    if not stop < close:
        return None, 'close_below_stop'
    # Reversal setups are bought only after reclaiming the zone, so the zone top is the
    # reference entry for targets and reward/risk; trend setups use the close.
    ref = close if sz['kind'] == 'trend' else max(close, top)
    resist = sorted((z for z in zone_list if z['bottom'] > ref and 'strategy' not in z['families']),
                    key=lambda z: z['bottom'])
    ext = sorted(e for e in data.map.extensions(i) if e > ref)
    targets = [(z['bottom'], z['sources']) for z in resist] + [(e, ['Fib extension']) for e in ext[:1]]
    targets.sort(key=lambda t: t[0])
    if not targets:
        return None, 'no_target'
    t1, t1_sources = targets[0]
    rr = (t1 - ref) / (ref - stop)
    if rr < rules['required_rr']:
        return None, 'rr_below_2'
    later = [t for t, _ in targets[1:] if t > t1]
    t2 = later[0] if later else None
    return dict(stop=stop, t1=t1, t2=t2, rr=rr, strong=strong, support_sources=sources,
                target_sources=t1_sources, zone_top=top, atr=atr), None


def is_reaction(data, signal, plan, d, signal_rsi, rules=RULES):
    b, prev = data.bars[d], data.bars[d - 1]
    span = b['high'] - b['low']
    if span <= 0:
        return False
    position = (b['close'] - b['low']) / span
    shape = b['close'] > prev['high'] or (b['close'] > b['open'] and position >= rules['reaction_close_position'])
    if not shape:
        return False
    avg = data.vol_avg[d]
    clv = ((b['close'] - b['low']) - (b['high'] - b['close'])) / span
    if not rules.get('skip_volume'):
        if avg is None or avg <= 0 or b['volume'] < rules['reaction_volume'] * avg or clv <= 0:
            return False
    if signal['strategy'] in REVERSAL and not rules.get('skip_rsi'):
        rsi = data.rsi(d)
        if rsi is None or signal_rsi is None or not (rsi > rules['rsi_floor'] and rsi > signal_rsi):
            return False
    if signal['strategy'].startswith('Discount') and not rules.get('skip_reclaim'):
        if not b['close'] > signal['top']:
            return False
    return True


def _apply(ep, plan):
    ep._plan = plan
    ep.stop, ep.t1, ep.t2, ep.rr = plan['stop'], plan['t1'], plan['t2'], plan['rr']
    ep.strong = plan['strength'] >= 3
    ep.zone_low, ep.zone_high = plan['stop_zone']['bottom'], plan['stop_zone']['top']
    ep.support_sources = list(dict.fromkeys(plan['stop_zone']['sources']))
    ep.target_sources = list(dict.fromkeys(plan['t1_zone']['sources']))


def run_episode_v3(data, signal, rules=RULES, live=False):
    """stage-v3. 1 signal -> 2 a plan exists at the signal close (shown, not a gate: the trade is
    planned at the reaction bar, as tested) -> 3 the first reaction bar within 10 sessions (15 for
    Discount 50/200 and the touch variants, stage-v3.1), the
    strategy's limits and a plan at its close -> 4 the next session: buy at the open when it is at or
    under the max entry, else a limit there for that session -> 5 exit A."""
    from . import operating, plans
    from .planning import blocked, plan_at
    i, bars = signal['index'], data.bars
    ep = Episode(data.ticker, signal['strategy'], i, data.dates[i], grade=data.grade(i))
    cfg = rules.get('config') or (operating.config_at(signal['strategy'], data.dates[i]) if live
                                  else operating.default(signal['strategy']))
    ep._config = cfg
    f, window = operating.limits(cfg)
    p2, why2 = plan_at(data, signal, i, window=window, mode=cfg.get('plan', 'zone'))
    ep._p2 = p2
    if p2 is not None:
        ep.stage = 2
        _apply(ep, p2)
        ep.max_entry = plans.max_entry(p2)
    else:
        ep.note = why2
    window_end = i + reaction_window(signal['strategy'], rules)
    last = min(len(bars) - 1, window_end)
    if last < window_end and not live:
        ep.outcome = 'incomplete'
        return ep
    rsi0 = data.rsi(i)
    for d in range(i + 1, last + 1):
        if not is_reaction(data, signal, None, d, rsi0, rules):
            continue
        ep.reaction = d
        why = ('filter:grade' if not operating.grade_ok(cfg, ep.grade) else
               'filter:rsi' if not operating.rsi_ok(cfg, rsi0) else blocked(data, signal, d, f) if f else None)
        p3 = None
        if why is None:
            p3, why = plan_at(data, signal, d, f, window=window, mode=cfg.get('plan', 'zone'))
            if p3 is not None:
                why = operating.plan_ok(cfg, p3)
                if why:
                    p3 = None
        ep._p3 = p3
        if p3 is None:
            ep.outcome, ep.note = 'reaction_fail', why
            return ep
        ep.stage = 3
        _apply(ep, p3)
        ep.note = None
        ep.max_entry = ep.trigger = plans.max_entry(p3)
        days = 3 if cfg['entry'] == 'limit3' else 1
        ep.deadline = d + days
        if d + 1 >= len(bars):
            ep.outcome = 'watching' if live else 'incomplete'
            return ep
        got, why = plans.enter(bars, d, p3, cfg['entry'])
        if got is None:
            if why == 'unfilled' and d + days >= len(bars):  # the limit is still working
                ep.outcome = 'watching' if live else 'incomplete'
                return ep
            ep.outcome, ep.note = 'missed', why
            return ep
        e, price = got
        ep.stage = 4
        ep.entry_index, ep.entry_session, ep.entry = e, data.dates[e], price
        ep.outcome = 'entered'
        manage_v3(data, ep, operating.exit_plan(cfg, p3), rules, cfg['exit'])
        if live and ep.outcome == 'open_at_end':
            ep.outcome = 'holding'
        return ep
    if live and last < window_end:
        ep.outcome = 'watching'
        now, why = plan_at(data, signal, last, window=window, mode=cfg.get('plan', 'zone'))  # show today's plan while waiting
        if now is not None:
            ep.stage = 2
            _apply(ep, now)
            ep.max_entry, ep.note = plans.max_entry(now), None
        elif ep.stop is None:
            ep.note = why
    else:
        ep.outcome = 'expired'
    return ep


FIRST = {'target': 't1', 'target2': 't2', 'stop': 'stop', 'raised_stop': 'stop', 'runner_sell': 't1', 'time': 'time'}


def manage_v3(data, ep, plan, rules=RULES, exit_mode='A'):
    """Exit A: a close below the stop sells at the next open, T1 limit sells everything,
    sell at the close after 60 sessions. Ends 'open_at_end' while the history runs out first."""
    from . import plans
    bars, e = data.bars, ep.entry_index
    room = len(bars) - 1 - e
    res = plans.simulate(bars, e, ep.entry, plan, exit_mode, max_hold=min(plans.MAX_HOLD, room))
    if res is None or (res['capped'] and room < plans.MAX_HOLD):
        ep.outcome = 'open_at_end'
        return
    x = e + res['held']
    ep.exit_session, ep.hold, ep.ret = data.dates[x], res['held'] + 1, res['ret']
    ep.exit_reason = FIRST.get(res['first'], res['first'])
    ep.r_multiple = (ep.ret * ep.entry) / (ep.entry - ep.stop) if ep.entry > ep.stop else None


def run_episode(data, signal, rules=RULES, live=False):
    if rules.get('plan') == 'v3':
        return run_episode_v3(data, signal, rules, live)
    return run_episode_v2(data, signal, rules, live)


def run_episode_v2(data, signal, rules=RULES, live=False):
    """Stages 1-4 for one buy candidate on session index i, then management.

    live=True evaluates up to the last available session instead of requiring the
    full reaction window: an unfinished episode ends as 'watching' (stage 2 or 3,
    with the trigger price when one is set) and an open trade as 'holding'.
    """
    i = signal['index']
    ep = Episode(data.ticker, signal['strategy'], i, data.dates[i], grade=data.grade(i))
    plan, why = locate(data, signal, i, rules)
    if plan is None:
        ep.outcome = f'stage2_fail:{why}'
        return ep
    if rules.get('require_strong') and not plan['strong']:
        ep.outcome = 'stage2_fail:not_strong'
        return ep
    ep.stage = 2
    ep.stop, ep.t1, ep.t2, ep.rr, ep.strong = plan['stop'], plan['t1'], plan['t2'], plan['rr'], plan['strong']
    ep.support_sources, ep.target_sources = plan['support_sources'], plan['target_sources']
    ep.max_entry = (plan['t1'] + 2 * plan['stop']) / 3
    ep.zone_low, ep.zone_high = plan['stop'] + rules['stop_buffer_atr'] * plan['atr'], plan['zone_top']
    signal_rsi = data.rsi(i)
    window_end = i + rules['reaction_window']
    last = min(len(data.bars) - 1, window_end)
    if last < window_end and not live:
        ep.outcome = 'incomplete'
        return ep
    trigger = deadline = None
    for d in range(i + 1, last + 1):
        b = data.bars[d]
        if trigger is not None:
            if b['high'] > trigger:
                price = max(b['open'], trigger)
                ep.stage = 4
                if price > ep.max_entry:
                    ep.outcome = 'missed'
                    ep.entry_index, ep.entry = d, price
                    return ep
                ep.entry_index, ep.entry_session, ep.entry = d, data.dates[d], price
                ep.outcome = 'entered'
                manage(data, ep, rules)
                if live and ep.outcome == 'open_at_end':
                    ep.outcome = 'holding'
                return ep
            if d >= deadline:
                trigger = None
                ep.stage = 2
        if b['close'] < ep.stop:
            ep.outcome = 'invalidated'
            return ep
        if trigger is None and is_reaction(data, signal, plan, d, signal_rsi, rules):
            ep.stage = 3
            ep.reaction = d
            trigger = b['high']
            deadline = min(d + rules['trigger_window'], window_end)
            if deadline == d:
                trigger = None
    ep.trigger, ep.deadline = trigger, deadline if trigger is not None else None
    ep.outcome = 'watching' if last < window_end else 'expired'
    return ep


def manage(data, ep, rules=RULES):
    """Stage 5. exit_mode 'stop_20d' (stage-v2): initial stop or close of the 20th session.
    exit_mode 'targets' (stage-v1): half at T1 then breakeven, rest at T2 or EMA21 break, time stops."""
    if rules.get('exit_mode') == 'stop_20d':
        return manage_stop_hold(data, ep, rules)
    bars, ema21 = data.bars, data.s['EMA21']
    cost = rules['cost_bps'] / 10000
    entry, stop = ep.entry, ep.stop
    remaining, fills, t1_hit = 1.0, [], False
    e = ep.entry_index
    exit_next_open = False
    for d in range(e, len(bars)):
        b = bars[d]
        held = d - e + 1
        if exit_next_open and d > e:
            fills.append((remaining, b['open'])); remaining = 0
            ep.exit_reason = 'ema21_trail'
        else:
            # gap through the stop on a later session exits at the open
            if d > e and b['open'] <= stop:
                fills.append((remaining, b['open'])); remaining = 0
                ep.exit_reason = 'stop' if not t1_hit else 'breakeven'
            elif b['low'] <= stop:
                fills.append((remaining, stop)); remaining = 0
                ep.exit_reason = 'stop' if not t1_hit else 'breakeven'
            else:
                if not t1_hit and b['high'] >= ep.t1:
                    price = max(b['open'], ep.t1) if d > e else ep.t1
                    fills.append((0.5, price)); remaining = 0.5
                    t1_hit, stop = True, max(stop, entry)
                if t1_hit and ep.t2 is not None and b['high'] >= ep.t2 and remaining:
                    price = max(b['open'], ep.t2) if d > e else ep.t2
                    fills.append((remaining, price)); remaining = 0
                    ep.exit_reason = 't2'
                if remaining:
                    if not t1_hit and held >= rules['t1_time_stop']:
                        fills.append((remaining, b['close'])); remaining = 0
                        ep.exit_reason = 'time'
                    elif t1_hit and held >= rules['max_hold']:
                        fills.append((remaining, b['close'])); remaining = 0
                        ep.exit_reason = 'time'
                    elif t1_hit and ema21[d] is not None and b['close'] < ema21[d]:
                        exit_next_open = True
        if not remaining:
            ep.exit_session = data.dates[d]
            ep.hold = d - e + 1
            gross = sum(w * p * (1 - cost) for w, p in fills)
            ep.ret = gross / (entry * (1 + cost)) - 1
            ep.r_multiple = (sum(w * p for w, p in fills) - entry) / (entry - ep.stop)
            return
    ep.outcome = 'open_at_end'


def manage_stop_hold(data, ep, rules=RULES):
    bars, cost = data.bars, rules['cost_bps'] / 10000
    e = ep.entry_index
    for d in range(e, len(bars)):
        b, held = bars[d], d - e + 1
        price = None
        if d > e and b['open'] <= ep.stop:
            price, ep.exit_reason = b['open'], 'stop'
        elif b['low'] <= ep.stop:
            price, ep.exit_reason = ep.stop, 'stop'
        elif held >= rules['hold_days']:
            price, ep.exit_reason = b['close'], 'time'
        if price is not None:
            ep.exit_session, ep.hold = data.dates[d], held
            ep.ret = price * (1 - cost) / (ep.entry * (1 + cost)) - 1
            ep.r_multiple = (price - ep.entry) / (ep.entry - ep.stop)
            return
    ep.outcome = 'open_at_end'


def simulate_plan(data, i, rules=RULES):
    """Baseline trade: enter next open on a random session i with the same map rules.

    Support = the nearest zone at or below the close (any families); same stop,
    targets and management. Returns (ret, hold) or None when no plan exists.
    """
    atr = data.atr(i)
    if atr is None or i + 1 >= len(data.bars):
        return None
    close = data.bars[i]['close']
    zone_list = zones(data.map.levels(i), atr)
    below = [z for z in zone_list if z['bottom'] < close]
    above = sorted([z['bottom'] for z in zone_list if z['bottom'] > close]
                   + [e for e in data.map.extensions(i) if e > close][:1])
    if not below or not above:
        return None
    stop = max(z['bottom'] for z in below) - rules['stop_buffer_atr'] * atr
    if not stop < data.bars[i + 1]['open']:
        return None
    ep = Episode(data.ticker, 'random', i, data.dates[i], stop=stop, t1=above[0],
                 t2=above[1] if len(above) > 1 else None)
    ep.entry_index, ep.entry = i + 1, data.bars[i + 1]['open']
    if not ep.t1 > ep.entry:
        return None
    manage(data, ep, rules)
    return None if ep.ret is None else (ep.ret, ep.hold)


def fixed_hold(data, i, horizon=20, cost_bps=10):
    """Old yardstick: buy bar i open (i = entry session), sell horizon sessions later."""
    from .outcomes import forward_return
    return forward_return(data.bars, i - 1, horizon, cost_bps)


def as_row(ep):
    return asdict(ep)
