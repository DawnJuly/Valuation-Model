# -*- coding: utf-8 -*-
"""Independent recomputation of history-derived fields (factor5, P25/P75, positions, valuation_history)."""
import sys, io, json, math, statistics
from collections import defaultdict
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
P = r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json"
d = json.load(open(P, encoding="utf-8"))
S = d["stocks"]; H = d["history"]; VH = d["valuation_history"]
ELIG = "2021-12-14"

def pos(x): return isinstance(x,(int,float)) and x>0
def pct(vals, c):
    a=[x for x in vals if pos(x)]
    if not a or not pos(c): return None
    return (sum(x<c for x in a)+0.5*sum(x==c for x in a))/len(a)
def q(vals,p):
    a=sorted(x for x in vals if pos(x))
    if not a: return None
    i=(len(a)-1)*p; l=int(i)
    return a[l]+(a[math.ceil(i)]-a[l])*(i-l)
def med(vals):
    a=[x for x in vals if pos(x)]
    return statistics.median(a) if a else None
def close(a,b,tol=1e-9):
    if isinstance(a,str) or isinstance(b,str): return a==b
    if a is None or b is None: return a is None and b is None
    return abs(a-b)<=tol*max(1,abs(a),abs(b))

by=defaultdict(list)
for r in H: by[r[0]].append(r)
for k in by: by[k].sort(key=lambda r:r[2])

issues=[]
for s in S:
    hs=by[s["code"]]
    pev=[r[5] for r in hs]; pbv=[r[6] for r in hs]
    calc={
      "first":hs[0][2], "histn":len(hs),
      "pe_n":sum(pos(x) for x in pev), "pb_n":sum(pos(x) for x in pbv),
      "pe25":q(pev,.25), "pe75":q(pev,.75), "pb25":q(pbv,.25), "pb75":q(pbv,.75),
      "pe_pos":pct(pev,s["pe"]), "pb_pos":pct(pbv,s["pb"]),
      "early_n":sum(r[7].startswith("回算") for r in hs),
    }
    perc=[v for k,v in (("pe",calc["pe_pos"]),("pb",calc["pb_pos"])) if calc[k+"_n"]>=24 and v is not None]
    calc["factor5"]=100*(1-statistics.mean(perc)) if perc and calc["first"]<=ELIG else None
    for k,v in calc.items():
        sv=s.get(k)
        if not close(sv,v,1e-9):
            issues.append((s["code"],s["name"],k,sv,v))
print("=== history-derived field mismatches:", len(issues))
for x in issues[:60]: print("  ", x)

grp=defaultdict(list)
for s in S: grp[s["sector"]].append(s)
vh_issues=0
print("=== valuation_history ===")
for sector, ss in grp.items():
    mature=[s for s in ss if s["first"]<=ELIG]
    h=[len(mature),*(med(s[k] for s in mature) for k in ("pe25","pe75","pb25","pb75")),
       *(sum(pos(s[k+"25"]) and pos(s[k+"75"]) for s in mature) for k in ("pe","pb"))]
    snap=VH.get(sector)
    ok=snap is not None and len(snap)==len(h) and all(close(a,b) for a,b in zip(snap,h))
    if not ok:
        vh_issues+=1
        print("  MISMATCH", sector, "snap", snap, "calc", h)
    print(f"  {sector}: n={h[0]} pe25={h[1]} pe75={h[2]} pb25={h[3]} pb75={h[4]} peN={h[5]} pbN={h[6]} {'OK' if ok else 'BAD'}")
print("valuation_history mismatches:", vh_issues)

print("=== eligibility (first <= 2021-12-14) ===")
for s in S:
    if s["first"]>ELIG: print("  NOT mature:", s["code"], s["name"], s["sector"], "first", s["first"], "factor5", s["factor5"], "mature peers", sum(1 for x in grp[s["sector"]] if x["first"]<=ELIG))
print("=== factor5 None but mature ===")
for s in S:
    if s["first"]<=ELIG and s["factor5"] is None: print("  ", s["code"], s["name"], s["pe_n"], s["pb_n"], s["pe_pos"], s["pb_pos"])
print("=== factor5 non-None but not mature ===")
for s in S:
    if s["first"]>ELIG and s["factor5"] is not None: print("  ", s["code"], s["name"])

try:
    import numpy as np
    mx=0
    for s in S:
        hs=by[s["code"]]
        for col,key in ((5,"pe"),(6,"pb")):
            a=sorted(x for x in (r[col] for r in hs) if pos(x))
            v=np.percentile(a,25); w=np.percentile(a,75)
            mx=max(mx,abs(v-s[key+"25"]),abs(w-s[key+"75"]))
    print("numpy linear percentile max diff:", mx)
except Exception as e:
    print("numpy check skipped", e)

bad=0
for s in S:
    hs=by[s["code"]]; cur=[r for r in hs if r[2]=="2026-12-14"]
    if len(cur)!=1: bad+=1; print("  current row missing/dup", s["code"], len(cur)); continue
    r=cur[0]
    if not (close(r[3],s["price"]) and close(r[4]/1e8,s["market"]) and close(r[5],s["pe"]) and close(r[6],s["pb"])):
        bad+=1; print("  current mismatch", s["code"], r[3:7], s["price"], s["market"], s["pe"], s["pb"])
print("current-row mismatches:", bad)

# detailed sample rows
print("=== sample per-company history summary ===")
for s in S[:0]: pass
for code in ["600036.SH","601318.SH","601336.SH","600938.SH","600941.SH","688235.SH","688271.SH","601088.SH","000538.SZ","002714.SZ"]:
    s=next(x for x in S if x["code"]==code); hs=by[code]
    print(f"  {code} {s['name']}: first={s['first']} histn={s['histn']} pe_n={s['pe_n']} pb_n={s['pb_n']} pe_pos={s['pe_pos']} pb_pos={s['pb_pos']} f5={s['factor5']} pe25={s['pe25']} pe75={s['pe75']} pb25={s['pb25']} pb75={s['pb75']} early={s['early_n']}")
