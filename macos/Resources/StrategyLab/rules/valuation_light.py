"""Daily public valuation references; relative price context, never trading signals.
Same-provider current/annual trailing P/E. No news-extracted numbers enter the score.
"""
from pathlib import Path
from datetime import datetime, timezone, timedelta
from html.parser import HTMLParser
from urllib.parse import urlsplit
from contextlib import closing
import json,re,statistics,math,fcntl,time,hashlib,zlib
from official_filings import fetch,parse,connect,record
VERSION='relative-pe-v1'

class Table(HTMLParser):
    def __init__(self):
        super().__init__();self.rows=[];self.row=[];self.cell=None;self.title='';self.in_title=False
    def handle_starttag(self,tag,attrs):
        if tag=='title':self.in_title=True
        if tag=='tr':self.row=[]
        if tag in ('td','th'):self.cell=[]
    def handle_data(self,data):
        if self.in_title:self.title+=data
        if self.cell is not None:self.cell.append(data)
    def handle_endtag(self,tag):
        if tag=='title':self.in_title=False
        if tag in ('td','th') and self.cell is not None:
            self.row.append(' '.join(''.join(self.cell).split()));self.cell=None
        if tag=='tr':self.rows.append(self.row)

def number(x):
    try:
        n=float(str(x).replace(',',''));return n if math.isfinite(n) and n>0 else None
    except (ValueError,TypeError):return None

def parse_ratios(body,symbol):
    p=Table();p.feed(body.decode('utf-8',errors='replace'))
    if f'({symbol})' not in p.title or 'Financial Ratios' not in p.title:raise ValueError('symbol_or_page_mismatch')
    rows={r[0]:r[1:] for r in p.rows if r}
    headers=rows.get('Fiscal Year',[]);dates=rows.get('Period Ending',[]);values=rows.get('PE Ratio',[])
    if not headers or headers[0]!='Current' or not(len(headers)==len(dates)==len(values)):raise ValueError('table_schema_changed')
    def date(text):
        match=re.search(r'[A-Z][a-z]{2} \d{1,2}, \d{4}',text)
        if not match:raise ValueError('price_date_missing')
        return datetime.strptime(match[0],'%b %d, %Y').date().isoformat()
    years=[{'period':h,'date':date(d),'pe':number(v)} for h,d,v in zip(headers[1:6],dates[1:6],values[1:6])]
    _,visible=parse(body)
    update=re.search(r'Last updated:\s*([A-Z][a-z]{2} \d{1,2}, \d{4})',visible)
    financial_updated=date(update[1]) if update else None
    return {'financial_updated':financial_updated,'current_pe':number(values[0]),'price_date':date(dates[0]),'price':number(rows.get('Last Close Price',[None])[0]),'history':years}

def latest_session(now):
    from market_calendar import calendar
    cal=calendar(now)
    days=cal.sessions_in_range((now-timedelta(days=10)).date().isoformat(),now.date().isoformat())
    closed=[d for d in days if cal.session_close(d).to_pydatetime()+timedelta(minutes=20)<=now]
    return closed[-1].date().isoformat() if closed else None

