"""Stage v3 view for one ticker at its latest session (used by the app's analysis document).

Reads only the supplied bars (and an optional SPY history for the Stage 0 grade),
rebuilds each strategy's latest buy candidate with the production rule modules,
and runs it through edge_lab.stages in live mode. Research display only: it never
emits alerts or orders and does not change any primary signal.
"""
from dataclasses import asdict
import json
from pathlib import Path

from .stages import MAX_REACTION, RULES, TickerData, reaction_window, run_episode

LOOKBACK = MAX_REACTION + RULES['hold_days'] + 5
VALIDATION = ('S&P 600 소형주 확인(2026-12-10, 같은 종목 무작위 진입 대비): Discount 50 +1.0%p, '
              'Discount 200 +0.7%p, Swing AVWAP(변동성 3% 이상) +0.7%p, 터치 +0.2~0.4%p. 이미 본 자료로 고른 규칙이라 '
              '실시간 기록으로 다시 확인해야 합니다. Harmonics는 무작위 이하라 참고 표시만. 연구용 참고 정보입니다.')
PRINCIPLES = [
    '0 환경: 시장(SPY 200일선·EMA21/50)과 종목 EMA21/50/89 배열로 A·B·C 등급. 막지 않고 비중만 조절',
    '1 신호: Discount 50/200, Swing AVWAP, Harmonics의 매수 후보',
    '2 자리: 근거 2개 이상 겹친 손절 구간(0.5~2 ATR 아래)과 첫 강한 목표 구간, 손익비 1.5:1 이상. '
    'Discount 200·Swing AVWAP은 구조 손절(디스카운트 구간 바닥 / AVWAP 기준 저점 − 0.25 ATR)과 손익비 1.5 이상 첫 저항',
    '3 반응: 15거래일(Swing AVWAP은 10거래일) 안에 반전 봉 + 거래량 20일 평균 1.2배 이상(역추세형은 RSI 회복, Discount는 박스 상단 회복). '
    'Discount는 반응 봉 거래량 1.5배 미만, Swing AVWAP은 ATR이 가격의 3% 이상일 때만',
    '4 진입: 반응 봉 다음 날 장 시작 예약 매수. 시가가 매수 상한 이하면 시가, 넘으면 상한 지정가(당일만)',
    '5 관리: 종가가 손절선 아래면 다음 날 시가 매도 · 1차 목표 지정가 전부 매도 · 최대 60거래일 '
    '(Discount 200·Swing AVWAP은 1차 목표 절반 · 2차 목표 절반, 1차 뒤 손절을 매수가로)',
]
STATUS = {
    'watching': '관찰 중',
    'holding': '보유 중(가상)',
    'entered': '청산 완료',
    'missed': '놓침 · 매수 상한까지 내려오지 않음',
    'reaction_fail': '반응 봉 뒤 조건 미달',
    'invalidated': '무효 · 손절선 아래 종가',
    'expired': '만료 · 기간 안에 반응 봉 없음',
}
REASON = {
    'no_stop_zone': '손절 근거 구간 없음(0.5~2 ATR 아래, 근거 2개 이상)',
    'no_target_zone': '위쪽 목표 구간 없음',
    'rr_below_1.5': '손익비 1.5 미만',
    'no_atr': 'ATR 자료 부족',
    'bad_points': '패턴 꼭짓점 정보 없음',
    'gap_below_stop': '시가가 손절선 아래(갭하락)',
    'unfilled': '매수 상한까지 내려오지 않음',
    'no_data': '다음 거래일 자료 없음',
    'filter:reaction_volume_max': '반응 봉 거래량이 1.5배 이상(이 전략엔 불리)',
    'filter:atr_pct_min': '변동성(ATR)이 가격의 3% 미만',
    'filter:grade': '환경 등급이 적용 규칙 밖',
    'filter:rsi': '신호일 RSI가 적용 규칙 밖',
    'rr_below_2': '손익비 2 미만(적용 규칙)',
    'weak_target': '목표 근거 3개 미만(적용 규칙)',
}
ENTRY_TEXT = {
    'limit1': '시가 ≤ {cap}면 시가, 아니면 {cap} 지정가(당일)',
    'limit3': '시가 ≤ {cap}면 시가, 아니면 {cap} 지정가(3거래일)',
    'open': '장 시작 시장가 예약 매수(상한 없음)',
}
EXIT_TEXT = {'A': '1차 목표 지정가 전부', 'B': '1차 목표 위 마감 시 2차 목표까지 보유', 'C': '절반 1차 목표 · 절반 보유',
             'H': '1차 목표 절반 · 2차 목표 절반, 1차 체결 뒤 남은 절반 손절은 매수가로'}


