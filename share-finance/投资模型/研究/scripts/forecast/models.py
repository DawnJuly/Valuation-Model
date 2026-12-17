"""Strict walk-forward 3-year price forecast lab (numpy-only: LAD/ridge/GBDT, drift, track models).

Conventions
-----------
ratio_real = target_hfq / adjusted = realized / spot  (3-year total-return multiple)
A forecast is a predicted multiple r_hat; forecast price in start-yuan = spot * r_hat.
Yuan absolute error  = spot  * |r_hat - ratio_real|
Hfq absolute error   = adjusted * |r_hat - ratio_real|
So weighted LAD on ratio_real with weights spot (or adjusted) directly targets MAE.
All models are trained only on rows whose target month < origin month (matured).
"""
import sys, json, math, time
from pathlib import Path
import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding='utf-8')
OUT = Path(r'D:/AI/DSH-File/_work/scripts/forecast/out')
RNG = np.random.default_rng(20261218)

pan = pd.read_pickle(OUT / 'panel_features.pkl')
pan['target_year'] = pan['target'].str[:4].astype(int)

# OOS origins: quarter-end origins with evaluable targets, exclude tiny 1-row origin
origins = sorted(pan.loc[pan.origin >= '2020-03-31', 'origin'].unique())
eval_origins = [o for o in origins if pan.loc[pan.origin == o].shape[0] >= 50]
print('OOS origins (%d):' % len(eval_origins), eval_origins)

FS1 = ['logm', 'pb', 'val_pb', 'log_pe', 'val_pe', 'pe_pct60', 'pb_pct60', 'pe_flag']
FS2 = FS1 + ['mom12', 'mom24', 'mom36', 'vol24', 'dd36']
FS3 = FS2 + ['mkt_val_pe', 'mkt_mom12', 'mkt_dd36']


def raw_feat(df, cols):
    X = pd.DataFrame(index=df.index)
    for c in cols:
        if c == 'log_pe':
            X[c] = np.log(df['pe'].where(df['pe'] > 0))
        elif c == 'pe_flag':
            X[c] = (df['pe'] > 0).astype(float)
        else:
            X[c] = pd.to_numeric(df[c], errors='coerce')
    return X


def prep_design(tr, te, cols):
    Xtr = raw_feat(tr, cols)
    Xte = raw_feat(te, cols)
    med = Xtr.median()
    Xtr = Xtr.fillna(med).fillna(0.0)
    Xte = Xte.fillna(med).fillna(0.0)
    mu = Xtr.mean()
    sd = Xtr.std(ddof=0).replace(0.0, 1.0)
    Ztr = (Xtr - mu) / sd
    Zte = (Xte - mu) / sd
    # zero-variance columns become 0
    for c in cols:
        if sd[c] == 1.0 and Xtr[c].std(ddof=0) < 1e-9:
            Ztr[c] = 0.0
            Zte[c] = 0.0
    return Ztr.to_numpy(), Zte.to_numpy()


def add_int(Z):
    return np.column_stack([np.ones(len(Z)), Z])


def wnorm(w):
    w = np.asarray(w, dtype=float)
    return w / w.mean()


def ridge_fit(X, y, w, alpha):
    Xa = add_int(X)
    wn = wnorm(w)
    A = Xa.T @ (Xa * wn[:, None])
    pen = np.eye(Xa.shape[1]) * alpha
    pen[0, 0] = 0.0
    b = Xa.T @ (wn * y)
    return np.linalg.solve(A + pen, b)


def lad_fit(X, y, w, alpha=1.0, iters=80, eps=0.02):
    Xa = add_int(X)
    wn = wnorm(w)
    beta = ridge_fit(X, y, wn, alpha)
    for _ in range(iters):
        r = y - Xa @ beta
        u = wn / np.maximum(np.abs(r), eps)
        A = Xa.T @ (Xa * u[:, None])
        pen = np.eye(Xa.shape[1]) * alpha * 0.02
        pen[0, 0] = 0.0
        b = Xa.T @ (u * y)
        nb = np.linalg.solve(A + pen, b)
        if np.max(np.abs(nb - beta)) < 1e-9:
            beta = nb
            break
        beta = nb
    return beta


