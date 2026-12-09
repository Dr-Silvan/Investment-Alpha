"""Versioned company briefs and screening membership. No orders or signal edits."""
from pathlib import Path
from datetime import date,datetime,timezone
from zoneinfo import ZoneInfo
import json,hashlib,uuid,re,contextlib,subprocess,sys
import control_store as store

SCHEMA='company-intelligence-v1'
def today():return datetime.now(ZoneInfo('America/New_York')).date()
def utc():return datetime.now(timezone.utc).isoformat()
def sha(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
def schema(db):
 db.executescript('''
 CREATE TABLE IF NOT EXISTS company_profiles(ticker TEXT PRIMARY KEY,company_id TEXT NOT NULL,payload TEXT NOT NULL,imported_at TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS company_versions(id INTEGER PRIMARY KEY,ticker TEXT,payload TEXT,imported_at TEXT);
 CREATE TABLE IF NOT EXISTS company_notes(ticker TEXT PRIMARY KEY,note TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS company_calendar(ticker TEXT PRIMARY KEY,payload TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS screening_rounds(id TEXT PRIMARY KEY,screened_on TEXT,created_at TEXT,criteria TEXT,members TEXT,changes TEXT);
 ''')
@contextlib.contextmanager
def connection(root):
 with store.connection(root) as db:
  schema(db);yield db

def valid_date(value,field,optional=True):
 if value in (None,'') and optional:return
 if not isinstance(value,str):raise ValueError(field+'은 YYYY-MM-DD 날짜여야 합니다.')
 try:date.fromisoformat(value)
 except ValueError:raise ValueError(field+' 날짜 형식 오류')

def validate(document):
 if not isinstance(document,dict):raise ValueError('JSON 최상위 항목은 객체여야 합니다.')
 if document.get('schema_version')!=SCHEMA:raise ValueError('지원하지 않는 기업 JSON 버전입니다.')
 policy={'earnings_notice_days':7,'earnings_urgent_days':1,'company_review_age_days':120,'screening_age_days':90,'new_earnings_fraction':0.3}
 if 'update_policy' in document and document['update_policy']!=policy:raise ValueError('이 버전의 갱신 정책은 7일/1일/120일/90일/30%입니다.')
 rows=document.get('companies')
 if not isinstance(rows,list) or not 1<=len(rows)<=500:raise ValueError('기업 목록은 1~500개여야 합니다.')
 seen=set()
 for p in rows:
  if not isinstance(p,dict):raise ValueError('기업 항목 형식 오류')
  ticker=p.get('ticker','');store._symbols(ticker)
  if not re.fullmatch(r'[A-Z][A-Z0-9.-]{0,19}',ticker) or ticker in seen:raise ValueError('중복 또는 잘못된 티커: '+ticker)
  seen.add(ticker)
  for key in ('company_id','company_name','business_summary'):
   if not isinstance(p.get(key),str) or not p[key].strip():raise ValueError(ticker+': '+key+' 필요')
  for key in ('industry','sector','economic_moat','investment_thesis','change_summary'):
   if key in p and not isinstance(p[key],str):raise ValueError(ticker+': '+key+' 문자열 필요')
  for key in ('growth_drivers','risk_factors','macro_drivers','review_questions','investment_tags'):
   if not isinstance(p.get(key,[]),list) or any(not isinstance(x,str) for x in p.get(key,[])):raise ValueError(ticker+': '+key+' 문장 목록 필요')
  for key in ('reviewed_on','financial_reviewed_on','last_earnings_reviewed_on'):
   valid_date(p.get(key),key)
   if p.get(key) and date.fromisoformat(p[key])>today():raise ValueError(ticker+': 미래 검토일은 허용하지 않습니다.')
  if p.get('verification','unverified') not in ('unverified','reviewed'):raise ValueError('검증 상태 오류')
  sources=p.get('sources',[])
  if not isinstance(sources,list):raise ValueError('sources 목록 필요')
  for source in sources:
   if not isinstance(source,dict) or not isinstance(source.get('title'),str) or not isinstance(source.get('url',''),str):raise ValueError('출처 형식 오류')
   url=source.get('url','')
   if url and not url.startswith(('https://','http://')):raise ValueError('출처 링크는 HTTP(S)만 허용합니다.')
  if p.get('verification')=='reviewed' and (not p.get('reviewed_on') or not sources):raise ValueError(ticker+': 검토일과 출처가 필요합니다.')
  event=p.get('earnings',{})
  if not isinstance(event,dict):raise ValueError('earnings 형식 오류')
  for key in ('next_date','last_reported_on','checked_on'):valid_date(event.get(key),key)
  for key in ('last_reported_on','checked_on'):
   if event.get(key) and date.fromisoformat(event[key])>today():raise ValueError('미래의 실적 확인일은 허용하지 않습니다.')
  if event.get('status','unknown') not in ('unknown','estimated','confirmed'):raise ValueError('실적 일정 상태 오류')
  for key in ('source','source_url','error'):
   if event.get(key) is not None and not isinstance(event[key],str):raise ValueError('실적 출처 형식 오류')
  if event.get('status')=='confirmed' and not event.get('source_url','').startswith('https://'):raise ValueError('확정 일정의 출처가 필요합니다.')
  if p.get('last_earnings_reviewed_on') and not p.get('financial_reviewed_on'):raise ValueError('실적 반영 시 재무 검토일도 필요합니다.')
 return document

def read_package(path):
 p=Path(path)
 if p.suffix.lower()!='.json' or p.stat().st_size>5_000_000:raise ValueError('5MB 이하 JSON 파일을 선택해주세요.')
 return validate(json.loads(p.read_text()))

def import_plan(root,document):
 changes=[]
 with connection(root) as db:
  for p in document['companies']:
   old=db.execute('SELECT payload,company_id FROM company_profiles WHERE ticker=?',(p['ticker'],)).fetchone()
   if old:
    if old['company_id']!=p['company_id']:raise ValueError(p['ticker']+': 기업 식별자가 다릅니다. 티커 변경·기업 변경을 먼저 확인해주세요.')
    previous=json.loads(old['payload'])
    for field in ('reviewed_on','financial_reviewed_on','last_earnings_reviewed_on'):
     if previous.get(field) and (p.get(field) or '')<previous[field]:raise ValueError(p['ticker']+': 이전 검토일을 되돌리는 파일입니다. 최신 정보를 포함해주세요.')
    status='변경 없음' if previous==p else '정보 갱신'
   else:status='신규 기업 정보'
   changes.append(p['ticker']+' · '+status)
 return changes

def import_package(root,args,apply=False):
 document=read_package(args['path']);digest=sha(document);changes=import_plan(root,document)
 if apply:
  if args.get('digest')!=digest:raise ValueError('파일이 변경되었습니다. 미리보기를 다시 확인해주세요.')
  with connection(root) as db:
   for p in document['companies']:
    encoded=json.dumps(p,ensure_ascii=False)
    old=db.execute('SELECT payload FROM company_profiles WHERE ticker=?',(p['ticker'],)).fetchone()
    if old and old['payload']==encoded:continue
    db.execute('INSERT INTO company_versions(ticker,payload,imported_at) VALUES(?,?,?)',(p['ticker'],encoded,utc()))
    db.execute('INSERT OR REPLACE INTO company_profiles VALUES(?,?,?,?)',(p['ticker'],p['company_id'],encoded,utc()))
 return dict(ok=True,digest=digest,message=('기업 정보 반영 완료. 감시 목록·사용자 메모는 유지됩니다.\n' if apply else '기업 정보 미리보기 · 아직 반영하지 않았습니다.\n')+'\n'.join(changes))

def screening_plan(root,args):
 from watchlist_actions import symbols
 members=symbols(args.get('tickers',''));screened=args.get('screened_on',today().isoformat())
 valid_date(screened,'선별일',False)
 if date.fromisoformat(screened)>today():raise ValueError('미래 선별일은 허용하지 않습니다.')
 if not members:raise ValueError('빈 목록 교체는 지원하지 않습니다. 전체 감시 해제를 사용해주세요.')
 store.sync_watchlist(root)
 with connection(root) as db:
  known={r['symbol']:bool(r['active']) for r in db.execute('SELECT symbol,active FROM stocks')}
 changes={'유지':sorted(s for s in members if known.get(s)), '신규':sorted(s for s in members if s not in known),'재편입':sorted(s for s in members if s in known and not known[s]),'제외':sorted(s for s,a in known.items() if a and s not in members)}
 return dict(members=members,screened_on=screened,criteria=str(args.get('criteria','사용자 스크리닝')),changes=changes,digest=sha(dict(known=known,members=members,screened_on=screened,criteria=args.get('criteria','사용자 스크리닝'))))

def replace_screening(root,args,apply=False):
 from watchlist_actions import locked,session
 with locked(root):
  plan=screening_plan(root,args)
  if apply:
   if __import__('screening_workflow').status(root).get('status') in ('running','starting'):raise ValueError('목록 분석이 진행 중입니다. 완료 후 목록을 변경해주세요.')
   if args.get('digest')!=plan['digest']:raise ValueError('목록 또는 입력이 변경됐습니다. 미리보기를 다시 확인해주세요.')
   from scan_watchlist import scan_one
   day=session();errors=[]
   for ticker in plan['changes']['신규']+plan['changes']['재편입']:
    try:
     row=scan_one(ticker,Path(root)/'data/watchlist',True,through_session=day)
     if row['date']!=day:raise ValueError('최신 완료 거래일 자료 없음')
    except Exception as e:errors.append(ticker+': '+str(e))
   if errors:raise ValueError('목록을 변경하지 않았습니다. 검증 실패 종목을 확인해주세요.\n'+'\n'.join(errors))
   path=Path(root)/'종목목록.txt';previous=path.read_bytes() if path.exists() else None
   try:
    with connection(root) as db:
     db.execute('BEGIN IMMEDIATE');now=utc()
     for label,names in plan['changes'].items():
      for ticker in names:
       if label=='유지':continue
       active=label!='제외';action={'신규':'added','재편입':'restored','제외':'removed'}[label]
       db.execute('INSERT INTO stocks VALUES(?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET active=excluded.active,removed_utc=excluded.removed_utc,validated_utc=CASE WHEN excluded.active=1 THEN excluded.validated_utc ELSE stocks.validated_utc END',(ticker,int(active),now,None if active else now,now if active else None))
       db.execute('INSERT INTO stock_history(symbol,action,occurred_utc) VALUES(?,?,?)',(ticker,action,now))
     db.execute('INSERT INTO screening_rounds VALUES(?,?,?,?,?,?)',(uuid.uuid4().hex,plan['screened_on'],now,plan['criteria'],json.dumps(plan['members']),json.dumps(plan['changes'],ensure_ascii=False)))
     text='# 제어판과 자동 검사가 공유하는 종목 목록\n'+'\n'.join(plan['members'])+'\n'
     tmp=path.with_suffix('.tmp');tmp.write_text(text);tmp.replace(path)
     db.execute("INSERT OR REPLACE INTO settings VALUES('watchlist_hash',?)",(hashlib.sha256(text.encode()).hexdigest(),))
   except Exception:
    if previous is not None:path.write_bytes(previous)
    else:path.unlink(missing_ok=True)
    raise
  return dict(ok=True,digest=plan['digest'],message=('목록 교체 완료\n' if apply else '목록 교체 미리보기 · 아직 반영하지 않았습니다.\n')+'\n'.join(f'{k} {len(v)}개: '+(', '.join(v) or '없음') for k,v in plan['changes'].items()))

def status(profile,event,day):
 badges=[];needs=False;new=False
 reviewed=profile.get('financial_reviewed_on') or profile.get('reviewed_on')
 last=event.get('last_reported_on')
 if profile.get('verification')!='reviewed':badges.append('기업 설명 검증 필요');needs=True
 if last and (not profile.get('last_earnings_reviewed_on') or last>profile['last_earnings_reviewed_on']):badges.append('새 실적 미반영 · 기업 검토 필요');needs=True;new=True
 if not reviewed:badges.append('검토일 미등록');needs=True
 elif (day-date.fromisoformat(reviewed)).days>=120:badges.append('검토 기한 경과 · 120일');needs=True
 upcoming=event.get('next_date');imminent=False
 if upcoming:
  delta=(date.fromisoformat(upcoming)-day).days
  label='확정' if event.get('status')=='confirmed' else '예상'
  checked=event.get('checked_on')
  stale=not checked or (day-date.fromisoformat(checked)).days>3
  if 0<=delta<=7:
   imminent=delta<=1
   badges.append(('실적 발표 임박' if imminent else '실적 발표 예정')+f' · D−{delta} · {label}'+(' · 일정 재확인 필요' if stale else ''))
  elif delta<0 and (not last or last<upcoming):badges.append('예정일 경과 · 발표 여부 확인 중')
 else:badges.append('다음 실적 일정 미확인')
 if event.get('error'):badges.append('일정 조회 실패 · 기존 정보 유지')
 return dict(badges=badges,needs_review=needs,new_earnings=new,imminent=imminent)

def overview(root,day=None):
 day=day or today();store.sync_watchlist(root)
 with connection(root) as db:
  profiles={r['ticker']:json.loads(r['payload']) for r in db.execute('SELECT * FROM company_profiles')}
  events={r['ticker']:json.loads(r['payload']) for r in db.execute('SELECT * FROM company_calendar')}
  notes={r['ticker']:r['note'] for r in db.execute('SELECT * FROM company_notes')}
  active={r['symbol'] for r in db.execute('SELECT symbol FROM stocks WHERE active=1')}
  rounds=[dict(r) for r in db.execute('SELECT * FROM screening_rounds ORDER BY created_at DESC LIMIT 30')]
  histories={}
  for r in db.execute('SELECT symbol,action,occurred_utc FROM stock_history ORDER BY id'):histories.setdefault(r['symbol'],[]).append(dict(r))
  versions={}
  for r in db.execute('SELECT ticker,payload,imported_at FROM company_versions ORDER BY id DESC'):
   versions.setdefault(r['ticker'],[]).append(dict(imported_at=r['imported_at'],profile=json.loads(r['payload'])))
 companies=[]
 for ticker in sorted(active|set(profiles)):
  p=profiles.get(ticker,{'ticker':ticker,'company_id':'unverified:'+ticker,'company_name':ticker,'business_summary':'기업 정보 JSON을 불러와주세요.','verification':'unverified'})
  event=dict(p.get('earnings',{}));fetched=events.get(ticker,{})
  # Never downgrade an officially confirmed, current imported date to a vendor estimate.
  if fetched:
   if event.get('status')=='confirmed' and (event.get('next_date') or '')>=day.isoformat():
    if fetched.get('last_reported_on'):event['last_reported_on']=max(event.get('last_reported_on') or '',fetched['last_reported_on'])
    event['error']=fetched.get('error','')
   else:event.update(fetched)
  flags=status(p,event,day);history=histories.get(ticker,[])
  membership='재편입' if history and history[-1]['action']=='restored' else '감시 중' if ticker in active else '보관'
  companies.append(dict(ticker=ticker,profile=p,active=ticker in active,earnings=event,note=notes.get(ticker,''),history=history,versions=versions.get(ticker,[]),membership=membership,**flags))
 watched=[c for c in companies if c['active']];new=sum(c['new_earnings'] for c in watched);n=len(watched)
 age=(day-date.fromisoformat(rounds[0]['screened_on'])).days if rounds else None
 reasons=[]
 if n and new/n>=.30:reasons.append(f'{n}종목 중 {new}종목에 새 실적 미반영 ({new/n:.0%})')
 if age is None:reasons.append('스크리닝 기준일 미등록')
 elif age>=90:reasons.append(f'마지막 스크리닝 후 {age}일 경과')
 return dict(workflow=__import__('screening_workflow').status(root),companies=companies,rounds=rounds,summary='목록 재검토 권장 · '+' / '.join(reasons) if reasons else f'현재 감시 {n}종목 · 새 실적 미반영 {new}종목 · 마지막 스크리닝 {age}일 전',needs_screening=bool(reasons),review_count=sum(c['needs_review'] for c in watched),unknown_calendar=sum(not c['earnings'].get('next_date') for c in watched),policy='실적 7일 전 안내 · 전날/당일 강조 · 기업 검토 120일 · 새 실적 30% 또는 선별 후 90일에 목록 재검토')

def refresh_calendar(root):
 from watchlist_actions import locked
 with locked(root):return refresh_calendar_unlocked(root)

def refresh_calendar_unlocked(root):
 root=Path(root);day=today().isoformat();todo=[]
 with connection(root) as db:
  for ticker in store.active_tickers(root):
   row=db.execute('SELECT payload FROM company_calendar WHERE ticker=?',(ticker,)).fetchone();old=json.loads(row[0]) if row else {}
   if old.get('attempted_on')!=day:todo.append((ticker,old))
 if not todo:return dict(ok=True,message='오늘 실적 일정 확인을 이미 수행했습니다. 저장된 일정을 사용합니다.')
 runtime=root.parent/'investment/.venv/bin/python'
 if not runtime.exists():return dict(ok=False,error='실적 일정 조회용 투자 장부 런타임이 없습니다.')
 from concurrent.futures import ThreadPoolExecutor
 def fetch_one(item):
  ticker,old=item;result=dict(old,attempted_on=day);success=False
  try:
   proc=subprocess.run([str(runtime),'-B',str(root/'company_calendar_provider.py'),ticker],capture_output=True,text=True,timeout=20)
   data=json.loads(proc.stdout)
   if not data.get('ok'):raise ValueError(data.get('error','자료 없음'))
   incoming=data['event']
   if not incoming.get('last_reported_on') and old.get('last_reported_on'):incoming['last_reported_on']=old['last_reported_on']
   result.update(incoming,checked_on=day,error='');success=True
  except Exception:result['error']='공급자 자료 확인 실패'
  return ticker,result,success
 successful=0
 with ThreadPoolExecutor(max_workers=3) as pool:
  for ticker,result,success in pool.map(fetch_one,todo):
   successful+=int(success)
   with connection(root) as db:db.execute('INSERT OR REPLACE INTO company_calendar VALUES(?,?)',(ticker,json.dumps(result)))
 return dict(ok=True,message=f'실적 일정 확인 {successful}/{len(todo)}종목 · 실패 시 기존 정보와 확인 필요 표시를 유지합니다.')

def command(action,value,root):
 args=json.loads(value or '{}')
 if action in ('company-preview','company-import'):return import_package(root,args,action=='company-import')
 if action=='screening-analyze':return __import__('screening_workflow').start(root)
 if action in ('screening-preview','screening-apply'):
  if action=='screening-apply' and args.get('company_path'):
   document=read_package(args['company_path']);import_plan(root,document)
   if sha(document)!=args.get('company_digest'):raise ValueError('기업 JSON이 변경되었습니다. 다시 선택해주세요.')
  result=replace_screening(root,args,action=='screening-apply')
  if action=='screening-apply':
   if args.get('company_path'):import_package(root,{'path':args['company_path'],'digest':args['company_digest']},True)
   follow=__import__('screening_workflow').start(root);result['message']+='\n'+follow['message']
  return result
 if action=='company-calendar':return refresh_calendar(root)
 if action=='company-note':
  store._symbols(args['ticker']);note=str(args.get('note',''))
  if len(note)>20000:raise ValueError('메모가 너무 깁니다.')
  with connection(root) as db:db.execute('INSERT OR REPLACE INTO company_notes VALUES(?,?)',(args['ticker'],note))
  return dict(ok=True,message='메모 저장 완료')
 if action=='company-export':
  view=overview(root);payload=dict(schema_version='company-review-request-v1',exported_at=utc(),policy=view['policy'],screening_rounds=view['rounds'],companies=[c for c in view['companies'] if c['active']])
  dest=Path(args['path'])
  if dest.exists():raise ValueError('기존 파일이 있습니다. 다른 이름을 선택해주세요.')
  dest.write_text(json.dumps(payload,ensure_ascii=False,indent=2));return dict(ok=True,message='검토 요청 파일 저장 완료: '+str(dest))
 raise ValueError('지원하지 않는 기업 정보 작업')
