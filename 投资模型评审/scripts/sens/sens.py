# -*- coding: utf-8 -*-
"""task-4 sensitivity: factor contribution, valuation distribution, correlation/PCA,
weight & rule perturbations, counterfactuals, stability. Writes out/*.csv, out/summary.json."""
import sys, json, csv, math
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import numpy as np
from common import *

D = DATA; OUT = Path(__file__).parent / "out"; OUT.mkdir(exist_ok=True)
CODES = [s["code"] for s in STOCKS]
NAME = {s["code"]: s["name"] for s in STOCKS}
SEC = {s["code"]: s["sector"] for s in STOCKS}
SCORE0 = {s["code"]: s["score"] for s in STOCKS}
RANK0 = {s["code"]: i + 1 for i, s in enumerate(sorted(STOCKS, key=lambda s: (-s["score"], s["code"])))}

def f6_ttm():
    """TTM adjusted-earnings anchor scenario: replace 5y-median EPS (eps5) with adj/shares
    for PE-type names; fund/ref/history-blend/premium follow refresh_prices.py:115-124;
    sector-level multiples (valuation_history) and per-stock current PE; PB/FCF/PS unchanged;
    negative TTM EPS -> factor6 = 0."""
    hw = D["historical_weight"]
    out = {}
    for s in STOCKS:
        typ = D["sectors"][s["sector"]][0]
        if typ != "PE":
            continue
        E = s["adj"] / s["shares"] if s.get("adj") is not None else None
        if E is None or E <= 0:
            out[s["code"]] = 0.0; continue
        if not s["history_applied"]:
            refs = [None, None]
        else:
            h = D["valuation_history"][s["sector"]]
            cur = s["price"] / E
            refs = [s["price"] * h[1] / cur, s["price"] * h[2] / cur]
        pl = []
        for j, k in enumerate(("lo", "hi")):
            f = s["fair_m" + k] * E
            if refs[j] is not None:
                f = (1 - hw) * f + hw * max(0.6 * f, min(1.4 * f, refs[j]))
            pl.append(f * (1 + s["premium"]))
        out[s["code"]] = clip(100 * ((pl[0] + pl[1]) / (2 * s["price"]) - 0.5))
    return out

def run_case(w, threshold=None, quota_rule="base", fill=None, allmarket_n=None, f6_override=None):
    w = np.asarray(w, dtype=float)
    F = factor_matrix()
    if f6_override:
        for idx, s in enumerate(STOCKS):
            if s["code"] in f6_override:
                F[idx, 6] = f6_override[s["code"]]
    if fill is not None:
        if fill == "mean": cm = np.nanmean(F, axis=0)
        elif fill == "median": cm = np.nanmedian(F, axis=0)
        else: cm = np.full(13, float(fill))
        F = np.where(np.isnan(F), cm, F)
    res = {}
    for idx in range(len(STOCKS)):
        f = F[idx]; mask = (~np.isnan(f)) & (w > 0)
        wp = float(w[mask].sum())
        sc = float((f[mask] * w[mask]).sum() / wp) if wp > 0 else None
        res[STOCKS[idx]["code"]] = {"score": sc, "weight_present": wp}
    bysec = {}
    for s in STOCKS: bysec.setdefault(s["sector"], []).append(s["code"])
    thr = SEL0["min_score"] if threshold is None else threshold
    for sec, cs in bysec.items():
        cs = sorted(cs, key=lambda c: (-res[c]["score"], c))
        q = quota(len(cs), SEL0, quota_rule)
        for i, c in enumerate(cs, 1):
            res[c]["sector_rank"] = i; res[c]["sector_quota"] = q
    if allmarket_n is not None:
        order = sorted([c for c in res if res[c]["score"] >= thr], key=lambda c: (-res[c]["score"], c))
        chosen = order[:allmarket_n]; ch = set(chosen)
        for c in res: res[c]["selected"] = c in ch
    else:
        for c in res: res[c]["selected"] = bool(res[c]["sector_rank"] <= res[c]["sector_quota"] and res[c]["score"] >= thr)
        chosen = sorted([c for c in res if res[c]["selected"]], key=lambda c: (-res[c]["score"], c))
    for i, c in enumerate(chosen, 1): res[c]["global_rank"] = i
    res["_selected_order"] = chosen
    return res

