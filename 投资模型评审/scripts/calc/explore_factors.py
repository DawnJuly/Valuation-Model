# -*- coding: utf-8 -*-
import sys, io, json, math
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
d = json.load(open(r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json", encoding="utf-8"))
S = d["stocks"]
def clip(x): return max(0.0, min(100.0, x))
def n(x): return None if x is None else round(x, 3)

def f0_rule(s):
    top = 0.17 if s["sector"]=="银行" else 0.20 if s["sector"]=="保险" else 0.22
    return None if s["roe5"] is None else clip(100*s["roe5"]/top)

def f3_rule(s):
    return None if s["growth3"] is None else clip(100*(s["growth3"]+0.15)/0.35)

def f7_rule(s):
    return None if s["ytd_yoy"] is None else clip(100*(s["ytd_yoy"]+0.25)/0.5)

print("== factor0 check ==")
bad=0
for s in S:
    e=f0_rule(s)
    if e is None or s["factor0"] is None or abs(e-s["factor0"])>1e-6:
        bad+=1
        if bad<15: print("  diff", s["code"], s["name"], s["sector"], "snap", n(s["factor0"]), "calc", n(e), "roe5", s["roe5"])
print("  bad:", bad)
print("== factor3 check ==")
bad=0
for s in S:
    e=f3_rule(s)
    if (e is None)!=(s["factor3"] is None) or (e is not None and abs(e-s["factor3"])>1e-6):
        bad+=1
        if bad<15: print("  diff", s["code"], s["name"], "snap", n(s["factor3"]), "calc", n(e), "growth3", s["growth3"])
print("  bad:", bad)
print("== factor7 check ==")
bad=0
for s in S:
    e=f7_rule(s)
    if (e is None)!=(s["factor7"] is None) or (e is not None and abs(e-s["factor7"])>1e-6):
        bad+=1
        if bad<20: print("  diff", s["code"], s["name"], "snap", n(s["factor7"]), "calc", n(e), "ytd_yoy", s["ytd_yoy"], "q_yoy", s["q_yoy"])
print("  bad:", bad)

print("== factor2 groups ==")
for s in S:
    if s["sector"] in ("银行","保险"):
        print(f"  {s['code']} {s['name']:6s} {s['sector']} f2={n(s['factor2'])} capital={n(s['capital'])} npl={n(s['npl'])} solv={n(s['solvency'])} pdf={n(s['pdf_solvency'])} life={n(s['life_solvency'])} cover={n(s['cover'])}")

print("== factor2 non-fin: solve remainder ==")
for s in S:
    if s["sector"] in ("银行","保险") or s["factor2"] is None: continue
    cov = None if s["cover"] is None else clip(100*(s["cover"]-0.5)/1.0)
    base = None if cov is None else 0.5*cov
    if base is not None and s["factor2"] is not None:
        rem = s["factor2"]-base
        fcfx = rem/0.5
        print(f"  {s['code']} {s['name']:6s} f2={s['factor2']:.3f} cover={n(s['cover'])} covscore={cov:.2f} rem={rem:.2f} fcf_score={fcfx:.2f} fcf5={n(s['fcf5'])} cfo5pct={n(s['cfo5pct'])} fcf={n(s['fcf'])} cfo={n(s['cfo'])}")