def rule_text(cfg, cap=None):
    """(entry, exit) wording of an operating config for the conditions and the buy card."""
    cfg = cfg or {}
    money = '—' if cap is None else f'${cap:,.2f}'
    entry = ENTRY_TEXT.get(cfg.get('entry', 'limit1'), '').format(cap=money)
    stop = '종가 손절 → 다음 날 시가 매도 · ' if cfg.get('stop', True) else '손절 없음 · '
    return entry, f"{stop}{EXIT_TEXT.get(cfg.get('exit', 'A'), '')} · 최대 {RULES['hold_days']}거래일"


def reason_text(code):
    return REASON.get(code, code) if code else None
STAGE2 = {
    'rr_below_2': '2단계 탈락 · 손익비 1.5 미만',
    'no_target': '2단계 탈락 · 위쪽 목표 없음',
    'no_confluence': '2단계 탈락 · AVWAP 근처에 겹친 지지 구간 없음',
    'trend_down': '2단계 탈락 · 종목 EMA 하락 배열',
    'no_atr': '2단계 탈락 · ATR 자료 부족',
    'no_strategy_level': '2단계 탈락 · 전략 가격 정보 없음',
    'close_below_stop': '2단계 탈락 · 종가가 손절선 아래',
}


def market_regime_from(path):
    try:
        from supplemental import ema, sma
        bars = json.loads(Path(path).read_text())['bars']
    except Exception:
        return None
    closes = [b['close'] for b in bars]
    e21, e50, s200 = ema(closes, 21), ema(closes, 50), sma(closes, 200)
    return {b['date']: ('hostile' if c < s else 'favorable' if a > m else 'neutral')
            for b, c, a, m, s in zip(bars, closes, e21, e50, s200) if s is not None}


TOUCH_GAP = 10  # sessions; equals the stage-v2 reaction window
TOUCH = ('Discount 50 터치', 'Discount 200 터치')


def rsi_bucket(rsi):
    """Signal-day RSI(14) in steps of ten: 'rsi:<30', 'rsi:30-40', 'rsi:40-50', 'rsi:50+'."""
    if rsi is None:
        return None
    return 'rsi:<30' if rsi < 30 else 'rsi:30-40' if rsi < 40 else 'rsi:40-50' if rsi < 50 else 'rsi:50+'


def all_signals(data, since=200):
    """Every buy candidate (Discount 50/200, Swing AVWAP, Harmonics) at or after index `since`.

    Uses the production rule modules unchanged. Laser is excluded by stage-v2.
    Also fills data.harmonic_states for the pattern family of the score.
    """
    from engine import calculate
    from discount_signals import evaluate as discount
    from signals import evaluate as swing
    found = []
    last_touch = {}
    for i, day in enumerate(discount(data.objs)):
        if i < since:
            continue
        for e in day['events']:
            if e['kind'] == 'BUY_CANDIDATE':
                found.append(dict(strategy=f"Discount {e['period']}", index=i, top=e['top'], bottom=e['bottom'],
                                  rsi=data.rsi(i)))
        # Research variant 'Discount N 터치': the low reaches the zone top (the previous N-day low),
        # any RSI. Touches within the reaction window of the last one belong to the same episode.
        for layer in day['layers']:
            top = layer.get('top')
            if top is None or not data.bars[i]['low'] <= top:
                continue
            name = f"Discount {layer['period']} 터치"
            if i - last_touch.get(name, -10**9) <= TOUCH_GAP:
                continue
            last_touch[name] = i
            found.append(dict(strategy=name, index=i, top=top, bottom=layer['bottom'], rsi=data.rsi(i)))
    for i, row in enumerate(swing(data.objs, calculate(data.objs))):
        if i >= since and row.get('event') == 'BUY_CANDIDATE':
            found.append(dict(strategy='Swing AVWAP', index=i, vwap=row.get('vwap')))
    try:
        from harmonics import timeline
        from harmonic_signals import evaluate as harmonic
        history = timeline(data.objs)
        data.harmonic_states = {b.date: h['state'] for b, h in zip(data.objs, history)}
        for i in range(max(since, 200), len(history)):
            r = harmonic(dict(status='valid', **history[i]), data.dates[i])
            if r['status'] == 'BUY_CANDIDATE':
                found.append(dict(strategy='Harmonics', index=i,
                                  prz_low=min(p['prz_low'] for p in r['patterns']),
                                  prz_high=max(p['prz_high'] for p in r['patterns']),
                                  xad=_xad(r['patterns'])))
    except Exception:
        pass
    return sorted(found, key=lambda s: (s['index'], s['strategy']))


def _xad(patterns):
    """X, A and D prices of the highest-scoring pattern (research: textbook Harmonics exits)."""
    try:
        best = max(patterns, key=lambda p: p.get('score', 0))
        pts = {p['label']: p['price'] for p in best['points']}
        return pts['X'], pts['A'], pts['D']
    except (KeyError, ValueError, TypeError):
        return None


def latest_signals(data, since):
    """Latest buy candidate per strategy at or after index `since`."""
    found = {s['strategy']: s for s in all_signals(data, since)}
    return [v for k, v in sorted(found.items())]


