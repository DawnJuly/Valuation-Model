# -*- coding: utf-8 -*-
import sys, json, statistics
sys.path.insert(0, r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2')
from common import *
m=load(); stocks=m['stocks']; vh=m['valuation_history']; sec=m['sectors']
def pb_fair(s, roe):
    typ,rlo,rhi,glo,ghi,*_=sec[s['sector']]
    bps=s['bps']
    sc=[]
    for r in (rlo,rhi):
        for raw_g in (glo,ghi):
            g=min(raw_g,.8*roe)
            if r>g: sc.append((roe-g)/(r-g))
    mlo,mhi=min(sc),max(sc)
    f_lo=mlo*bps; f_hi=mhi*bps
    if s['history_applied']:
        pb25,pb75=vh[s['sector']][3],vh[s['sector']][4]
        ref_lo=pb25*bps; ref_hi=pb75*bps
        b_lo=0.75*f_lo+0.25*max(.6*f_lo,min(1.4*f_lo,ref_lo))
        b_hi=0.75*f_hi+0.25*max(.6*f_hi,min(1.4*f_hi,ref_hi))
    else:
        b_lo,b_hi=f_lo,f_hi
    fl=b_lo*(1+s['premium']); fh=b_hi*(1+s['premium'])
    f6=cl(100*((fl+fh)/2/s['price']-.5))
    return mlo,mhi,fl,fh,f6
def run_alt(use_current_roe, use_ttm_f0=True):
    scores={}
    detail={}
    for s in stocks:
        sc=s['score']
        if s['sector'] in ('银行','保险'):
            roe=s['roe'] if use_current_roe else s['roe_anchor']
            scale=0.17 if s['sector']=='银行' else 0.20
            f0_alt=cl(roe/scale*100)
            mlo,mhi,fl,fh,f6=pb_fair(s,roe)
            sc=s['score']+(f0_alt-s['factor0'])*12/100+(f6-s['factor6'])*20/s['weight_present']
            detail[s['code']]=(roe,f0_alt,mlo,mhi,fl,fh,f6,sc)
        scores[s['code']]=sc
    return scores,detail
base_scores={s['code']:s['score'] for s in stocks}
r0=select(stocks,base_scores,55)
cur=set(s['code'] for s in stocks if s['selected'])
for label,use_cur in [('current TTM ROE (f0+PB)',True),('TTM ROE only in f0 (PB stays anchor)',None)]:
    if use_cur is None: break
    scores,detail=run_alt(use_cur)
    rr=select(stocks,scores,55)
    chosen=sorted([s for s in stocks if rr[s['code']]['selected']],key=lambda s:(-scores[s['code']],s['code']))
    now=set(s['code'] for s in chosen)
    print(f"\n== {label}: selected={len(now)} top: "+', '.join(f"{s['name']}{scores[s['code']]:.1f}" for s in chosen[:12]))
    print('   add:',[s['name'] for s in stocks if s['code'] in now-cur] or '-',' drop:',[s['name'] for s in stocks if s['code'] in cur-now] or '-')
    print('   bank/ins changes:')
    for s in sorted([s for s in stocks if s['sector'] in ('银行','保险')], key=lambda x:-(x['score']-scores[x['code']])):
        d=detail[s['code']]
        print(f"    {s['name']:5s} roeAnchor={s['roe_anchor']*100:5.2f}% roeTTM={s['roe']*100:5.2f}% f0 {s['factor0']:5.1f}->{d[1]:5.1f} PB {s['fair_mlo']:.2f}-{s['fair_mhi']:.2f}->{d[2]:.2f}-{d[3]:.2f} f6 {s['factor6']:5.1f}->{d[6]:5.1f} score {s['score']:5.1f}->{d[7]:5.1f} (+{d[7]-s['score']:+.1f}) sel={int(rr[s['code']]['selected'])} rank={rr[s['code']]['rank']}/{rr[s['code']]['quota']}")
