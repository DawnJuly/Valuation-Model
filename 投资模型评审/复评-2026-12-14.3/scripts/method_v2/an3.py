# -*- coding: utf-8 -*-
import sys, json
sys.path.insert(0, r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2')
from common import *
m=load(); st=m['stocks']; vh=m['valuation_history']; sec=m['sectors']
print('== historical leg binding: ratio=(fair/(1+premium))/fund ; 0.90=clamped low(hist<0.6fund), 1.10=clamped high(hist>1.4fund)')
rows=[]
for s in st:
    if not s['history_applied']: continue
    typ=sec[s['sector']][0]
    rlo=s['fair_plo']/(1+s['premium'])/s['fund_lo']; rhi=s['fair_phi']/(1+s['premium'])/s['fund_hi']
    def lab(r): return 'LOW0.9' if r<0.905 else ('HIGH1.1' if r>1.095 else 'mid')
    if typ=='PE':
        ttm_eps=s['price']/s['pe'] if s['pe'] else None
        at=s['eps_anchor']/ttm_eps if ttm_eps else None
    else:
        at=None
    rows.append((s['name'],s['sector'],typ,rlo,rhi,lab(rlo),lab(rhi),s['factor6'],round(at,3) if at else None,s['premium']))
from collections import Counter
print(' lo:',Counter(r[5] for r in rows),' hi:',Counter(r[6] for r in rows))
for r in sorted(rows,key=lambda x:(-(x[5]=='HIGH1.1'),x[1])):
    print(f"  {r[0]:6s} {r[1]:6s} {r[2]:3s} lo={r[3]:.4f} hi={r[4]:.4f} {r[5]:6s}/{r[6]:6s} f6={r[7]:5.1f} anchor/TTM={r[8]} prem={r[9]}")
print('\n== anchor/TTM adj ratio (anchor_profit / TTM adj), sorted')
arr=[]
for s in st:
    ttm=s['adj']
    if ttm and ttm>0:
        arr.append((s['anchor_profit']/ttm,s['name'],s['sector'],s['eps_anchor'],s['adj']/s['shares'],s['score'],s['selected'],s['fair_gap'],s['factor6'],s['price_status']))
arr.sort()
print(' n=',len(arr),' median=',round(st.median([x[0] for x in arr]),3))
for a in arr:
    print(f"  {a[0]:.3f} {a[1]:6s} {a[2]:6s} epsA={a[3]:.2f} epsTTM={a[4]:.2f} score={a[5]:.1f} sel={int(a[6])} gap={a[7]*100:6.1f}% f6={a[8]:5.1f} {a[9]}")