def describe(ep, data):
    if ep.outcome.startswith('stage2_fail'):
        return STAGE2.get(ep.outcome.split(':')[1], '2단계 탈락')
    text = STATUS.get(ep.outcome, ep.outcome)
    if ep.outcome in ('reaction_fail', 'missed') and ep.note:
        text = f"{text} · {reason_text(ep.note)}"
    if ep.outcome == 'watching':
        left = ep.signal + reaction_window(ep.strategy) - (len(data.bars) - 1)
        if ep.trigger is not None:
            text = f'3단계 · 반응 봉 확인, 다음 거래일 장 시작 매수 (상한 ${ep.trigger:,.2f})'
        elif ep.stop is not None:
            text = f'2단계 · 반응 봉 대기 (남은 {left}거래일)'
        else:
            text = f'1단계 · 지금은 자리 미달({reason_text(ep.note)}) · 반응 봉 대기 (남은 {left}거래일)'
    return text


def next_sessions(last_date, count):
    """The next `count` NYSE sessions after last_date (weekdays when the calendar is unavailable)."""
    try:
        import market_calendar
        from datetime import date, timedelta
        start = date.fromisoformat(last_date)
        c = market_calendar.calendar()
        out = c.sessions_in_range((start + timedelta(days=1)).isoformat(), (start + timedelta(days=count * 2 + 10)).isoformat())
        return [str(x.date()) for x in out[:count]]
    except Exception:
        from datetime import date, timedelta
        d, out = date.fromisoformat(last_date), []
        while len(out) < count:
            d += timedelta(days=1)
            if d.weekday() < 5:
                out.append(d.isoformat())
        return out


def entry_window(ep, last_date, last_index):
    """Stage 3 → 4 (stage-v3): the next session's opening reservation. Buy at the open when it is at
    or under the cap (trigger = max_entry), else a limit at the cap for that session only."""
    left = max(1, ep.deadline - last_index)
    days = next_sessions(last_date, left)
    rr = (ep.t1 - ep.trigger) / (ep.trigger - ep.stop) if ep.trigger > ep.stop else None
    cfg = getattr(ep, '_config', None) or {}
    entry, exit_ = rule_text(cfg, ep.max_entry)
    return dict(trigger=ep.trigger, max_entry=ep.max_entry, stop=ep.stop, target=ep.t1, target2=getattr(ep, 't2', None), rr=rr,
                sessions_left=left, start=days[0] if days else None, until=days[-1] if days else None,
                mode=cfg.get('entry', 'limit1'), rule=f'{entry}. 산 뒤에는 {exit_}.')


FAMILY_NAME = {'vp': '거래량 분포(VP)', 'fib': '피보나치', 'ema': '이동평균(EMA)', 'swing': '스윙 고저점',
               'strategy': '전략 기준선', 'hl': '스윙 고저점', 'flip': '저항→지지 전환', 'pattern': '차트 패턴',
               'volume': '거래량 돌파', 'avwap': 'AVWAP', 'discount': 'Discount 구간', 'gap': '갭 하락 전 가격',
               'range': '프리미엄 방향 비율', 'harmonic': 'Harmonics', 'anchor': '신호 기준가'}


def _band(zone, kind):
    members = [dict(family=FAMILY_NAME.get(f, f), name=n, price=p) for f, n, p in zone.get('members', [])]
    return dict(low=zone['bottom'], high=zone['top'], kind=kind,
                families=[FAMILY_NAME.get(f, f) for f in zone['families']], members=members)


def clusters(data, ep, sig):
    """Support and resistance clusters at the latest session for the chart and its explanation.

    Same rule as Stage 2: levels from VP, Fibonacci, EMA 21/50/89, swing points and the
    strategy line, chained within 0.5 ATR, kept when at least two families agree.
    """
    plan = getattr(ep, '_plan', None)
    if plan is not None:  # stage-v3: the plan's own zones (stop, T1, T2)
        out = [_band(plan['stop_zone'], 'support'), _band(plan['t1_zone'], 'target')]
        if plan.get('t2_zone'):
            out.append(_band(plan['t2_zone'], 'resistance'))
        return dict(atr=plan['atr'], bands=out)
    from .price_map import zones
    from .stages import strategy_zone
    last = len(data.bars) - 1
    atr = data.atr(last)
    if atr is None or ep.stop is None:
        return None
    sz = strategy_zone(data, sig, ep.signal, data.atr(ep.signal) or atr) if sig else None
    found = zones(data.map.levels(last, sz['levels'] if sz else ()), atr)
    close = data.bars[-1]['close']
    lo, hi = ep.zone_low or ep.stop, ep.zone_high or ep.stop
    support = [z for z in found if z['bottom'] <= hi + 0.5 * atr and z['top'] >= lo - 0.5 * atr]
    resist = sorted((z for z in found if z['bottom'] > max(close, hi) and set(z['families']) - {'strategy'}),
                    key=lambda z: z['bottom'])[:2]
    out = []
    if support:
        z = max(support, key=lambda z: len(z['families']))
        out.append(_band(z, 'support'))
    elif ep.zone_low is not None:
        out.append(dict(low=lo, high=hi, kind='support', families=[], members=[
            dict(family='Stage 2 지지 구간', name=n, price=None) for n in dict.fromkeys(ep.support_sources or [])]))
    for k, z in enumerate(resist):
        out.append(_band(z, 'target' if k == 0 else 'resistance'))
    if ep.t1 is not None and not any(b['kind'] == 'target' and b['low'] - atr <= ep.t1 <= b['high'] + atr for b in out):
        out.append(dict(low=ep.t1, high=ep.t1, kind='target', families=[], members=[
            dict(family='1차 목표(신호일 기준)', name=n, price=ep.t1) for n in dict.fromkeys(ep.target_sources or [])]))
    return dict(atr=atr, bands=out)


