# -*- coding: utf-8 -*-
import json, sys, io, math, csv
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
d = json.load(open(r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json", encoding="utf-8"))
S=d["stocks"]; SEC=d["sectors"]; VH=d["valuation_history"]; FW=[f[1] for f in d["factors"]]
def clip(x): return max(0,min(100,x))
def mults(s):
    typ=SEC[s["sector"]][0]; rlo,rhi=SEC[s["sector"]][1],SEC[s["sector"]][2]; glo,ghi=SEC[s["sector"]][3],SEC[s["sector"]][4]
    if typ in ("PS",): return None
    if typ=="FCF": return [(1+g)/(r-g) for r in (rlo,rhi) for g in (glo,ghi)]
    roe=s["roe5"]; out=[]
    for r in (rlo,rhi):
        for g in (glo,ghi):
            ge=min(g,0.8*roe)
            out.append((roe-ge)/(r-ge) if typ=="PB" else (1-ge/roe)*(1+ge)/(r-ge))
    return out
def calc_fair(s, mode="orig"):
    typ=SEC[s["sector"]][0]; prem=1+(s.get("premium",0) if mode!="noprem" else 0)
    rlo,rhi=SEC[s["sector"]][1],SEC[s["sector"]][2]; glo,ghi=SEC[s["sector"]][3],SEC[s["sector"]][4]
    if typ=="PS":
        anchor5=s["rev"]/s["shares"]; mg=d["innov_margin"]; rr=d["innov_reinvestment"]; hh=d["innov_growth"]
        out=[]
        for r in (rlo,rhi):
            for g in (glo,ghi):
                for m0 in mg:
                    for h in hh:
                        cm=m0*(1-g/rr); ds=(1+h)/(1+r)
                        phase=sum((t/5)*ds**t for t in range(1,6)); term=ds**5*(1+g)/(r-g)
                        out.append(cm*(phase+term)*anchor5)
        return min(out)*prem, max(out)*prem
    anchor5={'PB':s["bps"],'PE':s["eps5"],'FCF':s["fcf5"]/s["shares"]}[typ]
    ms=mults(s)
    if typ=="FCF":
        anchor=(s["fcf"]/s["shares"]) if mode=="ttm" else anchor5
        if not anchor or anchor<=0: return None
        return min(ms)*anchor*prem, max(ms)*anchor*prem
    if typ=="PB":
        anchor=s["bps"]
        if not anchor or anchor<=0: return None
        if mode in ("ttm","ttm_pb"):
            roe=s["roe"]; ms=[]
            for r in (rlo,rhi):
                for g in (glo,ghi):
                    ge=min(g,0.8*roe); ms.append((roe-ge)/(r-ge))
        h=VH[s["sector"]]; hlo=h[3]*anchor; hhi=h[4]*anchor
        flo=min(ms)*anchor; fhi=max(ms)*anchor
        if mode in ("nohist",) or not s.get("history_applied"):
            return flo*prem, fhi*prem
        w=d["historical_weight"]
        return (flo*(1-w+w*max(.6,min(1.4,hlo/flo))))*prem, (fhi*(1-w+w*max(.6,min(1.4,hhi/fhi))))*prem
    # PE
    anchor=(s["adj"]/s["shares"]) if mode=="ttm" else s["eps5"]
    if not anchor or anchor<=0: return None
    h=VH[s["sector"]]
    hlo=h[1]*s["price"]/s["pe"] if s.get("pe") else None; hhi=h[2]*s["price"]/s["pe"] if s.get("pe") else None
    flo=min(ms)*anchor; fhi=max(ms)*anchor
    if mode=="nohist" or not s.get("history_applied"):
        return flo*prem, fhi*prem
    w=d["historical_weight"]
    return (flo*(1-w+w*max(.6,min(1.4,hlo/flo))))*prem, (fhi*(1-w+w*max(.6,min(1.4,hhi/fhi))))*prem

bad=[]
for s in S:
    b=calc_fair(s,"orig")
    if s.get("fair_plo") is None: continue
    if b is None or abs(b[0]-s["fair_plo"])>0.03+1e-6*abs(s["fair_plo"]) or abs(b[1]-s["fair_phi"])>0.03+1e-6*abs(s["fair_phi"]):
        bad.append((s["name"], None if b is None else (round(b[0],2),round(b[1],2)), round(s["fair_plo"],2), round(s["fair_phi"],2)))
print("orig validation mismatches:", len(bad))
for x in bad[:25]: print("  ",x)
