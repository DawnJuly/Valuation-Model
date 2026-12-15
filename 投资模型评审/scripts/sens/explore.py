import json, math, statistics, os, sys
from pathlib import Path
import numpy as np

ROOT = Path(r"D:\Files\06_财报\a_share_finance\投资模型")
D = json.loads((ROOT/"数据/model.json").read_text(encoding="utf-8"))
stocks = D["stocks"]; factors = D["factors"]; W = [f[1] for f in factors]
print("weights:", W, "sum", sum(W))
print("n stocks", len(stocks))

# score reproduction
errs=[]
for s in stocks:
    valid=[(s[f"factor{i}"], W[i]) for i in range(13) if s.get(f"factor{i}") is not None]
    wp=sum(w for _,w in valid)
    sc=sum(a*w for a,w in valid)/wp
    errs.append((abs(sc-s["score"]), abs(wp-s["weight_present"])))
print("score max abs err", max(e[0] for e in errs), "wp max err", max(e[1] for e in errs))

# selection reproduction
def quota(n, sel):
    req = sel["small_limit"] if n<=sel["small_threshold"] else math.ceil(n*sel["ratio"])
    return min(n, sel["cap"], req)
from collections import defaultdict
bysec=defaultdict(list)
for s in stocks: bysec[s["sector"]].append(s)
mism=[]
for sec, ss in bysec.items():
    ss2=sorted(ss, key=lambda s:(-s["score"], s["code"]))
    q=quota(len(ss), D["selection"])
    for i,s in enumerate(ss2,1):
        sel = (i<=q and s["score"]>=D["selection"]["min_score"])
        if s["rank"]!=i or s["selected"]!=sel: mism.append((sec,s["name"],i,s["rank"],sel,s["selected"]))
print("rank/selection mismatches:", mism)
sel_top=sorted([s for s in stocks if s["selected"]], key=lambda s:(-s["score"], s["code"]))
print("selected", len(sel_top))
print("top15:", [(i+1, s["name"], round(s["score"],3)) for i,s in enumerate(sel_top[:15])])
print("global rank check:", [(s["name"], s.get("global_rank")) for s in sel_top[:5]], "...", [(s["name"], s.get("global_rank")) for s in sel_top[-3:]])

# missing factors
print("\nMissing factors:")
for s in stocks:
    miss=[i for i in range(13) if s.get(f"factor{i}") is None]
    if miss: print(" ", s["name"], s["code"], "wp", s["weight_present"], "missing", [(i,factors[i][0],W[i]) for i in miss])

# fair fields samples
print("\nFair fields samples:")
for name in ["招商银行","宁德时代","中远海控","云南白药","恒瑞医药","中国海油","牧原股份","百济神州","东鹏饮料","福耀玻璃","药明康德","海康威视","迈瑞医疗"]:
    s=next(x for x in stocks if x["name"]==name)
    mid=(s["fair_plo"]+s["fair_phi"])/2
    print(f"  {name} typ? fair_mlo={s['fair_mlo']:.4f} fair_mhi={s['fair_mhi']:.4f} fair_plo={s['fair_plo']:.4f} fair_phi={s['fair_phi']:.4f} price={s['price']:.2f} mid={mid:.2f} ratio={mid/s['price']-1:+.3f} f6={s['factor6']:.2f} f5={s['factor5']}")

# formula checks
def clip(x): return max(0,min(100,x))
print("\nFormula checks (max abs diff):")
# f0
diffs=[]
for s in stocks:
    typ=D["sectors"][s["sector"]][0]
    hi={"银行":0.17,"保险":0.20}.get(s["sector"],0.22)
    exp=clip(s["roe5"]/hi*100)
    diffs.append(abs(exp-s["factor0"]))
print(" f0 ROE map", max(diffs))
# f3
diffs=[]
for s in stocks:
    if s["factor3"] is not None and s["growth3"] is not None:
        diffs.append(abs(clip((s["growth3"]+0.15)/0.35*100)-s["factor3"]))