def _cmf_held(objs):
    """Gap policy shared with the alerts: CMF is not read when the last 21 bars hold a price gap or no volume."""
    tail = objs[-21:]
    return any(b.volume <= 0 for b in tail) or any(
        objs[k].low > objs[k - 1].high or objs[k].high < objs[k - 1].low for k in range(max(1, len(objs) - 21), len(objs)))


def recent_divergences(data):
    """Divergences live at the latest bar (same detector and 90-bar window as the Stage v2 score).

    Uses supplemental.divergence: strict 3/3 pivots, confirmed 3 bars after the second pivot,
    expires ten bars later, voided once price breaks the second pivot. CMF is skipped while
    the gap policy holds it.
    """
    from supplemental import divergence
    start = max(0, len(data.objs) - 91)
    window = data.objs[start:]
    out = []
    for name in ('RSI', 'Stochastic', 'MACD', 'CMF', 'OBV'):
        if name == 'CMF' and _cmf_held(data.objs):
            continue
        for d in divergence(window, data.s[name][start:]):
            out.append(dict(indicator=name, vote=d['vote'], first=d['first'], second=d['second'],
                            confirmed=d['confirmed']))
    return out


def avwap_series(data, sessions=260, base_apt=20):
    """The single Dynamic AVWAP line, drawn like the TradingView indicator: each regime's curve
    starts at its anchor pivot and runs until the next anchor takes over (support = anchored
    at a swing low, resistance = at a swing high). Anchors and the decaying VWAP formula are
    the production engine's (engine.calculate, default settings)."""
    import math
    from engine import calculate
    bars, states = data.objs, calculate(data.objs)
    apt = math.floor(max(5, min(300, base_apt)) + .5)
    alpha = 1 - math.exp(-math.log(2) / apt)
    index = {b.date: i for i, b in enumerate(bars)}
    regimes = []  # (anchor date, price, label, direction, last index of the regime)
    for i, s in enumerate(states):
        if s.anchor_date is None:
            continue
        if regimes and regimes[-1][0] == s.anchor_date:
            regimes[-1][4] = i
        else:
            regimes.append([s.anchor_date, s.anchor_price, s.anchor_label, s.direction, i])
    first = max(0, len(bars) - sessions)
    out = []
    for day, price, label, direction, end in regimes:
        if end < first:
            continue
        kind = 'support' if direction == 1 else 'resistance'
        x = index[day]
        p, vol, pts = price * bars[x].volume, bars[x].volume, []
        for j in range(x, end + 1):
            b = bars[j]
            p = (1 - alpha) * p + alpha * ((b.high + b.low + b.close) / 3) * b.volume
            vol = (1 - alpha) * vol + alpha * b.volume
            if j >= first and vol > 0:
                pts.append(dict(date=b.date, value=round(p / vol, 4)))
        if pts:
            out.append(dict(kind=kind, anchor=day, price=round(price, 4), label=label or None, points=pts))
    return out


def discount_series(data, sessions=260):
    """Discount 50/200 zones per session from the production rule (discount_signals.evaluate):
    discount = [low − width·ATR, lowest low of the previous N sessions], premium = [highest high,
    highest high + width·ATR]. {period: [{date, low, high, premium_low, premium_high}]}."""
    from discount_signals import DiscountRules, evaluate
    width = DiscountRules().width_atr
    out = {}
    for day in evaluate(data.objs)[-sessions:]:
        for layer in day['layers']:
            if layer.get('top') is None:
                continue
            r = lambda x: round(x, 4)
            out.setdefault(str(layer['period']), []).append(dict(
                date=day['date'], low=r(layer['bottom']), high=r(layer['top']),
                premium_low=r(layer['premium_bottom']), premium_high=r(layer['premium_bottom'] + width * layer['atr'])))
    return out


