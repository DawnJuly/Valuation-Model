import sys, json
from pathlib import Path
import numpy as np, pandas as pd
sys.stdout.reconfigure(encoding='utf-8')
OUT = Path(r'D:/AI/DSH-File/_work/scripts/forecast/out'); D = Path(r'D:/Files/02_Projects/Valuation-Model/share-finance/投资模型/数据')
pan = pd.read_pickle(OUT / 'panel_features.pkl'); grid = pd.read_pickle(OUT / 'grid_predictions.pkl'); grid = grid.loc[:, ~grid.columns.duplicated()]
res = pd.read_pickle(OUT / 'wf_predictions.pkl')
print('panel pb stats:', pan.pb.describe().round(3).to_dict()); print('val_pb:', pan.val_pb.describe().round(3).to_dict()); print('logm:', pan.logm.describe().round(3).to_dict()); print('mom36:', pan.mom36.describe().round(3).to_dict())
print('corr(pb,val_pb)=', round(float(pan[['pb','val_pb']].dropna().corr().iloc[0,1]),3), 'corr(logm, ...)')
print()
fm = pd.read_csv(OUT / 'final_metrics.csv')
cols=[c for c in fm.columns if c in ('model','mae_allOOS','map_allOOS','mae_2022+','map_2022+','mae_t2025','map_t2025','mae_t2026','map_t2026','ic_allOOS','ic_2022+')]
print(fm[cols].head(8).to_string(index=False))
print()
live = pd.read_csv(D / '三年价格预测.csv')
live['mult'] = live['三年目标折合起点元']/live['起点收盘']
print('live methods:', live['采用方法'].value_counts().to_dict())
u = live[live['采用方法']!='平价基准'].sort_values('mult', ascending=False)
print('估值修正 n=',len(u), ' mult>1.5:', (u.mult>1.5).sum(), ' mult>1.2:', (u.mult>1.2).sum(), ' mult<0.9:', (u.mult<0.9).sum())
print(u[['代码','公司','赛道','起点收盘','三年目标折合起点元','mult']].head(12).to_string(index=False))
print('...'); print(u[['代码','公司','赛道','起点收盘','三年目标折合起点元','mult']].tail(6).to_string(index=False))
# flat vs repo hfq & mape detail
for lbl, sub in [('all', res), ('2022+', res[res.origin>='2022-03-31'])]:
    print(lbl, 'flat mape', round(float(np.mean(np.abs(sub.spot*1/sub.spot - sub.spot*sub.ratio_real/sub.spot))),3) if False else '', 'flat mae', round(float(np.mean(sub.spot*abs(1-sub.ratio_real))),3), 'repo mae', round(float(np.mean(sub.spot*abs(sub.repo-sub.ratio_real))),3), 'repo mean multiple', round(float(sub.repo.mean()),3), 'flat vs repo mape', round(float(np.mean(np.abs(1-sub.ratio_real))),3), round(float(np.mean(np.abs(sub.repo-sub.ratio_real)/sub.ratio_real)),3))
