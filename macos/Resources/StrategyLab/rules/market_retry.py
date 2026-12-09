"""Bounded market-only refresh after stock scanning completes; never sends messages."""
from pathlib import Path
from datetime import datetime,timezone,timedelta
import json
from valuation_light import latest_session
from market_runtime import collect

def ready(snapshot,session):
    if snapshot.get('session')!=session:return False
    c=snapshot.get('components',{});ok=('valid','provisional')
    price=c.get('SPX',{}).get('status') in ok or snapshot.get('price_proxy',{}).get('status') in ok
    return price and all(c.get(k,{}).get('status') in ok for k in ('VIX','PCR'))

def run(root,now=None):
    root=Path(root);now=now or datetime.now(timezone.utc);session=latest_session(now)
    if not session:return 'no_completed_session'
    folder=root/'data/supplemental';latest=folder/'market_v2/latest.json'
    snapshot=json.loads(latest.read_text()) if latest.exists() else {}
    if ready(snapshot,session):return 'complete'
    path=folder/'market_retry.json';state=json.loads(path.read_text()) if path.exists() else {}
    attempts=state.get('attempts',[]) if state.get('session')==session else []
    attempts=[a for a in attempts if a[:10]==now.date().isoformat()]
    if len(attempts)>=6:return 'daily_limit'
    prior=attempts[-1] if attempts else snapshot.get('asof') if snapshot.get('session')==session else None
    if prior and now-datetime.fromisoformat(prior)<timedelta(hours=1):return 'cooldown'
    folder.mkdir(parents=True,exist_ok=True)
    state={'session':session,'attempts':attempts+[now.isoformat()]}
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(state));tmp.replace(path)
    result=collect(session,folder/'market',refresh=True)
    print('시장 자료 재확인:',session,result['status'],flush=True)
    return 'refreshed'