def stage_view(bars, market_path=None, with_stats=False):
    """bars: list of dicts (date/open/high/low/close/volume), oldest first.

    with_stats adds 'stats': this ticker's own per-stage outcome rates over all of
    the supplied history (edge_lab.stage_stats), computed from the same signals.
    """
    if len(bars) < 220:
        return dict(status='missing', reason='Stage에 필요한 일봉 220개 미만', items=[],
                    principles=PRINCIPLES, validation=VALIDATION, version=RULES['version'])
    market = market_regime_from(market_path) if market_path else None
    data = TickerData('LIVE', bars, market or {})
    items = []
    best, signals_by_episode = {}, {}
    signals = all_signals(data, 200)
    start = max(200, len(bars) - LOOKBACK)
    for sig in (x for x in signals if x['index'] >= start):
        ep = run_episode(data, sig, live=True)
        # Repeated candidates are separate episodes; show the most advanced live one,
        # otherwise the latest finished one.
        rank = (ep.outcome in ('watching', 'holding'), ep.outcome == 'holding', ep.stage if ep.outcome in ('watching', 'holding') else 0, ep.signal)
        if sig['strategy'] not in best or rank > best[sig['strategy']][0]:
            best[sig['strategy']] = (rank, ep)
            signals_by_episode[id(ep)] = sig
    for _, ep in (best[k] for k in sorted(best)):
        row = {k: v for k, v in asdict(ep).items()
               if k in ('strategy', 'session', 'grade', 'outcome', 'stage', 'strong', 'stop', 't1', 't2', 'rr',
                        'entry_session', 'entry', 'max_entry', 'exit_session', 'ret', 'hold', 'exit_reason',
                        'trigger', 'support_sources', 'target_sources', 'zone_low', 'zone_high')}
        row['status_text'] = describe(ep, data)
        row['note'] = reason_text(ep.note)
        row['config'] = getattr(ep, '_config', None)
        sig = signals_by_episode.get(id(ep), {})
        if ep.outcome == 'watching' and ep.stop is None:
            # Stage 1 without a passing plan: still show support / target / resistance and a reference plan.
            from .planning import zone_map
            from .stages import _apply
            ref = zone_map(data, sig, len(bars) - 1) if sig else None
            if ref is not None:
                _apply(ep, ref)
                row.update(stop=ep.stop, t1=ep.t1, t2=ep.t2, rr=ep.rr, zone_low=ep.zone_low, zone_high=ep.zone_high,
                           support_sources=ep.support_sources, target_sources=ep.target_sources,
                           max_entry=(ep.t1 + 1.5 * ep.stop) / 2.5, reference_plan=True)
        row['reference'] = ({'AVWAP': sig.get('vwap')} if ep.strategy == 'Swing AVWAP' else
                            {f"{ep.strategy} 상단": sig.get('top')} if ep.strategy.startswith('Discount') else
                            {'PRZ': sig.get('prz_high')} if ep.strategy == 'Harmonics' else {})
        row['reaction_session'] = data.dates[ep.reaction] if ep.reaction is not None else None
        score, families = data.score(len(bars) - 1)
        row['score'], row['families'] = score, families
        row['clusters'] = clusters(data, ep, sig)
        if ep.outcome == 'watching' and ep.trigger is not None:
            row['entry_window'] = entry_window(ep, data.dates[-1], len(bars) - 1)
        if ep.outcome == 'holding':
            row['days_held'] = len(bars) - ep.entry_index
            row['unrealized'] = bars[-1]['close'] / ep.entry - 1
        items.append(row)
    items.sort(key=lambda r: r['session'], reverse=True)
    last = len(bars) - 1
    score, families = data.score(last)
    since = {d: last - i for i, d in enumerate(data.dates[-LOOKBACK - 5:], start=len(bars) - len(data.dates[-LOOKBACK - 5:]))}
    closes = [b['close'] for b in bars]
    trend_levels = {'EMA21': data.s['EMA21'][last], 'EMA50': data.s['EMA50'][last],
                    'SMA200': sum(closes[-200:]) / 200 if len(closes) >= 200 else None}
    view = dict(status='valid', session=data.dates[-1], market_known=bool(market), items=items,
                trend_levels=trend_levels,
                grade=data.grade(last), score=score, families=families, sessions_since=since,
                principles=PRINCIPLES, validation=VALIDATION, version=RULES['version'],
                divergences=recent_divergences(data), avwap=avwap_series(data),
                discount=discount_series(data))
    if with_stats:
        from .stage_stats import finish, finish_gauge, ticker_cases, ticker_stats
        from .gauge import Gauge, keys_of
        total = ticker_stats(data, signals, 200, gauge='events')
        votes = Gauge(data).votes(last)
        view['stats'] = dict(start=data.dates[200], end=data.dates[-1], stats=finish(total),
                             by_gauge=finish_gauge(total),
                             gauge=dict(votes=votes, keys=list(keys_of(votes))),
                             cases=ticker_cases(data, signals),
                             by_rsi=finish_gauge(total, split='_rsi'),
                             rsi=dict(today=data.rsi(last), signal={r['strategy']: signals_by_episode.get(id(ep), {}).get('rsi')
                                                                     for _, ep in best.values() for r in [asdict(ep)]}))
    return view


# ---- adapter for the app's analysis document (replaces the old decision_support stage) ----
STRATEGY_OF = {'swing': 'Swing AVWAP', 'discount_50': 'Discount 50', 'discount_200': 'Discount 200',
               'harmonics': 'Harmonics'}
