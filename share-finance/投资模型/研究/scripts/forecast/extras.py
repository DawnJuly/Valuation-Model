"""10x feasibility extras: concentration, additive-FE oracles, residual dispersion, required precision."""
import sys
from pathlib import Path
import numpy as np, pandas as pd
sys.stdout.reconfigure(encoding='utf-8')
OUT = Path(r'D:/AI/DSH-File/_work/scripts/forecast/out')
pan = pd.read_pickle(OUT / 'panel_features.pkl')
pan['target_year'] = pan['target'].str[:4].astype(int)
N = len(pan)

def mae_from_ratio(r):
    return float(np.mean(pan.spot.to_numpy() * np.abs(r - pan.ratio_real.to_numpy())))
def hmae_from_ratio(r):
    return float(np.mean(pan.adjusted.to_numpy() * np.abs(r - pan.ratio_real.to_numpy())))

# --- concentration of flat error ---
pan['flat_err_y'] = pan.spot * np.abs(1 - pan.ratio_real)
pan['flat_err_h'] = pan.adjusted * np.abs(1 - pan.ratio_real)
tot = pan.flat_err_y.sum()
print('flat total yuan error %.1f  mean %.3f  -> 10x target total %.1f / MAE %.3f' % (tot, tot/N, tot/10, tot/10/N))
byc = pan.groupby('code').agg(err=('flat_err_y', 'sum'), n=('code', 'size'), mae=('flat_err_y', 'mean'), price=('spot', 'median')).sort_values('err', ascending=False)
byc['share'] = byc.err / tot
byc['cum'] = byc.share.cumsum()
byc['contrib_mae'] = byc.err / N
print('\ntop-12 stocks by flat error contribution (all 1994):')
print(byc.head(12).round(3).to_string())
print('cum share top1/3/5/10/20: ', [round(byc.share.head(k).sum(), 3) for k in (1,3,5,10,20)])
print('top10 codes contrib to MAE: %.2f yuan (10x target total MAE <= %.2f)' % (byc.head(10).contrib_mae.sum(), tot/10/N))

# --- oracles (log-ratio additive FE) ---
pan['lr'] = np.log(pan.ratio_real)
def fe_oracle(keys_list, label):
    # additive FE in log ratio: sum of group means, iterative demeaning (2-way), using medians for robustness
    pred = np.zeros(N)
    for keys in keys_list:
        m = pan.groupby(keys)['lr'].transform('median')
        pred = pred + m
    # crude additive: subtract overlaps; use iterative backfitting
    resid = pan.lr.to_numpy() - pred.to_numpy()
    # backfit 20 iterations
    pred = np.zeros(N)
    for it in range(30):
        for keys in keys_list:
            tmp = pan.lr.to_numpy() - pred
            s = pd.Series(tmp).groupby([pan[k] for k in keys]).transform('median').to_numpy()
            pred = pred + s
        # center
        pred -= np.median(pred)
    r = np.exp(pred)
    print('  %-42s MAE_yuan %7.3f (%.3fx flat)  hfq %7.2f (%.3fx)  rstd=%.3f' % (label, mae_from_ratio(r), mae_from_ratio(r)/31.75, hmae_from_ratio(r), hmae_from_ratio(r)/262.17, np.std(pan.lr.to_numpy()-pred)))
    return r

print('\nOracles (in-sample, perfect foresight of group future medians; log-ratio additive):')
base = np.ones(N)
print('  %-42s MAE_yuan %7.3f (%.3fx flat)  hfq %7.2f (%.3fx)' % ('flat (ratio=1)', mae_from_ratio(base), 1.0, hmae_from_ratio(base), 1.0))
fe_oracle([['origin_m']], 'origin FE')
fe_oracle([['track', 'origin_m']], 'track x origin FE')
fe_oracle([['track', 'origin_m'], ['code']], 'track x origin + stock FE')
fe_oracle([['track', 'origin_m'], ['code'], ['target_year']], 'track x origin + stock + target-year FE')
fe_oracle([['track', 'origin_m'], ['code'], ['origin_m', 'size_dec']], 'track x origin + stock + size x origin FE') if False else None
# residual dispersion after track x origin + stock FE
pred = np.zeros(N)
for it in range(30):
    for keys in [['track', 'origin_m'], ['code']]:
        tmp = pan.lr.to_numpy() - pred
        s = pd.Series(tmp).groupby([pan[k] for k in keys]).transform('median').to_numpy()
        pred = pred + s
    pred -= np.median(pred)
resid = pan.lr.to_numpy() - pred
print('\nafter track x origin + stock median FE: residual log-ratio std %.3f, MAD %.3f, IQR %.3f' % (np.std(resid), np.mean(np.abs(resid - np.median(resid))), np.percentile(resid,75)-np.percentile(resid,25)))
print('realized log-ratio: mean %.3f std %.3f' % (pan.lr.mean(), pan.lr.std()))
# required precision: MAE target 3.71 and 3.18
for tgt in (3.71, 3.175):
    print('\n10x target MAE_yuan = %.3f: mean |ratio_hat-ratio| weighted by spot must be %.4f ; in return terms with mean spot %.1f -> avg |ratio err| %.3f (=%.1f%% of typical ratio %.2f)' % (tgt, tgt/np.mean(pan.spot), np.mean(pan.spot), tgt/np.mean(pan.spot), 100*tgt/np.mean(pan.spot), pan.ratio_real.median()))
    # implied variance explained: if residual log std sigma, approximate MAE ~ mean(spot)*mean(ratio)*0.8*sigma
    # solve sigma s.t. mean(spot)*mean(ratio)*0.8*sigma = tgt
    print('   approximate residual log-std needed: %.3f (current realized log-ratio std %.3f; track x origin + stock residual std %.3f)' % (tgt/(np.mean(pan.spot)*pan.ratio_real.mean()*0.8), pan.lr.std(), np.std(resid)))

# --- error by price bucket / by target year / by origin for repo vs flat ---
print('\nby origin: flat/repo MAE, repo multiple mean, candidate share:')
g = pan.groupby('origin')
o = pd.DataFrame({'n': g.size(), 'flat': g.apply(lambda d: np.mean(d.spot*np.abs(1-d.ratio_real)), include_groups=False), 'repo': g.apply(lambda d: np.mean(d.spot*np.abs(d.multiple-d.ratio_real)), include_groups=False), 'cand_share': g['use_candidate'].mean(), 'mult_mean': g['multiple'].mean(), 'med_ret': g['ratio_real'].median(), 'mean_ret': g['ret'].mean()})
print(o[o.index >= '2020-03-31'].round(3).to_string())
print('\nby target year:')
ty = pan.groupby('target_year')
print(pd.DataFrame({'n': ty.size(), 'flat': ty.apply(lambda d: np.mean(d.spot*np.abs(1-d.ratio_real)), include_groups=False), 'repo': ty.apply(lambda d: np.mean(d.spot*np.abs(d.multiple-d.ratio_real)), include_groups=False), 'mean_ret': ty['ret'].mean(), 'med_ret': ty['ratio_real'].median()}).round(3).to_string())
