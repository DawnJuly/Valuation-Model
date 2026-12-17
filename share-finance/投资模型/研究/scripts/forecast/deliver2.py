"""Forecast lab deliverables: blend repo-new live bands, old-candidate OOS replay, oracle floor, calibration."""
import sys, json
from pathlib import Path
import numpy as np, pandas as pd
sys.stdout.reconfigure(encoding='utf-8')
OUT = Path(r'D:/AI/DSH-File/_work/scripts/forecast/out'); D = Path(r'D:/Files/02_Projects/Valuation-Model/share-finance/投资模型/数据'); W = Path(r'D:/AI/DSH-File/_work')
pan = pd.read_pickle(OUT / 'panel_features.pkl'); res = pd.read_pickle(OUT / 'wf_predictions.pkl')
grid = pd.read_pickle(OUT / 'grid_predictions.pkl'); grid = grid.loc[:, ~grid.columns.duplicated()]
m = json.loads((D / 'model.json').read_text('utf8')); name = {s['code']: s['name'] for s in m['stocks']}
res['name'] = res['code'].map(lambda c: name.get(c, c))
livef = pd.read_csv(D / '三年价格预测.csv')
bt = pd.read_csv(D / '三年价格回测.csv', encoding='utf-8-sig')
print('bt cols:', list(bt.columns)); print('live method:', livef['采用方法'].value_counts().to_dict(), '| sources:', livef['区间来源'].value_counts().to_dict())

# ---- new-design band replicated walk-forward: track if >=30 matured (target_m < origin_m) else all ----
def raw_band(tr_track, tr_all, p10=.10, p90=.90):
    if len(tr_track) >= 30: sel, src = tr_track, '赛道'
    elif len(tr_all) >= 30: sel, src = tr_all, '全样本'
    else: return -0.55, 0.65, None, '默认'
    lg = np.log(sel.ratio_real.to_numpy()) if 'ratio_real' in sel else sel
    return float(np.quantile(lg, p10)), float(np.quantile(lg, p90)), float(np.mean(lg > 0)), src

rows = []
for (o, t), g in res.groupby(['origin', 'track']):
    om = int(g.origin_m.iloc[0]); tr = pan[pan.target_m < om]
    lo, hi, pu, src = raw_band(tr[tr.track == t], tr)
    rows.append({'origin': o, 'track': t, 'b_lo': round(float(np.exp(lo)), 4), 'b_hi': round(float(np.exp(hi)), 4), 'b_pup': None if pu is None else round(pu, 4), 'b_src': src, 'b_mu': float(lo), 'b_sd': float(hi)})
rb = pd.DataFrame(rows)
d = res.merge(rb, on=['origin', 'track'], how='left')
d['band_cov'] = ((d.ratio_real >= d.b_lo) & (d.ratio_real <= d.b_hi)).astype(float)
d['band_w'] = d.b_hi - d.b_lo
print('\nnew-design band walk-forward (OOS 1129): coverage=%.3f  mean width=%.2fx  median width=%.2fx  source=%s' % (d.band_cov.mean(), d.band_w.mean(), d.band_w.median(), d.b_src.value_counts().to_dict()))
d['up'] = (d.ratio_real > 1).astype(float)
for lbl, sub in [('all', d), ('2022+', d[d.origin >= '2022-03-31'])]:
    print(' %s: cov=%.3f width=%.2f | p_up Brier=%.4f base=%.3f' % (lbl, sub.band_cov.mean(), sub.band_w.mean(), float(np.mean((sub.b_pup - sub.up) ** 2)), sub.up.mean()))
# per-track coverage
print(' coverage by track (n>=20):')
for t, g in d.groupby('track'):
    if len(g) >= 20: print('   %-10s n=%3d cov=%.2f width=%.2f src=%s' % (t, len(g), g.band_cov.mean(), g.band_w.mean(), g.b_src.mode().iloc[0]))

# ---- oracle: track x origin and per-stock (spot*(1+median ret)) ----
def oracle_mae(sub, key):
    med = sub.groupby(key).ratio_real.transform('median')
    return float(np.mean(sub.spot * np.abs(med - sub.ratio_real)))
