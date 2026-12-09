"""Data consistency checks, not intrinsic-value estimates or buy signals."""
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
import math

def number(x):
    return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x)

def validate(raw,session):
    info=raw.get('info',{});price=info.get('currentPrice')
    checks={};flags=[];estimates=[]
    stamp=info.get('regularMarketTime')
    quote_date=datetime.fromtimestamp(stamp,timezone.utc).astimezone(ZoneInfo('America/New_York')).date().isoformat() if number(stamp) and 0<stamp<4102444800 else None
    checks['quote_session']='same_date_only' if quote_date==session else 'missing_or_different_date'
    if quote_date!=session:flags.append('가격 시점 미확인 또는 거래일 불일치')
    checks['currency']=info.get('currency') or 'unknown'
    for kind,epskey,pekey in [('trailing','trailingEps','trailingPE'),('forward','forwardEps','forwardPE')]:
        eps=info.get(epskey);pe=info.get(pekey)
        calc=price/eps if number(price) and price>0 and number(eps) and eps>0 else None
        difference=abs(calc/pe-1) if calc is not None and number(pe) and pe>0 else None
        checks[kind]={'recomputed_pe':calc,'reported_pe':pe,'relative_difference':difference,
                      'arithmetic':'consistent_within_rounding' if difference is not None and difference<=.005 else 'unverified_or_mismatch',
                      'accounting_basis':'unverified'}
        if difference is not None and difference>.005:flags.append(kind+' P/E 산술 불일치')
    metadata={x.get('period'):x for x in raw.get('earnings_periods',[]) if isinstance(x,dict)}
    for label in ('0y','+1y'):
        row=raw.get('earnings_estimate',{}).get(label,{})
        eps=row.get('avg');currency=row.get('currency')
        period=metadata.get(label,{}).get('endDate')
        # Require explicit currency AND actual period end. Never label FY EPS as NTM.
        usable=bool(period) and currency==info.get('currency') and bool(currency) and number(eps) and eps>0 and number(price) and price>0
        trend=raw.get('eps_trend',{}).get(label,{})
        revisions={}
        for n in (7,30,60,90):
            old=trend.get(str(n)+'daysAgo');current=trend.get('current')
            revisions[str(n)]=current/old-1 if number(old) and old>0 and number(current) else None
        estimates.append(dict(period_label=label,period_end=period,currency=currency,eps=eps,
                              analyst_count=row.get('numberOfAnalysts'),period_pe=price/eps if usable else None,
                              revision_ratios=revisions,revision_basis='provider within-row history; rollover lineage unverified'))
    matches=[x['period_label'] for x in estimates if number(info.get('forwardEps')) and number(x['eps']) and abs(info['forwardEps']-x['eps'])<=.00001]
    checks['forward_eps_numeric_matches']=matches # Not evidence of definition.
    flags+=['GAAP·조정 EPS 정의 미검증',
            '전망 갱신시각 및 과거 수정치의 기간 전환 처리 미검증',
            '공시 대조·분할 조정·동종기업 비교 미완료']
    return dict(version='valuation-validation-v1',checks=checks,period_estimates=estimates,flags=flags,
                fair_value_eligible=False,valuation_signal=None,
                display_scope='provider reference; arithmetic consistency is not fundamental validation')
