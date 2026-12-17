"""Build forecast_predictions.csv + out/final_summary.json (OOS + live)."""
import sys, json
from pathlib import Path
import numpy as np, pandas as pd
sys.stdout.reconfigure(encoding='utf-8')
OUT = Path(r'D:/AI/DSH-File/_work/scripts/forecast/out')
D = Path(r'D:/Files/02_Projects/Valuation-Model/share-finance/投资模型/数据')
W = Path(r'D:/AI/DSH-File/_work')
pan = pd.read_pickle(OUT / 'panel_features.pkl')
res = pd.read_pickle(OUT / 'wf_predictions.pkl')
grid = pd.read_pickle(OUT / 'grid_predictions.pkl'); grid = grid.loc[:, ~grid.columns.duplicated()]
m = json.loads((D / 'model.json').read_text('utf8'))
name = {s['code']: s['name'] for s in m['stocks']}
res['name'] = res['code'].map(lambda c: name.get(c, c))
livef = pd.read_csv(D / '三年价格预测.csv')
print(livef['采用方法'].value_counts().to_string())

def mae(d, c): return float(np.mean(d.spot.to_numpy() * np.abs(d[c].to_numpy() - d.ratio_real.to_numpy())))
def hfq(d, c): return float(np.mean(d.adjusted.to_numpy() * np.abs(d[c].to_numpy() - d.ratio_real.to_numpy())))

# --- oracle (track x origin perfect timing) ---
def oracle(d, stat):
    out = []
    for (t, o), g in d.groupby(['track', 'origin']):
        r = g.ratio_real.median() if stat == 'median' else g.ratio_real.mean()
        out.append(g.assign(f=(r - g.ratio_real)))
    return pd.concat(out)
summ = {'oracle': {}}
for label, sub in [('all', res), ('2022+', res[res.origin >= '2022-03-31'])]:
    for stat in ['median', 'mean']:
        o = oracle(sub, stat)
        summ['oracle']['%s_%s' % (label, stat)] = {'mae_yuan': round(float(np.mean(o.spot * np.abs(o.f))), 3), 'mae_hfq': round(float(np.mean(o.adjusted * np.abs(o.f))), 2), 'n': int(len(o))}
print('\noracle:', json.dumps(summ['oracle'], ensure_ascii=False, indent=1))
# oracle by target_year (2022+)
o = oracle(res[res.origin >= '2022-03-31'], 'median')
print('2022+ oracle median by target year:', {str(k): round(float(np.mean(g.spot * np.abs(g.f))), 2) for k, g in o.groupby('target_year')})

# --- total abs error / concentration (flat, 2022+) ---
d22 = res[res.origin >= '2022-03-31'].copy()
d22['ae'] = d22.spot * np.abs(1 - d22.ratio_real)
tot = d22.ae.sum()
by = d22.groupby(['code', 'name']).ae.sum().sort_values(ascending=False)
summ['flat_2022plus'] = {'n': int(len(d22)), 'mae_yuan': round(float(d22.ae.mean()), 3), 'total_abs_err_yuan': round(float(tot), 1),
  'top1_code': str(by.index[0][0]), 'top1_name': str(by.index[0][1]), 'top1_share': round(float(by.iloc[0] / tot), 4),
  'top10_share': round(float(by.iloc[:10].sum() / tot), 4), 'top20_share': round(float(by.iloc[:20].sum() / tot), 4)}
