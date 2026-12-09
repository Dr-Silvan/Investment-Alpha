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

def fetch(symbol, through_session=None):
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
    x=raw['chart']['result'][0];q=x['indicators']['quote'][0];bars=[]
    today=datetime.now(ZoneInfo('America/New_York')).date()
    for i,t in enumerate(x['timestamp']):
        d=datetime.fromtimestamp(t,ZoneInfo('America/New_York')).date()
        # Conservative research download: exclude current NY date. This is NOT
        # the final post-close scheduler; sessions/early closes need a calendar.
        if through_session is not None:
            if d.isoformat()>through_session:continue
        elif d>=today:continue
        vals={k:q[k][i] for k in ['open','high','low','close','volume']}
        if any(v is None for v in vals.values()):
            raise ValueError(f'Missing OHLCV on {d}; refusing silent gaps')
        b=Bar(d.isoformat(),**vals)
        if not b.low <= min(b.open,b.close) <= max(b.open,b.close) <= b.high:
            raise ValueError(f'{symbol} {d}: inconsistent OHLC (open/close outside low-high); signal held')
        bars.append(b)
    calculate(bars)  # input validation before saving
    return raw,bars,{'symbol':symbol,'provider':'Yahoo public chart (experimental)',
                     'retrieved_utc':datetime.now(timezone.utc).isoformat(),
                     'adjustment':'quote OHLCV as supplied; not normalized to TradingView',
                     'feed_parity':'unverified','current_ny_date_excluded':through_session is None,
                     'calendar_completed_through':through_session}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('ticker');p.add_argument('--output',default='data')
    a=p.parse_args();raw,bars,meta=fetch(a.ticker.upper());out=Path(a.output);out.mkdir(parents=True,exist_ok=True)
    stem=a.ticker.lower()
    for suffix,value in [('raw',raw),('bars',[asdict(b) for b in bars]),('metadata',meta)]:
        (out/f'{stem}_{suffix}.json').write_text(json.dumps(value,indent=2,allow_nan=False))
    print(f'Saved {len(bars)} bars. Experimental data; no order or notification sent.')
