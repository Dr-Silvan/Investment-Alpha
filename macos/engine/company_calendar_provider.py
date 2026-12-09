"""Isolated vendor calendar query using existing ledger runtime; no AI calls."""
import sys,json,contextlib,io
from datetime import datetime
from zoneinfo import ZoneInfo
import yfinance as yf

def fetch(ticker):
 import pandas as pd
 day=datetime.now(ZoneInfo('America/New_York')).date()
 table=yf.Ticker(ticker).get_earnings_dates(limit=8)
 if table is None or table.empty:raise ValueError('실적 일정 자료 없음')
 upcoming=[];reported=[]
 for index,row in table.iterrows():
  d=index.date()
  if d>=day:upcoming.append(d.isoformat())
  if d<=day and pd.notna(row.get('Reported EPS')):reported.append(d.isoformat())
 return dict(next_date=min(upcoming) if upcoming else None,last_reported_on=max(reported) if reported else None,status='estimated',source_url='https://finance.yahoo.com/quote/'+ticker+'/calendar/',source='Yahoo Finance · 일정 예상 / 발표 확인은 Reported EPS 수신 기준')
if __name__=='__main__':
 try:
  with contextlib.redirect_stdout(io.StringIO()):event=fetch(sys.argv[1])
  print(json.dumps(dict(ok=True,event=event)))
 except Exception:print(json.dumps(dict(ok=False,error='공급자 일정 자료 없음')))
