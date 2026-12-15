# -*- coding: utf-8 -*-
import json, sys
from pathlib import Path
base = Path(r'D:/Files/06_财报/投资模型评审/复评-2026-12-14.3/scripts/code_v2')
a = json.loads(Path('D:/Files/06_财报/a_share_finance/投资模型/数据/model.json').read_text(encoding='utf-8'))
b = json.loads((base / 'out/apply_on_v3.json').read_text(encoding='utf-8'))
print('model_version:', a.get('model_version'), '->', b.get('model_version'))
print('asof:', a.get('asof'), '->', b.get('asof'), '| period:', a['stocks'][0]['period'], '->', b['stocks'][0]['period'])
print('factor_ids:', a.get('factor_ids'), '->', b.get('factor_ids'))
print('\nfactors before/after:')
for i, (x, y) in enumerate(zip(a['factors'], b['factors'])):
    print(f'  pos{i} id={i if x is None else ""} | {x[0]} w={x[1]} -> {y[0]} w={y[1]}')
print('\nselected:', sum(s['selected'] for s in a['stocks']), '->', sum(s['selected'] for s in b['stocks']))
# per-sector selected change
from collections import Counter
ca = Counter(s['sector'] for s in a['stocks'] if s['selected']); cb = Counter(s['sector'] for s in b['stocks'] if s['selected'])
for sec in a['sectors']:
    if ca[sec] != cb[sec]: print(f'  {sec}: {ca[sec]} -> {cb[sec]}')
# top 10 before/after
for tag, d in (('before', a), ('after', b)):
    ss = sorted([s for s in d['stocks'] if s['selected']], key=lambda s: (-s['score'], s['code']))[:8]
    print(tag, 'top:', ', '.join(f"{s['name']} {s['score']:.2f}" for s in ss))
# leader premium/ttm changes
print('\nleaders premium/TTM changes:')
cnt = 0
for k in a['leaders']:
    la, lb = a['leaders'][k], b['leaders'][k]
    fields = ['ttm_first','ttm_second','ttm_period','ttm_premium','ttm_status','premium','premium_status','annual_premium']
    diff = [f for f in fields if la.get(f) != lb.get(f)]
    if diff:
        cnt += 1
        print(f'  {k}: ' + '; '.join(f'{f}: {la.get(f)!r}->{lb.get(f)!r}' for f in diff))
print('leader changed tracks:', cnt, '/', len(a['leaders']))
# stock-level changes in premium, factors
chg = Counter()
for sa, sb in zip(a['stocks'], b['stocks']):
    for f in ['premium', 'factor2', 'factor4', 'factor5', 'factor6', 'factor8', 'factor9', 'factor10', 'factor11', 'factor12']:
        if sa.get(f) != sb.get(f): chg[f] += 1
print('\nchanged stock fields:', dict(chg))
# companies whose selection changed
sa = {s['code']: s for s in a['stocks']}; sb = {s['code']: s for s in b['stocks']}
add = [sb[c]['name'] for c in sb if sb[c]['selected'] and not sa[c]['selected']]
drop = [sa[c]['name'] for c in sa if sa[c]['selected'] and not sb[c]['selected']]
print('added:', add)
print('dropped:', drop)
