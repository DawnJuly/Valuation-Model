import sys
from pathlib import Path
import numpy as np, pandas as pd
sys.stdout.reconfigure(encoding='utf-8')
D = Path(r'D:/Files/02_Projects/Valuation-Model/share-finance/投资模型/数据')
bt = pd.read_csv(D / '三年价格回测.csv', encoding='utf-8-sig')
print(list(bt.columns)); print(len(bt))
bt['y']=bt['终点'].str[:4].astype(int); bt['oy']=bt['起点'].str[:4].astype(int)
for lbl, sub in [('all', bt), ('2022+origin', bt[bt['起点']>='2022-03-31']), ('t2025', bt[bt.y==2025]), ('t2026', bt[bt.y==2026])]:
    print(lbl, 'n=%d modelMAE=%.4f flatMAE=%.4f ratio=%.3f' % (len(sub), sub['模型绝对误差'].mean(), sub['平价基准绝对误差'].mean(), sub['模型绝对误差'].mean()/sub['平价基准绝对误差'].mean()))
print('cols tail:', [c for c in bt.columns if '修正' in c or '后复权' in c])
# model vs persistent-candidate error
if '持续采用估值修正的误差' in bt.columns:
    print('persistent candidate MAE all=%.4f; 2022+=%.4f' % (bt['持续采用估值修正的误差'].mean(), bt[bt['起点']>='2022-03-31']['持续采用估值修正的误差'].mean()))
print('\norigin counts 2022+:'); print(bt[bt['起点']>='2022-03-31'].groupby('起点').size().to_dict())
