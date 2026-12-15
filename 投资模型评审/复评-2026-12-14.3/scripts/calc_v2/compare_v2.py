# -*- coding: utf-8 -*-
"""compare_v2.py — .3 vs .2 snapshot archive; verify 评审处理结果.md numbers belong to .2; cycle rounding sensitivity."""
import json, zipfile, statistics, sys, io, math
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
z = zipfile.ZipFile(r'D:\Files\06_财报\a_share_finance\投资模型\历史归档\快照-2026-12-14.2.zip')
old = json.loads(z.read('model.json').decode('utf-8'))
new = json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json', encoding='utf-8'))
print('archive namelist', z.namelist(), '| .2 version', old.get('model_version'), '| .3', new.get('model_version'))
def stats(d, tag):
    S = d['stocks']
    sel = [s for s in S if s.get('selected')]
    sel.sort(key=lambda s: s.get('global_rank') or 999)
    above = sum(1 for s in sel if s.get('price_status') == '高于区间')
    below = sum(1 for s in sel if s.get('price_status') == '低于区间')
    inside = sum(1 for s in sel if s.get('price_status') == '区间内')
    print(f'[{tag}] selected={len(sel)} above={above} below={below} inside={inside} (低于+区间内={below+inside})')
    print('   top5:', [(s['code'], s['name'], round(s.get('score') or s.get('score_base') or 0, 4), s.get('rank')) for s in sel[:5]])
    return S, sel
S2, sel2 = stats(old, '.2')
S3, sel3 = stats(new, '.3')
# statuses for old: price_status may exist?
print('.2 stock keys has price_status?', 'price_status' in S2[0], '| selected field?', 'selected' in S2[0], '| rank?', S2[0].get('rank'), '| full_rank?', 'full_rank' in S2[0])
# 五粮液
for tag, S in (('.2', S2), ('.3', S3)):
    w = [s for s in S if s['code'] == '000858.SZ'][0]
    print(tag, '五粮液', {k: w.get(k) for k in ['score', 'q_yoy', 'ytd_cagr2', 'factor7', 'factor6', 'factor5', 'earnings_ratio', 'penalty', 'selected', 'rank', 'fair_gap']})
# leaders premium .2
for tag, d in (('.2', old), ('.3', new)):
    L = d['leaders']
    prem = [(k, v.get('premium'), v.get('premium_status', v.get('guard'))) for k, v in L.items() if v.get('premium', 0) > 0]
    print(tag, 'leaders premium>0:', len(prem), '| statuses:', {k: v for k, v in __import__('collections').Counter((v.get('premium_status') or 'n/a') for v in L.values()).items()})
    for k in ('创新药', '医疗器械', '非白酒', '养殖业', '养殖'):
        if k in L:
            v = L[k]
            print('   ', tag, k, 'prem', v.get('premium'), 'ratio', v.get('ratio'), 'ttm_ratio', v.get('ttm_ratio'), 'status', v.get('premium_status'))
    print('   .2/.3 恒瑞 premium', [ (s['code'], s['premium']) for s in (S2 if tag=='.2' else S3) if s['code'] == '600276.SH'])
# .2 protection: count selected with premium>0 etc
for tag, S, sel in (('.2', S2, sel2), ('.3', S3, sel3)):
    prem_sel = [s['code'] for s in sel if (s.get('premium') or 0) > 0]
    print(tag, 'selected premium>0:', len(prem_sel), '| premium>0 total:', sum(1 for s in S if (s.get('premium') or 0) > 0))

# ---------- cycle rounding sensitivity on .3 ----------
S = S3
def rnd_py(x): return round(x)  # banker's
def rnd_half_away(x):
    return int(math.floor(x + 0.5)) if x >= 0 else -int(math.floor(-x + 0.5))
def rnd_half_up(x):
    return int(math.floor(x + 0.5))
diffs = []
for s in S:
    inp = s['cycle_input']
    sd, ease, stress, ld = inp[0], inp[1], inp[2], inp[3]
    md_py = round((sd + ld) / 2)
    md_away = rnd_half_away((sd + ld) / 2)
    md_up = rnd_half_up((sd + ld) / 2)
    if md_py != md_away or md_py != md_up:
        diffs.append((s['code'], s['name'], sd, ld, md_py, md_away, md_up, s['factor8'], s['score']))
print('\ncycle md differs (banker vs half-away/up):', len(diffs))
for x in diffs:
    print('  ', x[:7], 'f8=', round(x[7], 4), 'score=', round(x[8], 4))
# alternative scores: delta factor8 = 0.4*(md_alt - md); delta score = 0.05 * delta factor8 = 0.02*(md_alt-md)
for label, idx in (('half-away', 5), ('half-up', 6)):
    alt = []
    for s in S:
        d = diffs_codes = None
        delta = 0.0
        for x in diffs:
            if x[0] == s['code']:
                delta = x[idx] - x[4]
                break
        # careful: x tuple positions: 0 code,1 name,2 sd,3 ld,4 md_py,5 md_away,6 md_up
        alt.append((s['code'], s['name'], s['score'] + 0.02 * delta, s['score']))
    alt_sorted = sorted(alt, key=lambda t: (-t[2], t[0]))
    base_sorted = sorted(alt, key=lambda t: (-t[3], t[0]))
    base_rank = {t[0]: i + 1 for i, t in enumerate(base_sorted)}
    alt_rank = {t[0]: i + 1 for i, t in enumerate(alt_sorted)}
    changed = [(t[0], t[1], base_rank[t[0]], alt_rank[t[0]], round(t[2] - t[3], 4)) for t in alt if base_rank[t[0]] != alt_rank[t[0]]]
    print(label, 'rank changes:', len(changed), changed[:10])
    # selected changes
    # recompute selection: sector rank then quota
    sel_base = {s['code'] for s in S if s['selected']}
    alt_by = {t[0]: t[2] for t in alt}
    A = []
    for s in S:
        sc = alt_by[s['code']]
        A.append((s['code'], s['name'], s['sector'], sc, s['selected'], s['score']))
    sectors = sorted(set(s['sector'] for s in S))
    alt_sel = set()
    for sec in sectors:
        ss = [x for x in A if x[2] == sec]
        ss.sort(key=lambda t: (-t[3], t[0]))
        n = len(ss)
        quota = min(n, 5, 3 if n <= 6 else math.ceil(n * 0.5))
        for i, x in enumerate(ss):
            if i + 1 <= quota and x[3] >= 55:
                alt_sel.add(x[0])
    print(label, 'selected diff:', (sel_base - alt_sel), (alt_sel - sel_base))
# min score gap among .3
allsc = sorted([(s['score'], s['code'], s['name']) for s in S], reverse=True)
gaps = []
for i in range(len(allsc) - 1):
    gaps.append((allsc[i][0] - allsc[i + 1][0], allsc[i][1], allsc[i][2], allsc[i + 1][1], allsc[i + 1][2]))
gaps.sort()
print('\nsmallest score gaps:', [(round(g[0], 4), g[1], g[2], g[3], g[4]) for g in gaps[:8]])
# boundary around 55 and quota edges
print('\naround 55:')
for sc, c, n in allsc:
    if 54 <= sc <= 57:
        s = [x for x in S if x['code'] == c][0]
        print('  ', c, n, s['sector'], 'rank', s['rank'], 'sel', s['selected'], 'score', round(sc, 4))
