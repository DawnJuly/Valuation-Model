# -*- coding: utf-8 -*-
"""独立复算估值：fair_mlo/fair_mhi -> fund -> history_applied -> fair_plo/fair_phi -> factor6；并复算龙头溢价。"""
import sys, io, json, math
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
D = r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json"
d = json.load(open(D, encoding="utf-8"))
S = d["stocks"]; SEC = d["sectors"]; VH = d["valuation_history"]; LEAD = d["leaders"]
HW = d["historical_weight"]; IM = d["innov_margin"]; IR = d["innov_reinvestment"]; IG = d["innov_growth"]
def pos(x): return x is not None and x > 0
def close(a, b, tol=1e-9):
    if a is None or b is None: return a is None and b is None
    return abs(a-b) <= tol*max(1.0, abs(a), abs(b))

# ---------- 1. 龙头/溢价复算 ----------
lead_mis = []
for t, l in LEAD.items():
    f, s = l["first"], l["second"]
    ratio = f[2]/s[2] if f[2] > 0 and s[2] > 0 else None
    prem = min(0.08, 0.02 + 0.02*(ratio-2)) if ratio is not None and ratio >= 2 else 0.0
    if not close(ratio, l["ratio"]) or not close(prem, l["premium"]):
        lead_mis.append((t, l["ratio"], ratio, l["premium"], prem))
print("== 龙头 leaders 复算 ==")
print("track数:", len(LEAD), "ratio/premium 不一致:", len(lead_mis))
for x in lead_mis: print("  ", x)
# 只给第一名：premium 归属
prem_mis = []
for s in S:
    l = LEAD.get(s["track"])
    exp = l["premium"] if (l and s["code"] == l["first"][0]) else 0.0
    if not close(exp, s["premium"]):
        prem_mis.append((s["code"], s["name"], s["track"], s["premium"], exp))
print("stock premium 与 leaders 不一致:", len(prem_mis))
for x in prem_mis: print("  ", x)
# 溢价公司列表（按快照非零）
prem_stocks = [(s["code"], s["name"], s["sector"], s["track"], s["premium"], s["selected"]) for s in S if s["premium"]]
print("溢价公司数:", len(prem_stocks))
for x in prem_stocks: print("  ", x)

# ---------- 2. 估值乘数复算 ----------
def scenarios(typ, rlo, rhi, glo, ghi, roe, anchor, rev_per_share, m0, m1, h0, h1):
    out = []
    if typ in ("PB", "PE"):
        if not (pos(roe) and pos(anchor)): return None
        gmax = min(ghi, 0.8*roe)
        if not (rlo > gmax): return None
        for r in (rlo, rhi):
            for g in (glo, ghi):
                ge = min(g, 0.8*roe)
                if not (r > ge): continue
                if typ == "PB":
                    v = (roe-ge)/(r-ge)
                else:
                    v = (1-ge/roe)*(1+ge)/(r-ge)
                out.append((r, g, v))
    elif typ == "FCF":
        if not (rev_per_share is not None and pos(rev_per_share) and rlo > ghi): return None
        for r in (rlo, rhi):
            for g in (glo, ghi):
                if not (r > g): continue
                out.append((r, g, (1+g)/(r-g)))
    elif typ == "PS":
        if not (rlo > ghi and IR > ghi and pos(m0) and pos(m1) and m0 <= m1 and pos(rev_per_share) and h0 <= h1): return None
        for r in (rlo, rhi):
            for g in (glo, ghi):
                if not (r > g): continue
                for m in (m0, m1):
                    cm = m*(1-g/IR)
                    for h in (h0, h1):
                        ds = (1+h)/(1+r)
                        phase = sum(t/5*ds**t for t in range(1, 6))
                        term = ds**5*(1+g)/(r-g)
                        out.append((r, g, m, h, cm*(phase+term)))
    return out