def assess(data,now=None,expected_session=None):
    now=now or datetime.now(timezone.utc)
    out={'tone':'grey','title':'가격 판단 보류','message':'비교 자료를 확인하고 있습니다.','details':'','asof':data.get('price_date',''),
         'source':data.get('url',''),'version':VERSION}
    valid=[x['pe'] for x in data.get('history',[]) if x.get('pe') and x['pe']>0]
    history=data.get('history',[]);current=data.get('current_pe')
    why=None
    try:
        age=(now.date()-datetime.fromisoformat(data['price_date']).date()).days
        if age<0 or age>7:why='가격 기준일이 오래되었거나 유효하지 않아 판단을 보류합니다.'
        if any(x['date']>=data['price_date'] for x in history):why='과거 비교 시점이 현재 가격 시점과 맞지 않습니다.'
        if len({x['date'] for x in history})!=len(history):why='중복된 비교 시점이 있어 판단을 보류합니다.'
    except (KeyError,ValueError):why='가격 기준일을 확인하지 못했습니다.'
    if expected_session and data.get('price_date')!=expected_session:why='최신 장 마감 자료가 아직 반영되지 않아 가격 판단을 보류합니다.'
    if data.get('financial_updated'):
        financial_age=(now.date()-datetime.fromisoformat(data['financial_updated']).date()).days
        if financial_age<0 or financial_age>150:why='이익 자료의 갱신일이 오래되었거나 유효하지 않습니다.'
    else:why='이익 자료의 갱신일을 확인하지 못했습니다.'
    if not current or current<=0:why='이익이 없거나 P/E를 확인하지 못해 가격 수준을 비교할 수 없습니다.'
    if len(valid)<4:why='유효한 과거 결산 시점 자료가 4개 미만입니다.'
    if valid and max(valid)/min(valid)>4:why='과거 이익·평가배수의 변동이 너무 커 단순 비교를 보류합니다.'
    if data.get('error'):why='최근 수집에 실패했습니다. 이전 자료는 상세에서 확인할 수 있습니다.'
    if why:out['message']=why
    else:
        median=statistics.median(valid);ratio=current/median
        tone='green' if ratio<.8 else 'red' if ratio>1.2 else 'yellow'
        title={'green':'과거보다 저렴한 편','yellow':'과거와 비슷한 수준','red':'과거보다 비싼 편'}[tone]
        direction='낮습니다' if ratio<1 else '높습니다'
        out.update(tone=tone,title=title,message=f'이 회사의 과거 결산 시점에 비해, 이익 대비 가격이 약 {abs(ratio-1)*100:.0f}% {direction}.')
    caution=data.get('earnings_caution')
    if caution:
        out['message']+=' '+caution
        if out['tone']=='green':out.update(tone='grey',title='낮아 보이나 이익 확인 필요')
    values=' / '.join(f"{x['date']}: {x['pe'] if x.get('pe') else '비교 불가'}배" for x in history)
    out['details']=(f"가격 기준일: {data.get('price_date','미확인')} · 조회: {data.get('retrieved_at','미확인')}\n"
        f"이익 자료 갱신일: {data.get('financial_updated') or '미확인'} (공급원 표시)\n"
        f"현재 실적 P/E: {current if current else '미확인'}배 · 과거 중간값: {statistics.median(valid) if valid else '미확인'}배\n"
        f"{values}\n\n동일 공급원의 실적 P/E를 과거 최대 5개 결산 시점의 중간값과 비교합니다. 매일의 5년 평균이나 경쟁사 비교가 아닙니다. "
        "중간값의 80% 미만은 낮은 편, 120% 초과는 높은 편이며 그 사이는 비슷한 수준입니다. 경계는 넓은 참고 구간으로, 수익률을 보장하는 검증된 매매 기준이 아닙니다.\n"
        "낮은 P/E도 성장 둔화나 일시적으로 커진 이익 때문일 수 있습니다. 이 표시는 적정 주가·장기 투자 적합성·매수 추천을 뜻하지 않습니다. "
        "예상 이익 및 기사에 등장한 조정 EPS는 이 계산에 섞지 않습니다.\n출처: StockAnalysis / S&P Global Market Intelligence")
    if data.get('earnings_note'):out['details']+='\n\n실적 대조 기록: '+data['earnings_note']
    if data.get('news'):
        out['details']+='\n\n보조 자료 접근 결과 (재게시 자료는 독립 검증이 아님):\n'+'\n'.join(x.get('kind','')+' · '+x['status']+'\n'+x['url'] for x in data['news'])
    return out

def view(root,now=None):
    path=Path(root)/'data/valuation/price-levels.json'
    try:
        expected=latest_session(now or datetime.now(timezone.utc))
        return {s:assess(d,now,expected) for s,d in json.loads(path.read_text()).items()}
    except (OSError,ValueError,TypeError,KeyError):return {}

