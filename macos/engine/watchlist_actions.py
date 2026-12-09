"""User-triggered list and analysis operations. Never sends notifications."""
from pathlib import Path
from datetime import datetime,timezone,timedelta
import contextlib,fcntl,json,re,uuid,sqlite3,hashlib
import control_store as store

def symbols(text):
    return store._symbols('\n'.join(re.split(r'[\s,;]+',text.strip())))

def session():
    from market_calendar import calendar,DELAY
    now=datetime.now(timezone.utc);cal=calendar(now)
    days=cal.sessions_in_range((now-timedelta(days=14)).date().isoformat(),now.date().isoformat())
    return [d.date().isoformat() for d in days if cal.session_close(d).to_pydatetime()+DELAY<=now][-1]

@contextlib.contextmanager
def locked(root):
    path=Path(root)/'data/notifications/worker.lock';path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('자동 검사 또는 다른 작업이 진행 중입니다. 완료 후 다시 실행해주세요.')
        yield

def execute(action,value,root):
    root=Path(root)
    with locked(root):
        if action in ('bulk-add','bulk-remove'):
            selected=symbols(value or '')
            if not selected:raise ValueError('티커를 입력하거나 종목을 선택해주세요.')
            errors=[];done=[]
            from scan_watchlist import scan_one
            day=session() if action=='bulk-add' else None
            for ticker in selected:
                try:
                    if action=='bulk-add':
                        row=scan_one(ticker,root/'data/watchlist',True,through_session=day)
                        if row['date']!=day:raise ValueError('최신 마감 자료 없음')
                    store.set_stock(ticker,action=='bulk-add',root,validated=action=='bulk-add');done.append(ticker)
                except Exception as error:errors.append(ticker+': '+str(error))
            return {'ok':True,'message':f'{len(done)}/{len(selected)}종목 처리 완료\n'+', '.join(done)+('\n처리 보류\n'+'\n'.join(errors) if errors else '')}
        tickers=store.active_tickers(root)
        if not tickers:raise ValueError('감시 종목을 먼저 등록해주세요.')
        day=session()
        if action=='manual-scan':
            from scan_watchlist import run,verify_chart_cache
            from notify_signals import messages
            from laser_signals import messages as laser_messages
            from harmonic_signals import messages as harmonic_messages
            from notification_policy import eligible
            report=run({'tickers':tickers},root/'data/watchlist',True,through_session=day)
            valid=[]
            for row in report['results']:
                try:
                    verify_chart_cache(row,root/'data/watchlist');valid.append(row)
                except Exception as error:report['errors'][row['ticker']]=str(error)
            report['results']=valid
            config=json.loads((root/'discount_config.json').read_text())
            items=messages(report,day,calendar_checked=True,discount_enabled=config.get('delivery_enabled',False))
            items+=laser_messages(report,day,json.loads((root/'laser_config.json').read_text()))
            items+=harmonic_messages(report,day);items=eligible(items)
            save_manual(root,report,items,day)
            signals={k.split('|')[0] for k,_ in items}
            details='\n'.join(r['ticker']+(' · 신호 있음' if r['ticker'] in signals else ' · 신규 알림 조건 미충족')+' / Swing '+str(r.get('event','미확인'))+' / Laser '+str(r.get('laser',{}).get('status','미확인')) for r in valid)
            errors='\n'.join(k+': '+v for k,v in report['errors'].items())
            return {'ok':True,'partial':bool(report['errors']),'message':f'{day} 마감 · 정상 {len(valid)}/{len(tickers)}종목 · 신호 {len(set(k.split("|")[0] for k,_ in items))}종목\n중앙 화면의 재분석에서 확인하세요. 텔레그램 미발송.\n'+details+('\n보류\n'+errors if errors else '')}
        if action=='performance-register':
            from scan_watchlist import scan_one
            from historical_replay import replay
            from enrich_replay import enrich
            from harmonic_performance import build
            identity=hashlib.sha256(json.dumps([day,sorted(tickers),'registration-v2']).encode()).hexdigest()[:24]
            run=root/'data/performance/registrations'/identity
            history=run/'input/history';history.mkdir(parents=True,exist_ok=True)
            checkpoint=run/'checkpoint.json'
            saved=json.loads(checkpoint.read_text()) if checkpoint.exists() else {}
            def save():
                temp=checkpoint.with_suffix('.tmp');temp.write_text(json.dumps(saved));temp.replace(checkpoint)
            def progress(message):
                from screening_workflow import read,write
                state=read(root)
                if state.get('status')=='running':state['message']=message;write(root,state)

            good=[];errors=[]
            for ticker in list(dict.fromkeys(tickers+['SPY'])):
                try:
                    progress(f'5년 가격 자료 확인 · {ticker} · {len(good)}/{len(tickers)}종목')
                    if ticker not in saved.get('downloaded',[]):
                        scan_one(ticker,run/'input',True,through_session=day)
                        saved.setdefault('downloaded',[]).append(ticker);save()
                    if ticker in tickers:good.append(ticker)
                except Exception as error:errors.append(ticker+': '+str(error))
            download_failed=bool(errors)
            if saved.get('base_good')!=good:
                for key in ('base','ready','harmonics'):saved.pop(key,None)
            if saved.get('base'):
                base=Path(saved['base']);manifest=json.loads((base/'manifest.json').read_text())
            else:
                progress('5년 전략 재현 계산 중 · 가격 수집 완료')
                base=run/('base-'+uuid.uuid4().hex)
                manifest=replay(history,good,base,day)
                saved['base']=str(base);saved['base_good']=good;save()
            included=[x['ticker'] for x in manifest['coverage'] if x['status']=='ok']
            errors += [x['ticker']+': '+x['reason'] for x in manifest['coverage'] if x['status']!='ok']
            if not included:raise ValueError('5년 분석 가능한 종목이 없습니다.\n'+'\n'.join(errors))
            # Publish only fully evaluated tickers; exclusion evidence stays in manifest.
            manifest.update(universe=included,requested_universe=tickers,complete=True,excluded=errors)
            (base/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False))
            with sqlite3.connect(base/'replay.sqlite3') as db:
                for ticker in set(good)-set(included):db.execute('DELETE FROM signals WHERE ticker=?',(ticker,))
            if saved.get('ready'):ready=Path(saved['ready'])
            else:
                progress('시장·보조지표별 성과 집계 중')
                ready=run/('ready-'+uuid.uuid4().hex);enrich(base,history,ready)
                saved['ready']=str(ready);save()
            if not saved.get('harmonics'):
                progress('하모닉스 성과 집계 중');build(ready,ready/'harmonics.json')
                saved['harmonics']=True;save()
            pointer=root/'data/performance/registered.json';tmp=pointer.with_suffix('.tmp')
            tmp.write_text(json.dumps({'path':str(ready),'tickers':included,'excluded':errors,'asof':day},ensure_ascii=False));tmp.replace(pointer)
            return {'ok':True,'partial':download_failed,'message':f'5년 성과 등록 완료 · {len(included)}/{len(tickers)}종목 · {day} 기준\n말풍선과 전략 성과 화면에 반영됩니다.'+('\n분석 제외\n'+'\n'.join(errors) if errors else '')}
        raise ValueError('Unknown action')


