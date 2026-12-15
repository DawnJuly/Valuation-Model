# -*- coding: utf-8 -*-
import sys, math
sys.path.insert(0, r"D:\Files\06_财报\投资模型评审\scripts\sens")
import numpy as np
from common import *

def combos(sec, roe):
    typ, rlo, rhi, glo, ghi, *_ = D["sectors"][sec]
    out=[]
    for r in (rlo,rhi):
        for g in (glo,ghi):
            ge=min(g, 0.8*roe)
            if r<=ge: continue
            if typ=="PB": m=(roe-ge)/(r-ge)
            elif typ=="PE": m=(1-ge/roe)*(1+ge)/(r-ge)
            elif typ=="FCF": m=(1+ge)/(r-ge)
            else: m=None
            out.append(m)
    return typ, out

for name in ["招商银行","中国平安","万华化学","宁德时代","中远海控","福耀玻璃","五粮液","格力电器","长江电力","中国神华","贵州茅台","海康威视","恒瑞医药","云南白药"]:
    s=next(x for x in STOCKS if x["name"]==name)
    sec=s["sector"]; typ=D["sectors"][sec][0]
    roe=s["roe5"]
    t_, ms = combos(sec, roe)
    if ms:
        print(f"{name:6s} {sec:8s} typ={typ:3s} roe5={roe:.4f} combos={[round(m,3) for m in ms]} min={min(ms):.4f} max={max(ms):.4f} | fair_m=({s['fair_mlo']:.4f},{s['fair_mhi']:.4f})")
    else:
        print(name, typ, "no combos")