GRADE_TEXT = {'A': 'A · 시장·종목 모두 우호', 'B': 'B · 중립', 'C': 'C · 시장·종목 모두 약세'}


def _names(sources):
    return ' · '.join(dict.fromkeys(sources or []))


def _money(x):
    return '—' if x is None else f'${x:,.2f}'


def _conditions(row, grade, session):
    """Per-stage rows {'0'..'5': {status, reason}}; status pass | fail | wait."""
    c = {'0': dict(status='pass', reason=f'환경 {GRADE_TEXT.get(grade, grade)} (막지 않고 비중만 조절)')}
    if row is None:
        c['1'] = dict(status='wait', reason='최근 30거래일 안에 이 전략의 매수 후보 없음')
        for k in '2345':
            c[k] = dict(status='wait', reason='1단계 신호 대기')
        return c
    c['1'] = dict(status='pass', reason=f"{row['session']} {row['strategy']} 매수 후보")
    out = row['outcome']
    if out.startswith('stage2_fail'):
        c['2'] = dict(status='fail', reason=STAGE2.get(out.split(':')[1], '2단계 탈락'))
        for k in '345':
            c[k] = dict(status='wait', reason='2단계 미통과')
        return c
    sup = _names(row.get('support_sources')) or '지지 구간'
    tgt = _names(row.get('target_sources')) or '저항'
    live = out in ('watching', 'holding')
    if row.get('reference_plan'):
        c['2'] = dict(status='wait', reason=f"참고 계획 · 지지 {sup} → 손절 {_money(row['stop'])} · 1차 목표 {_money(row['t1'])} "
                                             f"({tgt}) · 손익비 {row['rr']:.2f} · 기준({row.get('note') or '손익비 1.5'}) 미달")
    elif row.get('stop') is None:
        c['2'] = dict(status='wait' if live else 'fail',
                      reason=f"지금은 자리 미달 · {row.get('note') or '근거 구간 없음'} (반응 봉 날 다시 계산)")
    else:
        c['2'] = dict(status='pass', reason=f"손절 구간 {sup} → 손절 {_money(row['stop'])} · 1차 목표 {_money(row['t1'])}"
                                             f" ({tgt}) · 손익비 {row['rr']:.2f}")
    reacted = row.get('reaction_session')
    if reacted and out == 'reaction_fail':
        c['3'] = dict(status='fail', reason=f"{reacted} 반응 봉 · {row.get('note') or '조건 미달'}")
    elif reacted:
        c['3'] = dict(status='pass', reason=f"{reacted} 반응 봉 (거래량·종가 위치·회복·전략 제한 충족)")
    elif out == 'expired':
        c['3'] = dict(status='fail', reason=f"{reaction_window(row['strategy'])}거래일 안에 반응 봉 없음")
    else:
        c['3'] = dict(status='wait', reason=f"{reaction_window(row['strategy'])}거래일 안에 반응 봉 대기")
    if row.get('entry_session'):
        c['4'] = dict(status='pass', reason=f"{row['entry_session']} 매수 {_money(row['entry'])} (상한 {_money(row['max_entry'])})")
    elif out == 'missed':
        c['4'] = dict(status='fail', reason=f"매수 불발 · {row.get('note') or '상한까지 내려오지 않음'}")
    elif row.get('trigger') is not None:
        c['4'] = dict(status='wait', reason=f"다음 거래일 장 시작 예약 매수 · {rule_text(row.get('config'), row['max_entry'])[0]}")
    elif out in ('expired', 'reaction_fail'):
        c['4'] = dict(status='fail', reason='진입 조건 미성립')
    else:
        c['4'] = dict(status='wait', reason='반응 봉 다음 날 장 시작 예약 매수')
    hold = RULES['hold_days']
    manage = rule_text(row.get('config'))[1]
    if out == 'holding':
        c['5'] = dict(status='pass', reason=f"보유 {row['days_held']}거래일째 · 평가 {row['unrealized'] * 100:+.1f}% · "
                                             f"손절 {_money(row['stop'])} · 1차 목표 {_money(row['t1'])} · {manage}")
    elif out == 'entered':
        why = {'stop': '종가 손절', 't1': '1차 목표', 't2': '2차 목표', 'time': f'{hold}거래일 만기'}.get(row.get('exit_reason'), row.get('exit_reason'))
        c['5'] = dict(status='pass', reason=f"{row['exit_session']} {why} 청산 · {row['ret'] * 100:+.1f}%")
    else:
        c['5'] = dict(status='wait', reason=f'진입 후 {manage}')
    return c


BADGE = {'invalidated': '구조 무효', 'expired': '관찰 만료', 'missed': '매수 불발', 'entered': '청산 완료',
         'reaction_fail': '조건 미달'}


