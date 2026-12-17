import csv, json, math, statistics as st
from pathlib import Path
from collections import defaultdict
D=Path(r'D:/Files/02_Projects/Valuation-Model/share-finance/投资模型/数据')
d=json.loads((D/'model.json').read_text('utf8'))
def rows(name):
    with open(D/name, encoding='utf-8-sig', newline='') as f: return list(csv.DictReader(f))
back=rows('三年价格回测.csv')
def mkey(day): return int(day[:4])*12+int(day[5:7])-1
hist=defaultdict(dict)
for r in d['history']:
    hist[r[0]][mkey(r[2])]=r
# For each backtest row, get origin row and target row
res=[]
for b in back:
    code=b['代码']; o=mkey(b['起点']); t=mkey(b['终点'])
    h=hist[code]
    r0=h.get(o); r3=h.get(t)
    if not r0 or not r3: continue
    p0, pe0, p3, pe3 = r0[3], r0[5], r3[3], r3[5]
    if not(pe0 and pe0>0 and pe3 and pe3>0 and p0>0 and p3>0): continue
    eps0=p0/pe0; eps3=p3/pe3
    # actual start-yuan price in backtest may differ from history price; scale return ratio
    spot=float(b['起点价']); actual=float(b['实际折合起点元'])
    # predicted using constant current PE and actual EPS3: P0 * (eps3/eps0)
    pred_eps=spot*(eps3/eps0)
    err_eps=abs(pred_eps-actual)
    err_rw=abs(spot-actual)
    res.append((code,o,err_eps,err_rw,math.log(actual/spot),math.log(eps3/eps0),math.log(pe3/pe0)))
print('matched',len(res))
e=[x[2] for x in res]; rw=[x[3] for x in res]
print('oracle-EPS constant-PE MAE %.2f RW %.2f ratio %.3f'%(st.mean(e),st.mean(rw),st.mean(e)/st.mean(rw)))
# variance decomposition
lr=[x[4] for x in res]; le=[x[5] for x in res]; lm=[x[6] for x in res]
def var(a): return st.pvariance(a)
print('var log ret %.3f; var EPS %.3f (%.0f%%); var PE %.3f (%.0f%%); cov %.3f'%(var(lr),var(le),100*var(le)/var(lr),var(lm),100*var(lm)/var(lr),st.covariance(le,lm)))
# median/mean log growth
print('median log EPS growth %.3f (%.0f%% over 3y), median log PE change %.3f (%.0f%%)'%(st.median(le),100*(math.exp(st.median(le))-1),st.median(lm),100*(math.exp(st.median(lm))-1)))
print('mean abs log EPS move %.3f, mean abs log PE move %.3f, mean abs log ret %.3f'%(st.mean(abs(x) for x in le),st.mean(abs(x) for x in lm),st.mean(abs(x) for x in lr)))
# percentile of abs PE change
ap=sorted(abs(x) for x in lm); print('abs PE log change p50 %.2f p90 %.2f'%(ap[len(ap)//2],ap[int(.9*len(ap))]))
# constant-pe with current EPS? trivial. Add median PE target maybe not.
# oracle EPS + PE reversion to 60m median? skip