def performance_view(root):
    from performance_tracking import view,read
    from performance_integration import integrate
    from harmonic_performance import project
    root=Path(root);pointer=read(root/'data/performance/registered.json',{}) or {}
    if not pointer:return view(root)
    folder=Path(pointer['path']);replay=read(folder/'summary.json')
    if not replay:return view(root)
    summary=read(root/'data/performance/summary.json') or dict(asof=replay['asof'],activated='',note='5년 과거 재현 · 비용·배당 제외',records=[])
    observed=summary['records'];historical=replay['records']
    summary['records']=integrate(observed,historical,read(folder/'manifest.json',{}),root)+observed+historical
    summary['records']+=project(observed,read(folder/'harmonics.json'),root)
    return summary


def save_manual(root,report,items,day):
    rows={r['ticker']:r for r in report['results']}
    with store.connection(root) as db:
        for ticker in rows:
            db.execute("DELETE FROM signal_records WHERE ticker=? AND session=? AND origin='manual_reanalysis' AND event_key LIKE ?",(ticker,day,'%|manual|watchlist-v1'))
        for key,body in items:
            ticker,session,kind=key.split('|')
            db.execute('INSERT OR REPLACE INTO signal_records VALUES (?,?,?,?,?,?,?,?)',(key+'|manual|watchlist-v1',ticker,session,kind,body,'manual_reanalysis',None,json.dumps(rows[ticker],ensure_ascii=False)))
    path=Path(root)/'data/watchlist/manual_scan.json'
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(dict(report,manual_signal_keys=[k for k,_ in items]),ensure_ascii=False));tmp.replace(path)