base = run_case(W0)
assert base["_selected_order"] == BASE_SELECTED, "baseline reproduction failed"
assert max(abs(base[c]["score"] - SCORE0[c]) for c in CODES) < 1e-9
print("baseline OK: selected", len(BASE_SELECTED))

# ============ 0. selection structure ============
print("\n==== 0. SELECTED / EXCLUDED BY SECTOR ====")
bysec = {}
for s in STOCKS: bysec.setdefault(s["sector"], []).append(s)
sel_rows = []
for sec in sorted(bysec, key=lambda x: -len(bysec[x])):
    ss = sorted(bysec[sec], key=lambda s: (-s["score"], s["code"]))
    q = quota(len(ss), SEL0)
    inl = [s for s in ss if s["selected"]]; outl = [s for s in ss if not s["selected"]]
    print(f"[{sec}] n={len(ss)} quota={q} selected={len(inl)}")
    print("   IN :", " ".join(f"{s['name']}{s['score']:.2f}" for s in inl))
    if outl: print("   OUT:", " ".join(f"{s['name']}{s['score']:.2f}{'*' if s['score']>=55 else ''}" for s in outl))

# ============ 1. contribution decomposition ============
print("\n==== 1. CONTRIBUTION DECOMPOSITION ====")
CT = contrib_table(W0)
CTD = {r["code"]: r for r in CT}
mod_of = np.array([{"质量与增长": 0, "估值与分红": 1, "护城河": 2, "周期": 3}[MODULE_OF[i]] for i in range(13)])
mod_names = ["质量与增长", "估值与分红", "护城河", "周期"]
# per-stock module points and shares
for r in CT:
    pts = r["pts"]; sh = r["share"]
    r["mod_pts"] = [float(pts[mod_of == k].sum()) for k in range(4)]
    r["mod_share"] = [float(sh[mod_of == k].sum()) for k in range(4)]
# save per-stock contribution table
with open(OUT / "contrib.csv", "w", newline="", encoding="utf-8-sig") as fh:
    wr = csv.writer(fh)
    wr.writerow(["code", "name", "sector", "rank", "selected", "score", "weight_present"] + [f"f{i}_pts" for i in range(13)] + [f"f{i}_share" for i in range(13)] + [f"mod_{m}_pts" for m in mod_names] + [f"mod_{m}_share" for m in mod_names])
    for r in CT:
        s = BY_CODE[r["code"]]
        wr.writerow([r["code"], r["name"], r["sector"], s["rank"], s["selected"], r["score"], r["weight_present"]] + [round(float(x), 4) for x in r["pts"]] + [round(float(x), 5) for x in r["share"]] + [round(float(x), 4) for x in r["mod_pts"]] + [round(float(x), 5) for x in r["mod_share"]])

def mean(xs): return float(np.mean(xs))
def group_mean_share(codes):
    ms = [CTD[c]["mod_share"] for c in codes]
    return [round(mean([m[k] for m in ms]), 4) for k in range(4)]
top10 = BASE_SELECTED[:10]; sel11_36 = BASE_SELECTED[10:]; nonsel = [c for c in BASE_SCORE_RANK if c not in set(BASE_SELECTED)]
print("mean module contribution share (points):")
for lab, codes in [("all71", CODES), ("selected36", BASE_SELECTED), ("top10", top10), ("sel11-36", sel11_36), ("nonselected35", nonsel)]:
    print(f"  {lab:12s}", group_mean_share(codes))
print("\nTop15 contribution detail (score, f0,f5,f6,f4 pts | module shares %) :")
for c in BASE_SELECTED[:15]:
    r = CTD[c]; s = BY_CODE[c]
    print(f"  {s['global_rank']:2d} {s['name']:6s} score={r['score']:6.2f} wp={r['weight_present']:3.0f} | f0={r['pts'][0]:5.1f} f5={r['pts'][5]:5.1f} f6={r['pts'][6]:5.1f} f4={r['pts'][4]:5.1f} f3={r['pts'][3]:5.1f} | Q={r['mod_share'][0]*100:4.1f}% V={r['mod_share'][1]*100:4.1f}% M={r['mod_share'][2]*100:4.1f}% C={r['mod_share'][3]*100:4.1f}%")
# per-stock top3 contributors for all selected + nonselected above 55
def top3(r):
    idx = np.argsort(-r["pts"])[:3]
    return [(NAMES[i].split(" ")[0], round(float(r["pts"][i]), 1), round(float(r["share"][i]) * 100, 1)) for i in idx]