def _badge(row):
    if row is None:
        return '신호 대기'
    out = row['outcome']
    if out.startswith('stage2_fail'):
        return '자리 미달'
    if out == 'holding':
        return '보유 관리'
    if out == 'watching':
        return '매수 예약' if row.get('trigger') is not None else '반응 대기'
    return BADGE.get(out, out)


def _chart(view, row, active):
    """Bands (support / resistance clusters), a few lines and the scenario the app draws."""
    levels, bands, zone, scenario, entry_mark = [], [], None, None, None
    if row and active and row.get('stop') is not None:
        levels.append(dict(label='참고 손절' if row.get('reference_plan') else '손절', price=row['stop'], kind='stop'))
        if row.get('trigger') is not None:
            levels.append(dict(label='매수 상한', price=row['trigger'], kind='trigger'))
        if row['outcome'] == 'holding':
            levels.append(dict(label='진입', price=row['entry'], kind='entry'))
        bands = (row.get('clusters') or {}).get('bands', [])
        if row.get('zone_low') is not None:
            zone = dict(low=row['zone_low'], high=row['zone_high'], label='지지 구간')
        if row['outcome'] == 'holding':
            entry_mark = dict(session=row['entry_session'], price=row['entry'])
            scenario = dict(kind='holding', success='1차 목표 도달', failure='손절선 이탈',
                            stop=row['stop'], target=row['t1'], pivot=row['entry'])
        elif row.get('trigger') is not None:
            scenario = dict(kind='breakout', success='다음 날 매수 → 4단계', failure='갭하락 · 손절',
                            stop=row['stop'], target=row['t1'], pivot=row['trigger'])
        elif row.get('stop') is not None and row.get('reference_plan') and row.get('max_entry'):
            # A reference plan has no Stage 3 path yet: the setup needs a dip to the price where R:R reaches 1.5.
            scenario = dict(kind='pullback', success=f"{_money(row['max_entry'])}까지 눌림 → 2단계", failure='지지 이탈 · 손절',
                            stop=row['stop'], target=row['t1'], pivot=row['max_entry'])
        elif row.get('stop') is not None:
            scenario = dict(kind='reaction', success='반응 봉 → 3단계', failure='지지 실패 · 손절',
                            stop=row['stop'], target=row['t1'], pivot=row.get('zone_high') or row['stop'])
    return dict(levels=levels, zone=zone, bands=bands, scenario=scenario, entry_mark=entry_mark)


def _context_lines(chart, view, name):
    """Every chart, any stage (Stage 0 included): the Dynamic AVWAP line and a Discount/Premium
    zone (the document's own period for Discount 50/200, otherwise 50), since a new Stage 1 can
    come from either strategy."""
    chart['avwap'] = view.get('avwap')
    period = name.split()[1] if name and name.startswith('Discount') else '50'
    chart['discount'] = (view.get('discount') or {}).get(period)
    chart['discount_period'] = int(period)
    return chart