summ = {'oracle': {}}
for lbl, sub in [('all1994', pan), ('2022+', pan[pan.origin >= '2022-03-31'])]:
    summ['oracle'][lbl] = {'track_origin_yuan': round(oracle_mae(sub, ['track', 'origin']), 2),
                           'per_stock_yuan': round(oracle_mae(sub, ['code']), 2),
                           'track_targetyear_yuan': round(oracle_mae(sub, ['track', 'target']), 2),
                           'n': int(len(sub))}
print('\noracle:', json.dumps(summ['oracle']))
# 10x targets
summ['targets'] = {'all_flat10': round(31.7501 / 10, 3), 'all_old10': round(37.1083 / 10, 3), 'recent_flat10': round(22.1445 / 10, 3), 'recent_old10': round(41.6833 / 10, 3),
                   'all_flat10_hfq': round(262.1702 / 10, 2), 'all_old10_hfq': round(308.7349 / 10, 2), 'recent_flat10_hfq': round(171.9017 / 10, 2), 'recent_old10_hfq': round(342.2387 / 10, 2)}
# concentration & buckets (2022+)
d22 = d[d.origin >= '2022-03-31'].copy(); d22['ae'] = d22.spot * np.abs(1 - d22.ratio_real); d22['ae_old'] = d22.spot * np.abs(d22.repo - d22.ratio_real)
tot = d22.ae.sum(); by = d22.groupby(['code', 'name']).ae.sum().sort_values(ascending=False)
summ['conc'] = {'n': int(len(d22)), 'total': round(float(tot), 1), 'top1': [str(by.index[0][0]), str(by.index[0][1]), round(float(by.iloc[0] / tot), 4)], 'top10_share': round(float(by.iloc[:10].sum() / tot), 4), 'top20_share': round(float(by.iloc[:20].sum() / tot), 4)}
d22['bucket'] = pd.cut(d22.spot, [0, 20, 50, 100, 1e9], labels=['<20', '20-50', '50-100', '>100'])
bt_rows = []
for k, g in d22.groupby('bucket', observed=True):
    bt_rows.append({'bucket': str(k), 'n': int(len(g)), 'rows_share': round(len(g) / len(d22), 3), 'flat_mae': round(float(g.ae.mean()), 2), 'old_mae': round(float(g.ae_old.mean()), 2), 'flat_contrib': round(float(g.ae.sum() / tot), 4), 'excess': round(float((g.ae_old - g.ae).sum()), 1)})
summ['buckets'] = bt_rows; print('\nbuckets:', json.dumps(bt_rows, ensure_ascii=False))
cand = d22[d22.use_candidate == 1]; non = d22[d22.use_candidate == 0]
summ['cand'] = {'n_cand': int(len(cand)), 'share': round(len(cand) / len(d22), 3), 'flat_mae_cand': round(float(cand.ae.mean()), 2), 'old_mae_cand': round(float(cand.ae_old.mean()), 2),
                'flat_mae_non': round(float(non.ae.mean()), 2), 'old_mae_non': round(float(non.ae_old.mean()), 2),
                'excess_share_cand': round(float((cand.ae_old - cand.ae).sum() / (d22.ae_old - d22.ae).sum()), 4),
                'bias_gt100': round(float(d22[d22.spot > 100].repo.mean() - d22[d22.spot > 100].ratio_real.mean()), 3),
                'bias_lt20': round(float(d22[d22.spot < 20].repo.mean() - d22[d22.spot < 20].ratio_real.mean()), 3)}
print('cand:', json.dumps(summ['cand']))
print('\nper-origin 2022+:')
for o, g in d22.groupby('origin'):
    print('  %s n=%3d flat=%.2f old=%.2f cand=%.0f%% drift=%.3f' % (o, len(g), g.ae.mean(), g.ae_old.mean(), 100 * g.use_candidate.mean(), g.drift.mean()))

# ---- OOS frame for CSV ----
oos = pd.DataFrame({
  'period': 'oos', 'code': d.code, 'name': d.name, 'track': d.track, 'origin': d.origin, 'target': d.target,
  'spot': d.spot.round(4), 'realized_price': (d.spot * d.ratio_real).round(4),
  'recommended_price': d.spot.round(4), 'old_candidate_multiple': d.repo.round(4), 'old_candidate_price': (d.spot * d.repo).round(4),
  'band_low': (d.spot * d.b_lo).round(4), 'band_high': (d.spot * d.b_hi).round(4), 'band_source': d.b_src, 'p_up': d.b_pup,
  'realized_ratio': d.ratio_real.round(4), 'realized_up': d.up, 'band_covers': d.band_cov})
