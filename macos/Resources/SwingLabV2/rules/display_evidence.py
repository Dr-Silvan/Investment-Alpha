"""Pure UI projection. No DB writes, calculations, sends, or market substitution."""
from copy import deepcopy

STATES = {'bullish': '상승 방향', 'bearish': '하락 방향', 'neutral': '중립',
          'conflict': '상충', None: '미판정'}
GROUPS = {'price_momentum': '가격 모멘텀', 'volume': '거래량', 'structure': '가격 구조'}
EVENTS = {'HARMONIC_CANDIDATE':'형성 중인 하모닉 후보 (신규 발생 여부 별도 확인)', 'HARMONIC_CONFIRMED':'확정 하모닉 패턴', 'RECOVER20': '20선 회복', 'RECOVER30': '30선 회복', 'LEAVE80': '80선 이탈',
          'LEAVE70': '70선 이탈', 'CROSS_ABOVE20': '20 위 K/D 상향 교차',
          'CROSS_BELOW80': '80 아래 K/D 하향 교차 (이전 규칙)',
          'CROSS_DOWN_ABOVE80': '80 이상 K/D 하향 교차', 'SIGNAL_CROSS_UP': '신호선 상향 교차',
          'SIGNAL_CROSS_DOWN': '신호선 하향 교차', 'ZERO_CROSS_UP': '0선 상향 교차',
          'ZERO_CROSS_DOWN': '0선 하향 교차', 'EMA_CROSS_UP': 'EMA 상향 교차',
          'EMA_CROSS_DOWN': 'EMA 하향 교차', 'DIVERGENCE_CONFIRMED': '다이버전스 신규 확정'}
REASONS = {'DEPENDENCY_UNVERIFIED': '의존성과 수치 검증 대기', 'WARMUP_200': '200봉 준비 대기',
           'VOLUME_WARMUP_21': '유효 거래량 21봉 준비 대기', 'VALUES_UNAVAILABLE': '유효 값 부족',
           'D_WARMUP': 'D 평활 준비 대기', 'PRICE_GAP_HOLD_21': '가격 갭 후 21봉 해석 보류',
           'SOURCE_NOT_AVAILABLE_ASOF': '판단 시각 이후에 수신한 자료',
           'SOURCE_SESSION_STALE': '요청 거래일의 자료가 아직 없음',
           'SOURCE_HISTORY_GAP': '중간 거래일 누락 · 이후부터 지표 준비 기간 재계산',
           'SOURCE_METADATA_MISSING': '공급원·가격 조정 정보 부족',
           'SOURCE_METADATA_OR_ROWS_INVALID': '원본 자료·수신 시각 정보 불완전',
           'CAPTURE_BEFORE_RETRIEVAL': '자료 보관 시각과 수신 시각의 순서 불일치',
           'FINAL_BAR_RECEIVED_BEFORE_CLOSE': '장 종료 전 자료로 최종 일봉 확인 불가',
           'SESSION_NOT_CLOSED': '거래 종료 전', 'TIMEZONE_REQUIRED': '수신 시각의 시간대 정보 없음'}
REANALYSIS = {'rule_recalculated', 'reconstructed', 'historical_replay', 'manual_reanalysis'}


def scope(origin):
    if origin in REANALYSIS:
        return 'reanalysis'
    if origin == 'imported_delivery':
        return 'history'
    # Only positively identified detection origins are called actual detection.
    return 'live' if origin in ('detected', 'live_detection', 'policy_refreshed') else 'history'


def primary_body(body):
    # Display-only: old sent text and frozen DB payload remain untouched.
    for marker in ('\n\n보조 근거', '\n\n보조 분석 재계산', '\n\n⚪ 보조 분석'):
        body = body.split(marker, 1)[0]
    return body


def market_text(market, session):
    if not market or market.get('session') != session:
        return '시장 분석 미판정 · 같은 거래일·출처의 저장 자료 없음'
    if market.get('schema_version') == 'market-v2':
        from market_model import presentation
        try:
            return presentation(market)['summary']
        except ValueError:
            return '시장 분석 미판정 · 저장 자료 무결성 확인 실패'
    return market.get('summary') or '시장 분석 미판정 · 저장된 요약 없음'


