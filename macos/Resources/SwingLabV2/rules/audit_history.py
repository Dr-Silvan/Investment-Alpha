"""Offline historical signal-behavior audit, not user-label or profit validation.
Indicators are calculated from full cached history before slicing the audit dates.
"""
import argparse,json,statistics
from pathlib import Path
from dataclasses import asdict
from collections import Counter
from engine import Bar,calculate
from signals import evaluate,Rules
from signals_v2 import evaluate as evaluate_v2

def audit(folder,start,end):
    if start>end:raise ValueError('Invalid audit interval')
    tickers=json.loads(Path(__file__).with_name('watchlist.json').read_text())['tickers']
    candidates=[];errors={};per_ticker=[];eligible_bars=0;prefix_checks=0
    for ticker in tickers:
        try:
            cache=json.loads((folder/f'{ticker}.json').read_text())
            bars=[Bar(**b) for b in cache['bars']];states=calculate(bars)
            new=evaluate(bars,states);old=evaluate_v2(bars,states)
            previous_buy_index=None;records=[];window_count=0
            # Evaluate the old and new rules on identical OHLCV and as-of states.
            for i,(b,s,v3,v2) in enumerate(zip(bars,states,new,old)):
                if v3['event']=='BUY_CANDIDATE':
                    gap=None if previous_buy_index is None else i-previous_buy_index
                    previous_buy_index=i
                else:gap=None
                if not start<=b.date<=end:continue
                window_count+=1
                eligible_bars+=s.direction==1 and s.anchor_label in {'HL','LL'}
                if v3['event']!='BUY_CANDIDATE':continue
                age=v3['bars_since_observation']
                flags=[]
                if age is not None and age>20:flags.append('OBSERVATION_OVER_20_BARS')
                if gap is not None and gap<=3:flags.append('REPEAT_WITHIN_3_BARS')
                if v3['branch']!='CLOSE_RECLAIM':flags.append('NEW_BELOW_VWAP_BRANCH')
                records.append(dict(ticker=ticker,date=b.date,branch=v3['branch'],close=b.close,vwap=s.vwap,
                    distance_pct=v3['distance_pct'],anchor_label=s.anchor_label,anchor_date=s.anchor_date,
                    observation_started=v3['observation_started'],observation_age=age,
                    prior_recovery_date=v3['prior_recovery_date'],prior_pullback_date=v3['prior_pullback_date'],
                    previous_buy_gap_bars=gap,v2_same_day_buy=v2['event']=='BUY_CANDIDATE',flags=flags))
            candidates+=records
            old_count=sum(start<=b.date<=end and x['event']=='BUY_CANDIDATE' for b,x in zip(bars,old))
            per_ticker.append(dict(ticker=ticker,bars=window_count,v2_buys=old_count,v3_buys=len(records),
                below_buys=sum(x['branch']!='CLOSE_RECLAIM' for x in records)))
            # Test causality at one automatically selected boundary per symbol.
            in_window=[i for i,b in enumerate(bars) if start<=b.date<=end]
            if in_window:
                cut=in_window[len(in_window)//2]+1
                prefix_states=calculate(bars[:cut])
                if prefix_states!=states[:cut] or evaluate(bars[:cut],prefix_states)!=new[:cut]:
                    raise ValueError('Prefix causality check failed')
                prefix_checks+=1
        except Exception as e:errors[ticker]=f'{type(e).__name__}: {e}'
    ages=[x['observation_age'] for x in candidates if x['observation_age'] is not None]
    branches=Counter(x['branch'] for x in candidates)
    flags=Counter(flag for x in candidates for flag in x['flags'])
    v2count=sum(x['v2_buys'] for x in per_ticker)
    overlap=sum(x['v2_same_day_buy'] for x in candidates)
    summary=dict(symbols=len(per_ticker),v2_candidates=v2count,v3_candidates=len(candidates),
        same_day_overlap=overlap,v3_new_dates=len(candidates)-overlap,v2_dates_not_in_v3=v2count-overlap,
        by_branch=dict(branches),flags=dict(flags),
        observation_age_median=statistics.median(ages) if ages else None,
        observation_age_max=max(ages,default=None),
        observation_age_over_3=sum(x>3 for x in ages),observation_age_over_5=sum(x>5 for x in ages),
        eligible_up_low_anchor_bars=eligible_bars,prefix_checks=prefix_checks)
    # Explain risks before choosing charts; no future returns or outcome selection.
    chosen=[];used=set()
    selectors=[lambda r:'OBSERVATION_OVER_20_BARS' in r['flags'],
               lambda r:'REPEAT_WITHIN_3_BARS' in r['flags'],
               lambda r:r['branch']=='RECOVERY_PULLBACK_REBOUND',
               lambda r:r['branch']=='BELOW_LINE_TEST',
               lambda r:r['branch']=='CLOSE_RECLAIM' and r['observation_age']<=3]
    for choose in selectors:
        pool=sorted((r for r in candidates if choose(r) and (r['ticker'],r['date']) not in used),key=lambda r:(r['date'],r['ticker']))
        if pool:
            row=pool[0];chosen.append(row);used.add((row['ticker'],row['date']))
    return dict(status='OFFLINE_BEHAVIOR_AUDIT_NOT_STRATEGY_VALIDATION',start=start,end=end,
        rules=asdict(Rules()),summary=summary,errors=errors,per_ticker=per_ticker,
        review_selection=chosen,candidates=candidates,
        limitations=['No user labels for these windows: counts do not measure accuracy or false signals',
                     'Chosen watchlist and present-day adjusted history imply retrospective selection/data bias',
                     'Date interval chosen before audit counts; no parameter search or future-return scoring',
                     '23 symbols share market exposure and are not independent trials',
                     'Yahoo experimental feed, not same-input TradingView parity',
                     'Watch duration is unlimited; recovery memory expires separately',
                     'A BUY_CANDIDATE below VWAP is permitted by two explicit research branches'])

def markdown(r):
    s=r['summary'];lines=['# 登録 종목 과거 구간 행동 점검'.replace('登録','등록'),' ',f"기간: {r['start']} ~ {r['end']} · 운영/알림 보류",'',
        '**이 보고서는 발생 횟수와 상태 전이를 점검한다. 매매 정확도·수익성 검증이 아니다.**','',
        f"- 수집 캐시 검사: {s['symbols']}개 종목. 오류 {len(r['errors'])}개.",
        f"- v2 매수 후보 {s['v2_candidates']}건 → v3 {s['v3_candidates']}건.",
        f"- 같은 날짜 겹침 {s['same_day_overlap']}건. v3에만 있는 날짜 {s['v3_new_dates']}건, v2에만 있는 날짜 {s['v2_dates_not_in_v3']}건.",
        f"- 관찰 시작 후 경과 봉수: 중앙값 {s['observation_age_median']}, 최대 {s['observation_age_max']}.",
        f"- 3봉 초과 {s['observation_age_over_3']}건, 5봉 초과 {s['observation_age_over_5']}건.",
        f"- 과거 구간 절단 후 재계산 동일성: {s['prefix_checks']}개 종목 통과.",'',
        '| 분기 | 후보 수 |','|---|---:|']
    for k,v in s['by_branch'].items():lines.append(f'| {k} | {v} |')
    lines+=['','## 확인이 필요한 표시','']+[f'- {k}: {v}건' for k,v in s['flags'].items()]
    lines+=['','## 종목별 비교','','| 종목 | 일봉 수 | v2 후보 | v3 후보 | 선 아래 분기 |','|---|---:|---:|---:|---:|']
    for x in r['per_ticker']:lines.append(f"| {x['ticker']} | {x['bars']} | {x['v2_buys']} | {x['v3_buys']} | {x['below_buys']} |")
    lines+=['','## 후속 차트 점검용 선정','','발생 이후 수익/손실을 보지 않고 사전에 정한 위험 항목별 최초 날짜를 뽑았다.','', '| 종목 | 거래일 | 분기 | 관찰 경과 봉 | 검토 표시 |','|---|---|---|---:|---|']
    for x in r['review_selection']:lines.append(f"| {x['ticker']} | {x['date']} | {x['branch']} | {x['observation_age']} | {', '.join(x['flags']) or '기본 회복 대조'} |")
    lines+=['','## 한계','']+['- '+x for x in r['limitations']]
    if r['errors']:lines+=['','## 오류','',json.dumps(r['errors'],ensure_ascii=False)]
    return '\n'.join(lines)+'\n'

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--history',type=Path,default=Path('data/watchlist/history'))
    p.add_argument('--start',default='2026-01-01');p.add_argument('--end',default='2026-09-30')
    p.add_argument('--output',type=Path,default=Path('data/history_audit'));a=p.parse_args()
    r=audit(a.history,a.start,a.end);a.output.mkdir(parents=True,exist_ok=True)
    (a.output/'audit.json').write_text(json.dumps(r,ensure_ascii=False,indent=2))
    (a.output/'audit.md').write_text(markdown(r));print(json.dumps(r['summary'],ensure_ascii=False));print('errors',r['errors'])
