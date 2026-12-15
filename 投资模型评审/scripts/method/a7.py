# -*- coding: utf-8 -*-
import json, sys, io, math, statistics
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
d = json.load(open(r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json", encoding="utf-8"))
peer = json.load(open(r"D:\Files\06_财报\a_share_finance\投资模型\数据\同行扣非年报-2025.json", encoding="utf-8"))
S = d["stocks"]; SEC=d["sectors"]; FW=[f[1] for f in d["factors"]]
def clip(x): return max(0,min(100,x))
def g_eff(g, roe): return min(g, 0.8*roe)
def mult_pe(r,g,roe):
    return (1-g/roe)*(1+g)/(r-g)
def mult_pb(r,g,roe):
    return (roe-g)/(r-g)
def fair_components(s, anchor="five"):
    typ=SEC[s["sector"]][0]; rlo,rhi=SEC[s["sector"]][1],SEC[s["sector"]][2]; glo,ghi=SEC[s["sector"]][3],SEC[s["sector"]][4]
    if typ=="PE":
        eps = s["price"]/s["pe"] if anchor=="ttm" else s["eps5"]
        if not eps or eps<=0: return None
        vals=[]
        for r in (rlo,rhi):
            for g in (glo,ghi):
                ge=g_eff(g,s["roe5"]); vals.append(mult_pe(r,ge,s["roe5"])*eps)
        return min(vals),max(vals)
    if typ=="PB":
        roe = s["roe"] if anchor=="ttm" else s["roe5"]
        vals=[]
        for r in (rlo,rhi):
            for g in (glo,ghi):
                ge=g_eff(g,roe); vals.append(mult_pb(r,ge,roe)*s["bps"])
        return min(vals),max(vals)
    if typ=="FCF":
        fcf = s["fcf"]/s["shares"] if anchor=="ttm" else s["fcf5"]/s["shares"]
        if not fcf or fcf<=0: return None
        vals=[(1+g)/(r-g)*fcf for r in (rlo,rhi) for g in (glo,ghi)]
        return min(vals),max(vals)
    return None

def blended(s, anchor="five", use_premium=True, use_history=True):
    typ=SEC[s["sector"]][0]
    fc=fair_components(s,anchor)
    if fc is None: return None
    flo,fhi=fc
    if use_history and s.get("history_applied"):
        if typ=="PB":
            hlo=s["pb25"]*s["price"]/s["pb"]; hhi=s["pb75"]*s["price"]/s["pb"]
        else:
            hlo=s["pe25"]*s["price"]/s["pe"]; hhi=s["pe75"]*s["price"]/s["pe"]
        w=d["historical_weight"]
        flo=(1-w)*flo+w*max(.6*flo,min(1.4*flo,hlo))
        fhi=(1-w)*fhi+w*max(.6*fhi,min(1.4*fhi,hhi))
    p=(1+s.get("premium",0)) if use_premium else 1.0
    return flo*p,fhi*p

# validate
errs=[]
for s in S:
    b=blended(s,"five")
    if b and s.get("fair_plo") is not None:
        if abs(b[0]-s["fair_plo"])>0.02+1e-6*abs(s["fair_plo"]) or abs(b[1]-s["fair_phi"])>0.02+1e-6*abs(s["fair_phi"]):
            errs.append((s["name"],round(b[0],2),round(s["fair_plo"],2),round(b[1],2),round(s["fair_phi"],2)))
print("validation mismatches:", len(errs), errs[:8])

def rescore(s, anchor="five", use_premium=True, use_history=True, impute=None):
    b=blended(s,anchor,use_premium,use_history)
    if b is None: return s["score"], s.get("factor6"), None, None
    f6=clip(100*((b[0]+b[1])/(2*s["price"])-0.5))
    fac={i:s.get("factor%d"%i) for i in range(13)}
    fac[6]=f6
    if impute:
        for i,v in impute.items():
            if fac.get(i) is None: fac[i]=v
    num=sum(fac[i]*FW[i] for i in range(13) if fac[i] is not None)
    den=sum(FW[i] for i in range(13) if fac[i] is not None)
    return num/den, f6, b[0], b[1]

# main table
rows=[]
for s in S:
    p=s["price"]; eps_ttm=s["parent"]/s["shares"] if s["parent"] is not None else None
    adj_ttm=s["adj"]/s["shares"] if s["adj"] is not None else None
    p25=peer.get(s["code"][:6],{}).get("DEDUCT_PARENT_NETPROFIT")
    a25=p25/1e8 if p25 is not None else None
    a25_eps=a25/s["shares"] if a25 is not None else None
    gap=(s["fair_plo"]+s["fair_phi"])/(2*p)-1 if s.get("fair_plo") else None
    rows.append(dict(code=s["code"],name=s["name"],sector=s["sector"],score=s["score"],rank=s["rank"],sel=s["selected"],grank=s.get("global_rank"),
        price=p,fair_lo=s.get("fair_plo"),fair_hi=s.get("fair_phi"),fair_mid=(s.get("fair_plo",0)+s.get("fair_phi",0))/2 if s.get("fair_plo") else None,
        gap=gap,f6=s.get("factor6"),pe=s.get("pe"),pb=s.get("pb"),roe5=s.get("roe5"),roe=s.get("roe"),
        eps5=s.get("eps5"),ttm_eps=eps_ttm,adj_ttm_eps=adj_ttm,ann25=a25,ann25_eps=a25_eps,
        eps5_ttm=(s.get("eps5")/eps_ttm if eps_ttm and eps_ttm>0 and s.get("eps5") else None),
        ann_eps5=(a25_eps/s.get("eps5") if a25_eps and s.get("eps5") and s.get("eps5")>0 else None),
        ttm_ann=(eps_ttm/a25_eps if eps_ttm and a25_eps and a25_eps>0 else None),
        prem=s.get("premium",0),track=s.get("track"),wap=s["weight_present"],ytd=s.get("ytd_yoy"),qy=s.get("q_yoy"),g3=s.get("growth3"),
        f0=s.get("factor0"),f1=s.get("factor1"),f2=s.get("factor2"),f3=s.get("factor3"),f4=s.get("factor4"),f5=s.get("factor5"),f7=s.get("factor7"),
        f8=s.get("factor8"),f9=s.get("factor9"),f10=s.get("factor10"),f11=s.get("factor11"),f12=s.get("factor12")))
rows.sort(key=lambda x:(-x["score"],x["code"]))
import csv
with open(r"D:\Files\06_财报\投资模型评审\scripts\method\master.tsv","w",newline="",encoding="utf-8-sig") as f:
    w=csv.DictWriter(f,fieldnames=list(rows[0].keys()),delimiter="\t"); w.writeheader(); w.writerows(rows)
print("wrote master.tsv", len(rows))
# classification
for label, cond in [("selected",lambda x:x["sel"]),("all",lambda x:True)]:
    sub=[x for x in rows if cond(x) and x["fair_lo"] is not None]
    below=sum(x["price"]<x["fair_lo"] for x in sub); inside=sum(x["fair_lo"]<=x["price"]<=x["fair_hi"] for x in sub); above=sum(x["price"]>x["fair_hi"] for x in sub)
    print(f"{label}: n={len(sub)} below_fair_lo={below} inside={inside} above_fair_hi={above}")
print("\nSELECTED with price > fair_hi (model says above high estimate):")
for x in rows:
    if x["sel"] and x["fair_lo"] and x["price"]>x["fair_hi"]:
        print(f"  #{x['grank']} {x['name']} score={x['score']:.2f} price={x['price']} fair={x['fair_lo']:.2f}-{x['fair_hi']:.2f} f6={x['f6']:.1f}")
print("\nSELECTED with price < fair_lo:")
for x in rows:
    if x["sel"] and x["fair_lo"] and x["price"]<x["fair_lo"]:
        print(f"  #{x['grank']} {x['name']} score={x['score']:.2f} price={x['price']} fair={x['fair_lo']:.2f}-{x['fair_hi']:.2f} f6={x['f6']:.1f}")
print("\n5y median vs TTM EPS: sorted by eps5/ttm")
for x in sorted([r for r in rows if r["eps5_ttm"]], key=lambda r:r["eps5_ttm"]):
    print(f"  {x['name']:6s} {x['sector']:6s} eps5={x['eps5']:.3f} ttm={x['ttm_eps']:.3f} eps5/ttm={x['eps5_ttm']:.2f} ann25={x['ann25']} ann25/eps5={x['ann_eps5'] if x['ann_eps5'] is None else round(x['ann_eps5'],2)} pe={x['pe']} f6={x['f6'] if x['f6'] is None else round(x['f6'],1)} score={x['score']:.2f} sel={x['sel']}")
