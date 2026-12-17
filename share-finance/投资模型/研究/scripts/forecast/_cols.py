import sys
from pathlib import Path
import pandas as pd, numpy as np
sys.stdout.reconfigure(encoding='utf-8')
OUT = Path(r'D:/AI/DSH-File/_work/scripts/forecast/out')
pan = pd.read_pickle(OUT / 'panel_features.pkl')
print(list(pan.columns))
print(pan[['code','origin','target','spot','realized','adjusted','target_hfq','y']].head(3).to_string())
print(len(pan))
