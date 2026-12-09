"""Market v2 collection bridged to the existing operating v1 evidence/UI contract."""
from datetime import datetime,timezone
import json
from pathlib import Path
from market_model import build,REASONS,presentation
from market_sources_v2 import fetch_all,session_contract


def collect(session,folder,refresh=False):
    folder=Path(folder);legacy=folder/(session+'.json')
    if not refresh and legacy.exists():return json.loads(legacy.read_text())
    sessions,closed=session_contract(session);now=datetime.now(timezone.utc)
    observations=fetch_all(session,reference_cache=folder.parent/'external_breadth') if refresh and now>=datetime.fromisoformat(closed) else {}
    snapshot=build(session,asof=datetime.now(timezone.utc).isoformat(),closed_at=closed,sessions=sessions,observations=observations)
    # A transient retry failure must not erase already verified same-session data.
    if refresh and legacy.exists():
        try:
            old=json.loads(legacy.read_text());previous=old.get('market_v2',{})
            original=folder/'revisions'/previous['snapshot_id']/'observations.json'
            prior=json.loads(original.read_text()) if original.exists() else {}
            if previous.get('session')==session:
                def status(s,name):
                    return (s.get('price_proxy',{}) if name=='PriceProxy' else s.get('components',{}).get(name,{})).get('status')
                for name in ('SPX','VIX','PCR','PriceProxy'):
                    if status(snapshot,name) not in ('valid','provisional') and status(previous,name) in ('valid','provisional') and name in prior:
                        observations[name]=prior[name]
                snapshot=build(session,asof=datetime.now(timezone.utc).isoformat(),closed_at=closed,sessions=sessions,observations=observations)
        except (OSError,ValueError,KeyError,TypeError):pass
    ui=presentation(snapshot);components={}
    for name,c in snapshot['components'].items():
        available=c['status'] in ('valid','provisional')
        reason=' / '.join(REASONS.get(r,r) for r in c.get('reason_codes',[]))
        components[name]=dict(status='available' if available else c['status'],
                              date=c.get('session',c.get('observation_session','')),
                              source=c.get('provider',''),reason=reason,
                              source_status=c['status'],values=c.get('values',c.get('last_values',{})),
                              invalid_sessions=c.get('invalid_sessions',[]))
    result=dict(session=session,status=snapshot['status'],components=components,
                summary=ui['summary'],details=ui['details'],retrieved_utc=snapshot['asof'],
                snapshot_id=snapshot['snapshot_id'],market_v2=snapshot)
    if refresh:
        folder.mkdir(parents=True,exist_ok=True);archive=folder/'revisions'/snapshot['snapshot_id'];archive.mkdir(parents=True,exist_ok=True)
        for name,obj in [('snapshot.json',snapshot),('observations.json',observations)]:
            target=archive/name
            if not target.exists():
                with target.open('x') as f:json.dump(obj,f,ensure_ascii=False,indent=2,allow_nan=False)
        latest=folder.parent/'market_v2'/'latest.json';latest.parent.mkdir(parents=True,exist_ok=True)
        pointer=latest.with_suffix('.json.tmp');pointer.write_text(json.dumps(snapshot,ensure_ascii=False,allow_nan=False));pointer.replace(latest)
        temp=legacy.with_suffix('.json.tmp');temp.write_text(json.dumps(result,ensure_ascii=False,allow_nan=False));temp.replace(legacy)
    return result
