# -*- coding: utf-8 -*-
import sys, json, statistics
sys.path.insert(0, r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2')
from common import *
m=load(); stocks=m['stocks']; vh=m['valuation_history']; sec=m['sectors']; sel=m['selection']
by={s['code']:s for s in stocks}
print('weight 92 names:',[s['name'] for s in stocks if s['weight_present']!=100])
def alt_anchor(s, w):
    return w[0]*s['adj']+w[1]*s['adj3annual']+w[2]*s['adj5']
def recompute(s, w, roe_override=None):
    typ=sec[s['sector']][0]
    if typ!='PE': return None
    e=alt_anchor(s,w)/s['shares']
    if roe_override is None:
        mlo,mhi=s['fair_mlo'],s['fair_mhi']
    else:
        pass
    if e is None or e<=0: return None
    f_lo=mlo*e; f_hi=mhi*e
    if s['history_applied']:
        pe25,pe75=vh[s['sector']][1],vh[s['sector']][2]
        ttm_eps=s['price']/s['pe'] if s['pe'] else None
        if ttm_eps:
            ref_lo=pe25*ttm_eps; ref_hi=pe75*ttm_eps
            b_lo=0.75*f_lo+0.25*max(.6*f_lo,min(1.4*f_lo,ref_lo))
            b_hi=0.75*f_hi+0.25*max(.6*f_hi,min(1.4*f_hi,ref_hi))
        else:
            b_lo,b_hi=f_lo,f_hi
    else:
        b_lo,b_hi=f_lo,f_hi
    fair_lo=b_lo*(1+s['premium']); fair_hi=b_hi*(1+s['premium'])
    f6=cl(s['factor6'] if False else 100*((fair_lo+fair_hi)/2/s['price']-.5))
    return fair_lo,fair_hi,f6
scens={
 'TTM only':(1,0,0),
 '3y only':(0,1,0),
 '5y only':(0,0,1),
 'old .2 (50/25/25)':(.5,.25,.25),
 'current (30/50/20)':(.3,.5,.2),
 'TTM60/3y40':(.6,.4,0),
 'TTM45/3y40/5y15':(.45,.4,.15),
}
def run(label,w, topn=10):
    scores={}
    for s in stocks:
        r=recompute(s,w)
        if r is None:
            scores[s['code']]=s['score']
        else:
            fl,fh,f6=r
            scores[s['code']]=s['score']+(f6-s['factor6'])*20/s['weight_present']
    rr=select(stocks,scores,55)
    chosen=sorted([s for s in stocks if rr[s['code']]['selected']], key=lambda s:(-scores[s['code']],s['code']))
    cur=set(s['code'] for s in stocks if s['selected']); now=set(s['code'] for s in chosen)
    print(f"\n== {label}: selected={len(now)}; top: "+', '.join(f"{s['name']}{scores[s['code']]:.1f}" for s in chosen[:topn]))
    print('   add:',[by[c]['name'] for c in now-cur] or '-',' drop:',[by[c]['name'] for c in cur-now] or '-')
    return scores,rr,now
res={}
for k,w in scens.items():
    res[k]=run(k,w)
# key firms table across scenarios
print('\n== key firms: fair mid / f6 / score across anchor scenarios')
keys=['宁德时代','东鹏饮料','药明康德','福耀玻璃','海康威视','恒瑞医药','万华化学','宇通客车','五粮液','泸州老窖','中远海控','中国神华','陕西煤业','格力电器','招商银行','贵州茅台','迈瑞医疗','中国移动','山西汾酒']
for nm in keys:
    s=[x for x in stocks if x['name']==nm][0]
    row=[]
    for k in scens:
        w=scens[k]
        r=recompute(s,w)
        if r is None:
            row.append(f"{k.split(' ')[0]}:n/a")
        else:
            fl,fh,f6=r
            sc=res[k][0][s['code']]
            row.append(f"{f6:.0f}/{sc:.1f}")
    print(f"  {nm:6s} cur f6={s['factor6']:5.1f} score={s['score']:.1f} | "+' | '.join(row))
