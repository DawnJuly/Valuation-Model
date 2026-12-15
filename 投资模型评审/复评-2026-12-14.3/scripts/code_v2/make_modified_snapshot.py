# -*- coding: utf-8 -*-
"""Build a snapshot with edited 中药/创新药 sector assumptions (r/g, innov params), rerun update_prices_and_scores, save to out/modified_snapshot.json."""
import copy, json, sys
from pathlib import Path
from datetime import date
sys.path.insert(0, 'D:/Files/06_财报/a_share_finance/投资模型/代码')
from refresh_prices import update_prices_and_scores, ago

ROOT = Path('D:/Files/06_财报/投资模型评审/复评-2026-12-14.3/scripts/code_v2')
d = json.loads(Path('D:/Files/06_财报/a_share_finance/投资模型/数据/model.json').read_text(encoding='utf-8'))
m = copy.deepcopy(d)
m['sectors']['中药'] = ['FCF', 0.125, 0.165, 0.03, 0.04] + m['sectors']['中药'][5:]
m['sectors']['创新药'] = ['PS', 0.16, 0.22, 0.03, 0.05] + m['sectors']['创新药'][5:]
m['innov_margin'] = [0.15, 0.28]; m['innov_growth'] = [0.10, 0.25]
update_prices_and_scores(m, ago(date.fromisoformat(m['asof']), 5).isoformat())
(ROOT/'out').mkdir(exist_ok=True)
(ROOT/'out'/'modified_snapshot.json').write_text(json.dumps(m, ensure_ascii=False, allow_nan=False), encoding='utf-8')
print('written out/modified_snapshot.json')