# variance decomposition
def var_share(F, w, rows=None):
    F = F if rows is None else F[rows]
    w = np.asarray(w, float)
    pts = []
    for idx in range(len(F)):
        f = F[idx]; m = (~np.isnan(f)) & (w > 0); wp = w[m].sum()
        pts.append(np.where(m, f * w / wp, 0.0))
    pts = np.array(pts); s = pts.sum(1); ss = s - s.mean(); c = pts - pts.mean(0)
    sh = (c * ss[:, None]).sum(0) / (ss ** 2).sum()
    return sh
F0 = factor_matrix()
sel_idx = [CODES.index(c) for c in BASE_SELECTED]
top10_idx = [CODES.index(c) for c in top10]
non_idx = [CODES.index(c) for c in nonsel]
VS = {"all71": var_share(F0, W0), "selected36": var_share(F0, W0, sel_idx), "top10": var_share(F0, W0, top10_idx), "sel11_36": var_share(F0, W0, [CODES.index(c) for c in sel11_36]), "nonselected35": var_share(F0, W0, non_idx)}
print("\nvariance share of score (cov(c_i,score)/var(score)):")
for lab, sh in VS.items():
    print(f"  {lab:12s} f6={sh[6]*100:5.1f} f0={sh[0]*100:5.1f} f5={sh[5]*100:5.1f} f4={sh[4]*100:5.1f} f3={sh[3]*100:5.1f} | module Q={sh[[0,1,2,3,7]].sum()*100:5.1f} V={sh[[4,5,6]].sum()*100:5.1f} M={sh[[9,10,11,12]].sum()*100:5.1f} C={sh[8]*100:5.1f}")
# selected vs non-selected mean factor score / contribution
print("\nselected36 vs nonselected35: mean factor score | mean contribution points")
for i in range(13):
    ms = mean([CTD[c]["pts"][i] for c in BASE_SELECTED]); mn = mean([CTD[c]["pts"][i] for c in nonsel])
    fs = mean([BY_CODE[c][f"factor{i}"] for c in BASE_SELECTED if BY_CODE[c].get(f"factor{i}") is not None])
    fn = mean([BY_CODE[c][f"factor{i}"] for c in nonsel if BY_CODE[c].get(f"factor{i}") is not None])
    print(f"  f{i:2d} {NAMES[i]:10s} score {fs:5.1f} vs {fn:5.1f} | pts {ms:5.2f} vs {mn:5.2f} | diff {ms-mn:+5.2f}")
# factor-level nominal vs effective
print("\nfactor nominal weight vs effective size (all71 / selected36):")
FAC = []
for i in range(13):
    fa = mean([BY_CODE[c][f"factor{i}"] for c in CODES if BY_CODE[c].get(f"factor{i}") is not None])
    p_all = mean([CTD[c]["pts"][i] for c in CODES]); p_sel = mean([CTD[c]["pts"][i] for c in BASE_SELECTED])
    sh_all = mean([CTD[c]["share"][i] for c in CODES]); sh_sel = mean([CTD[c]["share"][i] for c in BASE_SELECTED])
    FAC.append(dict(i=i, name=NAMES[i], w=float(W0[i]), fmean=fa, pts_all=p_all, pts_sel=p_sel, share_all=sh_all, share_sel=sh_sel, var_all=float(VS["all71"][i]), var_sel=float(VS["selected36"][i])))
    print(f"  f{i:2d} {NAMES[i]:12s} w={W0[i]:4.0f} | fmean={fa:5.1f} | pts all={p_all:5.2f} sel={p_sel:5.2f} | share all={sh_all*100:4.1f}% sel={sh_sel*100:4.1f}% | var all={VS['all71'][i]*100:5.1f}% sel={VS['selected36'][i]*100:5.1f}%")

# ============ 2. valuation factors ============
print("\n==== 2. VALUATION FACTORS ====")
def st(x):
    x = np.asarray([v for v in x if v is not None], float)
    return dict(n=len(x), mean=round(float(x.mean()), 2), std=round(float(x.std(ddof=1)), 2), mn=round(float(x.min()), 2), p10=round(float(np.percentile(x, 10)), 2), p25=round(float(np.percentile(x, 25)), 2), med=round(float(np.median(x)), 2), p75=round(float(np.percentile(x, 75)), 2), p90=round(float(np.percentile(x, 90)), 2), mx=round(float(x.max()), 2))