def app_document(view, strategy_id, close):
    """(stage, plan) dicts in the app's DecisionStage / DecisionPlan shape for one strategy."""
    name = STRATEGY_OF.get(strategy_id)
    session = view.get('session')
    grade = view.get('grade', 'B')
    base = dict(assessment='known', frozen_source=None, history_status=RULES['version'], transitions=[],
                version=RULES['version'], principles=view['principles'], validation=view['validation'],
                strategy=name, grade=grade, score=view.get('score'), families=view.get('families', []))
    hold_plan = dict(status='unavailable', entry=None, stop=None, target=None, max_entry=None, rr=None,
                     entry_quality=None, note=None, stop_basis=[], target_basis=None)
    if name is None:
        stage = dict(base, lifecycle='Unobserved', stage=0, peak_stage=0, stage_dwell_sessions=0,
                     contact_session=None, invalidation_price=None, evidence={},
                     current_conditions={'0': dict(status='pass', reason=f'환경 {GRADE_TEXT.get(grade, grade)}'),
                                         '1': dict(status='fail', reason='Stage 매수 신호로 쓰지 않는 전략')},
                     focus='Stage 매수 신호로 쓰지 않는 전략입니다', badge='제외', state='wait', end_reason=None,
                     chart=_context_lines(_chart(view, None, False), view, None),
                     summary='다른 전략을 선택해 단계를 확인하세요')
        return stage, hold_plan
    row = next((r for r in view.get('items', []) if r['strategy'] == name), None)
    touch = next((r for r in view.get('items', []) if r['strategy'] == f'{name} 터치'), None)
    # The Discount document falls back to the touch variant when it is the live (or only) episode.
    live = ('watching', 'holding')
    if touch and (row is None or (touch['outcome'] in live and row['outcome'] not in live)):
        row, name = touch, touch['strategy']
        base['strategy'] = name
    cond = _conditions(row, grade, session)
    if row is None or row['outcome'].startswith('stage2_fail') or row['outcome'] in ('expired', 'missed', 'invalidated', 'entered', 'reaction_fail'):
        level, peak = 0, 0 if row is None else min(row['stage'] + (row['outcome'] == 'entered'), 5)
        lifecycle = 'Unobserved' if row is None else ('Invalidated' if row['outcome'] == 'invalidated' else 'Expired')
        focus = '새 매수 후보(1단계)를 기다립니다' if row is None else f"최근 회차 종료 · {row['status_text']}"
    else:
        level = 5 if row['outcome'] == 'holding' else row['stage']
        peak = level
        lifecycle = 'Active'
        focus = row['status_text']
    if row and row['outcome'] == 'holding':
        half = (row.get('config') or {}).get('exit') == 'H'
        goal = (f"1차 목표 {_money(row['t1'])} 절반 · 2차 목표 {_money(row.get('t2') or row['t1'])} 절반 지정가"
                if half else f"1차 목표 {_money(row['t1'])} 지정가")
        focus = (f"5단계 · 보유 중 · 종가가 손절 {_money(row['stop'])} 아래면 다음 날 시가 매도, "
                 f"{goal}, 최대 {RULES['hold_days']}거래일")
    transitions = []
    if row:
        transitions.append(dict(session=row['session'], reason='1단계 매수 후보'))
        if row.get('stop') is not None:
            transitions.append(dict(session=row['session'], reason='2단계 자리·손익비 통과'))
        if row.get('reaction_session') and row['outcome'] != 'reaction_fail':
            transitions.append(dict(session=row['reaction_session'], reason='3단계 반응 봉'))
        if row.get('entry_session'):
            transitions.append(dict(session=row['entry_session'], reason='4단계 진입 → 5단계 관리'))
    last = transitions[-1]['session'] if transitions else session
    dwell = view.get('sessions_since', {}).get(last, 0)
    evidence = {k: dict(session=session, reason=v['reason']) for k, v in cond.items() if v['status'] == 'pass'}
    summary = f"현재 {level}단계 · 환경 {grade}등급 · 보조 점수 {view.get('score', 0)}/5 · 미검증·연구용 규칙"
    if row and lifecycle != 'Active':
        summary = f"최근 회차 {row['session']}에서 최고 {peak}단계 후 종료 · 새 신호 대기 · 환경 {grade}등급"
    stage = dict(base, lifecycle=lifecycle, stage=level, peak_stage=peak, stage_dwell_sessions=dwell,
                 contact_session=row['session'] if row else None,
                 invalidation_price=row['stop'] if row and row.get('stop') else None,
                 current_conditions=cond, evidence=evidence, transitions=transitions,
                 focus=focus, summary=summary, badge=_badge(row), chart=_chart(view, row, lifecycle == 'Active'),
                 entry_window=row.get('entry_window') if row and lifecycle == 'Active' else None)
    _context_lines(stage['chart'], view, name)
    # List grouping: waiting for a new signal vs an episode that ended, with a one-line reason.
    if lifecycle == 'Active':
        stage['state'], stage['end_reason'] = ('hold' if row['outcome'] == 'holding' else 'live'), None
    elif row is None:
        stage['state'], stage['end_reason'] = 'wait', None
    else:
        stage['state'] = 'ended'
        # The stage it failed to pass: 2 = location/R:R, 3 = no reaction bar, 4 = no breakout or above max entry.
        failed = {'expired': 3, 'reaction_fail': 3, 'missed': 4}.get(row['outcome'], min(max(row['stage'], 1) + 1, 4))
        stage['end_reason'] = '청산 완료' if row['outcome'] == 'entered' else f"Stage {failed}에서 탈락"
    plan = hold_plan
    if row and row.get('stop') is not None and row.get('t1') is not None and lifecycle == 'Active':
        at_zone = row['outcome'] == 'watching' and not row.get('trigger') and row.get('zone_high') is not None
        entry = (row['entry'] if row['outcome'] == 'holding' else row['max_entry'] if row.get('trigger')
                 else min(close, row['zone_high']) if at_zone else close)
        rr = (row['t1'] - entry) / (entry - row['stop']) if entry > row['stop'] else None
        ok = entry <= row['max_entry'] and not row.get('reference_plan')
        plan = dict(status='valid', entry=entry, stop=row['stop'], target=row['t1'], max_entry=row['max_entry'], rr=rr,
                    target2=row.get('t2'), exit=(row.get('config') or {}).get('exit', 'A'),
                    entry_quality='rr_satisfied' if ok else 'rr_short',
                    note=('보유 중 진입가' if row['outcome'] == 'holding' else '매수 상한(다음 날 시가 또는 지정가)' if row.get('trigger')
                          else ('참고 계획 · ' if row.get('reference_plan') else '') + '지지 구간 상단 지정가' if at_zone else '현재 종가 기준'),
                    stop_basis=[dict(source=_names(row.get('support_sources')) or '지지 구간',
                                     price=row['stop'], as_of=row['session'], tier=RULES['version'])],
                    target_basis=dict(source=_names(row.get('target_sources')) or '저항',
                                      price=row['t1'], as_of=row['session'], tier=RULES['version']))
    return stage, plan
