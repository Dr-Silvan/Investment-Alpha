"""Laser daily candidate alerts, not a portfolio simulator or a full book port."""
import math
from supplemental import ema, series
from supplemental_v2 import stochastic_events
from history_reconcile import sessions_between

VERSION='laser-daily-candidate-v2'
EVENT_LABELS={'RSI_RECOVER30':'RSI가 30을 상향 회복',
              'STOCH_RECOVER20':'Stochastic 두 선이 과매도 구간에서 20 위로 회복',
              'MACD_CROSS_UP':'MACD가 신호선을 상향 돌파'}


def decide(values,events):
    """Explicit state/event distinction; thresholds are strictly above."""
    required=('close','ema50','rsi','k','d','macd','macd_signal')
    if any(not isinstance(values.get(k),(int,float)) or isinstance(values[k],bool)
           or not math.isfinite(values[k]) for k in required):
        return dict(status='DATA_BLOCKED',conditions={},events=[],values=values)
    conditions=dict(price_above_ema50=values['close']>values['ema50'],rsi_above30=values['rsi']>30,
                    stoch_both_above20=min(values['k'],values['d'])>20,
                    macd_above_signal=values['macd']>values['macd_signal'])
    events=[x for x in EVENT_LABELS if x in events]
    ready=all(conditions.values())
    return dict(status='BUY_CANDIDATE' if ready and events else 'SUSPICION_STARTED' if ready else 'NOT_READY',
                conditions=conditions,events=events,values=values)


def evaluate(bars):
    dates=[b.date for b in bars]
    base=dict(version=VERSION,session=dates[-1] if dates else None,
              scope='daily_recovery_branch',policy='book_derived_daily_interpretation')
    if len(bars)<200 or tuple(dates)!=sessions_between(dates[0],dates[-1]):
        return dict(base,status='DATA_BLOCKED',reason='일봉 준비 부족 또는 거래일 누락',conditions={},events=[],values={})
    s=series(bars);events=[]
    if s['RSI'][-2] is not None and s['RSI'][-1] is not None and s['RSI'][-2]<=30<s['RSI'][-1]:
        events.append('RSI_RECOVER30')
    if any(e['code']=='RECOVER20' for e in stochastic_events(s['Stochastic'],s['D'])[-1]):
        events.append('STOCH_RECOVER20')
    if s['MACD'][-2]<=s['MACD_signal'][-2] and s['MACD'][-1]>s['MACD_signal'][-1]:
        events.append('MACD_CROSS_UP')
    values=dict(close=bars[-1].close,ema50=ema([b.close for b in bars],50)[-1],
                rsi=s['RSI'][-1],k=s['Stochastic'][-1],d=s['D'][-1],
                macd=s['MACD'][-1],macd_signal=s['MACD_signal'][-1])
    return dict(base,**decide(values,events))


def market_context(market,session):
    snapshot=market.get('market_v2',{})
    if snapshot.get('session')!=session:
        return False,'시장 확인 불완전 · 같은 거래일의 시장 자료 없음'
    components=snapshot.get('components',{})
    spx=components.get('SPX',{});breadth=components.get('Breadth',{})
    # Only valid same-session determinations can block. Unknown is annotated.
    if spx.get('status')=='valid' and spx.get('state') in ('DOWN','MIXED'):
        return True,'시장 상승 조건 미충족'
    if breadth.get('status')=='valid' and breadth.get('state')=='OPPOSES':
        return True,'시장 가격 방향과 내부 확산도 상충'
    if (spx.get('state')=='UP' and breadth.get('state')=='CONFIRMS'
        and all(components.get(k,{}).get('status')=='valid' for k in ('SPX','VIX','PCR','Breadth'))):
        return False,'시장 상승·내부 확산도 확인'
    return False,'시장 확인 불완전 · 종목의 회복 조건으로 감지'


def messages(report,session,config):
    if not config.get('enabled') or session<=config['effective_after_session']:
        return []
    blocked,context=market_context(report.get('market',{}),session)
    # Market is supporting context only; it never suppresses stock conditions.
    output=[]
    for row in report['results']:
        result=row.get('laser',{})
        if row['date']!=session or row.get('behind_peer_latest') or result.get('session')!=session or result.get('status') not in ('BUY_CANDIDATE','SUSPICION_STARTED'):
            continue
        v=result['values'];events=' · '.join(EVENT_LABELS[e] for e in result['events'])
        buy=result['status']=='BUY_CANDIDATE'
        text=(f'{"🟢" if buy else "🟡"} {row["ticker"]} · {"매수 후보" if buy else "의심"}\n▸ Laser · {"새 회복 신호" if buy else "네 지표 동의"}\n미국 거래일: {session}\n\n'
              f'종가는 ${v["close"]:,.2f}로 EMA50(${v["ema50"]:,.2f}) 위에서 마감했습니다. '
              f'RSI는 {v["rsi"]:.2f}, Stochastic K·D는 {v["k"]:.2f}·{v["d"]:.2f}이며, MACD가 신호선 위에 있습니다.\n\n'
              + (f'오늘의 새 회복 신호: {events}.' if buy else '네 지표가 동의하지만 오늘 새 회복 신호는 없어 의심 단계로 관찰합니다.')
              + f'\n\n시장 참고: {context}.')
        output.append((f'{row["ticker"]}|{session}|LASER_{result["status"]}',text))
    return output