f6 = [s["factor6"] for s in STOCKS]; f5 = [s["factor5"] for s in STOCKS]; f4 = [s["factor4"] for s in STOCKS]
fair_mid = [(s["fair_plo"] + s["fair_phi"]) / 2 if s.get("fair_plo") is not None else None for s in STOCKS]
ratio = [fair_mid[i] / STOCKS[i]["price"] if fair_mid[i] is not None else None for i in range(len(STOCKS))]
price = [s["price"] for s in STOCKS]
VAL = {"factor6": st(f6), "factor5": st(f5), "factor4": st(f4), "fair_mid": st(fair_mid), "fair_mid_over_price": st(ratio), "price": st(price)}
for k, v in VAL.items(): print(f"  {k:18s}", v)
def cnt(x, cond): return sum(1 for v in x if v is not None and cond(v))
print("  f6 counts: ==0(<=0.5)", cnt(f6, lambda v: v <= 0.5), "| <=5", cnt(f6, lambda v: v <= 5), "| <=10", cnt(f6, lambda v: v <= 10), "| <=20", cnt(f6, lambda v: v <= 20), "| <=50", cnt(f6, lambda v: v <= 50), "| >=90", cnt(f6, lambda v: v >= 90), "| >=95", cnt(f6, lambda v: v >= 95), "| >=99.5", cnt(f6, lambda v: v >= 99.5), "| ==100", cnt(f6, lambda v: v >= 100))
print("  f5 counts: <=5", cnt(f5, lambda v: v <= 5), "| <=10", cnt(f5, lambda v: v <= 10), "| <=20", cnt(f5, lambda v: v <= 20), "| >=90", cnt(f5, lambda v: v >= 90), "| >=95", cnt(f5, lambda v: v >= 95), "| >=99.5", cnt(f5, lambda v: v >= 99.5), "| ==100", cnt(f5, lambda v: v >= 100))
print("  selected36 f6: <=5", cnt([BY_CODE[c]['factor6'] for c in BASE_SELECTED], lambda v: v <= 5), "| <=20", cnt([BY_CODE[c]['factor6'] for c in BASE_SELECTED], lambda v: v <= 20), "| >=90", cnt([BY_CODE[c]['factor6'] for c in BASE_SELECTED], lambda v: v >= 90), "| ==100", cnt([BY_CODE[c]['factor6'] for c in BASE_SELECTED], lambda v: v >= 100))
print("  selected36 f5: <=20", cnt([BY_CODE[c]['factor5'] for c in BASE_SELECTED], lambda v: v <= 20), "| >=90", cnt([BY_CODE[c]['factor5'] for c in BASE_SELECTED], lambda v: v >= 90), "| >=95", cnt([BY_CODE[c]['factor5'] for c in BASE_SELECTED], lambda v: v >= 95))
print("\n  selected with f6<=20 (high-rank, little/no model valuation margin):")
for c in sorted(BASE_SELECTED, key=lambda c: BY_CODE[c]["factor6"]):
    s = BY_CODE[c]
    if s["factor6"] > 20: continue
    r = CTD[c]; nv = 1 - r["mod_share"][1]
    t3 = " ".join(f"{NAMES[i].rsplit(' ',1)[0]}{r['pts'][i]:.1f}" for i in np.argsort(-r["pts"])[:4])
    f5s = f"{s['factor5']:5.1f}" if s.get('factor5') is not None else "  n/a"
    print(f"   rank {s['global_rank']:2d} {s['name']:6s} score={r['score']:5.2f} f6={s['factor6']:5.1f} f5={f5s} f0={s['factor0']:5.1f} f3={s['factor3']:5.1f} f7={s['factor7']:5.1f} f4={s['factor4']:5.1f} | nonval={nv*100:4.1f}% | top: {t3}")
print("\n  top15 f6/f5:")
for c in BASE_SELECTED[:15]:
    s = BY_CODE[c]; f5s = f"{s['factor5']:5.1f}" if s.get('factor5') is not None else "  n/a"; print(f"   {s['global_rank']:2d} {s['name']:6s} score={SCORE0[c]:5.2f} f6={s['factor6']:5.1f} f5={f5s} f4={s['factor4']:5.1f}")

