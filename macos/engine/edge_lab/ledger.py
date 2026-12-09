"""Holdout ledger: remembers every rule version that has looked at a sealed period.

Each look leaks information. When different rule versions keep being checked on
the same holdout, the holdout slowly turns into development data; the report says so.
"""
from datetime import datetime, timezone
import json
from pathlib import Path


def record(path, holdout_start, end, rule_hash, reserved):
    path = Path(path)
    prior = []
    if path.exists():
        prior = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    same = [p for p in prior if p['holdout_start'] == holdout_start and p['end'] == end
            and p['reserved'] == reserved]
    other_rules = sorted({p['rule_hash'] for p in same} - {rule_hash})
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as f:
        f.write(json.dumps(dict(at=datetime.now(timezone.utc).isoformat(), holdout_start=holdout_start,
                                end=end, rule_hash=rule_hash, reserved=reserved)) + '\n')
    if other_rules:
        return (f'이 봉인 구간은 이미 다른 규칙 버전 {len(other_rules)}개가 확인했습니다. '
                '규칙을 고친 뒤 같은 구간에서 다시 통과했다면 과최적화일 수 있으니, '
                '새 봉인 구간(더 최근 데이터)으로 확인하세요.')
    return None
