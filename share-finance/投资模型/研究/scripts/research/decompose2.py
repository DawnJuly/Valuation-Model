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
for r in d['history']: hist[r[0]][mkey(r[2])]=r
res=[]; diffs=[]
for b in back:
    code=b['代码']; o=mkey(b['起点']); t=mkey(b['终点']); h=hist[code]
    r0=h.get(o); r3=h.get(t)
    if not r0 or not r3: continue
    p0, pe0, p3, pe3 = r0[3], r0[5], r3[3], r3[5]
    if not(pe0 and pe0>0 and pe3 and pe3>0 and p0>0 and p3>0): continue
    spot=float(b['起点价']); actual=float(b['实际折合起点元'])
    diffs.append((p3/p0)/(actual/spot))
    eps0=p0/pe0; eps3=p3/pe3
    pred_eps=spot*(eps3/eps0)   # perfect earnings, constant PE
    pred_pe=spot*(pe3/pe0)      # perfect multiple, constant EPS
    res.append((abs(pred_eps-actual),abs(pred_pe-actual),abs(spot-actual)))
print('n',len(res),'median hist/actual ratio',round(st.median(diffs),4),'p10',round(sorted(diffs)[int(.1*len(diffs))],4),'p90',round(sorted(diffs)[int(.9*len(diffs))],4))
for i,name in enumerate(['perfect EPS/const PE','perfect PE/const EPS','RW']):
    print(name,round(st.mean(x[i] for x in res),2))
print('ratios to RW',round(st.mean(x[0] for x in res)/st.mean(x[2] for x in res),2),round(st.mean(x[1] for x in res)/st.mean(x[2] for x in res),2))
