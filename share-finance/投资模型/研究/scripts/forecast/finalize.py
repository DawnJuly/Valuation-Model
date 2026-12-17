"""Finalize: metrics, select, intervals, bootstrap, outputs. Numpy-only spearman."""
import sys, json
from pathlib import Path
import numpy as np, pandas as pd
sys.stdout.reconfigure(encoding='utf-8')
OUT = Path(r'D:/AI/DSH-File/_work/scripts/forecast/out')
D = Path(r'D:/Files/02_Projects/Valuation-Model/share-finance/投资模型/数据')
res = pd.read_pickle(OUT / 'wf_predictions.pkl')
m = json.loads((D / 'model.json').read_text('utf8'))
name = {s['code']: s['name'] for s in m['stocks']}
res['name'] = res['code'].map(name)
res['target_year'] = res['target'].str[:4].astype(int)

def rankdata(a):
    a = np.asarray(a, float)
    order = np.argsort(a, kind='mergesort')
    r = np.empty(len(a)); r[order] = np.arange(1, len(a) + 1)
    # average ties
    s = a[order]
    i = 0
    while i < len(s):
        j = i
        while j + 1 < len(s) and s[j + 1] == s[i]:
            j += 1
        if j > i:
            r[order[i:j + 1]] = (i + j + 2) / 2.0
        i = j + 1
    return r

def spearman(a, b):
    a = pd.Series(a).rank().to_numpy(); b = pd.Series(b).rank().to_numpy()
    if np.std(a) < 1e-12 or np.std(b) < 1e-12:
        return np.nan
    return float(np.corrcoef(a, b)[0, 1])

def mets(d, col):
    r = np.asarray(d[col], float); rr = d.ratio_real.to_numpy()
    spot = d.spot.to_numpy(); adj = d.adjusted.to_numpy()
    ey = spot * np.abs(r - rr); eh = adj * np.abs(r - rr)
    return dict(n=len(d), mae=float(ey.mean()), hfq=float(eh.mean()), mape=float(np.mean(np.abs(r / rr - 1))),
                medae=float(np.median(ey)), bias=float(np.mean(spot * (r - rr))), rmse=float(np.sqrt(np.mean(ey ** 2))),
                ic=spearman(r, rr), pear=float(np.corrcoef(r, rr)[0, 1]) if np.std(r) > 1e-12 else np.nan,
                top10=float(np.sort(ey)[-int(0.1 * len(d)):].sum() / ey.sum()))

# oracle per-track x origin (in-sample median ratio) for reference
g = res.groupby(['track', 'origin_m'])['ratio_real']
res['oracle_track_origin'] = g.transform('median')
res['oracle_origin'] = res.groupby('origin_m')['ratio_real'].transform('median')

cands = [c for c in res.columns if c not in ('code', 'name', 'track', 'origin', 'target', 'spot', 'forecast', 'realized', 'abs_err', 'flat_err', 'candidate_err', 'ratio', 'drift', 'candidate', 'use_candidate', 'multiple', 'adjusted', 'target_hfq', 'hfq_err', 'flat_hfq_err', 'origin_m', 'target_m', 'pe', 'pb', 'mcap', 'pe_med60', 'pb_med60', 'pe_n60', 'pb_n60', 'pe_pct60', 'pb_pct60', 'val_pe', 'val_pb', 'mom6', 'mom12', 'mom24', 'mom36', 'mom60', 'vol24', 'vol60', 'dd36', 'dd60', 'ma12gap', 'logm', 'family', 'mkt_pe', 'mkt_pb', 'mkt_pos_share', 'mkt_mom12', 'mkt_mom36', 'mkt_vol24', 'mkt_dd36', 'mkt_val_pe', 'mkt_val_pb', 'trk_pe', 'trk_mom36', 'trk_mom12', 'trk_val_pe', 'trk_val_pb', 'ret', 'y', 'ratio_real', 'pe_rel_mkt', 'pb_rel_mkt', 'rel_ret12', 'target_year', 'oracle_track_origin', 'oracle_origin')]
print('candidates:', len(cands))
subs = [('allOOS', res.origin >= '2020-03-31'), ('2021-03+', res.origin >= '2021-03-31'), ('2022-03+', res.origin >= '2022-03-31'), ('t2025', res.target_year == 2025), ('t2026', res.target_year == 2026)]
rows = []
for c in cands:
    row = {'model': c}
    for sn, sub in subs:
        mm = mets(res[sub], c)
        row['mae_' + sn] = mm['mae']; row['hfq_' + sn] = mm['hfq']; row['mape_' + sn] = mm['mape']; row['ic_' + sn] = mm['ic']
    rows.append(row)
tab = pd.DataFrame(rows)
tab.to_csv(OUT / 'final_metrics.csv', index=False)
cols = ['model', 'mae_allOOS', 'mae_2021-03+', 'mae_2022-03+', 'mae_t2025', 'mae_t2026', 'hfq_2022-03+', 'mape_2022-03+', 'ic_2022-03+']
print(tab.sort_values('mae_2022-03+')[cols].round(3).to_string(index=False))
print('\n--- allOOS sorted ---')
print(tab.sort_values('mae_allOOS')[['model', 'mae_allOOS', 'hfq_allOOS', 'mape_allOOS', 'ic_allOOS']].head(12).round(3).to_string(index=False))
