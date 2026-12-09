"""Explicit local report job. Reads operating data; writes only research output."""
import argparse,json,sys,os
from pathlib import Path
from datetime import datetime,timezone
p=argparse.ArgumentParser();p.add_argument('runtime',type=Path);p.add_argument('output',type=Path)
a=p.parse_args();sys.path[:0]=[str(Path(__file__).parent/'DecisionSupport'),str(a.runtime)]
from engine import Bar
from history_reconcile import sessions_between
from decision_support.adapter import read_records
from decision_support.analyzer import replay
from decision_support.core import Config,digest
from decision_support.performance import collect,VERSION
from decision_support.overlay import POLICY
from decision_support.ruleset import manifest
cfg=Config(enabled=True);a.output.mkdir(parents=True,exist_ok=True)
ruleset=manifest(cfg)
records=[];errors={};inputs={}
for path in sorted((a.runtime/'data/watchlist/history').glob('*.json')):
    if path.stem.endswith('_raw'):continue
    try:
        saved=json.loads(path.read_text());events=read_records(a.runtime/'data/notifications/delivery.sqlite3',path.stem)
        if not events:continue
        bars=[Bar(**b) for b in saved['bars']]
        rows=replay(path.stem,bars,sessions_between(bars[0].date,bars[-1].date),saved['metadata'],cfg,recorded_events=events)
        records.extend(collect(path.stem,rows,bars));inputs[path.stem]=digest(saved)
    except Exception as e:errors[path.stem]=str(e)
result=dict(ruleset=ruleset,version=VERSION,policy=POLICY,config_hash=cfg.fingerprint,generated=datetime.now(timezone.utc).isoformat(),
    asof=max((r['session'] for r in records),default=''),activated='',
    note='미검증·연구용 · 실제 감지 기록에 연결된 회차의 Stage 최초 관측만 집계. 다음 거래일 시가 진입, 편도 비용 0.10%, 배당 제외. 성공률은 비용 차감 후 수익이 양수인 비율. 종목 간·Stage 간 표본은 독립적이지 않음.',
    coverage='저장된 원본 감지 기록 연결 사례만 포함. Laser/Harmonics는 기록이 제공된 거래일의 Stage만 평가하며 미기록일 전이는 보간하지 않음. 표본 외 검증 아님.',
    records=records,errors=errors,input_hashes=inputs)
if not inputs:raise SystemExit('원본 기록을 읽을 수 없어 보고서를 작성하지 못했습니다. 기존 보고서는 보존됩니다.')
archive=a.output/'archive'/ruleset['id'];archive.mkdir(parents=True,exist_ok=True)
(archive/(datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')+'.json')).write_text(json.dumps(result,ensure_ascii=False,allow_nan=False))
temp=a.output/'stage-performance.tmp';temp.write_text(json.dumps(result,ensure_ascii=False,allow_nan=False));temp.replace(a.output/'stage-performance.json')
(a.output/'REPORT.md').write_text('# Stage별 전략 성과\n\n규칙 ID: '+ruleset['id']+'\n\n'+result['note']+'\n\n'+result['coverage']+'\n\n'+f"처리 종목 {len(inputs)} · 평가 행 {len(records)} · 오류 {len(errors)}\n\n"+json.dumps(errors,ensure_ascii=False,indent=2))
print(f'완료: {len(inputs)}종목 · {len(records)}개 평가 · 제외/오류 {len(errors)}종목')
