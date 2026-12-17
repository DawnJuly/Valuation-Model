import sys, json
from pathlib import Path
import numpy as np, pandas as pd
sys.stdout.reconfigure(encoding='utf-8')
OUT = Path(r'D:/AI/DSH-File/_work/scripts/forecast/out'); D = Path(r'D:/Files/02_Projects/Valuation-Model/share-finance/投资模型/数据')
res = pd.read_pickle(OUT / 'wf_predictions.pkl'); live = pd.read_csv(D / '三年价格预测.csv')
live['mult'] = live['三年目标折合起点元']/live['起点收盘']; u = live[live['采用方法']!='平价基准']
print('corrected stats: n=%d mean=%.3f median=%.3f; mult>1.2: %d; >1.5: %d' % (len(u), u.mult.mean(), u.mult.median(), (u.mult>1.2).sum(), (u.mult>1.5).sum()))
print('live overall: mean mult %.3f median %.3f' % (live.mult.mean(), live.mult.median()), 'mtime', pd.Timestamp(Path(D/'三年价格预测.csv').stat().st_mtime, unit='s', tz='UTC').tz_convert('Asia/Shanghai'))
d=res[res.origin>='2022-03-31'].copy(); d['ae_flat']=d.spot*abs(1-d.ratio_real); d['ae_repo']=d.spot*abs(d.repo-d.ratio_real)
print('\n2022+ by use_candidate:')
for k,g in d.groupby('use_candidate'):
    print(' cand=%s n=%d flat_mae=%.2f repo_mae=%.2f mean_ratio_real=%.3f mean_repo=%.3f bias_repo=%.3f' % (k,len(g),g.ae_flat.mean(),g.ae_repo.mean(),g.ratio_real.mean(),g.repo.mean(),(g.repo-g.ratio_real).mean()))
print('\n2022+ repo bias by price bucket:')
d['pb_bucket']=pd.cut(d.spot,[0,20,50,100,10000],labels=['<20','20-50','50-100','>100'])
for k,g in d.groupby('pb_bucket',observed=True):
    print(' spot %-7s n=%3d flat_mae=%6.2f repo_mae=%6.2f mean_repo=%.3f mean_ratio_real=%.3f bias=%.3f' % (k,len(g),g.ae_flat.mean(),g.ae_repo.mean(),g.repo.mean(),g.ratio_real.mean(),(g.repo-g.ratio_real).mean()))
print('\nMAPE flat/repo: all %.3f/%.3f ; 2022+ %.3f/%.3f' % (np.mean(np.abs(1-res.ratio_real)/res.ratio_real), np.mean(np.abs(res.repo-res.ratio_real)/res.ratio_real), np.mean(np.abs(1-d.ratio_real)/d.ratio_real), np.mean(np.abs(d.repo-d.ratio_real)/d.ratio_real)))
print('mean spot 2022+: %.2f ; all: %.2f' % (d.spot.mean(), res.spot.mean()))
# oracle on full 1994 for hfq & yuan (track x origin) - recompute from allp
pan = pd.read_pickle(OUT / 'panel_features.pkl')
for stat in ['median','mean']:
    o=[]
    for (t,org),g in pan.groupby(['track','origin']): o.append(g.assign(f=(g.ratio_real.median() if stat=='median' else g.ratio_real.mean())-g.ratio_real))
    o=pd.concat(o); print('full1994 oracle %s: yuan %.2f hfq %.2f' % (stat, (o.spot*abs(o.f)).mean(), (o.adjusted*abs(o.f)).mean()))
# per-period repo vs flat
print('\nper-origin (2022+): origin, n, flat_mae, repo_mae, cand_share')
for org,g in d.groupby('origin'):
    print(' %s n=%3d flat=%.2f repo=%.2f cand=%.0f%%' % (org,len(g),g.ae_flat.mean(),g.ae_repo.mean(),100*g.use_candidate.mean()))
# drift values in repo for 2022 origins
print('\nrepo multiple by origin 2022+:')
for org,g in res[res.origin>='2022-03-31'].groupby('origin'):
    print(' %s mean_mult=%.3f mean_drift=%.3f' % (org,g.repo.mean(),g.drift.mean()))
