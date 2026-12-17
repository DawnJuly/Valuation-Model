"""Error decomposition and oracle bounds for the 3-year backtest."""
import sys
from pathlib import Path
import numpy as np
import pandas as pd
sys.stdout.reconfigure(encoding='utf-8')
OUT = Path(r'D:/AI/DSH-File/_work/scripts/forecast/out')
pan = pd.read_pickle(OUT / 'panel_repo.pkl')
pan['ret'] = pan.realized/pan.spot - 1
pan['hfq_err2'] = (pan.adjusted * pan.multiple - pan.target_hfq).abs()
pan['flat_hfq_err2'] = (pan.adjusted - pan.target_hfq).abs()

def wmedian(x, w):
    x = np.asarray(x, float); w = np.asarray(w, float)
    o = np.argsort(x); x = x[o]; w = w[o]
    c = np.cumsum(w) / w.sum()
    return float(x[np.searchsorted(c, 0.5)])

def metrics(df, pred_col='forecast'):
    e = (df[pred_col] - df['realized']).abs()
    pct = (df[pred_col] - df['realized']).abs() / df['spot']
    bias = (df[pred_col] - df['realized']).mean()
    return dict(n=len(df), mae_yuan=e.mean(), medae_yuan=e.median(), mape=pct.mean(), medape=pct.median(),
                rmse=np.sqrt(((df[pred_col]-df['realized'])**2).mean()), bias=bias,
                dir_acc=float(np.mean(np.sign(df[pred_col]-df['spot']) == np.sign(df['realized']-df['spot']))))

print('=== baseline metrics ===')
for name, col in [('repo model', 'forecast'), ('flat', 'spot')]:
    print(name, {k: round(v, 4) if isinstance(v, float) else v for k, v in metrics(pan, col).items()})
# recent
recent = pan[pan.target.str[:4].astype(int) >= 2025]
print('recent 2025-2026 n', len(recent))
for name, col in [('repo model', 'forecast'), ('flat', 'spot')]:
    print(' ', name, {k: round(v, 3) if isinstance(v, float) else v for k, v in metrics(recent, col).items()})
print('return stats: mean %.3f median %.3f std %.3f p10 %.3f p25 %.3f p75 %.3f p90 %.3f min %.2f max %.2f' % (
    pan.ret.mean(), pan.ret.median(), pan.ret.std(), pan.ret.quantile(.1), pan.ret.quantile(.25),
    pan.ret.quantile(.75), pan.ret.quantile(.9), pan.ret.min(), pan.ret.max()))
print('logret mean %.3f median %.3f std %.3f' % (np.log1p(pan.ret).mean(), np.log1p(pan.ret).median(), np.log1p(pan.ret).std()))

print('\n=== price dominance (yuan MAE) ===')
pan['abs_err'] = (pan.forecast - pan.realized).abs()
pan['flat_err'] = (pan.spot - pan.realized).abs()
dec = pd.qcut(pan.spot, 10, labels=False, duplicates='drop')
g = pan.groupby(dec).agg(n=('code','size'), price=('spot','median'), mean_abs=('abs_err','mean'),
                         share_abs=('abs_err','sum'), share_flat=('flat_err','sum'), mape=('abs_err', lambda s: 0))
for d, row in g.iterrows():
    sub = pan[dec == d]
    print('decile %d n=%3d price_med=%7.1f MAE_yuan=%7.2f MAPE=%.3f share_yuan=%.3f share_flat=%.3f' % (
        d+1, row.n, row.price, sub.abs_err.mean(), (sub.abs_err/sub.spot).mean(),
        sub.abs_err.sum()/pan.abs_err.sum(), sub.flat_err.sum()/pan.flat_err.sum()))
top = pan.sort_values('abs_err', ascending=False)
print('top 12 contributors:')
for _, r in top.head(12).iterrows():
    print('  %-10s %-8s %s->%s spot %8.2f pred %8.2f realized %8.2f abs %8.2f share %.3f' % (
        r['code'], r['track'], r.origin, r.target, r.spot, r.forecast, r.realized, r.abs_err, r.abs_err/pan.abs_err.sum()))
