"""Oracle bounds: perfect-foresight cross-sectional medians at various information sets (unweighted MAE = repo metric)."""
import sys
import numpy as np, pandas as pd
from pathlib import Path
sys.stdout.reconfigure(encoding='utf-8')
OUT = Path(r'D:/AI/DSH-File/_work/scripts/forecast/out')
pan = pd.read_pickle(OUT / 'panel_features.pkl')
pan['target_year'] = pan['target'].str[:4].astype(int)
def mae(df, col):
    return float(np.mean(np.abs(df[col] - df['realized'])))
def hmae(df, col):
    return float(np.mean(np.abs(df[col] - df['target_hfq'])))
def sumtab(name, sub):
    print('\n==', name, 'rows', len(sub), 'origins', sub.origin.nunique(), 'codes', sub.code.nunique())
    res = {'flat': mae(sub, 'spot'), 'repo': mae(sub, 'forecast')}
    def oracle(keys, label):
        med = sub.groupby(keys)['ratio_real'].transform('median')
        res[label] = float(np.mean(np.abs(sub['spot'] * med - sub['realized'])))
        med_h = sub.groupby(keys)['y'].transform('median')
        res[label + '_hfq'] = float(np.mean(np.abs(sub['adjusted'] * np.exp(med_h) - sub['target_hfq'])))
    oracle(['origin_m'], 'oracle_origin')
    oracle(['target_year'], 'oracle_targetyear')
    oracle(['track'], 'oracle_track')
    oracle(['track', 'origin_m'], 'oracle_track_origin')
    oracle(['track', 'target_year'], 'oracle_track_targetyear')
    oracle(['code'], 'oracle_stock')
    # leave-one-out stock median (uses other cohorts of same stock)
    med_loo = sub.groupby('code')['ratio_real'].transform(lambda s: s.median())
    res['oracle_stock_loo'] = float(np.mean(np.abs(sub['spot'] * med_loo - sub['realized'])))
    k = np.mean(sub['ratio_real']); res['const_mean'] = float(np.mean(np.abs(sub['spot'] * k - sub['realized'])))
    km = sub['ratio_real'].median(); res['const_median'] = float(np.mean(np.abs(sub['spot'] * km - sub['realized'])))
    for k2, v in res.items():
        print('  %-26s %8.3f  (%.3fx flat)' % (k2, v, v / res['flat']))
    return res
sumtab('all 1994', pan)
sumtab('2022+ (target>=2024-03)', pan[pan.origin >= '2022-03'])
sumtab('target=2025', pan[pan.target_year == 2025])
sumtab('target=2026', pan[pan.target_year == 2026])
sub = pan[pan.origin >= '2022-03'].copy()
sub['err'] = np.abs(sub['spot'] - sub['realized'])
sub['share'] = sub['err'] / sub['err'].sum()
print('\ntop codes by flat error share 2022+:')
print(sub.groupby('code')['share'].sum().sort_values(ascending=False).head(8).to_string())
print('\norigin-level mean_ret (equal-wt) / median ratio / flat MAE:')
g = pan.groupby('origin')
print(pd.DataFrame({'n': g.size(), 'mean_ret': g['ret'].mean(), 'med_ratio': g['ratio_real'].median(), 'flat_mae': g.apply(lambda d: mae(d, 'spot'), include_groups=False), 'repo_mae': g.apply(lambda d: mae(d, 'forecast'), include_groups=False)}).round(3).to_string())
