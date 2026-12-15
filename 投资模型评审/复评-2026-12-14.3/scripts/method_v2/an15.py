# -*- coding: utf-8 -*-
import sys, json, math
sys.path.insert(0, r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2')
from common import *
m=load(); S=m['stocks']
FID=[0,1,2,3,4,6,7,8,9,10,11,12]; W={0:12,1:8,2:10,3:8,4:8,6:20,7:5,8:5,9:8,10:6,11:4,12:6}
def select(sc, th=55, quota=None):
    out={}
    for sec in sorted(set(s['sector'] for s in S)):
        arr=[s for s in S if s['sector']==sec]; arr.sort(key=lambda x:(-sc[x['code']],x['code']))
        q=quota if quota is not None else min(len(arr),5,3 if len(arr)<=6 else math.ceil(len(arr)*.5))
        for k,s in enumerate(arr): out[s['code']]=(k+1,k<q and sc[s['code']]>=th)
    return out
base_sel=set(s['code'] for s in S if s['selected'])
def report(tag, sc, th=55):
    sel=select(sc, th=th); chosen=set(c for c,(k,ok) in sel.items() if ok)
    top=sorted([s for s in S if s['code'] in chosen], key=lambda x:-sc[x['code']])[:3]
    print('%-30s n=%2d diff=%2d top=%s'%(tag,len(chosen),len(chosen^base_sel),'|'.join('%s %.2f'%(s['name'],sc[s['code']]) for s in top)))
def sc_override(ov):
    # ov: dict factoridx -> value/function; recompute with same weights, skip None
    out={}
    for s in S:
        num=0;den=0
        for i in FID:
            x=s.get('factor%d'%i)
            if i in ov: x=ov[i](s) if callable(ov[i]) else ov[i]
            if x is None: continue
            num+=x*W[i]; den+=W[i]
        out[s['code']]=max(0,min(100,num/den+s['bonus']-s['penalty']))
    return out
print('== C. moat / cycle neutralization')
report('moat all=60 (24% kept)', sc_override({9:60,10:60,11:60,12:60}))
report('moat all=50 (24% kept)', sc_override({9:50,10:50,11:50,12:50}))
# moat weight 0, others renormalized to 100
w={i:(0 if i in (9,10,11,12) else W[i]*100/76) for i in FID}
sc={}
for s in S:
    num=0;den=0
    for i in FID:
        x=s.get('factor%d'%i)
        if x is None: continue
        num+=x*w[i]; den+=w[i]
    sc[s['code']]=max(0,min(100,num/den+s['bonus']-s['penalty']))
report('moat weight 0 (renorm)', sc)
report('cycle all=55 (5% kept)', sc_override({8:55}))
# premium off: fair=fund (no premium); recompute f6 only
sc={}
for s in S:
    if s.get('fund_lo'):
        lo,hi=s['fund_lo'],s['fund_hi']
        f6=max(0,min(100,100*(((lo+hi)/2)/s['price']-.5)))
    else: f6=s['factor6']
    num=0;den=0
    for i in FID:
        x=f6 if i==6 else s.get('factor%d'%i)
        if x is None: continue
        num+=x*W[i]; den+=W[i]
    sc[s['code']]=max(0,min(100,num/den+s['bonus']-s['penalty']))
report('premium removed from fair (f6)', sc)
print('\n== D. selected f6 low / 0 / 100')
print(' selected f6=0:',[s['name'] for s in S if s['selected'] and s['factor6']==0])
print(' selected f6<=10:',[(s['name'],round(s['factor6'],1)) for s in sorted([x for x in S if x['selected']],key=lambda x:x['factor6']) if s['factor6']<=10])
print(' selected f6=100:',[s['name'] for s in S if s['selected'] and s['factor6']==100])
print(' f6=100 all:',[s['name'] for s in S if s['factor6']==100])
print(' f6=0 all:',[s['name'] for s in S if s['factor6']==0])
print('\n== E. threshold on base (bonus excluded), score>=55')
scb={s['code']:max(0,min(100,s['score_base']-s['penalty'])) for s in S}
print(' base>=55 & quota:',len([c for c,(k,ok) in select(scb).items() if ok]))
report('base threshold 55 (no bonus)', scb)
report('base threshold 52', scb, th=52)
report('base threshold 60', scb, th=60)
print('\n== F. 55 threshold current score')
for th in [50,52,54,55,56,57,58,60,62]: report('th=%d'%th, {s['code']:s['score'] for s in S}, th=th)
print('\n== G. current selected with base<55:')
for s in S:
    if s['selected'] and s['score_base']<55: print('  ',s['name'],'base',round(s['score_base'],2),'score',round(s['score'],2),'bonus',s['bonus'])
print('== H. rank gaps small:')
sel=sorted([x for x in S if x['selected']],key=lambda x:-x['score'])
for a,b in zip(sel,sel[1:]):
    if abs(a['score']-b['score'])<0.6: print('  %.2f %s vs %.2f %s  d=%.2f'%(a['score'],a['name'],b['score'],b['name'],a['score']-b['score']))
print('== I. 单价/PB/PE of selected; f6 saturate: f6==100 & price<fair_lo')
for s in S:
    if s['selected'] and s['factor6']==100: print('  %-5s px %.2f fair %.2f-%.2f gap%+.1f%%'%(s['name'],s['price'],s['fair_plo'],s['fair_phi'],100*s['fair_gap']))