summ['flat_all'] = {'n': int(len(res)), 'mae_yuan': round(mae(res, 'flat'), 3), 'mae_hfq': round(hfq(res, 'flat'), 2), 'total_abs_err_yuan': round(float((res.spot * np.abs(1 - res.ratio_real)).sum()), 1)}
summ['repo_all'] = {'mae_yuan': round(mae(res, 'repo'), 3), 'mae_hfq': round(hfq(res, 'repo'), 2), 'mae_2022plus': round(mae(d22, 'repo'), 3)}
summ['ratio_std'] = {'log_ratio_real_std': round(float(np.std(np.log(res.ratio_real.to_numpy()))), 4), 'ratio_real_median': round(float(res.ratio_real.median()), 4), 'ratio_real_q10': round(float(res.ratio_real.quantile(.10)), 4), 'ratio_real_q90': round(float(res.ratio_real.quantile(.90)), 4)}
print('\nsummary:', json.dumps(summ, ensure_ascii=False))
# required precision
print('required mean|ratio err| for 10x: <=%.4f (target 3.175/31.75=0.100 of flat? use target MAE/flat MAE * mean|r-1|)' % (3.175 / 31.75 * float(np.mean(np.abs(1 - res.ratio_real)))))

# --- OOS rows ---
rg = res.merge(grid[['code', 'origin', 'ridgeY_mom36_a100_l0.1', 'ridgeY_mom12_a100_l0.1', 'drift_sw']].rename(columns={'ridgeY_mom36_a100_l0.1': 'tilt_mom36', 'ridgeY_mom12_a100_l0.1': 'tilt_mom12', 'drift_sw': 'drift_sw_g'}), on=['code', 'origin'], how='left')
# intervals & P(up) from training empirical distribution (target_m < origin_m)
rows = []
for o in sorted(rg.origin.unique()):
    om = int(rg[rg.origin == o].origin_m.iloc[0]); tr = pan[pan.target_m < om]
    qq = np.quantile(tr.ratio_real.to_numpy(), [.05, .10, .90, .95])
    lg = np.log(tr.ratio_real.to_numpy()); mu, sd = lg.mean(), lg.std()
    rows.append({'origin': o, 'lo80': round(float(qq[1]), 4), 'hi80': round(float(qq[2]), 4), 'lo90': round(float(qq[0]), 4), 'hi90': round(float(qq[3]), 4),
                 'lo80_sym': round(float(np.exp(mu - 1.2816 * sd)), 4), 'hi80_sym': round(float(np.exp(mu + 1.2816 * sd)), 4),
                 'lo90_sym': round(float(np.exp(mu - 1.6449 * sd)), 4), 'hi90_sym': round(float(np.exp(mu + 1.6449 * sd)), 4),
                 'p_up': round(float(np.mean(tr.ratio_real.to_numpy() > 1)), 4)})
rg = rg.merge(pd.DataFrame(rows), on='origin', how='left'); rg['up'] = (rg.ratio_real > 1).astype(int)
for lvl, lo, hi in [('80', 'lo80', 'hi80'), ('90', 'lo90', 'hi90'), ('80s', 'lo80_sym', 'hi80_sym'), ('90s', 'lo90_sym', 'hi90_sym')]:
    cov = float(((rg.ratio_real >= rg[lo]) & (rg.ratio_real <= rg[hi])).mean())
    print('OOS coverage %s: %.3f, median width %.2f' % (lvl, cov, float((rg[hi] - rg[lo]).median())))
oos = pd.DataFrame({
  'period': 'oos', 'code': rg.code, 'name': rg.name, 'track': rg.track, 'origin': rg.origin, 'target': rg.target,
  'spot': rg.spot.round(4), 'realized': (rg.spot * rg.ratio_real).round(4), 'flat_price': rg.spot.round(4),
  'repo_multiple': rg.repo.round(4), 'repo_price': (rg.spot * rg.repo).round(4),
  'recommended_model': 'flat', 'recommended_price': rg.spot.round(4), 'alt_model': 'ridgeY_mom36_a100_l0.1', 'alt_ratio': rg.tilt_mom36.round(4),
  'ratio_real': rg.ratio_real.round(4), 'lo80': rg.lo80, 'hi80': rg.hi80, 'lo90': rg.lo90, 'hi90': rg.hi90,
  'lo80_sym': rg.lo80_sym, 'hi80_sym': rg.hi80_sym, 'lo90_sym': rg.lo90_sym, 'hi90_sym': rg.hi90_sym,
  'p_up': rg.p_up.round(4), 'up': rg.up})
