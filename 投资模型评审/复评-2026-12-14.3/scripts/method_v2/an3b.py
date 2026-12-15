# -*- coding: utf-8 -*-
import sys, json, statistics
sys.path.insert(0, r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2')
from common import *
m=load(); stocks=m['stocks']
arr=[]
for s in stocks:
    ttm=s['adj']
    if ttm and ttm>0:
        arr.append((s['anchor_profit']/ttm,s['name'],s['sector'],s['eps_anchor'],s['adj']/s['shares'],s['score'],s['selected'],s['fair_gap'],s['factor6'],s['price_status']))
arr.sort()
print(' n=',len(arr),' median=',round(statistics.median([x[0] for x in arr]),3))
for a in arr:
    print(f"  {a[0]:.3f} {a[1]:6s} {a[2]:6s} epsA={a[3]:.2f} epsTTM={a[4]:.2f} score={a[5]:.1f} sel={int(a[6])} gap={a[7]*100:6.1f}% f6={a[8]:5.1f} {a[9]}")
# correlation anchor/ttm vs fair_gap, f6 (rank corr)
def rank(v):
    idx=sorted(range(len(v)), key=lambda i:v[i]); r=[0]*len(v)
    for j,i in enumerate(idx): r[i]=j
    return r
def spear(x,y):
    rx,ry=rank(x),rank(y); n=len(x); mx=sum(rx)/n; my=sum(ry)/n
    num=sum((a-mx)*(b-my) for a,b in zip(rx,ry)); den=(sum((a-mx)**2 for a in rx)*sum((b-my)**2 for b in ry))**.5
    return num/den
xs=[a[0] for a in arr]; gaps=[a[7] for a in arr]; f6=[a[8] for a in arr]
print('spearman anchor/TTM vs fair_gap=',round(spear(xs,gaps),3),' vs f6=',round(spear(xs,f6),3))