print('top 10%% price stocks share of yuan error: %.3f' % (pan.nlargest(int(len(pan)*0.1), 'spot').abs_err.sum()/pan.abs_err.sum()))
print('top 20%% price stocks share of yuan error: %.3f' % (pan.nlargest(int(len(pan)*0.2), 'spot').abs_err.sum()/pan.abs_err.sum()))
print('top 10%% price stocks share of flat error: %.3f' % (pan.nlargest(int(len(pan)*0.1), 'spot').flat_err.sum()/pan.flat_err.sum()))
print('corr(spot, |err|) pearson %.3f spearman %.3f' % (np.corrcoef(pan.spot, pan.abs_err)[0,1], pan[['spot','abs_err']].corr(method='spearman').iloc[0,1]))
# hfq MAE decomposition
pan['hfq_err2'] = (pan.adjusted * pan.multiple - pan.target_hfq).abs()
pan['flat_hfq_err2'] = (pan.adjusted - pan.target_hfq).abs()
print('hfq err mean %.3f flat %.3f' % (pan.hfq_err2.mean(), pan.flat_hfq_err2.mean()))
print('top 10%% adjusted stocks share hfq error: %.3f' % (pan.nlargest(int(len(pan)*0.1), 'adjusted').hfq_err2.sum()/pan.hfq_err2.sum()))
print('top 10%% adjusted stocks share flat hfq error: %.3f' % (pan.nlargest(int(len(pan)*0.1), 'adjusted').flat_hfq_err2.sum()/pan.flat_hfq_err2.sum()))
print('hfq top contributors:')
for _, r in pan.sort_values('hfq_err2', ascending=False).head(8).iterrows():
    print('  %-10s %-8s %s adj %9.2f pred %9.2f act %9.2f err %8.2f share %.3f' % (r.code, r.track, r.origin, r.adjusted, r.adjusted*r.multiple, r.target_hfq, r.hfq_err2, r.hfq_err2/pan.hfq_err2.sum()))

print('\n=== oracle bounds ===')
res = {}
# 1. ex-post best global constant multiple k: weighted median of realized/spot with weights spot
ratio = (pan.realized/pan.spot).values
k_yuan = wmedian(ratio, pan.spot.values)
k_hfq = wmedian((pan.target_hfq/pan.adjusted).values, pan.adjusted.values)
k_mean = float(np.median(ratio))
for name, k in [('k_yuan_wmed', k_yuan), ('k_hfq_wmed', k_hfq), ('k_median', k_mean), ('k_mean', float(ratio.mean()))]:
    m = metrics(pan.assign(pred=pan.spot*k), 'pred')
    mh = float(np.mean(np.abs(pan.adjusted*k - pan.target_hfq)))
    print('%-12s k=%.4f  MAE_yuan=%7.3f (flat %7.3f, ratio %.3f) MAPE=%.4f  MAE_hfq=%7.2f (flat %7.2f, ratio %.3f)' % (
        name, k, m['mae_yuan'], metrics(pan,'spot')['mae_yuan'], m['mae_yuan']/metrics(pan,'spot')['mae_yuan'], m['mape'], mh, pan.flat_hfq_err2.mean(), mh/pan.flat_hfq_err2.mean()))
    res[name] = (k, m['mae_yuan'], mh, m['mape'])
# 2. ex-post per-track constant: weighted median per track
def wmed_track(df, ratio_col, w_col, target, w_target):
    pred = np.zeros(len(df))
    for tr, idx in df.groupby('track').groups.items():
        sub = df.loc[idx]
        k = wmedian(sub[ratio_col], sub[w_col])
        pred[df.index.get_indexer(idx)] = sub[w_target].values * k if w_target == 'spot' else sub[w_target].values * k
    return pred
# yuan: per-track weighted median of realized/spot weighted by spot
pred_y = pd.Series(index=pan.index, dtype=float)
for tr, sub in pan.groupby('track'):
    k = wmedian((sub.realized/sub.spot).values, sub.spot.values)
    pred_y.loc[sub.index] = (sub.spot * k).values
m = metrics(pan.assign(pred=pred_y), 'pred')
mh = float(np.mean(np.abs(pan.adjusted * (pred_y/pan.spot).values - pan.target_hfq)))
print('per-track oracle (yuan wmed)  MAE_yuan=%7.3f ratio_vs_flat=%.3f MAPE=%.4f MAE_hfq=%7.2f' % (m['mae_yuan'], m['mae_yuan']/metrics(pan,'spot')['mae_yuan'], m['mape'], mh))
# per-track oracle on hfq
pred_h = pd.Series(index=pan.index, dtype=float)
for tr, sub in pan.groupby('track'):
    k = wmedian((sub.target_hfq/sub.adjusted).values, sub.adjusted.values)
    pred_h.loc[sub.index] = (sub.adjusted * k).values
mh_h = float(np.mean(np.abs(pred_h - pan.target_hfq)))
print('per-track oracle (hfq wmed)   MAE_hfq=%7.2f ratio_vs_flat=%.3f' % (mh_h, mh_h/pan.flat_hfq_err2.mean()))
# 3. per-track + per-origin-year oracle (knows track-year median ex-post) - upper bound of any track/time model
pan['ty'] = pan.track + '|' + pan.origin.str[:4]
pred_ty = pd.Series(index=pan.index, dtype=float)
for tr, sub in pan.groupby('ty'):
    k = wmedian((sub.realized/sub.spot).values, sub.spot.values)
    pred_ty.loc[sub.index] = (sub.spot * k).values
if pred_ty.isna().any():
    fallback = pred_y.copy()
    pred_ty = pred_ty.fillna(fallback)
m = metrics(pan.assign(pred=pred_ty), 'pred')
print('per-track-year oracle          MAE_yuan=%7.3f ratio_vs_flat=%.3f MAPE=%.4f' % (m['mae_yuan'], m['mae_yuan']/metrics(pan,'spot')['mae_yuan'], m['mape']))
# 4. oracle: perfect knowledge of realized market return? per-origin (quarter) global constant
pred_q = pd.Series(index=pan.index, dtype=float)
for mo, sub in pan.groupby('origin_m'):
    k = wmedian((sub.realized/sub.spot).values, sub.spot.values)
    pred_q.loc[sub.index] = (sub.spot * k).values
