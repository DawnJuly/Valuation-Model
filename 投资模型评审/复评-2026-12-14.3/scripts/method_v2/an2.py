# -*- coding: utf-8 -*-
import sys, json
sys.path.insert(0, r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2')
from common import *
m=load(); st=m['stocks']; by={s['code']:s for s in st}
print('selected by price_status:', {k:sum(1 for s in st if s['selected'] and s['price_status']==k) for k in ['低于区间','区间内','高于区间']})
print('nonselected score>=55:')
for s in sorted([s for s in st if not s['selected'] and s['score']>=55], key=lambda x:-x['score']):
    print(f"  {s['name']:6s} {s['sector']:6s} {s['score']:.2f} {s['price_status']:4s} gap={s['fair_gap']*100:6.1f}% fair={s['fair_plo']:.2f}-{s['fair_phi']:.2f} price={s['price']:.2f}")
print('\nall score>=55 & price<=fair_hi (candidate "cheap" pool independent of quota):')
cand=[s for s in st if s['score']>=55 and s['price_status']!='高于区间']
cand.sort(key=lambda x:-x['score'])
print(' n=',len(cand))
for s in cand: print(f"  {s['name']:6s} {s['sector']:6s} {s['score']:.2f} sel={s['selected']} {s['price_status']} gap={s['fair_gap']*100:6.1f}%")
print('\nprice_rank / price pool composition:')
pp=sorted([s for s in st if s['selected'] and s['price_status']!='高于区间'], key=lambda x:-x['score'])
for s in pp: print(f"  {s['name']:6s} gap={s['fair_gap']*100:6.1f}% status={s['price_status']} fair={s['fair_plo']:.2f}-{s['fair_phi']:.2f} price={s['price']:.2f} f6={s['factor6']:.1f}")
print('\nfair_gap by selected: >0:',sum(1 for s in st if s['selected'] and s['fair_gap']>0),'<0:',sum(1 for s in st if s['selected'] and s['fair_gap']<0))
print('non-selected with fair_gap>0 & score>=50:')
for s in sorted([s for s in st if not s['selected'] and s['fair_gap']>0 and s['score']>=50], key=lambda x:-x['score']):
    print(f"  {s['name']:6s} {s['score']:.2f} gap={s['fair_gap']*100:6.1f}% {s['price_status']}")
