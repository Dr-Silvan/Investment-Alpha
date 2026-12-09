"""Causal, offline four-axis market description. Never filters stock signals."""
from datetime import datetime, date
import hashlib
import json
import math

from supplemental import ema

VERSION = 'market-context-v2.3-proxy'
MINIMUM = {'SPX': 325, 'VIX': 21, 'PCR': 1, 'Breadth': 6}
FIELDS = {'SPX': ('high', 'low', 'close'), 'VIX': ('close',), 'PCR': ('total_put_call',),
          'Breadth': ('ad_line', 'ad_volume', 'above50', 'above200', 'summation')}
LABELS = {'SPX': 'S&P 500', 'VIX': 'VIX', 'PCR': 'Total Put/Call', 'Breadth': '시장 내부 확산도'}
REASONS = {
    'SOURCE_NOT_CONNECTED': '자료 공급원 미연결',
    'VERIFIED_NYSE_BREADTH_SOURCE_NOT_CONNECTED': '검증된 NYSE 내부 확산도 공급원 미연결',
    'SESSION_NOT_UPDATED': '해당 거래일 자료가 아직 갱신되지 않음',
    'SESSION_NOT_CLOSED': '정규 거래 종료 전',
    'NOT_AVAILABLE_ASOF': '판단 시각에 아직 이용할 수 없던 자료',
    'MISSING_OR_NONFINITE_VALUES': '필요한 일봉 구간에 가격·값 누락 또는 비정상 값 존재',
    'INSUFFICIENT_HISTORY': '계산 준비에 필요한 과거 자료 부족',
    'MISSING_OR_UNEXPECTED_SESSION': '거래소 달력과 자료 날짜 불일치',
    'BREADTH_DEFINITION_UNVERIFIED': '모집단 또는 누적지수 시작 기준 미검증',
    'BREADTH_CONTRACT_MISSING': '시장 폭 자료의 모집단·이용 권한 검토 계약 없음',
    'BREADTH_DEFINITION_INCOMPLETE': '시장 폭 정의·권한·누적 기준 문서 부족',
    'BREADTH_USE_NOT_VERIFIED': '자료의 프로그램 이용 권한 미확인',
    'BREADTH_MEMBERSHIP_UNVERIFIED': '당시 모집단 구성 기준 미확인',
    'BREADTH_MA_DEFINITION_UNVERIFIED': '이동평균 및 상회 비율 정의 미확인',
    'BREADTH_BASELINE_UNVERIFIED': 'Summation 지수 수준 기준 미확인 · 임의 누적값 사용 불가',
    'BREADTH_COMPONENT_POPULATION_MISMATCH': '시장 폭 지표 사이 모집단 정의 불일치',
    'BREADTH_POPULATION_CHANGED': '입력 구간에서 모집단 정의 변경 · 계열 연결 보류',
    'BREADTH_INVALID_COUNTS': '상회 종목 수 또는 유효 분모 오류',
    'BREADTH_EXPORT_BINDING_MISMATCH': '시장 폭 원본과 정규화 입력 불일치',
    'PROVISIONAL_SOURCE': '잠정 공급원 · 공식 연동 보장 없음',
    'REPORT_NOT_PUBLISHED': '해당일 응답에 통계 값 없음 · 공개 시각 확인 불가 (구버전 코드)',
    'PCR_DATE_RESPONSE_EMPTY': '요청한 거래일 응답에 통계 값 없음 · 발표 전이라고 단정할 수 없음',
    'PCR_FETCH_FAILED': '당일 통계 조회 연결 실패 · 발표 여부 확인 불가',
    'PCR_RESPONSE_PARSE_FAILED': '당일 응답 구조 해석 실패 · 발표 여부 확인 불가',
    'PCR_REQUEST_RETURNED_OLDER_DATE': '당일 요청에 이전 날짜 자료가 반환됨',
    'PCR_PREVIOUS_SESSION_REFERENCE': '전 거래일 값을 날짜와 함께 참고 · 당일 값으로 사용하지 않음',
    'FETCH_DEADLINE_EXCEEDED': '자료 수집 제한 시간 초과',
}


