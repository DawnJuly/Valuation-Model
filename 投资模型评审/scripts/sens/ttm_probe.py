# -*- coding: utf-8 -*-
import sys, math
sys.path.insert(0, r"D:\Files\06_财报\投资模型评审\scripts\sens")
import numpy as np
from common import *
D=DATA; hw=D["historical_weight"]
def fair_ttm(s, E, ttm_current):
    typ=D["sectors"][s["sector"]][0]; pb=typ=="PB"
    h=D["valuation_history"][s["sector"]]
    mult=(h[3],h[4]) if pb else (h[1],h[2])
    cur=s["price"]/E if ttm_current else s["pe"]
    out=[]
    for j,m in enumerate((s["fair_mlo"],s["fair_mhi"])):
        f=m*E
        ref=s["price"]*mult[j]/cur if (s["history_applied"] and cur and cur>0 and mult[j] and mult[j]>0) else None
        if ref is not None and ref>0: f=(1-hw)*f+hw*max(.6*f,min(1.4*f,ref))
        out.append(f*(1+s["premium"]))
    return out
def eval_with_f6(newf6):
    score={}
    for s in STOCKS:
        f=[s.get(f"factor{i}") for i in range(13)]; f[6]=newf6.get(s["code"], s["factor6"])
        w=W0; mask=[(f[i] is not None) and w[i]>0 for i in range(13)]
        wp=sum(w[i] for i in range(13) if mask[i])
        score[s["code"]]=sum(f[i]*w[i] for i in range(13) if mask[i])/wp
    bysec={}
    for s in STOCKS: bysec.setdefault(s["sector"],[]).append(s["code"])
    sel={}
    for sec,cs in bysec.items():
        cs=sorted(cs,key=lambda c:(-score[c],c)); q=quota(len(cs),SEL0)
        for i,c in enumerate(cs,1): sel[c]=(i<=q and score[c]>=55)
    chosen=sorted([c for c in score if sel[c]],key=lambda c:(-score[c],c))
    return score,chosen,sel
for variant in ["anchor_only","ttm_current"]:
    newf6={}
    for s in STOCKS:
        if D["sectors"][s["sector"]][0]!="PE": continue
        E=s["adj"]/s["shares"] if s.get("adj") is not None else None
        if E is None or E<=0: newf6[s["code"]]=0.0; continue
        fl,fh=fair_ttm(s,E,ttm_current=(variant=="ttm_current"))
        newf6[s["code"]]=clip(100*((fl+fh)/(2*s["price"])-.5))
    score,chosen,sel=eval_with_f6(newf6)
    new=set(chosen); base=set(BASE_SELECTED)
    print("="*80); print("VARIANT",variant,"n_selected",len(chosen))
    print(" removed:", names([c for c in BASE_SELECTED if c not in new]))
    print(" added  :", names([c for c in chosen if c not in base]))
    print(" top10 overlap:", len(set(BASE_SELECTED[:10])&set(chosen[:10])), "top15:", len(set(BASE_SELECTED[:15])&set(chosen[:15])))
    rows=[(s["name"],s["sector"],s["factor6"],newf6.get(s["code"]),s["score"],score[s["code"]],s["selected"],sel[s["code"]]) for s in STOCKS if s["code"] in newf6]
    rows.sort(key=lambda x:-(x[3]-x[2]))
    print(" top f6 gainers:")
    for nm,sec,old,newf,oldsc,sc,so,sn in rows[:14]:
        print(f"   {nm:6s} {sec:5s} f6 {old:5.1f}->{newf:6.1f}  score {oldsc:5.2f}->{sc:5.2f}  sel {so}->{sn}")
    print(" top f6 losers:")
    for nm,sec,old,newf,oldsc,sc,so,sn in rows[-8:]:
        print(f"   {nm:6s} {sec:5s} f6 {old:5.1f}->{newf:6.1f}  score {oldsc:5.2f}->{sc:5.2f}  sel {so}->{sn}")
    print(" new top10:", names(chosen[:10]))
    print(" new top15:", names(chosen[:15]))
