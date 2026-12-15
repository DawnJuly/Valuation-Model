# -*- coding: utf-8 -*-
"""Demonstrate that update_prices_and_scores recomputes fair_m for PB/PE only, not PS/FCF.
Edits sector assumptions in a deep copy; compares fair_plo/phi/factor6 before vs after.
"""
import copy, json, sys
from pathlib import Path
sys.path.insert(0, 'D:/Files/06_财报/a_share_finance/投资模型/代码')
from refresh_prices import update_prices_and_scores, ago
from datetime import date

MODEL = Path('D:/Files/06_财报/a_share_finance/投资模型/数据/model.json')
d = json.loads(MODEL.read_text(encoding='utf-8'))
cut = ago(date.fromisoformat(d['asof']), 5).isoformat()

def snap(data, codes):
    return {s['code']: (s['name'], s['sector'], s['fair_plo'], s['fair_phi'], s['factor6']) for s in data['stocks'] if s['code'] in codes}

# target stocks: 创新药 (PS), 中药 (FCF), 食品饮料 (PE control), 银行 (PB control)
codes = [s['code'] for s in d['stocks'] if s['sector'] in ('创新药', '中药', '食品饮料', '银行')]
base = {c: (s['name'], s['sector'], round(s['fair_plo'], 4), round(s['fair_phi'], 4), s['factor6']) for c in codes for s in d['stocks'] if s['code'] == c}

# ---- case 1: raise r/g for 中药 (FCF) and 创新药 (PS); raise r for 食品饮料 (PE) and 银行 (PB)
m = copy.deepcopy(d)
m['sectors']['中药'] = ['FCF', 0.125, 0.165, 0.03, 0.04] + m['sectors']['中药'][5:]
print('before 中药 params:', d['sectors']['中药'][:5], '-> after:', m['sectors']['中药'][:5])
m['sectors']['创新药'] = ['PS', 0.16, 0.22, 0.03, 0.05] + m['sectors']['创新药'][5:]
print('before 创新药 params:', d['sectors']['创新药'][:5], '-> after:', m['sectors']['创新药'][:5])
m['sectors']['食品饮料'] = ['PE', 0.10, 0.14] + m['sectors']['食品饮料'][3:]
print('before 食品饮料 params:', d['sectors']['食品饮料'][:5], '-> after:', m['sectors']['食品饮料'][:5])
m['sectors']['银行'] = ['PB', 0.10, 0.14] + m['sectors']['银行'][3:]
print('before 银行 params:', d['sectors']['银行'][:5], '-> after:', m['sectors']['银行'][:5])
# also change innov assumptions
print('innov before:', m.get('innov_margin'), m.get('innov_growth'), 'after -> [0.15,0.28],[0.10,0.25]')
m['innov_margin'] = [0.15, 0.28]; m['innov_growth'] = [0.10, 0.25]

update_prices_and_scores(m, cut)
print('\n%-10s %-6s %-10s | %-28s | %-28s | changed' % ('name', 'sector', 'code', 'fair before (lo,hi) f6', 'fair after (lo,hi) f6'))
for c in codes:
    b = base[c]; s = next(x for x in m['stocks'] if x['code'] == c)
    if s['fair_plo'] is None: print('None fair for', c, s['sector'], 'pb', s['pb'], 'pe', s['pe'], 'hist', s['history_applied'])
    a = (round(s['fair_plo'], 4) if s['fair_plo'] is not None else None, round(s['fair_phi'], 4) if s['fair_phi'] is not None else None, s['factor6'])
    ch = (a != b[2:])
    print('%-10s %-6s %-10s | %-28s | %-28s | %s' % (b[0], b[1], c, str(b[2:]), str(a), 'CHANGED' if ch else 'same'))