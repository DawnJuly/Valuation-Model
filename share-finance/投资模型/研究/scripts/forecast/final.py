"""Final outputs: regime correlations, intervals/calibration, bootstrap, predictions CSV, summary JSON."""
import sys, json
from pathlib import Path
import numpy as np, pandas as pd
sys.stdout.reconfigure(encoding='utf-8')
OUT = Path(r'D:/AI/DSH-File/_work/scripts/forecast/out')
D = Path(r'D:/Files/02_Projects/Valuation-Model/share-finance/投资模型/数据')
pan = pd.read_pickle(OUT / 'panel_features.pkl')
pan['target_year'] = pan['target'].str[:4].astype(int)
res = pd.read_pickle(OUT / 'wf_predictions.pkl')
grid = pd.read_pickle(OUT / 'grid_predictions.pkl')
grid = grid.loc[:, ~grid.columns.duplicated()]
m = json.loads((D / 'model.json').read_text('utf8'))
name = {s['code']: s['name'] for s in m['stocks']}
res['name'] = res['code'].map(name)
if 'name' not in grid.columns:
    grid['name'] = grid['code'].map(name)
allp = pd.read_pickle(OUT / 'panel_features.pkl')

def mae(d, c):
    return float(np.mean(d.spot.to_numpy() * np.abs(d[c].to_numpy() - d.ratio_real.to_numpy())))
def hfq(d, c):
    return float(np.mean(d.adjusted.to_numpy() * np.abs(d[c].to_numpy() - d.ratio_real.to_numpy())))
def mape(d, c):
    return float(np.mean(np.abs(d[c].to_numpy() / d.ratio_real.to_numpy() - 1)))

print('== regime correlations of features with ratio_real (spearman) ==')
for c in ['pb', 'val_pb', 'logm', 'mom36', 'mom24', 'vol24', 'pe_pct60', 'dd36']:
    vals = []
    for a, b in [('all 1994', None), ('2020-03+', '2020-03-31'), ('2021-03+', '2021-03-31'), ('2022-03+', '2022-03-31'), ('2023-03+', '2023-03-31')]:
        d = pan if b is None else pan[pan.origin >= b]
        s = d[[c, 'ratio_real']].dropna()
        vals.append('%s %+.2f' % (a, s[c].rank().corr(s.ratio_real.rank())))
    print('  %-8s ' % c + ' | '.join(vals))

print('\n== drift models (grid) ==')
for c in ['flat', 'drift_sw', 'drift_med']:
    d22 = grid[grid.origin >= '2022-03-31']; da = grid
    print('  %-10s allOOS %.3f  hfq %.1f | 2022+ %.3f hfq %.1f | t2025 %.3f t2026 %.3f' % (c, mae(da, c), hfq(da, c), mae(d22, c), hfq(d22, c), mae(grid[grid.target_year == 2025], c), mae(grid[grid.target_year == 2026], c)))

# ---- recommended = flat; intervals from training empirical quantiles of ratio_real (walk-forward) ----
# For each origin, quantiles of ratio_real over matured rows (target_m < origin_m); unweighted empirical
rows = []
for o in sorted(res.origin.unique()):
    d = res[res.origin == o]
    om = int(d.origin_m.iloc[0])
    tr = pan[pan.target_m < om]
    q = np.quantile(tr.ratio_real.to_numpy(), [0.05, 0.10, 0.25, 0.5, 0.75, 0.90, 0.95])
    d = d.copy()
    d['lo80'] = round(1.0, 6) * q[1]; d['hi80'] = q[5]
    d['lo90'] = q[0]; d['hi90'] = q[6]
    d['med_tr'] = q[3]
    rows.append(d[['code', 'origin', 'lo80', 'hi80', 'lo90', 'hi90', 'med_tr']])