def market_details(market, session):
    if not market or market.get('session') != session or market.get('schema_version') != 'market-v2':
        return None
    from market_model import presentation
    try:
        return presentation(market)['details']
    except ValueError:
        return '저장 자료 무결성 확인 실패'


def v2_text(payload):
    summaries = []
    for group in payload.get('groups', []):
        text = GROUPS.get(group['name'], group['name']) + ' ' + STATES.get(group.get('state'), '미판정')
        if group.get('coverage') == 'partial':
            text += ' (자료 일부 미확보)'
        summaries.append(text)
    changes=[x['name']+' '+EVENTS.get(e['code'],e['code']) for x in payload.get('indicators',[]) if x['name']!='Harmonics' for e in x.get('events',[])]
    reversals=[x['name'] for x in payload.get('indicators',[]) if x.get('divergences')]
    summaries.append('오늘 변화: '+(' · '.join(changes) if changes else '새 변화 없음'))
    summaries.append('반전 경고: '+(' · '.join(reversals) if reversals else '유효 다이버전스 없음'))
    details = ['규칙: ' + payload['rules_version'],
               '판단 거래일: ' + payload['session'],
               '입력: ' + payload['input_sha256'],
               '책·TradingView 완전 일치 미검증 · 거래 지시가 아닌 보조 설명']
    source = payload.get('source', {})
    if source:
        if source['status'] == 'stale':
            summaries.insert(0, '자료 지연 · '+source.get('observation_session', '기준일 불명'))
        elif source['status'] == 'missing':
            summaries.insert(0, '원본 자료 검증 미완료')
        elif source['status'] == 'partial':
            summaries.insert(0, '중간 자료 누락 · 연속 구간만 계산')
        labels = [('provider', '공급원'), ('adjustment_basis', '가격 조정 기준'),
                  ('retrieved_at', '캐시에 기록된 수신 시각'), ('captured_at', '자료 버전 보관 시각'),
                  ('available_at', '시점 검증에 사용한 이용 가능 시각'),
                  ('asof', '판단 기준 시각'), ('input_revision', '입력 자료 버전'),
                  ('source_snapshot_id', '원본 보관 식별자')]
        details.append('\n'.join(label+': '+str(source[k]) for k, label in labels if source.get(k)))
        details.append('기존 캐시의 과거 수신 시각과 당시 내용의 일치는 미검증입니다. 이 자료 버전의 보관 시각을 기준으로 사용하며, 공급자의 공식 발표 시각을 뜻하지 않습니다.')
        if source.get('missing_sessions'):
            details.append('누락 거래일: '+', '.join(source['missing_sessions']))
        if source.get('reason_codes'):
            details.append('자료 상태: '+' / '.join(REASONS.get(r, r) for r in source['reason_codes']))
        details.append('근거 이용 가능 시각: '+str(payload.get('known_at') or '확인 불가'))
    else:
        summaries.append('자료 수신 시점 미검증')
    for item in payload['indicators']:
        value_text = ' · '.join(f'{k}={v:.4f}' for k, v in item.get('values', {}).items()
                                if isinstance(v, (int, float)))
        state = STATES.get(item.get('state'), '미판정')
        changes = ' / '.join(EVENTS.get(e['code'], e['code']) for e in item.get('events', [])) or '새 변화 없음'
        reason = ' / '.join(REASONS.get(r, r) for r in item.get('reason_codes', []))
        parts = [item['name'] + ' · 현재 ' + state,
                 ('당일 변화: ' + changes) if item.get('status') == 'valid' else '당일 변화: 미판정',
                 value_text, reason,
                 '설정: ' + str(item.get('parameters', {})),
                 '근거 규칙: ' + ', '.join(item.get('source_rule_ids', []))]
        if item.get('harmonics'):
            from harmonics import describe as harmonic_describe
            parts.append(harmonic_describe(item['harmonics'],detail=True))
        for div in item.get('divergences', []):
            parts.append('극점 ' + div['first'] + ' → ' + div['second'] + ' / 확정 ' + div['confirmed'])
        details.append('\n'.join(p for p in parts if p))
    if payload.get('context',{}).get('rsi_context'):details.append(payload['context']['rsi_context']+' · EMA21 가격 위치와 기울기 기준, 진입 조건 아님')
    context = ' · '.join(f'{k} {v:.2f}' for k, v in payload.get('context', {}).items()
                         if isinstance(v, (int, float)))
    return '\n'.join(summaries), '\n\n'.join(details), context


