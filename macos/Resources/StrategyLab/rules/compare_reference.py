"""Compare screenshot references. This report is NOT full Pine parity certification."""
import json
from dataclasses import asdict
from pathlib import Path
from engine import Bar,calculate
refs=[
 {'date':'2025-03-05','close':38.745,'volume':20666706,'vwap':38.470637376,'direction':1,'anchor_date':'2025-01-13','anchor_price':36.955,'anchor_label':'HL'},
 {'date':'2025-03-06','close':37.94,'volume':25405890,'vwap':38.4545882707,'direction':1,'anchor_date':'2025-01-13','anchor_price':36.955,'anchor_label':'HL'},
 {'date':'2025-03-07','close':38.645,'volume':23234438,'vwap':38.4547296528,'direction':1,'anchor_date':'2025-01-13','anchor_price':36.955,'anchor_label':'HL'}]
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('bars',type=Path);a=p.parse_args()
    states={x.date:x for x in calculate([Bar(**b) for b in json.loads(a.bars.read_text())])}
    rows=[]
    for ref in refs:
        s=states.get(ref['date'])
        if s is None:raise ValueError(f'Missing reference date {ref["date"]}')
        rows.append({'reference':ref,'python':asdict(s),'vwap_error':s.vwap-ref['vwap'],
                     'volume_error':s.volume-ref['volume'],
                     'state_matches':all(getattr(s,k)==ref[k] for k in ['direction','anchor_date','anchor_label']),
                     'same_close_side':(s.close>s.vwap)==(ref['close']>ref['vwap'])})
    report={'status':'PARTIAL CROSS-PROVIDER CHECK; NOT PARITY CERTIFIED','source':'user TradingView screenshots vs experimental Yahoo quote OHLCV','rows':rows}
    Path('data/xlu_reference_comparison.json').write_text(json.dumps(report,indent=2))
    for r in rows:print(r['reference']['date'],'VWAP delta',f'{r["vwap_error"]:+.10f}','volume delta',r['volume_error'],'state match',r['state_matches'])