# 复算基金/价格
def recompute(s):
    typ, rlo, rhi, glo, ghi = SEC[s["sector"]][:5]
    anchor = {"PB": s["bps"], "PE": s["eps5"], "PS": (s["rev"]/s["shares"] if pos(s["shares"]) and s["rev"] is not None else None), "FCF": (s["fcf5"]/s["shares"] if pos(s["shares"]) and s["fcf5"] is not None else None)}[typ]
    sc = scenarios(typ, rlo, rhi, glo, ghi, s["roe5"] if typ in ("PB","PE") else None, anchor, anchor if typ in ("PS","FCF") else None,
                   IM[0], IM[1], IG[0], IG[1])
    if not sc: return None
    vals = [x[-1] for x in sc]
    mlo, mhi = min(vals), max(vals)
    fund_lo = mlo*anchor if pos(anchor) else None
    fund_hi = mhi*anchor if pos(anchor) else None
    h = VH[s["sector"]]
    pb = typ == "PB"
    multiples = h[3:5] if pb else h[1:3]
    current = s["pb"] if pb else s["pe"]
    active = typ in ("PB", "PE") and s["first"] <= "2021-12-14" and h[6 if pb else 5] >= 2 and pos(current) and all(pos(x) for x in multiples)
    fair_plo = fair_phi = None
    if fund_lo is not None and fund_hi is not None:
        res = []
        for j, fund in enumerate((fund_lo, fund_hi)):
            ref = s["price"]*multiples[j]/current if active else None
            if ref is not None:
                fund = (1-HW)*fund + HW*max(0.6*fund, min(1.4*fund, ref))
            res.append(fund*(1+s["premium"]))
        fair_plo, fair_phi = res
    factor6 = max(0.0, min(100.0, 100*((fair_plo+fair_phi)/(2*s["price"])-0.5))) if fair_plo is not None else None
    return dict(typ=typ, anchor=anchor, mlo=mlo, mhi=mhi, fund_lo=fund_lo, fund_hi=fund_hi, active=active,
                fair_plo=fair_plo, fair_phi=fair_phi, factor6=factor6, sc=sc, h=h, multiples=multiples, current=current)

fields = ["fair_mlo","fair_mhi","fund_lo","fund_hi","fair_plo","fair_phi","factor6","history_applied","premium"]
mis = {f: [] for f in fields}
maxdiff = {f: 0.0 for f in fields}
computed = {}
for s in S:
    r = recompute(s); computed[s["code"]] = r
    if r is None:
        mis["fair_mlo"].append((s["code"], s["name"], s["sector"], "recompute None")); continue
    pairs = [("fair_mlo", r["mlo"]), ("fair_mhi", r["mhi"]), ("fund_lo", r["fund_lo"]), ("fund_hi", r["fund_hi"]),
             ("fair_plo", r["fair_plo"]), ("fair_phi", r["fair_phi"]), ("factor6", r["factor6"]),
             ("history_applied", r["active"]), ("premium", s["premium"])]
    for f, v in pairs:
        sv = s.get(f)
        if isinstance(v, bool):
            if bool(sv) != v: mis[f].append((s["code"], s["name"], sv, v))
        else:
            if not close(sv, v):
                mis[f].append((s["code"], s["name"], sv, v))
            if sv is not None and v is not None:
                maxdiff[f] = max(maxdiff[f], abs(sv-v))
print("\n== 全量估值复算 vs 快照（71家）==")
for f in fields:
    print(f"  {f}: 不一致 {len(mis[f])} / max|diff|={maxdiff[f]:.3g}")
    for x in mis[f][:10]: print("     ", x)

# 字段语义检查：fair_mlo/fair_mhi 是倍数，fair_plo/fair_phi 是价格
print("\n== fair_mlo 语义检查 ==")
for code in ["600036.SH","600519.SH","000538.SZ","600276.SH","600938.SH","601088.SH"]:
    s = next(x for x in S if x["code"]==code); r = computed[code]
    print(f"  {s['name']}: fair_mlo={s['fair_mlo']:.6f} fair_mhi={s['fair_mhi']:.6f} anchor={r['anchor']:.4f} fair_mlo*anchor={s['fair_mlo']*r['anchor']:.4f} vs fund_lo={s['fund_lo']:.4f}; fair_plo={s['fair_plo']:.4f}")