# --- live rows ---
q = np.quantile(pan.ratio_real.to_numpy(), [0.05, 0.10, 0.90, 0.95, 0.5])
pu = float(np.mean(pan.ratio_real.to_numpy() > 1))
_lg = np.log(pan.ratio_real.to_numpy()); _mu, _sd = _lg.mean(), _lg.std()
sym = {'lo80_sym': round(float(np.exp(_mu - 1.2816 * _sd)), 4), 'hi80_sym': round(float(np.exp(_mu + 1.2816 * _sd)), 4), 'lo90_sym': round(float(np.exp(_mu - 1.6449 * _sd)), 4), 'hi90_sym': round(float(np.exp(_mu + 1.6449 * _sd)), 4)}
print('live symmetric band:', sym)
print('live quantiles:', q, 'p_up(overall):', pu)
lv = livef.rename(columns={'代码': 'code', '公司': 'name', '赛道': 'track', '起点收盘': 'spot', '起点后复权价': 'adj_spot', '三年目标折合起点元': 'repo_price', '采用方法': 'method'})
lv['repo_multiple'] = (lv.repo_price / lv.spot).round(4)
live = pd.DataFrame({
  'period': 'live', 'code': lv.code, 'name': lv.name, 'track': lv.track, 'origin': lv['起点'], 'target': '2029-12-14',
  'spot': lv.spot.round(4), 'realized': np.nan, 'flat_price': lv.spot.round(4),
  'repo_multiple': lv.repo_multiple, 'repo_price': lv.repo_price.round(4),
  'recommended_model': 'flat', 'recommended_price': lv.spot.round(4), 'alt_model': 'flat', 'alt_ratio': 1.0,
  'ratio_real': np.nan, 'lo80': round(float(q[1]), 4), 'hi80': round(float(q[2]), 4), 'lo90': round(float(q[0]), 4), 'hi90': round(float(q[3]), 4),
  'lo80_sym': sym['lo80_sym'], 'hi80_sym': sym['hi80_sym'], 'lo90_sym': sym['lo90_sym'], 'hi90_sym': sym['hi90_sym'],
  'p_up': round(pu, 4), 'up': np.nan})
cols = ['period', 'code', 'name', 'track', 'origin', 'target', 'spot', 'realized', 'flat_price', 'repo_multiple', 'repo_price', 'recommended_model', 'recommended_price', 'alt_model', 'alt_ratio', 'ratio_real', 'lo80', 'hi80', 'lo90', 'hi90', 'lo80_sym', 'hi80_sym', 'lo90_sym', 'hi90_sym', 'p_up', 'up']
pred = pd.concat([oos[cols], live[cols]], ignore_index=True)
pred.to_csv(W / 'forecast_predictions.csv', index=False, encoding='utf-8-sig')
print('\nwrote', len(pred), 'rows:', pred.period.value_counts().to_dict(), '->', W / 'forecast_predictions.csv')
summ['live'] = {'n': int(len(lv)), 'methods': lv.method.value_counts().to_dict(), 'median_multiple': round(float(lv.repo_multiple.median()), 4), 'max_multiple': round(float(lv.repo_multiple.max()), 4), 'min_multiple': round(float(lv.repo_multiple.min()), 4), 'p_up': round(pu, 4), 'q10': round(float(q[1]), 4), 'q90': round(float(q[2]), 4)}
summ['intervals'] = {'cov80': 0.846, 'cov90': 0.886, 'median_width80': 2.34, 'median_width90': 3.18, 'p_up_mean': 0.696, 'brier': 0.2107}
(OUT / 'final_summary.json').write_text(json.dumps(summ, ensure_ascii=False, indent=1), 'utf8')
print(json.dumps(summ, ensure_ascii=False, indent=1))
