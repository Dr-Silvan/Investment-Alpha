"""Daily market context, separately from stock votes. Bounded, fail-open IO."""
import csv, io, json, math, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from supplemental import ema, sma

VIX_URL='https://cdn-api.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv'


def download(url):
    request=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0'})
    with urllib.request.urlopen(request,timeout=8) as response:
        data=response.read(5_000_001)
        if len(data)>5_000_000:raise ValueError('response_too_large')
        return data.decode('utf-8-sig')


def unavailable(reason):return dict(status='missing',reason=reason)


def dated(rows,session,minimum):
    rows=[r for r in rows if r['date']<=session]
    if len(rows)<minimum:raise ValueError('history_short')
    if any(a['date']>=b['date'] for a,b in zip(rows,rows[1:])):raise ValueError('date_order')
    if rows[-1]['date']!=session:raise ValueError('stale_or_missing_session')
    if any(not math.isfinite(v) for r in rows for k,v in r.items() if k!='date'):raise ValueError('nonfinite')
    return rows


def spx(session):
    from zoneinfo import ZoneInfo
    data=json.loads(download('https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC?range=2y&interval=1d'))['chart']['result'][0]
    q=data['indicators']['quote'][0];rows=[]
    for i,t in enumerate(data['timestamp']):
        day=datetime.fromtimestamp(t,ZoneInfo('America/New_York')).date().isoformat()
        if day>session:continue
        if any(q[k][i] is None for k in ('high','low','close')):raise ValueError('missing_ohlc')
        r=dict(date=day,**{k:float(q[k][i]) for k in ('high','low','close')})
        if not 0<r['low']<=r['close']<=r['high']:raise ValueError('invalid_spx')
        rows.append(r)
    return spx_state(dated(rows,session,200))


def spx_state(rows):
    c=[r['close'] for r in rows];high=ema([r['high'] for r in rows],20)[-1];low=ema([r['low'] for r in rows],20)[-1]
    macd=[a-b for a,b in zip(ema(c,20),ema(c,65))];signal=ema(macd,9)[-1]
    state='상승' if c[-1]>high and macd[-1]>signal else '하락' if c[-1]<low and macd[-1]<signal else '혼조'
    return dict(status='available',date=rows[-1]['date'],state=state,close=c[-1],ema20_high=high,ema20_low=low,macd=macd[-1],signal=signal,
                sma200=sma(c,200)[-1],source='Yahoo ^GSPC 일봉 · 잠정 공급원',policy='derived')


def vix(session):
    rows=[]
    for r in csv.DictReader(io.StringIO(download(VIX_URL))):
        rows.append(dict(date=datetime.strptime(r['DATE'],'%m/%d/%Y').date().isoformat(),close=float(r['CLOSE'])))
    rows=dated(rows,session,21);values=[r['close'] for r in rows];x=values[-1];ma=sum(values[-20:])/20
    if any(v<=0 for v in values):raise ValueError('invalid_vix')
    return dict(status='available',date=session,value=x,sma20=ma,rising=x>values[-2],
                state='고변동·위험 증가' if x>30 and x>ma and x>values[-2] else '고변동' if x>30 else '30 이하',source='Cboe VIX daily',policy='derived')


def parse_pcr_page(text,session):
    # Parse JSON embedded in the public server-rendered page, never execute JS.
    import re
    chunks=[]
    for match in re.finditer(r'self\.__next_f\.push\((.*?)\)</script>',text):
        try:part=json.loads(match.group(1))
        except (ValueError,TypeError):continue
        if isinstance(part,list) and len(part)>1 and isinstance(part[1],str):chunks.append(part[1])
    stream=''.join(chunks);index=stream.index('"optionsData"')
    start=stream.rfind('{"data":',0,index)
    if start<0:raise ValueError('pcr_schema')
    data=json.JSONDecoder().raw_decode(stream[start:])[0]['data']
    if data['selectedDate']!=session:raise ValueError('stale_or_missing_session')
    options=data['optionsData']
    matches=[r for r in options['ratios'] if r['name']=='TOTAL PUT/CALL RATIO']
    if len(matches)!=1:raise ValueError('pcr_schema')
    x=float(matches[0]['value'])
    if not math.isfinite(x) or x<0:raise ValueError('invalid_pcr')
    return dict(status='available',date=session,value=x,state='극단 구간 ≥1.4' if x>=1.4 else '1.4 미만',
                source='Cboe total put/call · USI:PCC 동일성 미검증',policy='context_only')


def pcr(session):
    return parse_pcr_page(download('https://www.cboe.com/us/options/market_statistics/daily/?dt='+session),session)


def breadth_state(rows,session):
    """Optional verified upstream data. NYSE universe, unchanged issues excluded.
    Ratio-adjusted MSI anchored at zero on first supplied session; not absolute level.
    """
    rows=dated(rows,session,200)
    for r in rows:
        if r['advances']<0 or r['declines']<0 or r['advances']+r['declines']<=0:raise ValueError('invalid_breadth')
    rana=[1000*(r['advances']-r['declines'])/(r['advances']+r['declines']) for r in rows]
    mo=[a-b for a,b in zip(ema(rana,19),ema(rana,39))]
    return dict(status='available',date=session,oscillator=mo[-1],summation=sum(mo),anchor=rows[0]['date'],
                state='개선' if mo[-1]>0 else '악화' if mo[-1]<0 else '보합',source='검증된 NYSE A/D 입력',policy='zero_anchor_no_level_vote')


def collect(session,folder,refresh=False):
    from market_calendar import completed
    if not session or not completed(session):return dict(session=session or '',summary='시장 분석: 완료 거래일 확인 대기',components={})
    folder=Path(folder);cache=folder/(session+'.json')
    if not refresh and cache.exists():return json.loads(cache.read_text())
    components={k:unavailable('검증된 데이터 공급원 미연결') for k in ('SPX','VIX','PCR','Breadth')}
    if refresh:
        def safe(name,fn):
            try:return name,fn(session)
            except Exception as error:
                reasons={'missing_ohlc':'공급자 OHLC 누락','stale_or_missing_session':'요청 거래일 자료 미갱신','history_short':'과거 자료 부족'}
                return name,unavailable(reasons.get(str(error),'당일 자료 확보 실패: '+type(error).__name__))
        with ThreadPoolExecutor(max_workers=3) as pool:
            for name,value in pool.map(lambda pair:safe(*pair), [('SPX',spx),('VIX',vix),('PCR',pcr)]):components[name]=value
    # A/D must come from a verified provider; never approximate it with the watchlist.
    available=sum(x['status']=='available' for x in components.values())
    labels=[f"{k} {v.get('state','자료 없음')}"+(f" ({v['value']:.2f})" if 'value' in v else '') for k,v in components.items()]
    result=dict(session=session,components=components,status='complete' if available==4 else 'partial',
                retrieved_utc=datetime.now(timezone.utc).isoformat(),summary='시장 '+session+' · '+' / '.join(labels)+f' · 확보 {available}/4')
    if refresh:
        folder.mkdir(parents=True,exist_ok=True)
        temp=cache.with_suffix('.tmp');temp.write_text(json.dumps(result,ensure_ascii=False,allow_nan=False));temp.replace(cache)
    return result