# 抽查 8+ 家：4 组合 / 16 组合
print("\n== 抽查公司估值明细（复算 vs 快照）==")
sample = ["600036.SH","601398.SH","601318.SH","601601.SH","601336.SH","600519.SH","000333.SZ","000538.SZ","600276.SH","688235.SH","600938.SH","601088.SH","600900.SH","002714.SZ","601919.SH","300750.SZ"]
for code in sample:
    s = next(x for x in S if x["code"]==code); r = computed[code]
    print(f"\n-- {code} {s['name']} [{s['sector']} / {r['typ']}] roe5={s['roe5']} anchor={r['anchor']:.6f} price={s['price']} hist_applied={s['history_applied']} (re={r['active']})")
    print(f"   行业参数 r={SEC[s['sector']][1]}–{SEC[s['sector']][2]} g={SEC[s['sector']][3]}–{SEC[s['sector']][4]}; 行业历史 h={r['h']}")
    if r["typ"] in ("PB","PE","FCF"):
        for x in r["sc"]: print(f"   r={x[0]} g={x[1]} -> {x[2]:.6f}")
    else:
        lo = min(r["sc"], key=lambda x: x[-1]); hi = max(r["sc"], key=lambda x: x[-1])
        print(f"   PS 16组合: min r={lo[0]} g={lo[1]} m={lo[2]} h={lo[3]} -> {lo[4]:.6f}; max r={hi[0]} g={hi[1]} m={hi[2]} h={hi[3]} -> {hi[4]:.6f}")
    print(f"   复算: mlo={r['mlo']:.8f} mhi={r['mhi']:.8f} fund_lo={r['fund_lo']:.6f} fund_hi={r['fund_hi']:.6f} fair_plo={r['fair_plo']:.6f} fair_phi={r['fair_phi']:.6f} f6={r['factor6']:.6f}")
    print(f"   快照: mlo={s['fair_mlo']:.8f} mhi={s['fair_mhi']:.8f} fund_lo={s['fund_lo']:.6f} fund_hi={s['fund_hi']:.6f} fair_plo={s['fair_plo']:.6f} fair_phi={s['fair_phi']:.6f} f6={s['factor6']:.6f}")

# 因子6 与 fair_gap 的关系（逐家验证）
fg_mis = 0; fg_ma = 0
for s in S:
    r = computed[s["code"]]
    if r and r["fair_plo"] is not None:
        gap = (s["fair_plo"]+s["fair_phi"])/(2*s["price"]) - 1
        f6 = max(0.0, min(100.0, 100*(gap+0.5)))
        if not close(f6, s["factor6"]): fg_mis += 1
        fg_ma = max(fg_ma, abs(f6 - s["factor6"]))
print(f"\nfactor6 与 100*(fair_gap+0.5) 不一致: {fg_mis}, max diff={fg_ma:.3g}")

# 历史校准四条件逐项统计
print("\n== history_applied 四条件 ==")
for s in S:
    r = computed[s["code"]]
    if r["typ"] not in ("PB","PE"): continue
    pb = r["typ"]=="PB"
    c = [r["typ"] in ("PB","PE"), s["first"] <= "2021-12-14", r["h"][6 if pb else 5] >= 2, pos(r["current"]), all(pos(x) for x in r["multiples"])]
    if all(c) != s["history_applied"]:
        print("  条件不一致", s["code"], s["name"], c, s["history_applied"])
print("   （无输出=全部一致）")
# 分类型统计 history_applied
from collections import Counter
c = Counter((r["typ"], s["history_applied"]) for s in S for r in [computed[s["code"]]] if r)
print("  typ,history_applied:", dict(c))
# PS/FCF 公司不应 history_applied
for s in S:
    r = computed[s["code"]]
    if r["typ"] in ("PS","FCF") and s["history_applied"]: print("  PS/FCF 误用历史", s["code"], s["name"])
