"""Offline, explanation-only evidence. Not imported by the live v1 pipeline.

Caller supplies completed, contiguous session bars; break_before identifies a
known missing session. Weekends alone are not gaps. Availability adapters are S3.
"""
from dataclasses import asdict
import hashlib
import json
import math

from engine import calculate
from supplemental import NAMES, divergence, series

VERSION = 'evidence-daily-v2.3-separated-state'
PARAMETERS = {
    'RSI': {'length': 14, 'center': 50, 'recover': 30, 'exit': 70},
    'Stochastic': {'length': 25, 'smooth_k': 5, 'smooth_d': 5},
    'MACD': {'fast': 12, 'slow': 26, 'signal': 9},
    'CMF': {'length': 21, 'gap_hold_bars': 21},
    'OBV': {'ema': 20}, 'Harmonics': {},
}
RULES = {'RSI': ['R01'], 'Stochastic': ['R02'], 'MACD': ['R03'],
         'CMF': ['R04'], 'OBV': ['R05'], 'Harmonics': []}


def cross(previous, current, level, up=True):
    if previous is None or current is None or level is None:
        return False
    return previous <= level < current if up else previous >= level > current


from stochastic_rules import stochastic_events


def direction(value):
    return 'bullish' if value > 0 else 'bearish' if value < 0 else 'neutral'


def combine(states):
    states = set(states) - {'neutral'}
    if 'conflict' in states or {'bullish', 'bearish'} <= states:
        return 'conflict'
    return next(iter(states)) if states else 'neutral'


def indicator(name, values=None, state='neutral', events=None, divergences=None, reason=None):
    return dict(name=name, parameters=dict(PARAMETERS[name]), values=values or {},
                state=None if reason else state, events=events or [], divergences=divergences or [],
                status='missing' if reason else 'valid', reason_codes=[reason] if reason else [],
                source_rule_ids=list(RULES[name]), policy='implementation_interpretation')


def group_summary(items):
    groups = []
    for name, members in (('price_momentum', ('RSI', 'Stochastic', 'MACD')),
                          ('volume', ('CMF', 'OBV')), ('structure', ('Harmonics',))):
        selected = [x for x in items if x['name'] in members]
        valid = [x for x in selected if x['status'] == 'valid']
        groups.append(dict(name=name, state=combine(x['state'] for x in valid) if valid else None,
                           status='valid' if valid else 'missing',
                           coverage='complete' if len(valid) == len(selected) else 'partial',
                           members=list(members), missing=[x['name'] for x in selected if x['status'] != 'valid']))
    return groups


