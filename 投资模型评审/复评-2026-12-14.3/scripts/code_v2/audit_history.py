# -*- coding: utf-8 -*-
"""Recompute history-derived fields (first, histn, pe/pb n, P25/P75, pos, early_n, valuation_history, history_applied)
from d['history'] and compare to snapshot. Independent of model code."""
import json, math, statistics
from collections import defaultdict
from datetime import date
from pathlib import Path

d = json.loads(Path('D:/Files/06_财报/a_share_finance/投资模型/数据/model.json').read_text(encoding='utf-8'))
S = d['stocks']; H = d['history']; asof = date.fromisoformat(d['asof'])
def pos(x): return isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0
def ago(stamp, years):
    try: return stamp.replace(year=stamp.year - years)
    except ValueError: return stamp.replace(year=stamp.year - years, day=28)
elig = ago(asof, 5).isoformat()
def pct(xs, c):
    n = sum(1 for x in xs if pos(x))
    if n == 0 or not pos(c): return None
    return (sum(1 for x in xs if pos(x) and x < c) + .5 * sum(1 for x in xs if pos(x) and x == c)) / n
def q(xs, p):
    v = sorted(x for x in xs if pos(x))
    if not v: return None
    if len(v) == 1: return v[0]
    k = (len(v) - 1) * p; f = math.floor(k); c = math.ceil(k)
    return v[f] + (v[c] - v[f]) * (k - f)
def med(xs):
    v = [x for x in xs if x is not None]
    return statistics.median(v) if v else None
def clip(x, lo=0, hi=100): return max(lo, min(hi, x))

issues = []
by = defaultdict(list)
for r in H: by[r[0]].append(r)
print('history rows', len(H), 'codes', len(by), 'stock codes', len(S), 'dates', min(r[2] for r in H), '..', max(r[2] for r in H))
extra = set(by) - {s['code'] for s in S}
missing = {s['code'] for s in S} - set(by)
print('history codes not in stocks:', extra, 'stocks without history:', missing)
# duplicates
for c, rs in by.items():
    ds = [r[2] for r in rs]
    if len(ds) != len(set(ds)): issues.append(f'dup history dates {c}')

recomputed = {}
for s in S:
    c = s['code']; rows = sorted(by.get(c, []), key=lambda r: r[2])
    def chk(tag, got, exp, tol=1e-9):
        if got is None and exp is None: return
        try:
            if got is None or exp is None or abs(got - exp) > tol: issues.append(f'{tag} {c}: got={got!r} exp={exp!r}')
        except TypeError: issues.append(f'{tag} {c}: got={got!r} exp={exp!r}')
    if not rows: continue
    if s.get('first') != rows[0][2]: issues.append(f'first {c}: got={s.get("first")!r} exp={rows[0][2]!r}')
    chk('histn', s.get('histn'), len(rows))
    chk('early_n', s.get('early_n'), sum(1 for r in rows if r[2] < '2018-01-01'))
    pev = [r[5] for r in rows]; pbv = [r[6] for r in rows]
    chk('pe_n', s.get('pe_n'), sum(pos(x) for x in pev))
    chk('pb_n', s.get('pb_n'), sum(pos(x) for x in pbv))
    for key, vals, cur in (('pe', pev, s.get('pe')), ('pb', pbv, s.get('pb'))):
        chk(key + '25', s.get(key + '25'), q(vals, .25))
        chk(key + '75', s.get(key + '75'), q(vals, .75))
        chk(key + '_pos', s.get(key + '_pos'), pct(vals, cur))
    # last row vs current fields
    last = rows[-1]
    if last[2] != d['asof']: issues.append(f'last history date {c}: {last[2]} != asof {d["asof"]}')
    chk('price/hist-last', s.get('price'), last[3])
    chk('market/hist-last', s.get('market'), last[4] / 1e8)
    chk('pe/hist-last', s.get('pe'), last[5])
    chk('pb/hist-last', s.get('pb'), last[6])
    recomputed[c] = dict(first=rows[0][2], pe25=s.get('pe25'), pe75=s.get('pe75'), pb25=s.get('pb25'), pb75=s.get('pb75'),
                         pe_n=s.get('pe_n'), pb_n=s.get('pb_n'), pe_pos=s.get('pe_pos'), pb_pos=s.get('pb_pos'), rows=rows)

# valuation_history + history_applied
bysec = defaultdict(list)
for s in S: bysec[s['sector']].append(s)
for sec, ss in bysec.items():
    mature = [s for s in ss if s['first'] <= elig]
    h = [len(mature), *(med(s[k] for s in mature) for k in ('pe25', 'pe75', 'pb25', 'pb75')),
         *(sum(pos(s[k + '25']) and pos(s[k + '75']) for s in mature) for k in ('pe', 'pb'))]
    got = d['valuation_history'].get(sec)
    exp = h
    if got is None or len(got) != 7:
        issues.append(f'valuation_history {sec}: got={got} exp={exp}')
    else:
        for i, (g, e) in enumerate(zip(got, exp)):
            if e is None and g is None: continue
            if g is None or e is None or abs(g - e) > 1e-9:
                issues.append(f'valuation_history {sec}[{i}]: got={g!r} exp={e!r}')
    typ = d['sectors'][sec][0]
    for s in ss:
        pb = typ == 'PB'
        multiples = h[3:5] if pb else h[1:3]
        current = s['pb'] if pb else s['pe']
        active = typ in ('PB', 'PE') and s['first'] <= elig and h[6 if pb else 5] >= 2 and pos(current) and all(pos(x) for x in multiples)
        if bool(s.get('history_applied')) != bool(active):
            issues.append(f'history_applied {s["code"]} {s["sector"]}: got={s.get("history_applied")} exp={active} first={s["first"]} hcount={h[6 if pb else 5]} current={current} multiples={multiples}')
    print('%-6s mature=%2d/%2d h=%s' % (sec, len(mature), len(ss), [None if x is None else (round(x, 4) if isinstance(x, float) else x) for x in h]))

print('\n--- issues:', len(issues))
for x in issues[:80]: print(' !', x)