# ---------- GBDT (weighted, L2 or L1) ----------
def _leaf_value(y, w, loss):
    if len(y) == 0:
        return 0.0
    if loss == 'l2':
        return float(np.sum(w * y) / np.sum(w))
    # weighted median
    idx = np.argsort(y)
    ys, ws = y[idx], w[idx]
    c = np.cumsum(ws)
    return float(ys[np.searchsorted(c, 0.5 * c[-1])])


def _fit_tree(X, y, w, depth, min_leaf, loss, max_features=None):
    n, p = X.shape

    def build(idx, d):
        yy, ww = y[idx], w[idx]
        m = len(idx)
        if d == 0 or m < 2 * min_leaf:
            return ('leaf', _leaf_value(yy, ww, loss))
        base = _leaf_value(yy, ww, loss) if loss == 'l1' else float(np.sum(ww * yy) / np.sum(ww))
        if loss == 'l2':
            base_obj = float(np.sum(ww * (yy - base) ** 2))
        else:
            base_obj = float(np.sum(ww * np.abs(yy - base)))
        best = None
        feats = range(p) if max_features is None else RNG.choice(p, size=min(max_features, p), replace=False)
        for j in feats:
            xj = X[idx, j]
            order = np.argsort(xj)
            xs = xj[order]
            if xs[0] == xs[-1]:
                continue
            # candidate thresholds: midpoints where value changes (subsample quantiles for speed)
            uniq = np.unique(xs)
            if len(uniq) > 24:
                ths = np.quantile(xs, np.linspace(0.05, 0.95, 20))
                ths = np.unique(ths)
            else:
                ths = (uniq[:-1] + uniq[1:]) / 2
            for th in ths:
                mask = xj <= th
                nl = int(mask.sum())
                if nl < min_leaf or m - nl < min_leaf:
                    continue
                yl, wl = yy[mask], ww[mask]
                yr, wr = yy[~mask], ww[~mask]
                if loss == 'l2':
                    ml = float(np.sum(wl * yl) / np.sum(wl)); mr = float(np.sum(wr * yr) / np.sum(wr))
                    obj = float(np.sum(wl * (yl - ml) ** 2) + np.sum(wr * (yr - mr) ** 2))
                else:
                    ml = _leaf_value(yl, wl, 'l1'); mr = _leaf_value(yr, wr, 'l1')
                    obj = float(np.sum(wl * np.abs(yl - ml)) + np.sum(wr * np.abs(yr - mr)))
                if best is None or obj < best[0] - 1e-12:
                    best = (obj, j, th)
        if best is None:
            return ('leaf', base)
        _, j, th = best
        mask = X[idx, j] <= th
        left = build(idx[mask], d - 1)
        right = build(idx[~mask], d - 1)
        return ('split', j, th, left, right)

    return build(np.arange(n), depth)


def _pred_tree(tree, X):
    out = np.empty(len(X))
    for i in range(len(X)):
        t = tree
        while t[0] == 'split':
            t = t[3] if X[i, t[1]] <= t[2] else t[4]
        out[i] = t[1]
    return out


def gbdt_fit_predict(Xtr, ytr, wtr, Xte, loss='l2', n_trees=100, depth=2, lr=0.05, min_leaf=20, seed=0):
    rng = np.random.default_rng(seed)
    wtr = np.asarray(wtr, float)
    if loss == 'l2':
        init = float(np.sum(wtr * ytr) / np.sum(wtr))
    else:
        init = _leaf_value(ytr, wtr, 'l1')
    ptr = np.full(len(ytr), init)
    pte = np.full(len(Xte), init)
    for m in range(n_trees):
        r = ytr - ptr
        t = _fit_tree(Xtr, r, wtr, depth, min_leaf, loss)
        ptr += lr * _pred_tree(t, Xtr)
        pte += lr * _pred_tree(t, Xte)
    return pte


# ---------- model runners ----------
def clip_ratio(r):
    return np.clip(r, 0.15, 6.0)