def analyze(bars, *, break_before=(), asof=None):
    """Return latest causal evidence, without clocks, network, storage or orders.

    A break is an actual bar date preceded by a known missing session. No
    interpolation or calendar inference is performed. Dates after asof rejected.
    """
    bars = list(bars)
    calculate(bars)
    dates = [b.date for b in bars]
    breaks = set(break_before)
    if not breaks <= set(dates):
        raise ValueError('Unknown break date')
    if asof is not None and any(day > asof for day in dates):
        raise ValueError('Future bar relative to asof')
    start = max((i for i, day in enumerate(dates) if day in breaks), default=0)
    segment = bars[start:]
    items = []
    context = {}
    if len(segment) < 200:
        items = [indicator(n, reason='DEPENDENCY_UNVERIFIED' if n == 'Harmonics' else 'WARMUP_200') for n in NAMES]
    else:
        s = series(segment)
        stoch = stochastic_events(s['Stochastic'], s['D'])[-1]
        # OBV cannot bridge a zero-volume observation; restart its own segment.
        volume_start = max((i + 1 for i, b in enumerate(segment) if b.volume <= 0), default=0)
        volume_bars = segment[volume_start:]
        volume_series = series(volume_bars) if len(volume_bars) >= 21 else None
        for name in NAMES:
            if name == 'Harmonics':
                from harmonics import analyze as harmonic_analyze
                harmonic = harmonic_analyze(segment)
                item = indicator(name, values={'confirmed_patterns':len(harmonic['patterns']),
                                              'candidate_patterns':len(harmonic['candidates'])},
                                 state=harmonic['state'],events=harmonic['events'],
                                 reason=None if harmonic['status']=='valid' else harmonic['reason_codes'][0])
                item['parameters']=harmonic.get('parameters',{})
                item['harmonics']=harmonic
                item['policy']='causal_observation_profile_not_original_entry_backtest'
                item['reason_codes']=harmonic['reason_codes']
                items.append(item)
                continue
            source = volume_series if name in ('CMF', 'OBV') else s
            data = volume_bars if name in ('CMF', 'OBV') else segment
            if source is None:
                items.append(indicator(name, reason='VOLUME_WARMUP_21'))
                continue
            x, previous = source[name][-1], source[name][-2]
            values = {'current': x, 'previous': previous}
            if x is None or previous is None:
                items.append(indicator(name, values, reason='VALUES_UNAVAILABLE'))
                continue
            if name == 'CMF' and any(
                data[j].low > data[j-1].high or data[j].high < data[j-1].low
                for j in range(max(1, len(data)-21), len(data))
            ):
                items.append(indicator(name, values, reason='PRICE_GAP_HOLD_21'))
                continue
            events = []
            if name == 'RSI':
                state = direction(x - 50)
                for level, up, code in ((30, True, 'RECOVER30'), (70, False, 'LEAVE70')):
                    if cross(previous, x, level, up):
                        events.append(dict(code=code, direction='bullish' if up else 'bearish'))
            elif name == 'Stochastic':
                d = source['D'][-1]
                values.update(D=d, previous_D=source['D'][-2])
                if d is None or source['D'][-2] is None:
                    items.append(indicator(name, values, reason='D_WARMUP'))
                    continue
                state = direction(x - d)
                events = [dict(e, episode_session=segment[e['episode_index']].date)
                          if 'episode_index' in e else dict(e) for e in stoch]
            elif name == 'MACD':
                line, old_line = source['MACD_signal'][-1], source['MACD_signal'][-2]
                values.update(signal=line, previous_signal=old_line, histogram=x-line)
                state = direction(x-line)
                for up, code in ((True, 'SIGNAL_CROSS_UP'), (False, 'SIGNAL_CROSS_DOWN')):
                    if cross(previous-old_line, x-line, 0, up):
                        events.append(dict(code=code, direction='bullish' if up else 'bearish'))
                for up, code in ((True, 'ZERO_CROSS_UP'), (False, 'ZERO_CROSS_DOWN')):
                    if cross(previous, x, 0, up):
                        events.append(dict(code=code, direction='bullish' if up else 'bearish'))
            elif name == 'CMF':
                state = direction(x)
                for up, code in ((True, 'ZERO_CROSS_UP'), (False, 'ZERO_CROSS_DOWN')):
                    if cross(previous, x, 0, up):
                        events.append(dict(code=code, direction='bullish' if up else 'bearish'))
            else:
                line, old_line = source['OBV_ema'][-1], source['OBV_ema'][-2]
                values.update(ema20=line, previous_ema20=old_line)
                state = 'bullish' if x > line and line > old_line else 'bearish' if x < line and line < old_line else 'neutral'
                for up, code in ((True, 'EMA_CROSS_UP'), (False, 'EMA_CROSS_DOWN')):
                    if cross(previous-old_line, x-line, 0, up):
                        events.append(dict(code=code, direction='bullish' if up else 'bearish'))
            divs = divergence(data, source[name])
            # Divergence is an independent reversal warning, not a state vote.
            for d in divs:
                if d['confirmed'] == dates[-1]:
                    events.append(dict(code='DIVERGENCE_CONFIRMED', direction='bullish' if d['vote'] == 'buy' else 'bearish',
                                       second_pivot=d['second']))
            for event in events:
                event['session'] = dates[-1]
            items.append(indicator(name, values, state, events, divs))
        context = {k: s[k][-1] for k in ('ATR', 'ADX', 'EMA21', 'SMA200')}
        close=segment[-1].close;ema_now=s['EMA21'][-1];ema_old=s['EMA21'][-2]
        trend='UP' if close>ema_now and ema_now>ema_old else 'DOWN' if close<ema_now and ema_now<ema_old else 'MIXED'
        rsi=s['RSI'][-1]
        context['trend_context']=trend
        context['rsi_context']=('상승 흐름의 RSI 40–50 지지 후보 구간 · 반등 확정 아님' if trend=='UP' and 40<=rsi<=50 else
                                '하락 흐름의 RSI 60–70 저항 후보 구간 · 하락 확정 아님' if trend=='DOWN' and 60<=rsi<=70 else
                                '추세별 RSI 지지·저항 참고 구간 밖')
        if context['ATR'] == 0:
            context['ADX'] = None
    raw = {'bars': [asdict(b) for b in bars], 'break_before': sorted(breaks)}
    return dict(schema_version='evidence-v2', rules_version=VERSION,
                session=dates[-1] if dates else None, segment_start=segment[0].date if segment else None,
                input_sha256=hashlib.sha256(json.dumps(raw, sort_keys=True, allow_nan=False).encode()).hexdigest(),
                indicators=items, groups=group_summary(items), context=context,
                quality={'missing': [x['name'] for x in items if x['status'] == 'missing'],
                         'stale': [], 'provisional': ['BOOK_PARITY_UNVERIFIED', 'SOURCE_AVAILABILITY_NOT_VALIDATED']},
                policy='explanation_only', primary_signal_changed=False)
