# -*- coding: utf-8 -*-
import sys, json, math
sys.path.insert(0, r"D:\Files\06_财报\投资模型评审\scripts\sens")
import numpy as np
from common import *

# ---------- correlations ----------
F = factor_matrix()
n = F.shape[1]
P = np.full((n, n), np.nan); S = np.full((n, n), np.nan); N = np.zeros((n, n), int)
for i in range(n):
    for j in range(n):
        m = ~np.isnan(F[:, i]) & ~np.isnan(F[:, j])
        N[i, j] = m.sum()
        if i == j:
            P[i, j] = 1.0; S[i, j] = 1.0
        elif m.sum() >= 5:
            P[i, j] = pearson(F[m, i], F[m, j]); S[i, j] = spearman(F[m, i], F[m, j])
pairs = []
for i in range(n):
    for j in range(i + 1, n):
        pairs.append((abs(P[i, j]), P[i, j], S[i, j], N[i, j], i, j))
pairs.sort(reverse=True)
print("== Top 25 Pearson |r| pairs (with Spearman) ==")
for a, p, s, nn, i, j in pairs[:25]:
    print(f"  f{i} {NAMES[i]:8s} ~ f{j} {NAMES[j]:8s}: r={p:+.3f} rho={s:+.3f} n={nn}")
print("\n== Pairs |r|>0.5 ==")
for a, p, s, nn, i, j in sorted(pairs, key=lambda x: -x[0]):
    if a > 0.5:
        print(f"  f{i} {NAMES[i]} ~ f{j} {NAMES[j]}: r={p:+.3f} rho={s:+.3f} n={nn}")

# ---------- variance decomposition of score ----------
C = np.zeros((71, 13))
for idx, s in enumerate(STOCKS):
    f = F[idx]
    mask = (~np.isnan(f)) & (W0 > 0)
    wp = W0[mask].sum()
    C[idx] = np.where(mask, f * W0 / wp, 0.0)
sc = C.sum(axis=1)
print("\nscore var", np.var(sc, ddof=1), "vs", np.var([s['score'] for s in STOCKS], ddof=1))
var = np.var(sc, ddof=1)
shares = np.array([np.cov(C[:, j], sc, ddof=1)[0, 1] / var for j in range(13)])
print("factor variance shares (all 71):", {NAMES[j]: round(float(shares[j]), 4) for j in range(13)})
for mod, idx in MODULES.items():
    print("  module", mod, round(float(shares[idx].sum()), 4), "nominal", W0[idx].sum())
# selected 36 only
sel_idx = [i for i, s in enumerate(STOCKS) if s["selected"]]
Cs = C[sel_idx]; scs = Cs.sum(axis=1); vars_ = np.var(scs, ddof=1)
shs = np.array([np.cov(Cs[:, j], scs, ddof=1)[0, 1] / vars_ for j in range(13)])
print("selected shares:", {NAMES[j]: round(float(shs[j]), 4) for j in range(13)})
for mod, idx in MODULES.items():
    print("  sel module", mod, round(float(shs[idx].sum()), 4))

# ---------- PCA ----------
def pca(X, label):
    Xs = (X - X.mean(axis=0)) / X.std(axis=0, ddof=1)
    R = np.corrcoef(Xs, rowvar=False)
    ev, evec = np.linalg.eigh(R)
    order = np.argsort(ev)[::-1]
    ev = ev[order]; evec = evec[:, order]
    tot = ev.sum()
    cum = np.cumsum(ev) / tot
    print(f"\n== PCA {label} (n={X.shape[0]}, p={X.shape[1]}) ==")
    print(" eigenvalues:", np.round(ev, 3))
    print(" var share:", np.round(ev / tot, 4))
    print(" cum share:", np.round(cum, 4))
    print(" effective #factors (sum l)^2/sum l^2:", round(float(tot**2 / (ev**2).sum()), 2))
    for k in range(3):
        load = evec[:, k] * math.sqrt(ev[k])
        order2 = np.argsort(np.abs(load))[::-1]
        print(f"  PC{k+1}: " + ", ".join(f"{NAMES[j]} {load[j]:+.2f}" for j in order2[:7]))
    return ev, evec, cum