print(" f3 growth3", max(diffs))
# f4
print(" f4 div", max(abs(clip(100*s["div_yield"]/0.07)-s["factor4"]) for s in stocks))
# f5
diffs=[]; f5ex=[]
for s in stocks:
    if s["factor5"] is not None:
        perc=[s[k] for k in ("pe_pos","pb_pos") if s.get(k) is not None]
        exp=100*(1-statistics.mean(perc))
        diffs.append(abs(exp-s["factor5"]))
        if abs(exp-s["factor5"])>1e-6: f5ex.append((s["name"],exp,s["factor5"]))
print(" f5 hist", max(diffs), "examples", f5ex[:3])
# f6
diffs=[]
for s in stocks:
    if s["factor6"] is not None:
        exp=clip(100*((s["fair_plo"]+s["fair_phi"])/(2*s["price"])-0.5))
        diffs.append(abs(exp-s["factor6"]))
print(" f6 fair", max(diffs))
# f7
diffs=[]
for s in stocks:
    if s["factor7"] is not None and s.get("ytd_yoy") is not None:
        diffs.append(abs(clip((s["ytd_yoy"]+0.25)/0.5*100)-s["factor7"]))
print(" f7 trend", max(diffs))
# f8
print(" f8 cycle", max(abs(s["cycle_short"]*0.4+s["cycle_long"]*0.6 - s["factor8"]) for s in stocks))
# f9-12
print(" f9-12 moat", max(max(abs(s["factor"+str(9+j)]-s["moat_scores"][j]) for j in range(4)) for s in stocks))

# TTM feasibility
print("\nTTM vs 5yr anchors by type:")
bytyp=defaultdict(list)
for s in stocks:
    typ=D["sectors"][s["sector"]][0]
    bytyp[typ].append(s)
for typ, ss in bytyp.items():
    print(" type", typ, "n", len(ss), "sectors", sorted(set(x["sector"] for x in ss)))
    for s in ss[:4]:
        if typ=="PE":
            ttm_eps=s["adj"]/s["shares"] if s["shares"] else None
            print(f"   {s['name']} adj={s['adj']:.1f} adj5={s['adj5']:.1f} eps5={s['eps5']:.2f} ttm_eps={ttm_eps:.2f} ratio={ttm_eps/s['eps5']:.2f} fair_mid={((s['fair_plo']+s['fair_phi'])/2):.2f} price={s['price']:.2f}")
        elif typ=="PB":
            print(f"   {s['name']} roe={s['roe']:.3f} roe5={s['roe5']:.3f} ratio={s['roe']/s['roe5']:.2f} bps={s['bps']:.2f} fair_mid={((s['fair_plo']+s['fair_phi'])/2):.2f}")
        elif typ=="FCF":
            print(f"   {s['name']} fcf={s['fcf']:.1f} fcf5={s['fcf5']:.1f} ratio={s['fcf']/s['fcf5']:.2f} fair_mid={((s['fair_plo']+s['fair_phi'])/2):.2f}")
        elif typ=="PS":
            print(f"   {s['name']} rev={s['rev']:.1f} fair_mid={((s['fair_plo']+s['fair_phi'])/2):.2f}")

# history coverage
print("\nHistory:")
print(" rows", len(D["history"]), "first", D["history"][0][2], "last", D["history"][-1][2])
from collections import Counter
cnt=Counter(r[0] for r in D["history"])
print(" companies", len(cnt), "min months", min(cnt.values()), "median", statistics.median(cnt.values()), "max", max(cnt.values()))
print(" least covered:", sorted(cnt.items(), key=lambda kv: kv[1])[:8])
print(" any return field? row len", len(D["history"][0]), "sample", D["history"][-1])
# sectors structure
print("\nsector keys:", {k:v[:5] for k,v in list(D["sectors"].items())[:3]})
print("outlook 动力电池:", D["outlook"]["动力电池"])
