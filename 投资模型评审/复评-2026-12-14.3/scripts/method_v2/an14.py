# -*- coding: utf-8 -*-
import sys, json, math
from collections import Counter
sys.path.insert(0, r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2')
from common import *
m=load(); S=m['stocks']; sectors=m['sectors']; VH=m['valuation_history']
FID=[0,1,2,3,4,6,7,8,9,10,11,12]; W={0:12,1:8,2:10,3:8,4:8,6:20,7:5,8:5,9:8,10:6,11:4,12:6}
def fval(s,i): return s.get('factor%d'%i)
def score(s,w,over=None,val=None):
    num=0; den=0
    for i in FID:
        x=fval(s,i)
        if i==6 and val is not None: x=val
        if x is None: continue
        ww=w[i]
        if i in (9,10,11,12) and over and over.get('moat') is not None: x=over['moat']
        if i==8 and over and over.get('cycle') is not None: x=over['cycle']
        num+=x*ww; den+=ww
    sc=num/den + (s['bonus']-s['penalty'])
    return max(0,min(100,sc))
def select(sc, quota=None, th=55):
    out={}
    for sec in sorted(set(s['sector'] for s in S)):
        arr=[s for s in S if s['sector']==sec]
        arr.sort(key=lambda x:(-sc[x['code']],x['code']))
        q=quota if quota is not None else min(len(arr),5,3 if len(arr)<=6 else math.ceil(len(arr)*.5))
        for k,s in enumerate(arr):
            out[s['code']]=(k+1, k<q and sc[s['code']]>=th)
    return out
base_sc={s['code']:s['score'] for s in S}; base_sel=set(s['code'] for s in S if s['selected'])
def report(tag, sc, th=55):
    sel=select(sc, th=th); chosen=set(c for c,(k,ok) in sel.items() if ok)
    dif=chosen^base_sel
    top=sorted([s for s in S if s['code'] in chosen], key=lambda x:-sc[x['code']])[:3]
    print('%-28s n=%2d  diff=%2d  top=%s'%(tag,len(chosen),len(dif),'|'.join('%s %.2f'%(s['name'],sc[s['code']]) for s in top)))
    return chosen
print('== A. history leg: actual clamped vs unclamped 25% vs 50/50')
# rebuild fair per stock using fund & sector hist multiples
alt={}
for s in S:
    if not s.get('history_applied') or not s.get('fund_lo'):
        alt[s['code']]=(s['fair_plo'],s['fair_phi']); continue
    sec=s['sector']; h=VH[sec]; kind='PB' if s['sector'] in ('银行','保险') else 'PE'
    mult=(h[3],h[4]) if kind=='PB' else (h[1],h[2])
    if kind=='PE': ref=(mult[0]*(s['price']/s['pe']), mult[1]*(s['price']/s['pe']))
    else: ref=(mult[0]*s['bps'], mult[1]*s['bps'])
    fund=(s['fund_lo'],s['fund_hi'])
    raw=(.75*fund[0]+.25*ref[0], .75*fund[1]+.25*ref[1])
    alt[s['code']]=(raw[0]*(1+s['premium']), raw[1]*(1+s['premium']))
    if s['name'] in ('东鹏饮料','药明康德','贵州茅台','五粮液','招商银行','新华保险','中国太保','中国平安','中国神华','长江电力','福耀玻璃','伊利股份','格力电器','山西汾酒','双汇发展'):
        print('  %-5s %s hist/fund=%.2f-%.2f  clamp_fair/fund=%.2f-%.2f  raw25/fund=%.2f-%.2f'%(s['name'],kind,ref[0]/fund[0],ref[1]/fund[1],s['fair_plo']/((1+s['premium'])*fund[0]),s['fair_phi']/((1+s['premium'])*fund[1]),raw[0]/fund[0],raw[1]/fund[1]))
# ratios hist/fund distribution
rr=[]
for s in S:
    if s.get('history_applied') and s.get('fund_lo'):
        sec=s['sector']; h=VH[sec]; kind='PB' if sec in ('银行','保险') else 'PE'
        mult=(h[3],h[4]) if kind=='PB' else (h[1],h[2])
        ref=(mult[0]*(s['price']/s['pe']), mult[1]*(s['price']/s['pe'])) if kind=='PE' else (mult[0]*s['bps'], mult[1]*s['bps'])
        rr.append((round(ref[0]/s['fund_lo'],2),round(ref[1]/s['fund_hi'],2),s['name']))
print('  hist/fund low>1.4:',sum(1 for a,b,_ in rr if a>=1.4),' low<0.6:',sum(1 for a,b,_ in rr if a<=0.6),' high>1.4:',sum(1 for a,b,_ in rr if b>=1.4),' high<0.6:',sum(1 for a,b,_ in rr if b<=0.6),' n=',len(rr))
print('  min/max low:',min(a for a,_,_ in rr),max(a for a,_,_ in rr),' min/max high:',min(b for _,b,_ in rr),max(b for _,b,_ in rr))
# selection using unclamped fair (recompute factor6)
def with_fair(fairmap, tag):
    sc={}
    for s in S:
        lo,hi=fairmap[s['code']]; mid=(lo+hi)/2
        f6=max(0,min(100,100*(mid/s['price']-.5)))
        # recompute base replacing factor6
        num=0;den=0
        for i in FID:
            x=s.get('factor%d'%i)
            if i==6: x=f6
            if x is None: continue
            num+=x*W[i]; den+=W[i]
        sc[s['code']]=max(0,min(100,num/den+s['bonus']-s['penalty']))
    report(tag, sc)
cur={s['code']:(s['fair_plo'],s['fair_phi']) for s in S}
with_fair(cur,'fair current')
with_fair(alt,'fair raw 25/75 unclamped')
# remove history leg: fair = fund*(1+premium)
nohist={s['code']:((s['fund_lo']*(1+s['premium']),s['fund_hi']*(1+s['premium'])) if s.get('fund_lo') else (s['fair_plo'],s['fair_phi'])) for s in S}
with_fair(nohist,'fair no history (fund only)')
# 50/50
half={}
for s in S:
    if not s.get('history_applied') or not s.get('fund_lo'): half[s['code']]=(s['fair_plo'],s['fair_phi']); continue
    sec=s['sector']; h=VH[sec]; kind='PB' if sec in ('银行','保险') else 'PE'
    mult=(h[3],h[4]) if kind=='PB' else (h[1],h[2])
    ref=(mult[0]*(s['price']/s['pe']), mult[1]*(s['price']/s['pe'])) if kind=='PE' else (mult[0]*s['bps'], mult[1]*s['bps'])
    fund=(s['fund_lo'],s['fund_hi'])
    half[s['code']]=((.5*fund[0]+.5*ref[0])*(1+s['premium']),(.5*fund[1]+.5*ref[1])*(1+s['premium']))
with_fair(half,'fair 50/50 unclamped')
print('\n== B. f6 weight sensitivity (others scaled to sum 100)')
for w6 in [0,10,15,20,25,30]:
    w=dict(W)
    if w6==0:
        w={i:(0 if i==6 else W[i]*100/(100-W[6])) for i in FID}
    else:
        rest=100-w6; base=sum(W[i] for i in FID if i!=6)
        w={i:(w6 if i==6 else W[i]*rest/base) for i in FID}
    sc={s['code']:max(0,min(100,sum((s.get('factor%d'%i) if i!=6 else s['factor6'])*w[i] for i in FID if s.get('factor%d'%i) is not None)/sum(w[i] for i in FID if s.get('factor%d'%i) is not None)+s['bonus']-s['penalty'])) for s in S}
    report('f6 weight %d'%w6, sc)
print('\n== C. moat / cycle neutralization')
# moat neutral: set four moat factors to 60 (weighted 60)
sc={s['code']:max(0,min(100,sum((60 if i in (9,10,11,12) else s['factor%d'%i])*W[i] for i in FID)/100+s['bonus']-s['penalty'])) for s in S}
report('moat all=60 (24% kept)', sc)
# moat weight 0 with renormalization
w={i:(0 if i in (9,10,11,12) else W[i]*100/76) for i in FID}
sc={s['code']:max(0,min(100,sum(s['factor%d'%i]*w[i] for i in FID)/100+s['bonus']-s['penalty'])) for s in S}
report('moat weight 0 (renorm)', sc)
# cycle neutral: f8=55
sc={s['code']:max(0,min(100,sum((55 if i==8 else s['factor%d'%i])*W[i] for i in FID)/100+s['bonus']-s['penalty'])) for s in S}
report('cycle all=55 (5% kept)', sc)
# premium off
sc={s['code']:s['score'] for s in S}
sel=select(sc); chosen=set(c for c,(k,ok) in sel.items() if ok)
print('premium off: current selection unchanged?',chosen==base_sel)
# 55 threshold on base score (no bonus)
sc={s['code']:max(0,min(100,s['score_base']-s['penalty'])) for s in S}
report('threshold on base (bonus excluded)', sc)
print('\n== D. selected f6=0 / f6<=5 / f6=100')
for s in sorted([x for x in S if x['selected']], key=lambda x:x['factor6']):
    if s['factor6']<=5: print('  %-5s f6=%.1f price %.2f fair %.2f-%.2f'%(s['name'],s['factor6'],s['price'],s['fair_plo'],s['fair_phi']))
print(' count selected f6=0:',sum(1 for s in S if s['selected'] and s['factor6']==0))
