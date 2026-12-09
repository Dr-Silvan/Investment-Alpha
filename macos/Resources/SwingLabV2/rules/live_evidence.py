"""One causal supplemental schema for all live strategy records."""
from supplemental_v2 import analyze as calculate_evidence
from history_reconcile import sessions_between


def analyze(bars, metadata):
    days=[b.date for b in bars]
    expected=sessions_between(days[0],days[-1]);positions={d:i for i,d in enumerate(expected)}
    breaks=[days[i] for i in range(1,len(days)) if positions[days[i]]-positions[days[i-1]]!=1]
    result=calculate_evidence(bars,break_before=breaks,asof=days[-1])
    result['version']=result['rules_version']
    result['source']={'status':'partial' if breaks else 'valid','provider':metadata.get('provider','未確認'),
                      'adjustment_basis':metadata.get('adjustment','unknown'),
                      'retrieved_at':metadata.get('retrieved_utc'),
                      'missing_sessions':[d for d in expected if d not in set(days)],
                      'reason_codes':['SOURCE_HISTORY_GAP'] if breaks else []}
    result['quality']['provisional'].append('PRICE_ADJUSTMENT_PARITY_UNVERIFIED')
    return result
