"""Oracle variants: reconcile 11.34 / 17.2 / 204."""
import sys
from pathlib import Path
import numpy as np, pandas as pd
sys.stdout.reconfigure(encoding='utf-8')
OUT = Path(r'D:/AI/DSH-File/_work/scripts/forecast/out')
pan = pd.read_pickle(OUT / 'panel_features.pkl')
N = len(pan)
def show(label, r):
    ey = pan.spot.to_numpy() * np.abs(r - pan.ratio_real.to_numpy())
    eh = pan.adjusted.to_numpy() * np.abs(r - pan.ratio_real.to_numpy())
    print('  %-46s yuan %7.3f (%.3fx)  hfq %7.2f (%.3fx)' % (label, ey.mean(), ey.mean()/31.75, eh.mean(), eh.mean()/262.17))
show('flat', np.ones(N))
g = pan.groupby(['track', 'origin_m'])['ratio_real']
for name, s in [('track x origin  median(ratio)', g.transform('median')),
                ('track x origin  mean(ratio)', g.transform('mean')),
                ('track x origin  exp(median(log ratio))', g.transform(lambda x: np.exp(np.median(np.log(x))))),
                ('track x origin  exp(mean(log ratio))', g.transform(lambda x: np.exp(np.mean(np.log(x))))) ]:
    show(name, s.to_numpy())
# per-track x origin, hfq-ratio (same) vs hfq-price targets
g2 = pan.groupby(['track', 'origin_m'])['y']
show('track x origin  exp(median(y)) [same as med log]', np.exp(g2.transform('median')).to_numpy())
# origin-only variants
go = pan.groupby('origin_m')['ratio_real']
show('origin median(ratio)', go.transform('median').to_numpy())
show('origin mean(ratio)', go.transform('mean').to_numpy())
# track x target-year
gt = pan.groupby(['track', 'target_year'])['ratio_real']
show('track x target-year median(ratio)', gt.transform('median').to_numpy())
# additive FE track x origin + code, using mean log (not median)
pan['lr'] = np.log(pan.ratio_real)
pred = np.zeros(N)
for it in range(30):
    for keys in [['track', 'origin_m'], ['code']]:
        tmp = pan.lr.to_numpy() - pred
        s = pd.Series(tmp).groupby([pan[k] for k in keys]).transform('mean').to_numpy()
        pred = pred + s
    pred -= pred.mean()
show('track x origin + code additive FE (mean log)', np.exp(pred))
# track x origin FE only (mean log)
pred = np.zeros(N)
for it in range(30):
    tmp = pan.lr.to_numpy() - pred
    s = pd.Series(tmp).groupby([pan[k] for k in ['track', 'origin_m']]).transform('mean').to_numpy()
    pred = pred + s
    pred -= pred.mean()
show('track x origin additive FE (mean log)', np.exp(pred))
# per origin x track where each cell's forecast = median of *realized price* / spot? same ratio