# ============ 3. correlation / PCA / R2 ============
print("\n==== 3. CORRELATION / PCA / R2 ====")
C = np.full((13, 13), np.nan); CS = np.full((13, 13), np.nan); CN = np.zeros((13, 13), int)
for i in range(13):
    for j in range(13):
        xi = F0[:, i]; xj = F0[:, j]; m = ~np.isnan(xi) & ~np.isnan(xj)
        CN[i, j] = int(m.sum()); C[i, j] = pearson(xi[m], xj[m]); CS[i, j] = spearman(xi[m], xj[m])
np.savetxt(OUT / "corr_pearson.csv", C, fmt="%.4f", delimiter=","); np.savetxt(OUT / "corr_spearman.csv", CS, fmt="%.4f", delimiter=",")
open(OUT / "corr_labels.txt", "w", encoding="utf-8").write("\n".join(f"f{i} {NAMES[i]}" for i in range(13)))
pairs = []
for i in range(13):
    for j in range(i + 1, 13):
        pairs.append((C[i, j], CS[i, j], i, j, int(CN[i, j])))
pairs.sort(key=lambda x: -abs(x[0]))
print("  pairs |Pearson r|>0.35:")
for r, sr, i, j, n in pairs:
    if abs(r) > 0.35:
        print(f"   f{i:2d}~f{j:2d} r={r:+.3f} rho={sr:+.3f} n={n}  ({NAMES[i].rsplit(' ',1)[0]} ~ {NAMES[j].rsplit(' ',1)[0]})")
# module scores & correlations
MIDX = [MODULES[m] for m in mod_names]
MS = np.array([[np.nanmean(F0[i, idx]) for idx in MIDX] for i in range(len(CODES))])
MC = np.zeros((4, 4)); MCS = np.zeros((4, 4))
for i in range(4):
    for j in range(4):
        MC[i, j] = pearson(MS[:, i], MS[:, j]); MCS[i, j] = spearman(MS[:, i], MS[:, j])
print("  module mean-score correlation (Pearson):\n   ", " ".join(f"{m:>6s}" for m in mod_names))
for i in range(4): print("   ", f"{mod_names[i]:>6s}", " ".join(f"{MC[i,j]:+.3f}" for j in range(4)))
print("  module Spearman:\n   ", " ".join(f"{m:>6s}" for m in mod_names))
for i in range(4): print("   ", f"{mod_names[i]:>6s}", " ".join(f"{MCS[i,j]:+.3f}" for j in range(4)))

def pca(X, labels, title):
    X = np.asarray(X, float); Xs = (X - X.mean(0)) / X.std(0, ddof=1); Cm = np.corrcoef(Xs, rowvar=False)
    ev, evec = np.linalg.eigh(Cm); o = np.argsort(ev)[::-1]; ev = ev[o]; evec = evec[:, o]
    vr = ev / ev.sum(); cum = np.cumsum(vr); eff = (ev.sum() ** 2) / (ev ** 2).sum()
    print(f"  PCA {title}: n={len(X)}, effective={eff:.2f}; variance={[round(float(v)*100,1) for v in vr[:6]]}; cum={[round(float(v)*100,1) for v in cum[:8]]}")
    for k in range(min(3, len(labels))):
        ld = evec[:, k]; oo = np.argsort(-np.abs(ld))
        print(f"    PC{k+1} ({vr[k]*100:.1f}%): " + ", ".join(f"{labels[i]}{ld[i]:+.2f}" for i in oo[:7]))
    return dict(eff=float(eff), var=[float(v) for v in vr], cum=[float(v) for v in cum], loadings=evec.tolist())
comp = ~np.isnan(F0).any(1)
PC = pca(F0[comp], [f"f{i}" for i in range(13)], "13 factors (complete n=62)")
PCA_OBJ = pca(F0[comp][:, [0, 1, 2, 3, 4, 5, 6, 7]], [f"f{i}" for i in range(8)], "objective f0-f7")
PCA_SUB = pca(F0[comp][:, [8, 9, 10, 11, 12]], [f"f{i}" for i in range(8, 13)], "subjective f8-f12")
PCA_MOD = pca(MS, mod_names, "4 module means")