def run(root,now=None,max_symbols=3,fetcher=fetch):
    root=Path(root);now=now or datetime.now(timezone.utc);stamp=now.isoformat()
    from valuation_data import universe
    names,_=universe(root)
    session=latest_session(now)
    if not session:return {}
    folder=root/'data/valuation';folder.mkdir(parents=True,exist_ok=True)
    config=root/'config/public_valuation_sources.json'
    news=json.loads(config.read_text()) if config.exists() else {}
    facts_path=root/'config/official_reviews.json'
    facts=json.loads(facts_path.read_text()) if facts_path.exists() else {}
    cautions_path=root/'config/valuation_cautions.json'
    cautions=json.loads(cautions_path.read_text()) if cautions_path.exists() else {}
    with (folder/'public-reference.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return {}
        with closing(connect(folder/'public-reference.sqlite3')) as db:
            configuration=json.dumps({'news':news,'cautions':cautions,'reviews':facts,'version':VERSION},ensure_ascii=False,sort_keys=True).encode()
            config_hash=hashlib.sha256(configuration).hexdigest()
            with db:db.execute('INSERT OR IGNORE INTO documents VALUES (?,?,?)',(config_hash,zlib.compress(configuration),'application/json'))
            processed=0
            for symbol in sorted(names):
                prior=db.execute('SELECT checked_at,payload FROM checks WHERE symbol=? ORDER BY id DESC LIMIT 1',(symbol,)).fetchone()
                if prior:
                    prev=json.loads(prior[1])
                    if prev.get('price_date')==session and not prev.get('error'):continue
                    attempts=db.execute('SELECT checked_at,payload FROM checks WHERE symbol=? AND checked_at>=?',(symbol,stamp[:10])).fetchall()
                    count=sum(json.loads(p).get('expected_session')==session for _,p in attempts)
                    if count>=3 or (prev.get('expected_session')==session and now-datetime.fromisoformat(prior[0])<timedelta(hours=1)):continue
                if processed>=max_symbols:break
                processed+=1
                url=f'https://stockanalysis.com/stocks/{symbol.lower()}/financials/ratios/'
                result={'url':url,'retrieved_at':stamp,'news':[],'version':VERSION,'configuration_hash':config_hash,'expected_session':session,'earnings_note':facts.get(symbol,{}).get('note','')}
                try:
                    body,ctype,final=fetcher(url,{'stockanalysis.com','www.stockanalysis.com'})
                    record(db,symbol,url,stamp,body,ctype)
                    result.update(parse_ratios(body,symbol))
                    if result['price_date']!=session:result['error']='latest_close_not_available'
                    caution=cautions.get(symbol,{})
                    if caution.get('from','9999')<=result['price_date']<=caution.get('through','0000'):
                        result['earnings_caution']=caution['message']
                except Exception as error:
                    record(db,symbol,url,stamp,status='failed',detail=type(error).__name__)
                    if prior:result.update({k:v for k,v in json.loads(prior[1]).items() if k in ('current_pe','price_date','price','history','financial_updated','earnings_caution')})
                    result['error']=type(error).__name__
                # Public news is separate evidence, never silently a replacement EPS.
                for item in news.get(symbol,[])[:2]:
                    u=item['url'];entry=dict(item)
                    try:
                        b,c,f=fetcher(u,{urlsplit(u).hostname})
                        sha=record(db,symbol,u,stamp,b,c)
                        _,text=parse(b)
                        earnings=bool(re.search(r'(earnings per|per diluted|diluted earnings|\bEPS\b)',text,re.I))
                        entry.update(status='본문 확보 · 수치 검증 전' if earnings else '페이지 확보 · EPS 본문 미확인',hash=sha)
                    except Exception as error:
                        record(db,symbol,u,stamp,status='failed',detail=type(error).__name__);entry['status']='접근 실패 · '+type(error).__name__
                    result['news'].append(entry)
                with db:db.execute('INSERT INTO checks(symbol,checked_at,payload) VALUES (?,?,?)',(symbol,stamp,json.dumps(result,ensure_ascii=False)))
                time.sleep(.2)
            rows={s:json.loads(p) for s,p in db.execute('SELECT symbol,payload FROM checks ORDER BY id') if s in names}
            tmp=folder/'price-levels.tmp';tmp.write_text(json.dumps(rows,ensure_ascii=False,indent=2));tmp.replace(folder/'price-levels.json')
            return rows

if __name__=='__main__':
    import sys
    result=run(Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parent,max_symbols=23)
    print(json.dumps({s:assess(d)['title'] for s,d in result.items()},ensure_ascii=False))
