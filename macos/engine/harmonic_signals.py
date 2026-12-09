"""Standalone first-confirmation alerts; never alert candidates or revisions."""
VERSION='harmonic-first-confirmation-v1'
# Deployment starts with future closed sessions; no historical backfill alerts.
EFFECTIVE_AFTER_SESSION='2026-11-12'
def evaluate(result,session):
    if not result or result.get('status')!='valid':
        return dict(status='DATA_BLOCKED',session=session,version=VERSION,patterns=[])
    fresh={e['pattern_id'] for e in result.get('events',[]) if e.get('code')=='HARMONIC_CONFIRMED' and e.get('direction')=='bullish' and e.get('session')==session}
    patterns=[p for p in result.get('patterns',[]) if p['pattern_id'] in fresh and p.get('direction')=='bullish' and p.get('stage')=='confirmed' and p.get('score',0)>=.9]
    if result.get('state')!='bullish':patterns=[]
    return dict(status='BUY_CANDIDATE' if patterns else 'NONE',session=session,version=VERSION,patterns=patterns)

def messages(report,session):
    if session<=EFFECTIVE_AFTER_SESSION:return []
    output=[]
    for row in report['results']:
        r=row.get('harmonic_signal',{})
        if row.get('date')!=session or row.get('behind_peer_latest') or r.get('session')!=session or r.get('status')!='BUY_CANDIDATE':continue
        patterns=r['patterns'];names=', '.join(dict.fromkeys(p['type'] for p in patterns))
        details='\n'.join(f"{p['type']}: D점 {p['pivot_session']} · 반전 관찰 구간 ${p['prz_low']:,.2f}–${p['prz_high']:,.2f}" for p in patterns)
        text=(f"🟢 {row['ticker']} · 매수 후보\n▸ Harmonics · 새 상승 패턴 확정 ({names})\n미국 거래일: {session}\n\n"
              f"후속 일봉을 통해 상승 패턴의 D점이 오늘 처음 확정됐습니다. 패턴 점수 90점 이상이며, 현재 하락 패턴과 충돌하지 않습니다.\n\n{details}\n\n"
              f"이날 종가는 ${row['close']:,.2f}입니다. D점 날짜로 소급한 신호가 아니라 오늘 확인된 매수 후보입니다.")
        output.append((f"{row['ticker']}|{session}|HARMONIC_BUY_CANDIDATE",text))
    return output