m = metrics(pan.assign(pred=pred_q), 'pred')
print('per-origin-quarter oracle      MAE_yuan=%7.3f ratio_vs_flat=%.3f MAPE=%.4f' % (m['mae_yuan'], m['mae_yuan']/metrics(pan,'spot')['mae_yuan'], m['mape']))
# 5. oracle per-stock ex-post median (same stock's other cohorts? no) -> trivial 0. Report residual dispersion within track
within = []
for tr, sub in pan.groupby('track'):
    if len(sub) >= 10:
        within.append(sub.ret.std())
print('median within-track 3y return std: %.3f (cross-sectional); mean abs dev from track median: %.3f' % (np.median(within), np.median([np.mean(np.abs(sub.ret - sub.ret.median())) for tr, sub in pan.groupby('track') if len(sub) >= 10])))
# 6. perfect foresight of market index return (weighted): each stock's return = its beta? skip
# 7. oracle: actual realized sector return equal weighted average per quarter, applied to all stocks in track
# 8. "best single stock-level feature" upper bound: use actual return of stock's track in the SAME cohort (that's per-track-year oracle above)
# 9. Oracle: perfect knowledge of stock's own 3y return is 0 error (trivial)
# 10. Best constant per stock across its cohorts (ex-post stock median return factor): predict realized_i ~ spot_i * median_ratio_i -> uses future of same stock's other cohorts (look-ahead oracle)
pred_s = pd.Series(index=pan.index, dtype=float)
for code, sub in pan.groupby('code'):
    k = wmedian((sub.realized/sub.spot).values, sub.spot.values)
    pred_s.loc[sub.index] = (sub.spot * k).values
m = metrics(pan.assign(pred=pred_s), 'pred')
print('per-stock oracle (other cohorts) MAE_yuan=%7.3f ratio_vs_flat=%.3f MAPE=%.4f' % (m['mae_yuan'], m['mae_yuan']/metrics(pan,'spot')['mae_yuan'], m['mape']))

print('\n=== 10x target arithmetic ===')
cur_y = metrics(pan,'forecast')['mae_yuan']; flat_y = metrics(pan,'spot')['mae_yuan']
cur_h = pan.hfq_err2.mean(); flat_h = pan.flat_hfq_err2.mean()
cur_mape = metrics(pan,'forecast')['mape']; flat_mape = metrics(pan,'spot')['mape']
print('current vs flat: MAE_yuan %.3f -> 10x = %.3f (vs flat 10x = %.3f); MAE_hfq %.2f -> 10x = %.2f (vs flat 10x = %.2f); MAPE %.1f%% -> 10x = %.2f%% (vs flat 10x %.2f%%)' % (
    cur_y, cur_y/10, flat_y/10, cur_h, cur_h/10, flat_h/10, cur_mape*100, cur_mape*10, flat_mape*10))
print('best ex-post global constant: MAE_yuan %.3f (%.2fx flat), MAPE %.1f%%; per-track oracle %.3f (%.2fx flat), MAPE %.1f%%' % (
    res['k_yuan_wmed'][1], res['k_yuan_wmed'][1]/flat_y, res['k_yuan_wmed'][3]*100, m['mae_yuan'] if False else float(metrics(pan.assign(pred=pred_y),'pred')['mae_yuan']), float(metrics(pan.assign(pred=pred_y),'pred')['mae_yuan'])/flat_y, float(metrics(pan.assign(pred=pred_y),'pred')['mape'])*100))

print('\n=== by target year (model vs flat) ===')
pan['tyear'] = pan.target.str[:4].astype(int)
for y, sub in pan.groupby('tyear'):
    print('target %d n=%3d  yuan MAE model %7.2f flat %7.2f ratio %.3f | hfq MAE model %7.2f flat %7.2f ratio %.3f | MAPE model %.3f flat %.3f' % (
        y, len(sub), sub.abs_err.mean(), sub.flat_err.mean(), sub.abs_err.mean()/sub.flat_err.mean(),
        sub.hfq_err2.mean(), sub.flat_hfq_err2.mean(), sub.hfq_err2.mean()/sub.flat_hfq_err2.mean(),
        sub.abs_err.div(sub.spot).mean(), sub.flat_err.div(sub.spot).mean()))
print('\n=== by track: model vs flat (yuan), worst 10 and best 10 ===')
tr = pan.groupby('track').agg(n=('code','size'), mae=('abs_err','mean'), flat=('flat_err','mean'), mape=('abs_err', lambda s: float(np.mean(s/pan.loc[s.index,'spot']))), fmape=('flat_err', lambda s: float(np.mean(s/pan.loc[s.index,'spot']))), mh=('hfq_err2','mean'), fh=('flat_hfq_err2','mean'))
tr['ratio'] = tr.mae/tr.flat
print(tr.sort_values('ratio', ascending=False).round(3).to_string())
