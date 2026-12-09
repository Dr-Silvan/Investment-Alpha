"""Plain Korean explanations for already-computed signals. No rule changes."""
def price(value):
    return f'${value:,.2f}'


def avwap_explanation(row):
    value=row.get('vwap')
    line=f'AVWAP({price(value)})' if value is not None else 'AVWAP'
    if row['event']!='BUY_CANDIDATE':
        if row.get('avwap_near_zone_reentry'):
            return f'가격이 {line} 근처로 돌아와 관찰을 다시 시작했습니다.'
        return f'종가가 상승 기준선인 {line} 아래에서 마감해 의심 조건에 해당합니다.'
    branch=row.get('avwap_branch')
    if branch=='CLOSE_RECLAIM':
        return f'장중 {line} 아래까지 내려갔지만, 종가는 선 위에서 마감했습니다.'
    if branch=='BELOW_LINE_TEST':
        return f'종가는 아직 {line} 아래지만, 장중 고가가 선 위를 시험했고 캔들 몸통의 위치가 전날보다 높아졌습니다.'
    if branch=='RECOVERY_PULLBACK_REBOUND':
        return f'앞선 회복 시도와 재하락 뒤 종가가 전날보다 상승했고, 캔들 몸통의 절반 이상이 {line} 위에 놓였습니다.'
    return f'AVWAP 회복 조건을 충족했습니다. {row["reason"]}.'


def discount_price_explanation(event,row):
    period=event['period'];top=price(event['top']);low=event.get('low',row.get('low'))
    if event.get('kind')=='SUSPICION_STARTED' and event.get('contact')=='NEAR_ABOVE':
        return (f'당일 최저가는 {price(low)}로, {period}일 Discount 시작선 {top} 위의 근접 구간에 있습니다.\n'
                f'시작선까지 거리는 {event["low_distance_atr"]:.2f} ATR입니다.'
                + (f' 의심 구간 상한은 {price(event["proximity_top"])}이며, 1ATR과 Discount–Premium 간격의 10% 중 좁은 범위를 적용했습니다.' if "proximity_top" in event else ""))
    contact=event['contact']
    if contact=='GAP_BELOW_BOX':
        return (f'{period}일 Discount 구간 전체를 건너뛰어 그 아래에서 거래됐습니다. '
                f'구간은 {price(event["bottom"])}~{top}이며, 경계 가격의 실제 접촉을 확인한 것은 아닙니다.')
    if contact=='GAP_BELOW_TOP':
        return (f'{period}일 Discount 시작선 {top} 아래에서만 거래됐습니다. '
                '시작선 접촉이 아닌 하회 조건으로 감지했습니다.')
    if low is not None:
        if low < event['top']:
            return f'장중 {period}일 Discount 시작선 {top} 아래에서 거래됐으며, 당일 최저가는 {price(low)}였습니다.'
        return f'장중 가격이 {period}일 Discount 시작선 {top}에 닿았습니다.'
    return f'장중 가격이 {period}일 Discount 시작선 {top}에 닿거나 그 아래에서 거래됐습니다.'


def discount_explanation(event,row):
    text=discount_price_explanation(event,row)
    if 'rsi_period' not in event:return text
    rsi=event.get('rsi');length=event['rsi_period'];threshold=event['rsi_oversold']
    if rsi is None:return text+f'\n종가 기준 RSI({length})를 계산할 수 없어 매수 후보가 아닌 의심으로 관찰합니다.'
    if event.get('oversold'):
        return text+f'\n종가 기준 RSI({length})는 {rsi:.2f}로 과매도 기준({threshold:g} 이하)도 충족해 매수 후보입니다.'
    return text+f'\n종가 기준 RSI({length})는 {rsi:.2f}로 과매도 기준({threshold:g} 이하)을 충족하지 않아 의심으로 관찰합니다.'


def format_signal(row,session,kind,discount_events):
    title='매수 후보' if kind=='BUY_CANDIDATE' else '의심'
    paragraphs=[]
    if row['event'] in ('BUY_CANDIDATE','SUSPICION_STARTED') or row.get('mechanical_suspicion'):
        paragraphs.append(avwap_explanation(row))
    paragraphs.extend(discount_explanation(e,row) for e in discount_events)
    causes=[]
    groups={}
    for e in discount_events:
        if e.get('contact')=='NEAR_ABOVE':label='상단 근접 · 1ATR/가격구간 10% 중 좁은 범위'
        elif 'rsi_period' in e:
            label='상단 도달·하회 + RSI 과매도' if e.get('oversold') else '상단 도달·하회 · RSI 확인 대기' if e.get('rsi') is None else '상단 도달·하회 · RSI 과매도 미충족'
        else:label='상단 도달·하회'
        groups.setdefault(label,set()).add(e['period'])
    for label,periods in groups.items():
        group='·'.join(str(n)+'일' for n in sorted(periods))
        causes.append(f'{group} Discount {label}')
    if row['event']=='BUY_CANDIDATE':
        causes.append('AVWAP 회복 조건 충족')
    elif row['event']=='SUSPICION_STARTED' or row.get('mechanical_suspicion'):
        causes.append('AVWAP 아래 종가 형성')
    icon='🟢' if kind=='BUY_CANDIDATE' else '🟡'
    header=f'{icon} {row["ticker"]} · {title}'
    if causes:
        header+='\n'+'\n'.join('▸ '+cause for cause in causes)
    header+=f'\n미국 거래일: {session}'
    return header+'\n\n'+'\n\n'.join(paragraphs)+f'\n\n이날 종가는 {price(row["close"])}입니다.'