def instant(value):
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('TIMEZONE_REQUIRED')
    return parsed


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False,
                                     separators=(',', ':')).encode()).hexdigest()


def finite(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def unknown(reason, **extra):
    return dict(status='missing', state='UNKNOWN', reason_codes=[reason], **extra)


def validate(name, observation, session, asof, closed_at, sessions):
    """Exact session, availability, calendar continuity, source identity, values.

    A declared provider is provenance, not independent provider certification.
    Reanalysis cannot prove the snapshot was available at an earlier date.
    """
    fields=FIELDS['SPX'] if name in ('SPY','IVV','VOO') else FIELDS[name]
    if not observation:
        return unknown('SOURCE_NOT_CONNECTED')
    if not isinstance(observation, dict):
        return unknown('MALFORMED_OBSERVATION')
    if observation.get('error'):
        return unknown(observation['error'], query_audit=observation.get('query_audit', []),
                       publication_schedule=observation.get('publication_schedule', 'not_verified'))
    try:
        if observation.get('series_id') != name:
            raise ValueError('SERIES_ID_MISMATCH')
        if not all(observation.get(k) for k in ('provider', 'universe', 'revision', 'retrieved_at',
                                                'available_at', 'availability_basis')):
            raise ValueError('SOURCE_METADATA_MISSING')
        received = instant(observation['retrieved_at'])
        available = instant(observation['available_at'])
        if received > asof or available > asof:
            raise ValueError('NOT_AVAILABLE_ASOF')
        if available > received:
            raise ValueError('AVAILABILITY_AFTER_RETRIEVAL')
        if observation['availability_basis'] not in ('first_observed', 'provider_published'):
            raise ValueError('AVAILABILITY_BASIS_UNVERIFIED')
        if observation['availability_basis'] == 'first_observed' and available != received:
            raise ValueError('FIRST_OBSERVED_TIME_MISMATCH')
        expected_universe = {'SPX': 'SPX', 'VIX': 'CBOE_VIX', 'PCR': 'CBOE_TOTAL_OPTIONS', 'Breadth': 'NYSE','SPY':'SPY','IVV':'IVV','VOO':'VOO'}[name]
        if observation['universe'] != expected_universe:
            raise ValueError('UNIVERSE_MISMATCH')
        if name == 'Breadth' and not (observation.get('population_verified') is True
                                      and observation.get('summation_baseline_verified') is True):
            raise ValueError('BREADTH_DEFINITION_UNVERIFIED')
        if name == 'Breadth':
            from breadth_source_v2 import observation_error
            error = observation_error(observation)
            if error:
                raise ValueError(error)
        rows = observation.get('rows', [])
        if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
            raise ValueError('MALFORMED_OBSERVATION')
        if not rows:
            raise ValueError('NO_OBSERVATIONS')
        days = [r['date'] for r in rows]
        for day in days:
            date.fromisoformat(day)
        if any(a >= b for a, b in zip(days, days[1:])):
            raise ValueError('DUPLICATE_OR_UNSORTED_DATES')
        if any(day > session for day in days):
            raise ValueError('FUTURE_ROWS_NOT_TRIMMED')
        for r in rows:
            if any(not finite(r.get(k)) for k in fields):
                raise ValueError('MISSING_OR_NONFINITE_VALUES')
            if name == 'PCR' and r['total_put_call'] < 0:
                raise ValueError('INVALID_PCR')
        if observation.get('input_sha256') != fingerprint(rows):
            raise ValueError('INPUT_HASH_MISMATCH')
        if days[-1] != session:
            if (name == 'PCR' and len(sessions) >= 2 and days[-1] == sessions[-2]
                    and observation.get('fallback_policy') == 'previous_session_reference'
                    and observation.get('requested_session') == session
                    and observation.get('fallback_reason') in (
                        'PCR_DATE_RESPONSE_EMPTY', 'PCR_FETCH_FAILED',
                        'PCR_RESPONSE_PARSE_FAILED', 'PCR_REQUEST_RETURNED_OLDER_DATE')):
                return dict(status='reference', state='REFERENCE', requested_session=session,
                            observation_session=days[-1], lag_sessions=1,
                            values=dict(total_put_call=rows[-1]['total_put_call']),
                            reason_codes=['PCR_PREVIOUS_SESSION_REFERENCE', observation['fallback_reason']],
                            provider=observation['provider'], universe=observation['universe'],
                            available_at=observation['available_at'], retrieved_at=observation['retrieved_at'],
                            availability_basis=observation['availability_basis'], revision=observation['revision'],
                            input_sha256=observation['input_sha256'], query_audit=observation.get('query_audit', []),
                            publication_schedule='fixed_release_time_not_verified')
            return dict(status='stale', state='UNKNOWN', reason_codes=['SESSION_NOT_UPDATED'],
                        observation_session=days[-1], provider=observation['provider'],
                        last_values={k: rows[-1].get(k) for k in fields},
                        retrieved_at=observation['retrieved_at'])
        if available < closed_at:
            raise ValueError('FINAL_BAR_NOT_AVAILABLE_BEFORE_CLOSE')
        count = MINIMUM.get(name,325)
        if len(rows) < count or len(sessions) < count:
            raise ValueError('INSUFFICIENT_HISTORY')
        rows = rows[-count:]
        if [r['date'] for r in rows] != sessions[-count:]:
            raise ValueError('MISSING_OR_UNEXPECTED_SESSION')
        for r in rows:
            if any(not finite(r.get(k)) for k in fields):
                raise ValueError('MISSING_OR_NONFINITE_VALUES')
            if name in ('SPX','SPY','IVV','VOO') and not 0 < r['low'] <= r['close'] <= r['high']:
                raise ValueError('INVALID_OHLC')
            if name == 'VIX' and r['close'] <= 0:
                raise ValueError('INVALID_VIX')
            if name == 'PCR' and r['total_put_call'] < 0:
                raise ValueError('INVALID_PCR')
            if name == 'Breadth' and not all(0 <= r[k] <= 100 for k in ('above50', 'above200')):
                raise ValueError('INVALID_BREADTH_PERCENT')
        return dict(status='provisional' if observation.get('provisional') else 'valid',
                    rows=rows, session=session, provider=observation['provider'],
                    universe=observation['universe'], revision=observation['revision'],
                    input_sha256=observation['input_sha256'], available_at=observation['available_at'],
                    retrieved_at=observation['retrieved_at'], availability_basis=observation['availability_basis'],
                    **({'definition': observation['definition'], 'raw_sha256': observation['raw_sha256'],
                        'reported_retrieved_at': observation['reported_retrieved_at'],
                        'verification': observation.get('verification')} if name == 'Breadth' else {}),
                    reason_codes=['PROVISIONAL_SOURCE'] if observation.get('provisional') else [])
    except (ValueError, KeyError, TypeError, OverflowError) as error:
        code = str(error) if isinstance(error, ValueError) else 'MALFORMED_OBSERVATION'
        diagnostic_rows = observation.get('rows')
        invalid = [r.get('date', '?') for r in (diagnostic_rows if isinstance(diagnostic_rows, list) else []) if isinstance(r, dict)
                   and any(not finite(r.get(k)) for k in fields)][:8]
        current = next((r for r in reversed(diagnostic_rows if isinstance(diagnostic_rows,list) else []) if isinstance(r,dict) and r.get('date')==session and all(finite(r.get(k)) for k in fields)),None)
        return unknown(code, provider=observation.get('provider', ''),
                       universe=observation.get('universe', ''),
                       retrieved_at=observation.get('retrieved_at', ''), invalid_sessions=invalid,
                       **({'observation_session':session,'last_values':{k:current[k] for k in fields}} if current else {}))


def describe_component(name, checked, direction=None):
    if checked['status'] not in ('valid', 'provisional'):
        return checked
    result = {k: v for k, v in checked.items() if k != 'rows'}
    rows = checked['rows']
    latest = rows[-1]
    if name == 'SPX':
        c = [r['close'] for r in rows]
        upper = ema([r['high'] for r in rows], 20)[-1]
        lower = ema([r['low'] for r in rows], 20)[-1]
        line = [a-b for a, b in zip(ema(c, 20), ema(c, 65))]
        signal = ema(line, 9)[-1]
        state = 'UP' if c[-1] > upper and line[-1] > signal else 'DOWN' if c[-1] < lower and line[-1] < signal else 'MIXED'
        result.update(state=state, values=dict(close=c[-1], ema20_high=upper, ema20_low=lower,
                      macd=line[-1], macd_signal=signal, sma200=sum(c[-200:])/200),
                      parameters=dict(ema_channel=20, macd=[20, 65, 9], seed='first', warmup=325))
    elif name == 'VIX':
        value = latest['close']; previous = rows[-2]['close']
        mean = sum(r['close'] for r in rows[-20:])/20
        result.update(state='ABOVE_AVERAGE' if value > mean else 'BELOW_AVERAGE' if value < mean else 'AT_AVERAGE',
                      values=dict(value=value, previous=previous, change=value-previous, sma20=mean),
                      interpretation='volatility_only_not_market_direction')
    elif name == 'PCR':
        result.update(state='OBSERVED', values=dict(total_put_call=latest['total_put_call']),
                      interpretation='reported_ratio_only_no_bull_bear_vote')
    else:
        values = dict(latest)
        values.pop('date')
        values.update(ad_line_change5=latest['ad_line']-rows[-6]['ad_line'],
                      ad_volume_change5=latest['ad_volume']-rows[-6]['ad_volume'])
        a, v = values['ad_line_change5'], values['ad_volume_change5']
        # Research interpretation from the handoff; no watchlist breadth proxy.
        up = a > 0 and v > 0 and values['above50'] > 50 and values['above200'] > 50 and values['summation'] > 0
        down = a < 0 and v < 0 and values['above50'] < 40 and values['above200'] < 50 and values['summation'] < 0
        alignment = 'UP' if up else 'DOWN' if down else 'MIXED'
        state = 'UNKNOWN' if direction not in ('UP', 'DOWN') else 'CONFIRMS' if alignment == direction else 'OPPOSES' if alignment in ('UP', 'DOWN') else 'MIXED'
        result.update(state=state, alignment=alignment, values=values,
                      long_entry_context='BELOW_SMA200_HALF' if values['above200'] < 50 else 'NONE',
                      policy='implementation_interpretation_not_author_certified')
    return result


def build(session, *, asof, closed_at, sessions, observations, origin='manual_reanalysis'):
    """Build a new immutable-value snapshot from explicit data, not system time."""
    date.fromisoformat(session)
    now, close = instant(asof), instant(closed_at)
    if origin not in ('live_detection', 'manual_reanalysis', 'historical_replay'):
        raise ValueError('INVALID_ORIGIN')
    if not sessions or sessions[-1] != session or any(a >= b for a, b in zip(sessions, sessions[1:])):
        raise ValueError('INVALID_EXPECTED_SESSIONS')
    if close > now:
        components = {k: unknown('SESSION_NOT_CLOSED') for k in MINIMUM}
    else:
        checked = {k: validate(k, observations.get(k), session, now, close, sessions) for k in MINIMUM}
        components = {k: describe_component(k, checked[k]) for k in ('SPX', 'VIX', 'PCR')}
        components['Breadth'] = describe_component('Breadth', checked['Breadth'], components['SPX'].get('state'))
    direction = components['SPX'].get('state', 'UNKNOWN')
    breadth = components['Breadth'].get('state', 'UNKNOWN')
    if direction == 'UNKNOWN':
        regime = 'UNKNOWN'
    elif direction == 'MIXED':
        regime = 'PRICE_MIXED'
    elif breadth == 'CONFIRMS':
        regime = direction + '_CONFIRMED'
    elif breadth == 'OPPOSES':
        regime = 'DIRECTION_BREADTH_CONFLICT'
    else:
        regime = direction + '_UNCONFIRMED'
    coverage = {k: v['status'] for k, v in components.items()}
    snapshot = dict(schema_version='market-v2', rules_version=VERSION, session=session,
                    asof=asof, closed_at=closed_at, origin=origin, components=components,
                    regime=regime, coverage=coverage,
                    status='complete' if all(v == 'valid' for v in coverage.values()) else 'partial',
                    policy='description_only_primary_signals_unchanged')
    proxy=observations.get('PriceProxy')
    if proxy and components['SPX'].get('state')=='UNKNOWN' and close<=now:
        proxy_name=proxy.get('series_id')
        if proxy_name in ('SPY','IVV','VOO'):
            snapshot['price_proxy']=describe_component('SPX',validate(proxy_name,proxy,session,now,close,sessions))
        else:snapshot['price_proxy']=unknown('PROXY_NOT_AVAILABLE')
    reference=observations.get('ExternalBreadth')
    if reference and close<=now and reference.get('session')==session:
        snapshot['external_breadth']=reference
    snapshot['summary'] = summary(snapshot)
    snapshot['snapshot_id'] = fingerprint(snapshot)
    return snapshot


def summary(snapshot):
    c = snapshot['components']
    d = {'UP': '상승 추세', 'DOWN': '하락 추세', 'MIXED': '혼조', 'UNKNOWN': '미판정'}[c['SPX'].get('state', 'UNKNOWN')]
    b = {'CONFIRMS': '추세 확인', 'OPPOSES': '가격 추세와 반대', 'MIXED': '상충·혼재', 'UNKNOWN': '미판정'}[c['Breadth'].get('state', 'UNKNOWN')]
    lines = [f"미국 {snapshot['session']} 장 마감 기준 · S&P 500 {d} / 시장 내부 {b}"]
    if snapshot['regime'].endswith('_UNCONFIRMED'):
        lines.append('가격 방향만 확인됨 · 시장 전체의 확인된 추세로 단정하지 않음')
    spx=c['SPX']
    if spx.get('last_values',{}).get('close') is not None:
        lines.append(f"S&P 500 종가 {spx['last_values']['close']:.2f} 확보 · 추세 계산용 과거 일봉 불완전" +
                     (' ('+', '.join(spx['invalid_sessions'])+')' if spx.get('invalid_sessions') else ''))
    vix = c['VIX']; pcr = c['PCR']
    if vix['status'] in ('valid', 'provisional'):
        v = vix['values']
        lines.append(f"VIX {v['value']:.2f} (전일 대비 {v['change']:+.2f}, 20일 평균 {v['sma20']:.2f})")
    else:
        lines.append('VIX 미판정' + (f" · 마지막 자료 {vix['observation_session']}" if vix.get('observation_session') else ''))
    if pcr['status'] == 'reference':
        lines.append(f"Total Put/Call {pcr['values']['total_put_call']:.2f} · 전 거래일 {pcr['observation_session']} 참고")
        reason = pcr['reason_codes'][-1]
        lines.append('당일 값 확인 불가: '+REASONS[reason])
    elif pcr['status'] in ('valid', 'provisional'):
        lines.append(f"Total Put/Call {pcr['values']['total_put_call']:.2f} · 옵션 거래 비율 참고")
    else:
        lines.append('Total Put/Call 미판정' + (f" · 마지막 자료 {pcr['observation_session']}" if pcr.get('observation_session') else ''))
    missing = [LABELS[k] for k, v in c.items() if v['status'] not in ('valid', 'provisional')]
    provisional = [LABELS[k] for k, v in c.items() if v['status'] == 'provisional']
    if missing:
        lines.append('판정 자료 미확보·불완전: ' + ', '.join(missing))
    if provisional:
        lines.append('잠정 공급원: ' + ', '.join(provisional))
    return '\n'.join(lines)


def presentation(snapshot):
    """Validate stored snapshot integrity before displaying market-v2 data."""
    if snapshot.get('schema_version') != 'market-v2':
        raise ValueError('MARKET_SCHEMA_MISMATCH')
    if fingerprint({k: v for k, v in snapshot.items() if k != 'snapshot_id'}) != snapshot.get('snapshot_id'):
        raise ValueError('MARKET_SNAPSHOT_HASH_MISMATCH')
    details = [f"미국 거래일: {snapshot['session']}", f"분석 시각(UTC): {snapshot['asof']}",
               f"출처 구분: {snapshot['origin']}", f"규칙: {snapshot['rules_version']}",
               'VIX는 변동성, Put/Call은 옵션 거래 비율이며 가격 방향 투표에 더하지 않습니다.']
    for name, component in snapshot['components'].items():
        lines = [LABELS[name] + ' · ' + component['status']]
        for code in component.get('reason_codes', []):
            reason = REASONS.get(code, '수집·검증 실패')
            lines.append(reason + ' [' + code + ']')
        if component.get('invalid_sessions'):
            lines.append('누락·비정상 자료 날짜: '+', '.join(component['invalid_sessions']))
        for key, label in (('session', '자료 거래일'), ('observation_session', '마지막 자료 거래일'),
                           ('provider', '공급원'), ('universe', '모집단'), ('available_at', '이용 가능 시각'),
                           ('retrieved_at', '조회 시각'), ('availability_basis', '시각 근거'), ('revision', '자료 버전')):
            if component.get(key): lines.append(label + ': ' + str(component[key]))
        if name == 'PCR':
            lines.append('집계 방식: 해당 거래일 풋 거래량 ÷ 콜 거래량 (Cboe TOTAL 범주)')
            lines.append('고정 공개 시각: 공식 무료 안내에서 확인되지 않음 · 항상 다음 날 발표한다고 가정하지 않음')
            for attempt in component.get('query_audit', []):
                lines.append('조회 확인: '+str(attempt))
        if name == 'Breadth' and component.get('definition'):
            definition = component['definition']
            lines.extend(['모집단: '+definition['population_id'],
                          '구성 기준: '+definition['inclusions']+' / 제외: '+definition['exclusions'],
                          'Summation 기준: '+definition['summation_baseline'],
                          '권한 검토 근거: '+definition['rights_reference'],
                          '검토 선언이며 공급원 독립 인증은 아닙니다.'])
        values = component.get('values', component.get('last_values', {}))
        lines.append(' · '.join(f'{k}={v:.4f}' for k, v in values.items() if isinstance(v, (int, float))))
        if component['status'] == 'stale':
            lines.append('이전 거래일 값은 참고용이며 이번 거래일 판정에 사용하지 않았습니다.')
        if component['status'] == 'reference':
            lines.append('당일 옵션 심리로 확정하지 않습니다. 당일 통계를 확보하면 새 조회 기록에 반영합니다.')
        details.append('\n'.join(lines))
    from market_outlook import outlook, readable_summary
    overview=outlook(snapshot)
    details.extend(overview.pop('detail_sections'))
    return dict(session=snapshot['session'], asof=snapshot['asof'], origin=snapshot['origin'],
                summary=readable_summary(snapshot), details='\n\n'.join(details),**overview)
