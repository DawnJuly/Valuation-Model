# -*- coding: utf-8 -*-
"""Shared loader / scoring / selection / metrics for sensitivity analysis (task-4)."""
import json, math, statistics, itertools
from pathlib import Path
import numpy as np

ROOT = Path(r"D:\Files\06_财报\a_share_finance\投资模型")
DATA = json.loads((ROOT / "数据/model.json").read_text(encoding="utf-8"))
STOCKS = DATA["stocks"]
FACTORS = DATA["factors"]
NAMES = [f[0] for f in FACTORS]
W0 = np.array([f[1] for f in FACTORS], dtype=float)
SEL0 = DATA["selection"]
MODULES = {"质量与增长": [0, 1, 2, 3, 7], "估值与分红": [4, 5, 6], "护城河": [9, 10, 11, 12], "周期": [8]}
MODULE_ORDER = ["质量与增长", "估值与分红", "护城河", "周期"]
MODULE_OF = {i: m for m, idx in MODULES.items() for i in idx}
BY_CODE = {s["code"]: s for s in STOCKS}
BASE_TOP = sorted([s for s in STOCKS if s["selected"]], key=lambda s: (-s["score"], s["code"]))
BASE_SELECTED = [s["code"] for s in BASE_TOP]
BASE_SCORE_RANK = {s["code"]: i + 1 for i, s in enumerate(sorted(STOCKS, key=lambda s: (-s["score"], s["code"])))}
BASE_SECTOR_RANK = {s["code"]: s["rank"] for s in STOCKS}
BASE_SCORE = {s["code"]: s["score"] for s in STOCKS}


def clip(x):
    return max(0.0, min(100.0, x))


def factor_matrix(stocks=None):
    stocks = STOCKS if stocks is None else stocks
    return np.array([[np.nan if s.get(f"factor{i}") is None else float(s[f"factor{i}"]) for i in range(13)] for s in stocks], dtype=float)


def quota(n, sel, rule="base"):
    if rule == "top3":
        return min(n, 3)
    if rule == "top5":
        return min(n, 5)
    if rule == "nocap":
        req = sel["small_limit"] if n <= sel["small_threshold"] else math.ceil(n * sel["ratio"])
        return min(n, req)
    req = sel["small_limit"] if n <= sel["small_threshold"] else math.ceil(n * sel["ratio"])
    return min(n, sel["cap"], req)


def evaluate(w, threshold=None, quota_rule="base", fill=None, stocks=None, sel=None):
    """Score all stocks with weights w; rank within sector; select; return per-code metrics."""
    stocks = STOCKS if stocks is None else stocks
    sel = SEL0 if sel is None else sel
    w = np.asarray(w, dtype=float)
    F = factor_matrix(stocks)
    if fill is not None:
        if fill == "mean":
            cm = np.nanmean(F, axis=0)
            F = np.where(np.isnan(F), cm, F)
        elif fill == "median":
            cm = np.nanmedian(F, axis=0)
            F = np.where(np.isnan(F), cm, F)
        else:
            F = np.where(np.isnan(F), float(fill), F)
    scores, wps = [], []
    for idx in range(len(stocks)):
        f = F[idx]
        mask = (~np.isnan(f)) & (w > 0)
        wp = float(w[mask].sum())
        sc = float((f[mask] * w[mask]).sum() / wp) if wp > 0 else None
        scores.append(sc)
        wps.append(wp)
    res = {}
    bysec = {}
    for idx, s in enumerate(stocks):
        res[s["code"]] = {"score": scores[idx], "weight_present": wps[idx]}
        bysec.setdefault(s["sector"], []).append(s["code"])
    thr = sel["min_score"] if threshold is None else threshold
    for sec, codes in bysec.items():
        codes = sorted(codes, key=lambda c: (-res[c]["score"], c))
        q = quota(len(codes), sel, quota_rule)
        for i, c in enumerate(codes, 1):
            res[c]["sector_rank"] = i
            res[c]["sector_quota"] = q
            res[c]["selected"] = bool(i <= q and res[c]["score"] >= thr)
    chosen = sorted([c for c in res if res[c]["selected"]], key=lambda c: (-res[c]["score"], c))
    for i, c in enumerate(chosen, 1):
        res[c]["global_rank"] = i
    res["_selected_order"] = chosen
    return res