iv = pd.concat(rows, ignore_index=True)
res = res.merge(iv, on=['code', 'origin'], how='left')
for lvl, lo, hi in [('80', 'lo80', 'hi80'), ('90', 'lo90', 'hi90')]:
    cov = ((res.ratio_real >= res[lo]) & (res.ratio_real <= res[hi])).mean()
    print('\ninterval %s%% (training-empirical quantiles, flat point): coverage on OOS = %.3f (n=%d); median width = %.2f x' % (lvl, cov, len(res), (res[hi] - res[lo]).median()))

# P(up) using training empirical CDF of log ratio: P(ratio_real > 1)
def p_up(tr, spot_ratio=1.0):
    y = np.log(tr.ratio_real.to_numpy())
    return float(np.mean(y > 0))
pu = []
for o in sorted(res.origin.unique()):
    om = int(res[res.origin == o].origin_m.iloc[0]); tr = pan[pan.target_m < om]
    pu.append({'origin': o, 'p_up': float(np.mean(np.log(tr.ratio_real.to_numpy()) > 0))})
pu = pd.DataFrame(pu)
res = res.merge(pu, on='origin', how='left')
res['up'] = (res.ratio_real > 1).astype(int)
brier = float(np.mean((res.p_up - res.up) ** 2))
print('\nP(up) flat prior (training share of ratio>1): mean %.3f, Brier %.4f, base up-rate %.3f' % (res.p_up.mean(), brier, res.up.mean()))
print('p_up by origin:'); print(pu.round(3).to_string(index=False))

# ---- bootstrap CI: best two models vs flat, cluster by origin ----
cands = ['ridgeY_mom36_a100_l0.1', 'ridgeY_mom12_a100_l0.1', 'ridgeY_logm_a100_l0.1', 'drift_sw', 'drift_med_25', 'repo']
g2 = grid[['code', 'origin', 'ridgeY_mom36_a100_l0.1', 'ridgeY_mom12_a100_l0.1', 'ridgeY_logm_a100_l0.1', 'drift_sw']].copy()
g2 = g2.rename(columns={'ridgeY_mom36_a100_l0.1': 'g_mom36', 'ridgeY_mom12_a100_l0.1': 'g_mom12', 'ridgeY_logm_a100_l0.1': 'g_logm', 'drift_sw': 'drift_sw'})
rg = res.merge(g2, on=['code', 'origin'], how='left')
rg['ridgeY_mom36_a100_l0.1'] = rg['g_mom36']; rg['ridgeY_mom12_a100_l0.1'] = rg['g_mom12']; rg['ridgeY_logm_a100_l0.1'] = rg['g_logm']
rng = np.random.default_rng(7)
origins = sorted(rg.origin.unique())
def boot_ci(col, sub=None):
    d = rg if sub is None else rg[sub]
    a = d.spot.to_numpy() * np.abs(d[col].to_numpy() - d.ratio_real.to_numpy()) - d.spot.to_numpy() * np.abs(1 - d.ratio_real.to_numpy())
    idx = {o: np.where(d.origin.to_numpy() == o)[0] for o in d.origin.unique()}
    os_ = sorted(idx)
    ds = []
    for _ in range(2000):
        pick = rng.choice(os_, size=len(os_), replace=True)
        ii = np.concatenate([idx[o] for o in pick])
        ds.append(a[ii].mean())
    ds = np.array(ds)
    return a.mean(), np.percentile(ds, 2.5), np.percentile(ds, 97.5), (ds > 0).mean()
print('\n== paired MAE difference vs flat (yuan; + = worse than flat), cluster bootstrap by origin ==')
for c in cands:
    for label, sub in [('allOOS', None), ('2022+', rg.origin >= '2022-03-31')]:
        dm, lo, hi, p = boot_ci(c, sub)
        print('  %-24s %-6s diff %+7.3f  95%%CI [%+7.3f, %+7.3f]  P(worse)=%.3f' % (c, label, dm, lo, hi, p))

# ---- write predictions CSV: OOS + live ----
repo_live = pd.read_csv(D / '三年价格预测.csv')
print('\nlive file cols:', list(repo_live.columns))
print(repo_live.head(2).to_string())
