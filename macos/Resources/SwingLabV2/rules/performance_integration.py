"""Conservative current-rule read projection; never rewrites source observations."""
import hashlib
from pathlib import Path

def integrate(observed,replayed,manifest,root):
    root=Path(root); hashes=manifest.get('code_hashes',{})
    required=('engine.py','signals.py','discount_signals.py','laser_signals.py','supplemental.py','stochastic_rules.py')
    compatible=all(n in hashes and (root/n).exists() and hashlib.sha256((root/n).read_bytes()).hexdigest()==hashes[n] for n in required)
    if not compatible:return []  # Never silently mix a stale replay with a changed engine.
    live_hash=hashlib.sha256(b''.join((root/n).read_bytes() for n in ('signals.py','discount_signals.py','laser_signals.py'))).hexdigest()[:12]
    chosen={}
    def key(r):return (r['ticker'],r['session'],r['strategy'],r['layer'],r['kind'],r['days'])
    for r in replayed:
        chosen[key(r)]=dict(r,provenance='과거 재현')
    for r in observed:
        if r['cohort']!='실시간 누적' or not r['rule'].endswith('/'+live_hash):continue
        expected=next((x['rule'].split('/')[0] for x in replayed if x['strategy']==r['strategy']),None)
        if r['rule'].split('/')[0]!=expected:continue
        chosen[key(r)]=dict(r,provenance='실제 관측')
    return [dict(r,id='integrated|'+r['id'],cohort='현재 전략의 성과',rule='current/'+r['strategy']) for r in chosen.values()]
