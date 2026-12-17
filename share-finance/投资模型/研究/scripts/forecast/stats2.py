import sys
from pathlib import Path
import numpy as np, pandas as pd
sys.stdout.reconfigure(encoding='utf-8')
OUT = Path(r'D:/AI/DSH-File/_work/scripts/forecast/out')
p = pd.read_pickle(OUT/'panel_repo.pkl')
p['ret'] = p.realized/p.spot-1
print('origins:')
for mo, sub in p.groupby('origin_m'):
    print('%s n=%3d use_cand=%.2f mean_ret=%+.3f med_ret=%+.3f flat_mae=%7.2f repo_mae=%7.2f repo_bias=%+8.2f' % (
        sub.origin.iloc[0], len(sub), sub.use_candidate.mean(), sub.ret.mean(), sub.ret.median(),
        sub.flat_err.mean(), sub.abs_err.mean(), (sub.forecast-sub.realized).mean()))
print('\nfirst origin repo candidate on:', p[p.use_candidate].origin.min(), 'n candidate rows', p.use_candidate.sum())
print('rows with origin >= 2020-03:', (p.origin >= '2020-03').sum(), ' target>=2023-03:', (p.target>='2023-03').sum())
print('\nby target year flat MAE / repo MAE / MAPE flat / MAPE repo:')
for y, sub in p.groupby(p.target.str[:4]):
    print(y, len(sub), round(sub.flat_err.mean(),2), round(sub.abs_err.mean(),2), round((sub.flat_err/sub.spot).mean(),3), round((sub.abs_err/sub.spot).mean(),3), 'n_high(price>100)=', (sub.spot>100).sum())
