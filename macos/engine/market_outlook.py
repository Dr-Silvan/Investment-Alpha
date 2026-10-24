"""Human-readable market weather. Description only, never a stock signal gate."""
VERSION='market-weather-v1.1-risk-precedence'
USABLE=('valid','provisional')


def outlook(snapshot):
    c=snapshot['components'];price=c['SPX'];basis='S&P 500 지수 기준'
    if price.get('state')=='UNKNOWN':
        proxy=snapshot.get('price_proxy',{})
        if proxy.get('status') in USABLE:
            price=proxy;basis=proxy['universe']+' ETF 대체 참고'
    trend=price.get('state','UNKNOWN');vix=c['VIX']
    valid_vix=vix.get('status') in USABLE
    v=vix.get('values',{}) if valid_vix else {}
    level=v.get('value');previous=v.get('previous')
    change_pct=100*v['change']/previous if previous and 'change' in v else None
    rapid=change_pct is not None and change_pct>=10
    if level is not None and level>=30:
        headline='불안';icon='cloud.bolt.rain.fill';tone='risk'
        message=(f'VIX가 {level:.2f}로 높은 변동성 구간이며, 대표 가격의 추세는 아직 확인하지 못했습니다.' if trend=='UNKNOWN'
                 else f'VIX가 {level:.2f}로 높은 변동성 구간이어서 큰 가격 변동에 주의가 필요합니다.')
    elif trend=='UNKNOWN':
        headline='판단 보류';icon='questionmark.circle.fill';tone='unknown'
        message='대표 가격의 추세 자료를 확보하지 못했습니다. 확보된 변동성·옵션 자료는 상세에서 확인할 수 있습니다.'
    elif trend=='DOWN':
        headline='불안';icon='cloud.bolt.rain.fill';tone='risk'
        message='대표 가격이 하락 흐름을 보이고 있어 신중한 접근이 필요한 상태입니다.'
    elif trend=='UP' and level is not None and level<20 and not rapid:
        headline='양호';icon='sun.max.fill';tone='calm'
        message='대표 가격은 상승 흐름이며 예상 변동성도 비교적 차분합니다.'
    else:
        headline='주의';icon='cloud.sun.fill';tone='caution'
        message=('대표 가격의 방향이 섞여 있어 추세를 더 확인할 필요가 있습니다.' if trend=='MIXED'
                 else '대표 가격은 상승 흐름이지만 변동성 측면에서는 경계가 필요합니다.' if valid_vix
                 else '대표 가격은 상승 흐름이지만 변동성 자료가 없어 종합 판단은 제한적입니다.')
    if rapid and (level is None or level<30):
        if trend=='UP' and headline=='주의':message=f'추세는 상승이지만 변동성이 전일보다 {change_pct:.1f}% 높아져 경계가 필요합니다.'
        elif trend=='MIXED':message=f'추세가 혼조인 가운데 변동성도 전일보다 {change_pct:.1f}% 높아졌습니다.'
        elif trend=='DOWN':message=f'추세가 하락하고 변동성도 전일보다 {change_pct:.1f}% 높아져 신중한 접근이 필요합니다.'
    breadth=c['Breadth']
    opposed=breadth.get('status') in USABLE and breadth.get('state')=='OPPOSES'
    if opposed:
        if headline=='양호':headline='주의';icon='cloud.sun.fill';tone='caution'
        message+=' 검증된 시장 참여도는 가격 추세와 반대여서 확인이 필요합니다.'
    values=price.get('values',{});close=values.get('close');long=values.get('sma200')
    location=('200일선 위' if close>long else '200일선 아래' if close<long else '200일선과 같음') if close is not None and long is not None else '확인 대기'
    participation={'CONFIRMS':'가격 추세와 일치','OPPOSES':'가격 추세와 반대','MIXED':'혼재'}.get(breadth.get('state'),'미확인') if breadth.get('status') in USABLE else '미확인'
    axes='현재 추세: '+{'UP':'상승','DOWN':'하락','MIXED':'혼조'}.get(trend,'미확인')+' · 장기 위치: '+location+'\n변동성: '+(f'VIX {level:.2f}' if level is not None else '당일 자료 대기')+' · 시장 참여도: '+participation
    message=headline+': '+message
    sections=['현재 시장 상황 · '+VERSION+'\n'+headline+' · '+message,
              '요약 규칙: 지수 또는 검증된 ETF의 EMA20 고저 채널·MACD(20/65/9) 추세와 VIX를 조합한 설명용 해석입니다. '
              '확인된 VIX≥30은 추세 자료 누락 여부와 무관하게 불안, 하락 추세도 불안, 상승 추세·VIX<20·VIX 일간 상승률<10%는 양호, 그 외는 주의이며 추세 미확인·고변동성 근거 없음은 판단 보류입니다. '
              'VIX는 예상 변동성이지 실제 투자자의 감정이나 상승·하락 확률은 아닙니다. '
              'Put/Call과 미확보한 시장 확산도를 임의의 방향 점수로 더하지 않습니다.']
    if basis.endswith('대체 참고'):
        sections.append('ETF 대체 근거: 지수의 추세를 계산할 연속 자료가 불완전하여 '+price['universe']+
                        ' ETF 자체의 325거래일 자료로 계산했습니다. 지수와 가격 단위·분배금·추적 오차가 다르며 지수 가격으로 환산하거나 이어 붙이지 않았습니다. '
                        'ETF는 시장 내부 확산도(상승 종목 수 등)를 대체하지 않습니다.\n공급원: '+price.get('provider','')+
                        '\n거래일: '+price.get('session','')+'\n조회: '+price.get('retrieved_at','')+
                        '\n자료 해시: '+price.get('input_sha256','')+'\n'+str(price.get('values',{})))
    if c['Breadth'].get('state')=='UNKNOWN':sections.append('시장 내부 확산도는 공급원 미연결로 미확인입니다. 현재 요약은 확보된 대표 가격·변동성을 기반으로 한 제한적 시장 설명입니다.')
    reference=snapshot.get('external_breadth',{})
    if reference.get('status')=='reference_only':
        sections.append(f"외부 시장 참여도 참고 · {reference['session']}\n상승 {reference['advancing']:,}개 · 하락 {reference['declining']:,}개 · 보합 {reference['unchanged']:,}개. 전체 {reference['population']:,}개 중 상승 비중 {reference['advance_fraction']:.1%}.\n미국 상장 보통주 재구성 집계이며 NYSE 공식 통계와 다릅니다. 현재 시장 판정에는 합산하지 않습니다.\n출처: "+reference['source_url']+"\n확인: "+reference['captured_at'])
    elif reference:
        sections.append('외부 시장 참여도 참고: 해당 거래일의 검증 가능한 수치를 확보하지 못했습니다. 이전 날짜를 당일 값으로 대체하지 않습니다.')
    return dict(headline=headline,message=message,icon=icon,tone=tone,basis=basis,
                detail_sections=sections,axes=axes)