def r2(cols, idx):
    F = F0[idx]; y = (F * W0).sum(1) / W0.sum()
    X = F[:, cols]; X1 = np.column_stack([np.ones(len(X)), X]); beta, *_ = np.linalg.lstsq(X1, y, rcond=None)
    pred = X1 @ beta; return float(1 - ((y - pred) ** 2).sum() / ((y - y.mean()) ** 2).sum()), len(idx)
allc = list(np.where(comp)[0]); selc = [CODES.index(c) for c in BASE_SELECTED if comp[CODES.index(c)]]
MODELS = [("f0", [0]), ("f6", [6]), ("f5", [5]), ("f0+f5+f6", [0, 5, 6]), ("f0+f5", [0, 5]), ("f0+f6", [0, 6]), ("f5+f6", [5, 6]), ("quality(f0,f1,f2,f3,f7)", [0, 1, 2, 3, 7]), ("valuation(f4,f5,f6)", [4, 5, 6]), ("moat(f9-f12)", [9, 10, 11, 12]), ("cycle(f8)", [8]), ("objective f0-f7", list(range(8))), ("subjective f8-f12", list(range(8, 13))), ("quality+moat", [0, 1, 2, 3, 7, 9, 10, 11, 12]), ("all13", list(range(13)))]
print("  R2 of score on factor subsets (complete cases):")
R2T = {}
for nm, cols in MODELS:
    a, na = r2(cols, allc); s, ns = r2(cols, selc); R2T[nm] = (a, na, s, ns)
    print(f"   {nm:28s} all: R2={a:.3f} (n={na})   selected: R2={s:.3f} (n={ns})")
print(f"   incremental: subjective beyond objective = {1-R2T['objective f0-f7'][0]:.3f}; objective beyond subjective = {1-R2T['subjective f8-f12'][0]:.3f}; quality+moat beyond? ")

# ============ 4. scenarios ============
print("\n==== 4. SCENARIOS ====")
def module_w(tot):
    w = np.zeros(13)
    order = ["质量与增长", "估值与分红", "护城河", "周期"]
    for k, m in enumerate(order):
        idx = MODULES[m]; w[idx] = np.array([W0[i] for i in idx]) * tot[k] / sum(W0[i] for i in idx)
    return w
def swap_w(a, b):
    order = ["质量与增长", "估值与分红", "护城河", "周期"]; tot = {m: sum(W0[MODULES[m]]) for m in order}
    tot[a], tot[b] = tot[b], tot[a]; return module_w([tot[m] for m in order])
def val_w(V):
    w = W0.copy()
    for i in [4, 5, 6]: w[i] = W0[i] * V / 27.0
    for i in [0, 1, 2, 3, 7, 8, 9, 10, 11, 12]: w[i] = W0[i] * (100 - V) / 73.0
    return w
TTM = f6_ttm()
SC = []
def add(name, group, w=W0, **kw): SC.append(dict(name=name, group=group, w=w, kw=kw))
for i in range(13):
    for pct, grp in ((0.2, "扰动±20%"), (0.5, "扰动±50%")):
        w = W0.copy(); w[i] *= 1 + pct; add(f"{NAMES[i].rsplit(' ',1)[0]}+{int(pct*100)}%", grp, w=w)
        w = W0.copy(); w[i] *= 1 - pct; add(f"{NAMES[i].rsplit(' ',1)[0]}-{int(pct*100)}%", grp, w=w)
add("质量↔估值 整组互换", "整组互换", w=swap_w("质量与增长", "估值与分红"))
add("质量↔护城河 整组互换", "整组互换", w=swap_w("质量与增长", "护城河"))
add("估值↔护城河 整组互换", "整组互换", w=swap_w("估值与分红", "护城河"))
add("估值↔周期 整组互换", "整组互换", w=swap_w("估值与分红", "周期"))
add("护城河↔周期 整组互换", "整组互换", w=swap_w("护城河", "周期"))
add("13因子等权", "等权", w=np.ones(13) * 100 / 13)
add("四模块等权(各25%)", "等权", w=module_w([25, 25, 25, 25]))
for nm, idx in [("去掉护城河(f9-f12)", [9, 10, 11, 12]), ("去掉周期(f8)", [8]), ("去掉估值余量(f6)", [6]), ("去掉估值模块(f4,f5,f6)", [4, 5, 6]), ("去掉长期资本回报(f0)", [0])]:
    w = W0.copy(); w[idx] = 0; add(nm, "删因子", w=w)