complete = ~np.isnan(F).any(axis=1)
print("\ncomplete cases:", complete.sum())
pca(F[complete], "13 factors, complete cases")
o = [0,1,2,3,4,5,6,7]
s_ = [8,9,10,11,12]
pca(F[complete][:, o], "objective f0-f7 only, complete")
pca(F[complete][:, s_], "subjective f8-f12 only, complete")
# module aggregates complete
modmat = np.column_stack([np.nanmean(F[:, idx], axis=1) for idx in MODULES.values()])
print("module corr:\n", np.round(np.corrcoef(modmat[complete], rowvar=False), 3))
pca(modmat[complete], "4 module averages, complete")

# regression R2
def r2(y, X):
    X = np.column_stack([np.ones(len(X)), X])
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    pred = X @ beta
    ssr = ((y - pred) ** 2).sum(); sst = ((y - y.mean()) ** 2).sum()
    return 1 - ssr / sst, beta
y = np.array([s["score"] for s in STOCKS])
Fc = F[complete]; yc = y[complete]
print("\n== R2 of score on factor subsets (complete cases n=%d) ==" % complete.sum())
for label, idx in [("quality f0,f1,f2,f3,f7", [0,1,2,3,7]), ("valuation f4,f5,f6", [4,5,6]), ("moat f9-f12", [9,10,11,12]),
                   ("cycle f8", [8]), ("objective f0-f7", [0,1,2,3,4,5,6,7]), ("subjective f8-f12", [8,9,10,11,12]),
                   ("f0 alone", [0]), ("f0+f5+f6", [0,5,6]), ("moat+cycle", [8,9,10,11,12]), ("quality+moat", [0,1,2,3,7,9,10,11,12]),
                   ("all 13", list(range(13))), ("f0+f1+f2+f3+f4+f5+f6+f7", list(range(8)))]:
    rr, _ = r2(yc, Fc[:, idx])
    print(f"  {label}: R2={rr:.4f}")

# ---------- key scenarios preview ----------
print("\n== key scenarios ==")
def show(label, w=None, **kw):
    ww = W0 if w is None else np.asarray(w, float)
    ev = evaluate(ww, **kw)
    mm = metrics(evaluate(W0), ev)
    print(f"{label:22s} sel={mm['n_selected']:2d} symdiff={mm['symdiff']:2d} top10={mm['top10_overlap']:2d} top15={mm['top15_overlap']:2d} rho={mm['spearman_all']:.3f} tau={mm['kendall_all']:.3f} tau36={mm['kendall_base36']:.3f} | -{names(mm['removed'])} +{names(mm['added'])}")

show("equal13", np.ones(13) * 100 / 13)
# module equal 25 each
w_eqmod = W0.copy()
for mod, idx in MODULES.items():
    w_eqmod[idx] = W0[idx] * 25 / W0[idx].sum()
show("equal_module", w_eqmod)
def zero(idx):
    w = W0.copy(); w[idx] = 0; return w
show("drop_moat", zero([9,10,11,12]))
show("drop_cycle", zero([8]))
show("drop_f6", zero([6]))
show("drop_valuation", zero([4,5,6]))
def modtotal(v):
    w = W0.copy()
    w[[4,5,6]] = W0[[4,5,6]] * v / 27
    oth = [i for i in range(13) if i not in (4,5,6)]
    w[oth] = W0[oth] * (100 - v) / 73
    return w
show("val40", modtotal(40))
show("val10", modtotal(10))
show("f6_25", np.where(np.arange(13)==6, 25, W0))
show("f6_5", np.where(np.arange(13)==6, 5, W0))
show("no_quota_top36", evaluate(W0, quota_rule="top5"), threshold=55)  # placeholder