# ----- rank / correlation helpers (no scipy) -----
def rankdata(x):
    x = np.asarray(x, dtype=float)
    order = np.argsort(x, kind="mergesort")
    ranks = np.empty(len(x), dtype=float)
    i = 0
    while i < len(x):
        j = i
        while j + 1 < len(x) and x[order[j + 1]] == x[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def pearson(x, y):
    x = np.asarray(x, dtype=float); y = np.asarray(y, dtype=float)
    if len(x) < 3 or x.std() == 0 or y.std() == 0:
        return float("nan")
    return float(np.corrcoef(x, y)[0, 1])


def spearman(x, y):
    return pearson(rankdata(x), rankdata(y))


def kendall_tau(x, y):
    """Kendall tau-b."""
    x = np.asarray(x, dtype=float); y = np.asarray(y, dtype=float)
    n = len(x)
    C = D = Tx = Ty = 0
    for i in range(n):
        for j in range(i + 1, n):
            dx = x[i] - x[j]; dy = y[i] - y[j]
            if dx == 0 and dy == 0:
                continue
            elif dx == 0:
                Tx += 1
            elif dy == 0:
                Ty += 1
            elif dx * dy > 0:
                C += 1
            else:
                D += 1
    den = math.sqrt((C + D + Tx) * (C + D + Ty))
    return (C - D) / den if den else float("nan")


def metrics(base, new, stocks=None):
    """Compare a scenario evaluation against baseline."""
    stocks = STOCKS if stocks is None else stocks
    codes = [s["code"] for s in stocks]
    bs = np.array([base[c]["score"] for c in codes], dtype=float)
    ns = np.array([new[c]["score"] for c in codes], dtype=float)
    btop = base["_selected_order"][:10]
    ntop = new["_selected_order"][:10]
    btop15 = base["_selected_order"][:15]
    ntop15 = new["_selected_order"][:15]
    bsel = set(base["_selected_order"]); nsel = set(new["_selected_order"])
    common = sorted(bsel & nsel)
    removed = [c for c in base["_selected_order"] if c not in nsel]
    added = [c for c in new["_selected_order"] if c not in bsel]
    base36 = [c for c in BASE_SELECTED if c in set(codes)]
    bs36 = np.array([base[c]["score"] for c in base36], dtype=float)
    ns36 = np.array([new[c]["score"] for c in base36], dtype=float)
    out = {
        "n_selected": len(nsel),
        "common": len(common), "removed_n": len(removed), "added_n": len(added),
        "symdiff": len(removed) + len(added),
        "jaccard": len(common) / len(bsel | nsel) if (bsel | nsel) else float("nan"),
        "top10_overlap": len(set(btop) & set(ntop)),
        "top15_overlap": len(set(btop15) & set(ntop15)),
        "top10_jaccard": len(set(btop) & set(ntop)) / len(set(btop) | set(ntop)),
        "spearman_all": spearman(bs, ns),
        "kendall_all": kendall_tau(bs, ns),
        "kendall_base36": kendall_tau(bs36, ns36),
        "mean_abs_dscore": float(np.mean(np.abs(ns - bs))),
        "max_abs_dscore": float(np.max(np.abs(ns - bs))),
        "removed": removed, "added": added,
        "top10_changed": [c for c in ntop if c not in set(btop)],
        "top10_lost": [c for c in btop if c not in set(ntop)],
    }
    return out


def names(codes):
    return "、".join(BY_CODE[c]["name"] for c in codes)


def contrib_table(w=None, stocks=None):
    """Per-stock per-factor contribution points and shares, using effective weights."""
    stocks = STOCKS if stocks is None else stocks
    w = W0 if w is None else np.asarray(w, dtype=float)
    F = factor_matrix(stocks)
    rows = []
    for idx, s in enumerate(stocks):
        f = F[idx]
        mask = (~np.isnan(f)) & (w > 0)
        wp = float(w[mask].sum())
        pts = np.where(mask, f * w / wp, 0.0)
        total = float(pts.sum())
        rows.append({"code": s["code"], "name": s["name"], "sector": s["sector"], "score": total,
                     "weight_present": wp, "pts": pts, "share": pts / total if total else pts})
    return rows
