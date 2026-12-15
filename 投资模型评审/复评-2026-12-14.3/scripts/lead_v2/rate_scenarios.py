# -*- coding: utf-8 -*-
"""Lead scenario: shift sector r/g and observe pool/top changes (PB/PE recomputed; PS/FCF unchanged by refresh tool)."""
import copy, json, sys
from pathlib import Path
from datetime import date
sys.path.insert(0, 'D:/Files/06_财报/a_share_finance/投资模型/代码')
from refresh_prices import update_prices_and_scores, ago

BASE = Path('D:/Files/06_财报/a_share_finance/投资模型/数据/model.json')
d = json.loads(BASE.read_text(encoding='utf-8'))
cut = ago(date.fromisoformat(d['asof']), 5).isoformat()

def run(label, fn):
    m = copy.deepcopy(d)
    fn(m)
    update_prices_and_scores(m, cut)
    sel = sorted((s for s in m['stocks'] if s['selected']), key=lambda s: s['global_rank'])
    top = [(s['name'], round(s['score'], 2), s['price_status'], round(s['factor6'], 1)) for s in sel[:8]]
    print(label, '| selected', len(sel), '| high', sum(1 for s in sel if s['price_status']=='高于区间'), '| top', top)
    return {s['code']: s for s in m['stocks']}, sel

base, bsel = run('baseline', lambda m: None)

def shift_r(sectors, delta):
    def f(m):
        for sec in sectors:
            row = m['sectors'][sec]
            row[1] = round(row[1] + delta, 4); row[2] = round(row[2] + delta, 4)
    return f

bank, bsel2 = run('bank r +1.5pct', shift_r(['银行'], 0.015))
ins, isel = run('insurance r +2.0pct', shift_r(['保险'], 0.02))
both, xsel = run('bank+insurance r up', lambda m: (shift_r(['银行'],0.015)(m), shift_r(['保险'],0.02)(m)))
allpe, asel = run('all sectors r +1.5pct (PB/PE only)', shift_r([k for k,v in d['sectors'].items() if v[0] in ('PB','PE')], 0.015))
allg, gsel = run('all PE/PB sectors g +1.0pct', None if False else (lambda m: [ (m['sectors'][k].__setitem__(3, round(m['sectors'][k][3]+0.01,4)), m['sectors'][k].__setitem__(4, round(m['sectors'][k][4]+0.01,4))) for k,v in d['sectors'].items() if v[0] in ('PB','PE') ]))
for code in ('600036.SH','601601.SH','000651.SZ','601336.SH','601319.SH'):
    name = base[code]['name']
    print(name, 'base', round(base[code]['score'],2), 'bank', round(bank[code]['score'],2), 'ins', round(ins[code]['score'],2), 'both', round(both[code]['score'],2), 'allr', round(allpe[code]['score'],2), 'allg', round(allg[code]['score'],2))
print('both diff vs base:', 'entered', [c for c in [s['code'] for s in xsel] if c not in [s['code'] for s in bsel]], 'left', [c for c in [s['code'] for s in bsel] if c not in [s['code'] for s in xsel]])
