import sys
from pathlib import Path
import numpy as np, pandas as pd
sys.stdout.reconfigure(encoding='utf-8')
OUT = Path(r'D:/AI/DSH-File/_work/scripts/forecast/out')
pan = pd.read_pickle(OUT / 'panel_features.pkl')
pan['target_year'] = pan['target'].str[:4].astype(int)
N = len(pan)
def show(label, r):
    ey = pan.spot.to_numpy() * np.abs(r - pan.ratio_real.to_numpy())
    eh = pan.adjusted.to_numpy() * np.abs(r - pan.ratio_real.to_numpy())
    print('  %-52s yuan %7.3f  hfq %7.2f' % (label, ey.mean(), eh.mean()))
# direct target_hfq forecasts
for keys in [['track', 'origin_m'], ['track', 'target_year'], ['track', 'origin_m', 'cost']]:
    if any(k == 'cost' for k in keys):
        continue
    g = pan.groupby(keys)['target_hfq']
    for agg in ['median', 'mean']:
        predh = g.transform(agg).to_numpy()
        eh = np.mean(np.abs(predh - pan.target_hfq.to_numpy()))
        print('  hfq target directly: %-30s %-6s hfq %7.2f  (0.%03dx)' % ('+'.join(keys), agg, eh, round(eh/262.17*1000)))
# ratio mean/median per track x target_year
g = pan.groupby(['track', 'target_year'])['ratio_real']
for agg in ['median', 'mean']:
    show('track x target_year %s(ratio)' % agg, g.transform(agg).to_numpy())
# additive FE (mean log) track x origin + target_year? computed before
pan['lr'] = np.log(pan.ratio_real)
for label, keys_list in [('track x origin + target_year (mean log)', [['track','origin_m'],['target_year']]),
                          ('track x origin + price-decile x origin (mean log)', [['track','origin_m'],['origin_m','pd']])]:
    if 'pd' in str(keys_list):
        pan['pd'] = pan.groupby('origin_m')['spot'].transform(lambda s: pd.qcut(s.rank(method='first'), 5, labels=False))
    pred = np.zeros(N)
    for it in range(40):
        for keys in keys_list:
            tmp = pan.lr.to_numpy() - pred
            s = pd.Series(tmp).groupby([pan[k] for k in keys]).transform('mean').to_numpy()
            pred = pred + s
        pred -= pred.mean()
    show(label, np.exp(pred))
# within-cell: track x origin + stock FE (mean log) on hfq & yuan
pred = np.zeros(N)
for it in range(40):
    for keys in [['track','origin_m'],['code']]:
        tmp = pan.lr.to_numpy() - pred
        s = pd.Series(tmp).groupby([pan[k] for k in keys]).transform('mean').to_numpy()
        pred = pred + s
    pred -= pred.mean()
show('track x origin + stock additive FE (mean log)', np.exp(pred))
# perfect cell mean with stock effect: ratio = track-origin mean ratio * (stock mean deviation)
