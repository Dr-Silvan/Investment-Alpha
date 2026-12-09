"""Public event calendars; date-only entries never pretend to have exact times."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from html import unescape
import json,re

FED='https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm'
NASDAQ='https://api.nasdaq.com/api/calendar/earnings?date='
EARNINGS_PAGE='https://www.nasdaq.com/market-activity/earnings'
NY=ZoneInfo('America/New_York')
# Context companies are separate from the user's trading/signal watchlist.
CORE={'NVDA','MSFT','AAPL','AMZN','GOOGL','META','TSLA'}
def text(s):return re.sub(r'\s+',' ',unescape(re.sub('<[^>]+>',' ',s))).strip()

def parse_fomc(raw,now):
    sections=re.split(r'(20\d{2}) FOMC Meetings',raw)
    today=now.astimezone(NY).date();end=today+timedelta(days=7);out=[];recognized=0
    for i in range(1,len(sections)-1,2):
        year=int(sections[i])
        pairs=re.findall(r'fomc-meeting__month[^>]*>(.*?)</div>\s*<div[^>]*fomc-meeting__date[^>]*>(.*?)</div>',sections[i+1],re.S)
        for month,days in pairs:
            month=text(month);days=text(days).rstrip('*')
            match=re.fullmatch(r'(\d{1,2})(?:\s*[-–]\s*(\d{1,2}))?',days)
            if not match:continue # Unscheduled notation votes are not regular meetings.
            try:
                start=datetime.strptime(f'{year} {month} {match[1]}','%Y %B %d').date()
                finish=start.replace(day=int(match[2] or match[1]))
            except ValueError:continue
            recognized+=1
            if finish<today or start>end:continue
            stamp=datetime.combine(finish,datetime.min.time(),NY)
            out.append(dict(title=f'FOMC 회의 · {start.isoformat()}~{finish.isoformat()} (연준 공식 예정)',
                at=stamp.isoformat(),koreaTime=f'미국 {start:%m-%d}~{finish:%m-%d} · 발표 시각 별도 확인',
                url=FED,precision='date_range',certainty='official_scheduled',startDate=start.isoformat(),endDate=finish.isoformat()))
    if not recognized:raise ValueError('FOMC calendar schema changed')
    return out

def parse_earnings(raw,day,tickers):
    obj=json.loads(raw);data=obj.get('data')
    if not isinstance(data,dict):raise ValueError('Earnings unavailable')
    # The response must explicitly match the requested date.
    reported=datetime.strptime(data['asOf'],'%a, %b %d, %Y').date()
    if reported.isoformat()!=day:raise ValueError('Wrong earnings date')
    rows=data.get('rows')
    if rows is None:raise ValueError('Earnings rows unavailable')
    if not isinstance(rows,list):raise ValueError('Earnings schema changed')
    out=[];wanted=set(tickers)|CORE;seen=set()
    for row in rows:
        symbol=row.get('symbol')
        if symbol not in wanted or symbol in seen:continue
        seen.add(symbol)
        timing={'time-pre-market':'장 시작 전','time-after-hours':'장 종료 후','time-not-supplied':'시각 미정'}.get(row.get('time'),'시각 미정')
        stamp=datetime.combine(reported,datetime.min.time(),NY)
        out.append(dict(title=f'{symbol} 실적 발표 · {timing} (예상·기업 확정 미검증)',
            at=stamp.isoformat(),koreaTime=f'미국 {reported:%m-%d} · {timing}',url=EARNINGS_PAGE+'?date='+day,
            precision='date_window',certainty='estimated_unverified',ticker=symbol,
            scope='watchlist' if symbol in tickers else 'market_core',sourceUrl=NASDAQ+day))
    return out

def collect(now,tickers,fetch):
    events=[];status=[]
    try:
        rows=parse_fomc(fetch(FED),now);events+=rows;status.append('FOMC 공식 7일 일정: '+str(len(rows))+'건')
    except Exception:status.append('FOMC 공식 일정 수신 실패 · 일정 없음으로 판단하지 않음')
    today=now.astimezone(NY).date()
    days=[(today+timedelta(days=i)).isoformat() for i in range(1,8)]
    def one(day):
        try:return day,parse_earnings(fetch(NASDAQ+day),day,tickers),True
        except Exception:return day,[],False
    with ThreadPoolExecutor(max_workers=3) as pool:results=list(pool.map(one,days))
    for _,rows,_ in results:events+=rows
    failed=[day for day,_,ok in results if not ok]
    status.append(f'Nasdaq 실적 일정: {len(results)-len(failed)}/{len(days)}일 조회 · 감시 종목 및 주요 7종목 · 기업 확정 미검증')
    if failed:status.append('실적 일정 미확인 날짜: '+', '.join(failed))
    return events,status
