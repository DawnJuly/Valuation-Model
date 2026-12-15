# -*- coding: utf-8 -*-
import sys, io, json, math
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
d = json.load(open(r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json", encoding="utf-8"))
S = d["stocks"]
def clip(x): return max(0.0, min(100.0, x))
print("== banks ==")
for s in S:
    if s["sector"]!="银行": continue
    cap, npl, f2 = s["capital"], s["npl"], s["factor2"]
    caps = None if cap is None else clip((cap-0.08)/0.08*100)
    npls = None if npl is None else clip((0.025-npl)/0.021*100)
    print(f"{s['code']} {s['name']:5s} f2={f2!r} cap={cap!r} npl={npl!r} cap_s={None if caps is None else round(caps,3)} npl_s={None if npls is None else round(npls,3)} avg={None if caps is None or npls is None else round((caps+npls)/2,3)}")
    if f2 is not None and npl is not None and caps is not None:
        implied_cap = 0.08 + 0.08*(2*f2 - npls)/100
        implied_npl = 0.025 - 0.021*(2*f2 - caps)/100
        print(f"    implied_cap={implied_cap:.6f} implied_npl={implied_npl:.6f}")
print("== insurance ==")
for s in S:
    if s["sector"]!="保险": continue
    sol, pdf, life, f2 = s["solvency"], s["pdf_solvency"], s["life_solvency"], s["factor2"]
    for nm,v in (("sol",sol),("pdf",pdf),("life",life)):
        if v is not None:
            print(f"{s['code']} {s['name']:5s} f2={f2!r} {nm}={v!r} implied_if_this={(v-1.0)/1.5*100:.4f} impl_from_f2={1.0+1.5*f2/100 if f2 is not None else None}")
print("== non-fin factor2 integer N check ==")
bad=0; rows=[]
for s in S:
    if s["sector"] in ("银行","保险"): continue
    cfo, f2 = s["cfo5pct"], s["factor2"]
    cov = None if cfo is None else clip((cfo-0.5)*100)
    if cov is None or f2 is None:
        rows.append((s["code"],s["name"],"MISSING",cfo,f2)); continue
    rem = f2 - 0.5*cov
    N = rem/10.0
    Nint = round(N)
    err = abs(N-Nint)
    rows.append((s["code"],s["name"],Nint,err,round(rem,3),cfo,s["fcf5"]))
    if err>0.02: bad+=1
for r in rows:
    if r[2]=="MISSING" or r[3]>0.02: print("  ODD", r)
print("  bad:", bad, "total", len(rows))
print("  sample:", rows[:8])