def project(events, frozen, manual=None):
    """Never replace actual frozen evidence with later manual analysis.

    Manual file contract: session, computed_at, origin=manual_reanalysis,
    results=[{ticker, evidence}], market. Results are computed offline beforehand.
    """
    result = deepcopy(events)
    manual = manual or {}
    session = manual.get('session')
    rows = {r['ticker']: r.get('evidence', {}) for r in manual.get('results', [])}
    clones = []
    seen = set()
    for event in result:
        base_id = event['id'].split('|manual|', 1)[0]
        event['recordScope'] = scope(event['origin'])
        if event['recordScope'] == 'reanalysis':
            # A matching event key is not proof that today's replay used the
            # original live observation. Never attach live evidence to replay.
            for field in ('supplementalDetails', 'supplementalContext', 'supplementalSummary',
                          'evidenceOrigin', 'evidenceVersion', 'evidenceSession', 'evidenceComputedAt'):
                event.pop(field, None)
        payload = frozen.get(event['id']) if event['recordScope'] != 'reanalysis' else None
        if payload and payload.get('source_contract_version'):
            from source_evidence_v2 import validate_evidence
            try:
                validate_evidence(payload)
                if payload['origin'] != 'live_detection' or payload['event_key'] != base_id:
                    raise ValueError('EVIDENCE_ORIGIN_MISMATCH')
            except (ValueError, KeyError, TypeError):
                payload = None
                event['supplementalSummary'] = '보조 근거 출처·무결성 확인 실패'
        if payload and payload.get('session') == event['session']:
            event['evidenceOrigin'] = '실제 감지 당시 저장 근거' if event['recordScope'] == 'live' else '해당 기록에 저장된 근거'
            event['evidenceVersion'] = payload.get('version', '')
            event['evidenceSession'] = payload['session']
            event['marketSummary'] = market_text(payload.get('market'), event['session'])
            event['marketDetails'] = market_details(payload.get('market'), event['session'])
            event['marketSession'] = event['session']
            if payload.get('schema_version') == 'evidence-v2':
                event['evidenceVersion'] = payload['rules_version']
                event['evidenceComputedAt'] = payload.get('computed_at', '')
                event['supplementalSummary'], event['supplementalDetails'], event['supplementalContext'] = v2_text(payload)
                event['body'] = primary_body(event['body'])
            # v1 stays v1; never relabel its old votes as v2 states/events.
        else:
            event.pop('marketDetails', None)
            event['marketSummary'] = '시장 분석 미판정 · 이 기록에 저장된 자료 없음'
            event['marketSession'] = event['session']
        p = rows.get(event['ticker'], {})
        if p.get('source_contract_version'):
            from source_evidence_v2 import validate_evidence
            try:
                validate_evidence(p)
                if p['origin'] != 'manual_reanalysis' or p['event_key'] != base_id:
                    raise ValueError('EVIDENCE_ORIGIN_MISMATCH')
            except (ValueError, KeyError, TypeError):
                continue
        if (manual.get('origin') != 'manual_reanalysis' or event['session'] != session
                or p.get('session') != session or p.get('schema_version') != 'evidence-v2'
                or event['id'] in seen):
            continue
        seen.add(event['id'])
        card = deepcopy(event)
        selected_market = p.get('market', {}) if p.get('source_contract_version') else manual.get('market')
        card.update(id=base_id+'|manual|'+p['rules_version'], origin='manual_reanalysis',
                    recordScope='reanalysis', delivery='not_sent', observedAt='',
                    body=primary_body(event['body']),
                    evidenceOrigin='보조 분석 재계산 · 알림 미발송', evidenceVersion=p['rules_version'],
                    evidenceSession=session, evidenceComputedAt=p.get('computed_at', manual.get('computed_at', '')),
                    marketSummary=market_text(selected_market, session), marketSession=session)
        card['marketDetails'] = market_details(selected_market, session)
        card['supplementalSummary'], card['supplementalDetails'], card['supplementalContext'] = v2_text(p)
        if event['recordScope'] == 'reanalysis':
            event.update(card)
        else:
            clones.append(card)
    return list({event['id']: event for event in result + clones}.values())