def readable_summary(snapshot):
    c=snapshot['components'];price=c['SPX']
    label='S&P 500'
    if price.get('state')=='UNKNOWN' and snapshot.get('price_proxy',{}).get('status') in USABLE:
        price=snapshot['price_proxy'];label=price['universe']+' ETF'
    trend={'UP':'상승','DOWN':'하락','MIXED':'혼조','UNKNOWN':'확인 대기'}.get(price.get('state'),'확인 대기')
    lines=[f"미국 {snapshot['session']} 장 마감 · {label} {trend} 추세"]
    if price.get('state')=='UNKNOWN' and c['SPX'].get('last_values',{}).get('close') is not None:
        lines.append(f"S&P 500 종가 {c['SPX']['last_values']['close']:.2f} 확보 · 과거 일봉 확인 필요: "+', '.join(c['SPX'].get('invalid_sessions',[])))
    ref=snapshot.get('external_breadth',{})
    if c['Breadth'].get('state')=='UNKNOWN' and ref.get('status')=='reference_only' and ref.get('session')==snapshot['session']:
        direction='상승 종목이 더 많았습니다' if ref['advancing']>ref['declining'] else '하락 종목이 더 많았습니다' if ref['declining']>ref['advancing'] else '상승·하락 종목 수가 같았습니다'
        lines.append(f"시장 참여도: {direction}. 상승 {ref['advancing']:,}개 · 하락 {ref['declining']:,}개 · 상승 비중 {ref['advance_fraction']:.1%} (외부 미국 보통주 집계)")
        lines.append('지수 추세와 개별 종목의 상승·하락 분포는 서로 다를 수 있습니다.')
    elif c['Breadth'].get('state')=='UNKNOWN':lines.append('시장 참여도: 해당 거래일 자료를 확보하지 못했습니다.')
    else:lines.append('시장 참여도: '+{'CONFIRMS':'가격 추세와 일치','OPPOSES':'가격 추세와 반대','MIXED':'상충·혼재'}.get(c['Breadth'].get('state'),'확인 대기'))
    v=c['VIX']
    if v.get('status') in USABLE:lines.append(f"변동성 VIX {v['values']['value']:.2f} · 전일 대비 {v['values']['change']:+.2f}")
    else:lines.append('변동성: 자료 확인 대기')
    p=c['PCR']
    if p.get('status') in (*USABLE,'reference'):
        value=p['values']['total_put_call'];date=p.get('observation_session') if p['status']=='reference' else snapshot['session']
        lines.append(f"옵션 거래: 콜 100건당 풋 약 {value*100:.0f}건 · {date} Total Put/Call {value:.2f}")
    else:lines.append('옵션 거래: 자료 확인 대기')
    return '\n'.join(lines)


def observed_history(latest, folder):
    """Describe contiguous stored observations, not an inferred historical regime."""
    import json
    from market_model import presentation
    from history_reconcile import sessions_between
    current=presentation(latest)['headline'];rows={latest['session']:current}
    for path in sorted(folder.glob('????-??-??.json'))[-60:]:
        try:
            snap=json.loads(path.read_text())['market_v2']
            if snap['session']<latest['session']:rows[snap['session']]=presentation(snap)['headline']
        except (ValueError,KeyError,TypeError):continue
    dates=list(sessions_between(min(rows),latest['session']))
    run=0;start=latest['session'];previous=None
    for day in reversed(dates):
        if day not in rows:break
        if rows[day]!=current:previous=rows[day];break
        run+=1;start=day
    text=f'저장 관측 기준: {start}부터 {run}거래일 {current}'
    if previous:text=f'{start} 관측에서 {previous} → {current} · '+str(run)+'거래일 유지'
    return text+' · 현재 규칙으로 해석한 저장 자료 범위'
