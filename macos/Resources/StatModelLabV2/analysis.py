from statistics import mean
from model import fit,predict,split

def summarize(rows):
 if not rows:return {'n':0}
 return dict(n=len(rows),up=mean(r['y'] for r in rows),risk=mean(r['risk_y'] for r in rows),net=mean(r['net'] for r in rows),win=mean(r['net']>0 for r in rows),down=mean(r['down'] for r in rows),loss10=mean(r['net']<=-.1 for r in rows),up_brier=mean((r['p']-r['y'])**2 for r in rows),risk_brier=mean((r['risk_p']-r['risk_y'])**2 for r in rows),up_baseline_brier=mean((r['base']-r['y'])**2 for r in rows),risk_baseline_brier=mean((r['risk_base']-r['risk_y'])**2 for r in rows))

def fold(dataset,year):
 train,test=split(dataset,year)
 if len(train)<200 or any(min(sum(r[k]==v for r in train) for v in (0,1))<20 for k in ('y','risk_y')):
  return dict(year=year,status='insufficient',train=len(train),predictions=[])
 up=fit(train);risk=fit([dict(r,y=r['risk_y']) for r in train])
 def quantile(a,q):return sorted(a)[int(q*(len(a)-1))]
 cut=quantile([predict(up,r['x']) for r in train],.7)
 riskcut=quantile([predict(risk,r['x']) for r in train],.5)
 defaults={k:mean(r[k] for r in train) for k in ('y','risk_y')};groups={}
 for g in {r['group'] for r in train}:
  a=[r for r in train if r['group']==g];groups[g]={k:mean(r[k] for r in a) if len(a)>=20 else defaults[k] for k in defaults}
 bc=quantile([groups[r['group']]['y'] for r in train],.7);brc=quantile([groups[r['group']]['risk_y'] for r in train],.5)
 pred=[]
 for r in test:
  b=groups.get(r['group'],defaults);p=predict(up,r['x']);rp=predict(risk,r['x'])
  pred.append(dict(r,p=p,risk_p=rp,base=b['y'],risk_base=b['risk_y'],selected=p>=cut,balanced=p>=cut and rp<=riskcut,baseline_selected=b['y']>=bc,baseline_balanced=b['y']>=bc and b['risk_y']<=brc,year=year))
 return dict(year=year,status='complete',train=len(train),train_last_outcome=max(r['end'] for r in train),cutoff=cut,risk_cutoff=riskcut,baseline_cutoff=bc,baseline_risk_cutoff=brc,model=up,risk_model=risk,predictions=pred)

def report(folds):
 rows=[r for f in folds for r in f['predictions']]
 def cohorts(a):return {k:summarize(a if k=='all' else [r for r in a if r[k]]) for k in ('all','selected','balanced','baseline_selected','baseline_balanced')}
 out={'folds':folds,'summary':cohorts(rows),'groups':{},'calibration':{}}
 for dimension,key in [('year',lambda r:str(r['year'])),('strategy_market',lambda r:r['group'])]:
  out['groups'][dimension]={g:cohorts([r for r in rows if key(r)==g]) for g in sorted({key(r) for r in rows})}
 for name,p,y in [('up','p','y'),('risk','risk_p','risk_y')]:
  out['calibration'][name]=[]
  for lo in (0,.2,.4,.6,.8):
   a=[r for r in rows if lo<=r[p]<(lo+.2 if lo<.8 else 1.01)]
   out['calibration'][name].append(dict(lower=lo,n=len(a),predicted=mean(r[p] for r in a) if a else None,observed=mean(r[y] for r in a) if a else None))
 # Descriptive overlap comparison, no outcomes used to form pairs.
 pairs=[]
 for group in sorted({(r['year'],r['group']) for r in rows}):
  a=[r for r in rows if (r['year'],r['group'])==group];yes=[r for r in a if r['balanced']];no=[r for r in a if not r['balanced']]
  edges=sorted((abs(x['x'][7]-y['x'][7]),i,j) for i,x in enumerate(yes) for j,y in enumerate(no) if abs(x['x'][7]-y['x'][7])<=.002)
  useda=set();usedb=set()
  for _,i,j in edges:
   if i not in useda and j not in usedb:useda.add(i);usedb.add(j);pairs.append((yes[i],no[j]))
 out['volatility_matched']={'pairs':len(pairs),'selected':summarize([a for a,b in pairs]),'control':summarize([b for a,b in pairs]),'caliper':.002}
 return out

def markdown(result):
 def pct(v):return '—' if v is None else f'{v*100:.2f}%'
 lines=['# 상승 기회 · 하락 위험 모델 v2','+5%와 −5%는 동시에 발생할 수 있으며 손절/익절 주문을 모사하지 않습니다. 기존 개발자료의 재검증, 운영 미반영.','Swing/Discount20거래일, Laser21거래일. 비용25bps. 최대하락은 거래별 평균으로 계좌 MDD가 아닙니다.','', '|비교|표본|+5% 도달|−5% 도달|기간말 순수익|최대하락 평균|','|---|---:|---:|---:|---:|---:|']
 for k,a in result['summary'].items():lines.append(f"|{k}|{a['n']}|{pct(a.get('up'))}|{pct(a.get('risk'))}|{pct(a.get('net'))}|{pct(a.get('down'))}|")
 lines+=['','selected=기존 상승모델 기준. balanced=상승 기준 충족 AND 학습기간 하락확률 중앙값 이하. baseline=전략×시장 과거평균. 선별 개수는 서로 다르며 빈 표본도 유효한 결과입니다.','', '## 연도별 비교','|연도|전체/기존/기회·위험 표본|전체 순수익|기존 순수익|기회·위험 순수익|','|---|---|---:|---:|---:|']
 for y,g in result['groups']['year'].items():lines.append(f"|{y}|{g['all']['n']}/{g['selected']['n']}/{g['balanced']['n']}|{pct(g['all'].get('net'))}|{pct(g['selected'].get('net'))}|{pct(g['balanced'].get('net'))}|")
 lines+=['','## 확률오차 (Brier: 작을수록 좋음)']
 a=result['summary']['all']
 for k in ('up_brier','up_baseline_brier','risk_brier','risk_baseline_brier'):lines.append(f"- {k}: {a.get(k,'—')}")
 m=result['volatility_matched'];lines+=['',f"변동성 유사 대조: {m['pairs']}쌍. 같은 연도·전략·시장, 일중변동폭 차이0.2%p 이하, 중복 없는 가까운 쌍. 비교 가능한 일부에 한하며 인과효과/유의성 검정이 아닙니다.",f"선별/대조 순수익: {pct(m['selected'].get('net'))} / {pct(m['control'].get('net'))}",'','report.json에 전략×시장·연도별 손익, 두 확률의 보정, 두 모델 계수, 개별 예측 및 짝대조 집계가 저장됩니다. 개발자료가 이미 노출됐고 종목·날짜 중복과 공통 시장충격이 있어 독립 확증으로 해석하지 않습니다.']
 return '\n'.join(lines)
