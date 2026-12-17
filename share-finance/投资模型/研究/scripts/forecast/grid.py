"""Robust grid: heavily shrunk linear tilts, spot-weighted drift, clipping; honest walk-forward."""
import sys
from pathlib import Path
import numpy as np, pandas as pd
sys.stdout.reconfigure(encoding='utf-8')
OUT = Path(r'D:/AI/DSH-File/_work/scripts/forecast/out')
pan = pd.read_pickle(OUT / 'panel_features.pkl')
pan['target_year'] = pan['target'].str[:4].astype(int)
eval_origins = [o for o in sorted(pan.loc[pan.origin >= '2020-03-31', 'origin'].unique()) if (pan.origin == o).sum() >= 50]

FS1 = ['logm', 'pb', 'val_pb', 'log_pe', 'val_pe', 'pe_pct60', 'pb_pct60', 'pe_flag']
FS2 = FS1 + ['mom12', 'mom24', 'mom36', 'vol24', 'dd36']
SINGLE = ['val_pb', 'pb', 'logm', 'mom36', 'val_pe', 'pe_pct60', 'mom12', 'vol24', 'dd36']

def raw(df, cols):
    X = pd.DataFrame(index=df.index)
    for c in cols:
        if c == 'log_pe': X[c] = np.log(df['pe'].where(df['pe'] > 0))
        elif c == 'pe_flag': X[c] = (df['pe'] > 0).astype(float)
        else: X[c] = pd.to_numeric(df[c], errors='coerce')
    return X

def fitpred(tr, te, cols, alpha=100.0, kind='ridge', wcol='spot'):
    Xtr, Xte = raw(tr, cols), raw(te, cols)
    med = Xtr.median(); Xtr = Xtr.fillna(med).fillna(0.0); Xte = Xte.fillna(med).fillna(0.0)
    mu = Xtr.mean(); sd = Xtr.std(ddof=0).replace(0.0, 1.0)
    Ztr = ((Xtr - mu) / sd).to_numpy().copy(); Zte = ((Xte - mu) / sd).to_numpy().copy()
    for j, c in enumerate(cols):
        if Xtr[c].std(ddof=0) < 1e-9: Ztr[:, j] = 0.0; Zte[:, j] = 0.0
    y = np.log(tr.ratio_real.to_numpy()); w = tr[wcol].to_numpy(); w = w / w.mean()
    Xa = np.column_stack([np.ones(len(Ztr)), Ztr]); Xb = np.column_stack([np.ones(len(Zte)), Zte])
    A = Xa.T @ (Xa * w[:, None]); pen = np.eye(Xa.shape[1]) * alpha; pen[0, 0] = 0.0
    beta = np.linalg.solve(A + pen, Xa.T @ (w * y))
    return Xb @ beta, y, w, Xa

def wquant(v, w, q):
    o = np.argsort(v); v, w = v[o], w[o]; c = np.cumsum(w) / np.sum(w)
    return float(v[np.searchsorted(c, q)])

def clip_ratio(r, lo=0.5, hi=2.0):
    return np.clip(r, lo, hi)

rows = []
configs = []
configs.append(('flat', None, None, 0, None))
configs.append(('drift_sw', 'drift_sw', None, None, None))
configs.append(('drift_med', 'drift_med', None, None, None))
for cols, cn in [(FS1, 'FS1'), (FS2, 'FS2')]:
    for alpha in (30.0, 100.0, 300.0, 1000.0):
        for lam in (0.1, 0.2, 0.3, 0.45, 0.6, 0.8, 1.0):
            configs.append((f'ridgeY_{cn}_a{int(alpha)}_l{lam}', 'ridge', (cols, alpha), lam, (0.5, 2.0)))
for c in SINGLE:
    for lam in (0.1, 0.2, 0.3, 0.45, 0.6, 1.0):
        configs.append((f'ridgeY_{c}_a100_l{lam}', 'ridge', ([c], 100.0), lam, (0.5, 2.0)))

for o in eval_origins:
    te = pan[pan.origin == o].copy(); om = int(te.origin_m.iloc[0]); tr = pan[pan.target_m < om].copy()
    rec = {'origin': o, 'target': te.target.iloc[0], 'n': len(te)}
    k_sw = wquant(tr.ratio_real.to_numpy(), tr.spot.to_numpy(), 0.5)
    k_med = float(np.median(tr.ratio_real))
    for name, kind, params, lam, cl in configs:
        if kind is None:
            r = np.ones(len(te))
        elif kind == 'drift_sw':
            r = np.full(len(te), 1 + 0.5 * (k_sw - 1))
        elif kind == 'drift_med':
            r = np.full(len(te), 1 + 0.5 * (k_med - 1))
        else:
            cols, alpha = params
            pred_log, _, _, _ = fitpred(tr, te, cols, alpha)
            r = np.exp(lam * pred_log)
            r = clip_ratio(r, cl[0], cl[1])
        rec[name] = r
    rec['flat'] = np.ones(len(te))
    te2 = te[['code', 'name' if 'name' in te else 'code', 'track', 'origin', 'target', 'spot', 'adjusted', 'realized', 'target_hfq', 'ratio_real', 'target_year', 'origin_m', 'target_m']].copy()
    for name, *_ in configs:
        te2[name] = rec[name]
    rows.append(te2)
res = pd.concat(rows, ignore_index=True)
res.to_pickle(OUT / 'grid_predictions.pkl')

def mae(d, c):
    return float(np.mean(d.spot.to_numpy() * np.abs(d[c].to_numpy() - d.ratio_real.to_numpy())))
def hfq(d, c):
    return float(np.mean(d.adjusted.to_numpy() * np.abs(d[c].to_numpy() - d.ratio_real.to_numpy())))
def mape(d, c):
    return float(np.mean(np.abs(d[c].to_numpy() / d.ratio_real.to_numpy() - 1)))
def spear(d, c):
    a = d[c].to_numpy(); b = d.ratio_real.to_numpy()
    return float(pd.Series(a).rank().corr(pd.Series(b).rank()))
subs = {'allOOS': res.origin >= '2020-03-31', '2022+': res.origin >= '2022-03-31', 't2025': res.target_year == 2025, 't2026': res.target_year == 2026}
tab = []
for name, *_ in configs:
    row = {'model': name}
    for sn, sub in subs.items():
        d = res[sub]
        row['mae_' + sn] = round(mae(d, name), 3)
        row['map_' + sn] = round(mape(d, name), 3)
        if sn in ('allOOS', '2022+'):
            row['hfq_' + sn] = round(hfq(d, name), 1); row['ic_' + sn] = round(spear(d, name), 3)
    tab.append(row)
tab = pd.DataFrame(tab).sort_values('mae_2022+')
tab.to_csv(OUT / 'grid_metrics.csv', index=False)
print(tab.head(30).round(3).to_string(index=False))