def run():
    rows = []
    for o in eval_origins:
        te = pan[pan.origin == o].copy()
        om = int(te.origin_m.iloc[0])
        tr = pan[pan.target_m < om].copy()
        ratio = te.ratio_real.to_numpy()
        w_te = te.spot.to_numpy()
        rec = {'origin': o, 'target': te.target.iloc[0], 'n': len(te), 'n_train': len(tr)}
        # --- reference: flat, repo, drift ---
        rec['flat'] = 1.0
        rec['repo'] = te['multiple'].to_numpy()
        k_med = float(np.clip(np.median(tr.ratio_real), 0.5, 2.0))
        k_mean = float(np.clip(np.mean(tr.ratio_real), 0.5, 2.0))
        rec['drift_med'] = k_med
        rec['drift_med_50'] = 1 + 0.5 * (k_med - 1)
        rec['drift_med_25'] = 1 + 0.25 * (k_med - 1)
        rec['drift_mean'] = k_mean
        rec['drift_mean_50'] = 1 + 0.5 * (k_mean - 1)
        # global quantile-based (median ratio by target year? no)
        # per-track drift, shrunk to global
        g = tr.groupby('track')['ratio_real'].agg(['median', 'count'])
        for kappa in (10, 30):
            kt = (g['median'] * g['count'] + k_med * kappa) / (g['count'] + kappa)
            rec['drift_track_s%d' % kappa] = te['track'].map(kt).fillna(k_med).to_numpy()
        # --- feature models ---
        for fsname, cols in [('FS1', FS1), ('FS2', FS2), ('FS3', FS3)]:
            Ztr, Zte = prep_design(tr, te, cols)
            ytr_ratio = tr.ratio_real.to_numpy()
            ytr_log = np.log(ytr_ratio)
            wtr = tr.spot.to_numpy()
            # LAD ratio
            b = lad_fit(Ztr, ytr_ratio, wtr, alpha=1.0)
            pr = clip_ratio(add_int(Zte) @ b)
            rec['lad_ratio_' + fsname] = pr
            rec['lad_ratio_' + fsname + '_50'] = 1 + 0.5 * (pr - 1)
            # LAD log
            b = lad_fit(Ztr, ytr_log, wtr, alpha=1.0)
            pr = clip_ratio(np.exp(add_int(Zte) @ b))
            rec['lad_log_' + fsname] = pr
            rec['lad_log_' + fsname + '_50'] = 1 + 0.5 * (pr - 1)
            # ridge ratio / log
            for alpha in (5.0, 20.0, 60.0):
                b = ridge_fit(Ztr, ytr_ratio, wtr, alpha)
                rec['ridge_ratio_%s_a%g' % (fsname, alpha)] = clip_ratio(add_int(Zte) @ b)
            b = ridge_fit(Ztr, ytr_log, wtr, 20.0)
            rec['ridge_log_%s' % fsname] = clip_ratio(np.exp(add_int(Zte) @ b))
            # GBDT on ratio (L1) and log (L2)
            if fsname in ('FS2', 'FS3'):
                seed = abs(hash(o)) % 10000
                p = gbdt_fit_predict(Ztr, ytr_ratio, wtr, Zte, loss='l1', n_trees=100, depth=2, lr=0.05, min_leaf=25, seed=seed)
                rec['gbdt_l1_ratio_' + fsname] = clip_ratio(p)
                rec['gbdt_l1_ratio_' + fsname + '_50'] = 1 + 0.5 * (clip_ratio(p) - 1)
                p = gbdt_fit_predict(Ztr, ytr_log, wtr, Zte, loss='l2', n_trees=150, depth=2, lr=0.05, min_leaf=25, seed=seed)
                rec['gbdt_l2_log_' + fsname] = clip_ratio(np.exp(p))
                rec['gbdt_l2_log_' + fsname + '_50'] = 1 + 0.5 * (clip_ratio(np.exp(p)) - 1)
        # ensemble of LAD-ratio FS2 and GBDT-L1-ratio FS2 and track drift (log-average)
        if 'lad_ratio_FS2' in rec and 'gbdt_l1_ratio_FS2' in rec:
            e = np.exp((np.log(rec['lad_ratio_FS2']) + np.log(rec['gbdt_l1_ratio_FS2']) + np.log(rec['drift_track_s30'])) / 3)
            rec['ens3'] = clip_ratio(e)
            rec['ens3_50'] = 1 + 0.5 * (clip_ratio(e) - 1)
        for k, v in rec.items():
            if k in ('origin', 'target'):
                continue
            if np.isscalar(v):
                te[k] = np.full(len(te), float(v))
            else:
                te[k] = np.asarray(v, float)
        te['ratio_real'] = ratio
        rows.append(te)
        print('origin', o, 'n_train', len(tr), 'done', flush=True)
    res = pd.concat(rows, ignore_index=True)
    res.to_pickle(OUT / 'wf_predictions.pkl')
    return res


