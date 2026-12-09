"""Experimental public Yahoo chart reader. No stability/availability guarantee.
Uses provider quote OHLCV unchanged; adjclose is NOT substituted for OHLC.
Production feed selection and adjustment parity remain open.
"""
import argparse,json,re,urllib.request,time
import urllib.error
from datetime import datetime,timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from engine import Bar,calculate
from dataclasses import asdict

def fetch(symbol, through_session=None, saved_snapshot=None):
    if through_session is not None:
        from market_calendar import completed
        if not completed(through_session):
            raise ValueError("Requested session has not completed with the 20-minute buffer")
    if not re.fullmatch(r'[A-Z0-9.^=-]{1,20}',symbol):
        raise ValueError('Invalid ticker')
    url=f'https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=10y&interval=1d'
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0'}),timeout=20) as r:
                raw=json.load(r)
            break
        except (OSError, urllib.error.URLError) as error:
            if isinstance(error, urllib.error.HTTPError) and error.code not in (429,500,502,503,504):
                raise
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)

    error=raw.get('chart',{}).get('error')
    if error:raise ValueError(f'Provider error: {error}')
    return parse_response(symbol,raw,through_session=through_session,saved_snapshot=saved_snapshot)


def parse_response(symbol,raw,through_session=None,saved_snapshot=None):
    x=raw['chart']['result'][0];q=x['indicators']['quote'][0];rows=[]
    today=datetime.now(ZoneInfo('America/New_York')).date()
    for i,t in enumerate(x['timestamp']):
        d=datetime.fromtimestamp(t,ZoneInfo('America/New_York')).date()
        if through_session is not None:
            if d.isoformat()>through_session:continue
        elif d>=today:continue
        rows.append(dict(date=d.isoformat(),**{k:q[k][i] for k in ['open','high','low','close','volume']}))
    received=datetime.now(timezone.utc).isoformat();extra={}
    missing=[r['date'] for r in rows if any(r[k] is None for k in ['open','high','low','close','volume'])]
    if missing:
        if saved_snapshot is None or through_session is None:
            raise ValueError(f'Missing OHLCV on {missing[0]}; refusing silent gaps')
        from history_reconcile import restore
        bars,extra=restore(rows,saved_snapshot,symbol,through_session,received)
    else:
        bars=[Bar(**r) for r in rows]
    for b in bars:
        if not b.low <= min(b.open,b.close) <= max(b.open,b.close) <= b.high:
            raise ValueError(f'{symbol} {b.date}: inconsistent OHLC (open/close outside low-high); signal held')
    calculate(bars)
    if through_session and (not bars or bars[-1].date!=through_session):
        raise ValueError('Requested completed session not returned')
    return raw,bars,{'symbol':symbol,'provider':'Yahoo public chart (experimental)',
                     'retrieved_utc':received,
                     'adjustment':'quote OHLCV as supplied; not normalized to TradingView',
                     'feed_parity':'unverified','current_ny_date_excluded':through_session is None,
                     'calendar_completed_through':through_session,**extra}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('ticker');p.add_argument('--output',default='data')
    a=p.parse_args();raw,bars,meta=fetch(a.ticker.upper());out=Path(a.output);out.mkdir(parents=True,exist_ok=True)
    stem=a.ticker.lower()
    for suffix,value in [('raw',raw),('bars',[asdict(b) for b in bars]),('metadata',meta)]:
        (out/f'{stem}_{suffix}.json').write_text(json.dumps(value,indent=2,allow_nan=False))
    print(f'Saved {len(bars)} bars. Experimental data; no order or notification sent.')