# 90% band (q05/q95) replicate using same source rule
rows9 = []
for (o, t), g in res.groupby(['origin', 'track']):
    om = int(g.origin_m.iloc[0]); tr = pan[pan.target_m < om]; tt = tr[tr.track == t]; ta = tr
    if len(tt) >= 30: sel = tt
    elif len(ta) >= 30: sel = ta
    else: sel = None
    if sel is None: rows9.append({'origin': o, 'track': t, 'lo90': 0.577, 'hi90': 1.732}); continue
    lg = np.log(sel.ratio_real.to_numpy()); rows9.append({'origin': o, 'track': t, 'lo90': round(float(np.exp(np.quantile(lg, .05))), 4), 'hi90': round(float(np.exp(np.quantile(lg, .95))), 4)})
r9 = pd.DataFrame(rows9)
oos = oos.merge(r9, on=['origin', 'track'], how='left')
oos['lo90_price'] = (oos.spot * oos.lo90).round(4); oos['hi90_price'] = (oos.spot * oos.hi90).round(4)
cov90 = float(((d.ratio_real >= oos.lo90) & (d.ratio_real <= oos.hi90)).mean()); print('90%% band (q05/q95, same rule) OOS coverage=%.3f' % cov90)

# ---- live frame from repo's published CSV ----
lv = livef.rename(columns={'代码': 'code', '公司': 'name', '赛道': 'track', '起点收盘': 'spot', '区间下限': 'band_low', '区间上限': 'band_high', '上涨概率': 'p_up', '区间来源': 'band_source', '采用方法': 'method'})
live = pd.DataFrame({
  'period': 'live', 'code': lv.code, 'name': lv.name, 'track': lv.track, 'origin': lv['起点'], 'target': '2029-12-16',
  'spot': lv.spot.round(4), 'realized_price': np.nan, 'recommended_price': lv.spot.round(4),
  'old_candidate_multiple': np.nan, 'old_candidate_price': np.nan,
  'band_low': lv.band_low.round(4), 'band_high': lv.band_high.round(4), 'band_source': lv.band_source, 'p_up': lv.p_up,
  'realized_ratio': np.nan, 'realized_up': np.nan, 'band_covers': np.nan, 'lo90': np.nan, 'hi90': np.nan, 'lo90_price': np.nan, 'hi90_price': np.nan})
cols = ['period', 'code', 'name', 'track', 'origin', 'target', 'spot', 'realized_price', 'recommended_price', 'old_candidate_multiple', 'old_candidate_price',
        'band_low', 'band_high', 'band_source', 'p_up', 'realized_ratio', 'realized_up', 'band_covers', 'lo90', 'hi90', 'lo90_price', 'hi90_price']
pred = pd.concat([oos[cols], live[cols]], ignore_index=True)
pred.to_csv(W / 'forecast_predictions.csv', index=False, encoding='utf-8-sig')
print('\nwrote', len(pred), pred.period.value_counts().to_dict())
summ['new_design'] = {'oos_cov80': round(float(d.band_cov.mean()), 4), 'oos_mean_width': round(float(d.band_w.mean()), 3), 'oos_cov90': round(cov90, 4),
                      'brier_pup': round(float(np.mean((d.b_pup - d.up) ** 2)), 4), 'base_up': round(float(d.up.mean()), 4),
                      'source_counts': d.b_src.value_counts().to_dict()}
summ['flat'] = {'all_mae': 31.7501, 'recent_mae': 22.1445, 'all_hfq': 262.1702, 'recent_hfq': 171.9017}
summ['old'] = {'all_mae': 37.1083, 'recent_mae': 41.6833, 'all_hfq': 308.7349, 'recent_hfq': 342.2387}
summ['bt_coverage'] = {'repo_cov_all': round(float((bt['区间覆盖'] == '是').mean()), 4), 'repo_cov_recent': round(float((bt[bt['起点'] >= '2022-03-31']['区间覆盖'] == '是').mean()), 4)}
print('repo bt coverage:', summ['bt_coverage'])
(OUT / 'final_summary.json').write_text(json.dumps(summ, ensure_ascii=False, indent=1), 'utf8')
print(json.dumps({k: v for k, v in summ.items() if k not in ('buckets',)}, ensure_ascii=False)[:1600])