add("估值模块40%", "估值权重", w=val_w(40)); add("估值模块10%", "估值权重", w=val_w(10))
for v in (25, 5):
    w = W0.copy(); w[6] = v; add(f"f6权重{v}%", "单因子权重", w=w)
add("f6全部中性化=50", "估值中性化", w=W0, f6_override={c: 50.0 for c in CODES})
add("TTM扣非替代5年中位(PE)", "TTM锚", w=W0, f6_override=TTM)
for th in (50, 53, 57, 60, 0):
    add(f"门槛{th}" if th else "无门槛(0)", "门槛", threshold=th)
add("统一前3", "名额规则", quota_rule="top3"); add("统一前5", "名额规则", quota_rule="top5"); add("取消cap(保留50%)", "名额规则", quota_rule="nocap")
add("取消行业名额(全市场前36)", "反事实", allmarket_n=36)
for fl in ("mean", "median", 50, 0, 100):
    add(f"缺失因子填{fl}", "缺失填充", fill=fl)

SC_RES = {}; met_rows = []
for sc in SC:
    res = run_case(sc["w"], **sc["kw"]); m = metrics(base, res); SC_RES[sc["name"]] = res
    row = dict(group=sc["group"], name=sc["name"], n_selected=m["n_selected"], removed_n=m["removed_n"], added_n=m["added_n"], symdiff=m["symdiff"], top10_overlap=m["top10_overlap"], top15_overlap=m["top15_overlap"], spearman_all=round(m["spearman_all"], 3), kendall_all=round(m["kendall_all"], 3), kendall_base36=round(m["kendall_base36"], 3), mean_abs_dscore=round(m["mean_abs_dscore"], 2), max_abs_dscore=round(m["max_abs_dscore"], 2), removed="、".join(NAME[c] for c in m["removed"]), added="、".join(NAME[c] for c in m["added"]), top10_lost="、".join(NAME[c] for c in m["top10_lost"]), top10_new="、".join(NAME[c] for c in m["top10_changed"]))
    met_rows.append(row)
with open(OUT / "scenarios.csv", "w", newline="", encoding="utf-8-sig") as fh:
    wr = csv.DictWriter(fh, fieldnames=list(met_rows[0].keys())); wr.writeheader(); wr.writerows(met_rows)
print(f"  wrote {len(met_rows)} scenarios to out/scenarios.csv")
CORE_GROUPS = {"扰动±20%", "扰动±50%", "整组互换", "等权", "删因子", "估值权重", "单因子权重", "估值中性化", "TTM锚"}
RULE_GROUPS = {"门槛", "名额规则", "反事实"}
for r in met_rows:
    if r["group"] in CORE_GROUPS or r["name"] in ("门槛53", "门槛57", "门槛50", "门槛60", "无门槛(0)", "统一前3", "统一前5", "取消cap(保留50%)", "取消行业名额(全市场前36)"):
        print(f"  {r['group']:6s} {r['name']:26s} sel={r['n_selected']:2d} sym={r['symdiff']:2d} top10={r['top10_overlap']:2d} top15={r['top15_overlap']:2d} rho={r['spearman_all']:.3f} tau={r['kendall_all']:.3f} tau36={r['kendall_base36']:.3f}")
print("\n  key scenario details:")
for nm in ["13因子等权", "四模块等权(各25%)", "质量↔估值 整组互换", "质量↔护城河 整组互换", "估值↔护城河 整组互换", "估值↔周期 整组互换", "护城河↔周期 整组互换", "去掉护城河(f9-f12)", "去掉周期(f8)", "去掉估值余量(f6)", "去掉估值模块(f4,f5,f6)", "去掉长期资本回报(f0)", "估值模块40%", "估值模块10%", "f6权重25%", "f6权重5%", "f6全部中性化=50", "TTM扣非替代5年中位(PE)", "门槛50", "门槛53", "门槛57", "门槛60", "无门槛(0)", "统一前3", "统一前5", "取消cap(保留50%)", "取消行业名额(全市场前36)", "缺失因子填mean", "缺失因子填0", "缺失因子填100"]:
    r = next(x for x in met_rows if x["name"] == nm)
    print(f"  -- {nm}: sel={r['n_selected']} | -[{r['removed']}] +[{r['added']}] | top10 lost=[{r['top10_lost']}] new=[{r['top10_new']}]")

