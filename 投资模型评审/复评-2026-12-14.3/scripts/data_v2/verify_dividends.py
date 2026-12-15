# -*- coding: utf-8 -*-
"""verify_dividends.py: model.dividends / dps / div_count / bonus consistency vs 同花顺输入."""
import json, os, sys
sys.stdout.reconfigure(encoding='utf-8')
snap = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'snapshot')
m = json.load(open(os.path.join(snap, 'model.json'), encoding='utf-8'))
inp = json.load(open(os.path.join(snap, '同花顺输入-2026-12-14.json'), encoding='utf-8'))
start, end = '2025-12-15', '2026-12-14'
want = []
for k, rows in inp['dividends'].items():
    for r in rows:
        if start <= r['date'] <= end:
            want.append((k[:6], r['date'], r['cash_per_ten'], r.get('shares_per_ten') or 0, r.get('plan'), r.get('period')))
want.sort(key=lambda x: (x[1], x[0]))
print('THS input rows in window:', len(want), '| model.dividends rows:', len(m['dividends']))
have = set((r[0], r[1], r[3]) for r in m['dividends'])
for w in want:
    if (w[0], w[1], w[2]) not in have:
        print('MISSING in model.dividends:', w)
want_set = set((w[0], w[1], w[2]) for w in want)
for r in m['dividends']:
    if (r[0], r[1], r[3]) not in want_set:
        print('EXTRA in model.dividends:', r)
# dpc: sum rows/10 with bonus adjustment, compare to dps/div_count/div_yield
byc = {}
for r in m['dividends']:
    byc.setdefault(r[0], []).append(r)
for s in m['stocks']:
    c = s['code'][:6]; rows = byc.get(c, [])
    if not rows and s['dps'] == 0:
        continue
    # bonus adjustment: for each cash row, divide by prod(1+bonus/10) for bonus rows with ex-date >= cash ex-date
    tot = 0.0
    for x in rows:
        adj = 1.0
        for y in rows:
            if y[5] and y[1] >= x[1]:
                adj *= (1 + y[5] / 10.0)
        tot += x[3] / 10.0 / adj
    flag = '' if abs(tot - s['dps']) < 1e-6 and len(rows) == s['div_count'] else '  <-- CHECK'
    if flag:
        print(f"{s['code']} {s['name']}: dps={s['dps']} sum_rows={tot:.7f} rows={len(rows)} div_count={s['div_count']}{flag}")
print('done')