def metrics(res, pred_col, sub=None, wcol='spot'):
    d = res if sub is None else res[sub]
    r = d[pred_col].to_numpy() if pred_col in d.columns else np.full(len(d), float(pred_col))
    rr = d.ratio_real.to_numpy()
    spot = d.spot.to_numpy(); adj = d.adjusted.to_numpy()
    err_y = spot * np.abs(r - rr)
    err_h = adj * np.abs(r - rr)
    out = {
        'n': len(d),
        'mae_yuan': float(np.mean(err_y)),
        'mae_hfq': float(np.mean(err_h)),
        'mape': float(np.mean(np.abs(r / rr - 1))),
        'medae_yuan': float(np.median(err_y)),
        'bias_yuan': float(np.mean(spot * (r - rr))),
        'rmse_yuan': float(np.sqrt(np.mean(err_y ** 2))),
        'spearman': float(pd.Series(r).corr(pd.Series(rr), method='spearman')) if len(d) > 5 else np.nan,
        'pearson': float(np.corrcoef(r, rr)[0, 1]) if len(d) > 5 else np.nan,
        'top10_err_share': float(np.sort(err_y)[-max(1, int(0.1 * len(d))):].sum() / err_y.sum()),
    }
    return out


if __name__ == '__main__':
    t0 = time.time()
    res = run()
    print('elapsed %.1fs' % (time.time() - t0))
    res.to_pickle(OUT / 'wf_predictions.pkl')
    pred_cols = [c for c in res.columns if c not in ['code', 'track', 'origin', 'target', 'spot', 'forecast', 'realized', 'abs_err', 'flat_err', 'candidate_err', 'ratio', 'drift', 'candidate', 'use_candidate', 'multiple', 'adjusted', 'target_hfq', 'hfq_err', 'flat_hfq_err', 'origin_m', 'target_m', 'pe', 'pb', 'mcap', 'pe_med60', 'pb_med60', 'pe_n60', 'pb_n60', 'pe_pct60', 'pb_pct60', 'val_pe', 'val_pb', 'mom6', 'mom12', 'mom24', 'mom36', 'mom60', 'vol24', 'vol60', 'dd36', 'dd60', 'ma12gap', 'logm', 'family', 'mkt_pe', 'mkt_pb', 'mkt_pos_share', 'mkt_mom12', 'mkt_mom36', 'mkt_vol24', 'mkt_dd36', 'mkt_val_pe', 'mkt_val_pb', 'trk_pe', 'trk_mom36', 'trk_mom12', 'trk_val_pe', 'trk_val_pb', 'ret', 'y', 'ratio_real', 'pe_rel_mkt', 'pb_rel_mkt', 'rel_ret12', 'target_year']]
    tab = []
    subsets = [('all', res.origin >= '2020-03-31'), ('2021-03+', res.origin >= '2021-03-31'), ('2022-03+', res.origin >= '2022-03-31'), ('target2025', res.target_year == 2025), ('target2026', res.target_year == 2026)]
    for c in pred_cols:
        row = {'model': c}
        for sname, sub in subsets:
            mt = metrics(res, c, sub)
            row['mae_' + sname] = round(mt['mae_yuan'], 3)
            row['hfq_' + sname] = round(mt['mae_hfq'], 2)
        row['spearman_all'] = round(metrics(res, c, subsets[0][1])['spearman'], 3)
        tab.append(row)
    tab = pd.DataFrame(tab).sort_values('mae_2022-03+')
    tab.to_csv(OUT / 'wf_metrics.csv', index=False)
    print(tab.to_string(index=False))
