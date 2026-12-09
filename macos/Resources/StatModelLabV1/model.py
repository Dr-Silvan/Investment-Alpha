"""Fixed regularized logistic regression, standard library only."""
import math
from statistics import mean,pstdev
FEATURES=['discount50','discount200','laser','market_up','market_down','return5','return20','range14','volume_ratio','rsi14']
def sigmoid(z):return 1/(1+math.exp(-max(-35,min(35,z))))
def fit(rows,iterations=300):
 xs=[r['x'] for r in rows];ys=[r['y'] for r in rows];n=len(xs);d=len(xs[0])
 mu=[mean(x[j] for x in xs) for j in range(d)];sd=[max(pstdev(x[j] for x in xs),1e-8) for j in range(d)]
 xx=[[1]+[(x[j]-mu[j])/sd[j] for j in range(d)] for x in xs];w=[0.]*(d+1)
 for _ in range(iterations):
  grad=[0.]*(d+1)
  for x,y in zip(xx,ys):
   e=sigmoid(sum(a*b for a,b in zip(w,x)))-y
   for j in range(d+1):grad[j]+=e*x[j]/n
  for j in range(d+1):w[j]-=.15*(grad[j]+(.1*w[j] if j else 0))
 return {'mean':mu,'scale':sd,'weights':w,'features':FEATURES,'iterations':iterations,'l2':.1}
def predict(m,x):return sigmoid(m['weights'][0]+sum(w*(v-u)/s for w,v,u,s in zip(m['weights'][1:],x,m['mean'],m['scale'])))
def split(rows,year):
 start=f'{year}-01-01';end=f'{year+1}-01-01'
 return ([r for r in rows if r['session']<start and r['end']<start],[r for r in rows if start<=r['session']<end])
def summary(rows):
 if not rows:return {'n':0}
 return {'n':len(rows),'hit_rate':mean(r['y'] for r in rows),'mean_net_return':mean(r['net'] for r in rows),'mean_max_down':mean(r['down'] for r in rows),'brier':mean((r['p']-r['y'])**2 for r in rows),'baseline_brier':mean((r['base']-r['y'])**2 for r in rows)}
