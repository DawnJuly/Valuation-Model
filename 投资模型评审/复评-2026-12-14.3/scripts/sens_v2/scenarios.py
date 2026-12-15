# -*- coding: utf-8 -*-
"""Second-round sensitivity scenarios for 2026-12-14.3 (task-9).
Reproduces baseline, root 7 scenarios, weight/rule/risk/valuation perturbations,
stability and knife-edge tables. Writes out/scenarios.csv, out/stability.csv, out/extras.json.
"""
import sys, json, math, statistics, csv
from collections import Counter, defaultdict
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from senlib import (load_model, M, OUT, clip, compute_scores, risk_adjust, select, run, metrics,
                    spearman, kendall, rankdata, quota_for, MODULE_ORDER)

m = M(load_model())
d = m.d
B = run(m)
base_w = dict(m.weights)
F0 = {fid: dict(m.F[fid]) for fid in m.fids}

# ---------- baseline assertions ----------
err = max(abs(B['scores'][c] - m.by[c]['score']) for c in m.codes)
assert err < 1e-9, err
assert set(B['chosen']) == {c for c in m.codes if m.by[c]['selected']}
print('[baseline] max score err =', err, 'selected =', B['n'], 'top3 =', [m.name(c) for c in B['top3']])

# ---------- helpers: f6 variants ----------
def get_typ(c):
    return d['sectors'][m.sector(c)][0]

def hist_fair(c, w):
    s = m.by[c]; typ = get_typ(c); prem = s.get('premium', 0.0) or 0.0
    fl, fh = s['fund_lo'], s['fund_hi']
    if s.get('history_applied'):
        h = d['valuation_history'][m.sector(c)]
        mult = (h[3], h[4]) if typ == 'PB' else (h[1], h[2])
        cur = s['pb'] if typ == 'PB' else s['pe']
        rl = s['price'] * mult[0] / cur; rh = s['price'] * mult[1] / cur
        fl = (1 - w) * fl + w * max(.6 * fl, min(1.4 * fl, rl))
        fh = (1 - w) * fh + w * max(.6 * fh, min(1.4 * fh, rh))
    return fl * (1 + prem), fh * (1 + prem)

def f6_from_fair(lo, hi, c):
    return clip(100 * ((lo + hi) / 2 / m.by[c]['price'] - 0.5))

# check hist_fair at w=.25 == baseline fair_plo/phi
maxe = 0.0
for c in m.codes:
    lo, hi = hist_fair(c, 0.25)
    maxe = max(maxe, abs(lo - m.by[c]['fair_plo']), abs(hi - m.by[c]['fair_phi']))
print('[check] hist_fair(w=.25) max abs err vs baseline fair =', maxe)

def f6_hist(w):
    return {c: f6_from_fair(*hist_fair(c, w), c) for c in m.codes}

def f6_premium0():
    out = {}
    for c in m.codes:
        s = m.by[c]; prem = s.get('premium', 0.0) or 0.0
        mid = (s['fair_plo'] + s['fair_phi']) / (1 + prem) / 2
        out[c] = clip(100 * (mid / s['price'] - 0.5))
    return out

def f6_ttm():
    out = {}
    for c in m.codes:
        s = m.by[c]; typ = get_typ(c)
        if typ != 'PE':
            out[c] = s['factor6']; continue
        eps = s['adj'] / s['shares']
        if eps <= 0:
            out[c] = 0.0; continue
        prem = s.get('premium', 0.0) or 0.0
        fair = []
        h = d['valuation_history'][m.sector(c)]
        for j, fm in enumerate((s['fair_mlo'], s['fair_mhi'])):
            f = fm * eps
            if s.get('history_applied') and typ in ('PB', 'PE'):
                mult = (h[1], h[2])[j]
                ref = s['price'] * mult / s['pe']
                f = (1 - .25) * f + .25 * max(.6 * f, min(1.4 * f, ref))
            fair.append(f * (1 + prem))
        out[c] = clip(100 * ((fair[0] + fair[1]) / 2 / s['price'] - 0.5))
    return out

def f0_roecap(cap):
    return {c: clip((m.by[c].get('roe_anchor', m.by[c]['roe5']) or 0.0) / cap * 100) for c in m.codes}

# ---------- helpers: weights ----------
MOD = {'质量与增长': [0, 1, 2, 3, 7], '估值与分红': [4, 6], '护城河': [9, 10, 11, 12], '周期': [8]}
MODT = {'质量与增长': 43.0, '估值与分红': 28.0, '护城河': 24.0, '周期': 5.0}

def mod_totals_w(totals):
    w = {}
    for mod, fids in MOD.items():
        t = totals[mod]; s = sum(base_w[f] for f in fids)
        for f in fids:
            w[f] = base_w[f] * t / s
    return w

def scale_module(mod, factor):
    w = dict(base_w)
    for f in MOD[mod]:
        w[f] *= factor
    return w

def scale_factor(fid, factor):
    w = dict(base_w); w[fid] *= factor
    return w

def swap_modules(a, b):
    t = dict(MODT); t[a], t[b] = t[b], t[a]
    return mod_totals_w(t)

def val_total(v):
    t = dict(MODT); rest = 100.0 - v
    t['估值与分红'] = v
    for k in ('质量与增长', '护城河', '周期'):
        t[k] = MODT[k] * rest / (100.0 - MODT['估值与分红'])
    return mod_totals_w(t)

def set_factor(fid, val):
    w = dict(base_w); w[fid] = val
    return w

# ---------- scenario registry ----------
SC = []
def add(name, group, w=None, ov=None, fill=None, threshold=None, quota='base', mode='industry', topn=None,
        bonus='base', penalty='base', moderate=True, root=None, note=''):
    SC.append(dict(name=name, group=group, w=w, ov=ov, fill=fill,
                   threshold=(m.sel['min_score'] if threshold is None else threshold),
                   quota=quota, mode=mode, topn=topn, bonus=bonus, penalty=penalty,
                   moderate=moderate, root=root, note=note))

# baseline + root 7
add('默认', '根7情景', root='default', moderate=True, note='基准：12因子/55分/行业名额')
add('护城河权重归零', '根7情景', w={**base_w, 9: 0, 10: 0, 11: 0, 12: 0}, root='moat0', moderate=False)
add('周期权重归零', '根7情景', w={**base_w, 8: 0}, root='cycle0')
add('龙头溢价归零', '根7情景', ov={6: f6_premium0()}, root='premium0')
add('PE仅用TTM扣非', '根7情景', ov={6: f6_ttm()}, root='ttm')
add('ROE评分统一22%上限', '根7情景', ov={0: f0_roecap(0.22)}, root='roe22')
add('最低分改为60', '根7情景', threshold=60.0, root='threshold60')

# single factor +/-20, +/-50
for fid in m.fids:
    for pct in (20, -20, 50, -50):
        add(f'f{fid}权重{"+" if pct>0 else ""}{pct}%', f'单因子±{abs(pct)}%', w=scale_factor(fid, 1 + pct / 100),
            moderate=(abs(pct) == 20))
# module +/-20, +/-50
for mod in MODULE_ORDER:
    for pct in (20, -20, 50, -50):
        add(f'{mod}组权重{"+" if pct>0 else ""}{pct}%', f'组±{abs(pct)}%', w=scale_module(mod, 1 + pct / 100),
            moderate=(abs(pct) == 20))
# equal / module equal / swaps
add('12因子等权(各8.33)', '等权与互换', w={f: 100 / 12 for f in m.fids})
add('四模块等权(各25%)', '等权与互换', w=mod_totals_w({k: 25.0 for k in MOD}))
add('质量↔估值模块权重互换', '等权与互换', w=swap_modules('质量与增长', '估值与分红'))
add('质量↔护城河模块权重互换', '等权与互换', w=swap_modules('质量与增长', '护城河'))
add('估值↔护城河模块权重互换', '等权与互换', w=swap_modules('估值与分红', '护城河'))
add('估值↔周期模块权重互换', '等权与互换', w=swap_modules('估值与分红', '周期'))
add('护城河↔周期模块权重互换', '等权与互换', w=swap_modules('护城河', '周期'))
add('f0↔f6权重互换(12↔20)', '等权与互换', w={**base_w, 0: 20, 6: 12})
# module totals
for v in (10, 20, 30, 40):
    add(f'估值模块权重{v}%', '估值权重', w=val_total(float(v)), moderate=(v in (10, 40)), note='其余三组按比例缩放')
for v in (10, 25, 30):
    add(f'f6估值余量权重{v}%', '估值权重', w=set_factor(6, float(v)), moderate=(v != 30), note='其余因子权重不变')
for v in (12, 36):
    add(f'护城河组权重{v}%', '模块权重', w=mod_totals_w({**MODT, '护城河': float(v)}), moderate=(v == 36))
for v in (30, 55):
    add(f'质量组权重{v}%', '模块权重', w=mod_totals_w({**MODT, '质量与增长': float(v)}))
add('周期组权重10%', '模块权重', w=mod_totals_w({**MODT, '周期': 10.0}))
add('周期组权重20%', '模块权重', w=mod_totals_w({**MODT, '周期': 20.0}))
# drop factors / modules
for fid in m.fids:
    add(f'去掉f{fid}({m.fnames[fid]})', '删除因子', w={**base_w, fid: 0})
add('去掉估值余量f6', '删除因子', w={**base_w, 6: 0}, moderate=False)
add('去掉估值模块(f4+f6)', '删除因子', w={**base_w, 4: 0, 6: 0}, moderate=False)
add('去掉护城河模块', '删除因子', w={**base_w, 9: 0, 10: 0, 11: 0, 12: 0}, moderate=False)
add('去掉周期模块', '删除因子', w={**base_w, 8: 0})
add('去掉质量模块', '删除因子', w={**base_w, 0: 0, 1: 0, 2: 0, 3: 0, 7: 0}, moderate=False)
# risk
add('bonus归零', '风险加减分', bonus='zero')
add('penalty归零', '风险加减分', penalty='zero')
add('bonus与penalty均归零', '风险加减分', bonus='zero', penalty='zero')
add('bonus减半', '风险加减分', bonus='half')
add('bonus加倍', '风险加减分', bonus='double')
add('penalty减半', '风险加减分', penalty='half')
add('penalty加倍', '风险加减分', penalty='double')
add('仅保留会计差错惩罚', '风险加减分', penalty='corr_only')
add('仅保留业绩下滑惩罚', '风险加减分', penalty='earn_only')
add('bonus上限2分', '风险加减分', bonus='cap2')
add('bonus上限1分', '风险加减分', bonus='cap1')
# valuation variants / fills
add('无历史校准(历史权重0%)', '估值口径', ov={6: f6_hist(0.0)})
add('历史权重50%', '估值口径', ov={6: f6_hist(0.5)})
add('历史权重100%', '估值口径', ov={6: f6_hist(1.0)})
add('ROE统一20%上限', '估值口径', ov={0: f0_roecap(0.20)})
add('ROE统一25%上限', '估值口径', ov={0: f0_roecap(0.25)})
for fill in ('0', '50', '100', 'mean', 'median', 'sector'):
    fillv = fill if fill in ('mean', 'median', 'sector') else float(fill)
    add(f'缺失因子填充={fill}', '缺失填充', fill=fillv)
# threshold
for t in (50, 52, 53, 54, 56, 57, 58, 59, 60, 65):
    add(f'最低分{float(t):.0f}', '门槛', threshold=float(t), moderate=(t in (50, 53, 57, 60)))
add('取消55分门槛', '门槛', threshold=0.0, moderate=False)
# quota / selection rules
add('统一每行业前3', '名额规则', quota='top3')
add('统一每行业前5', '名额规则', quota='top5')
add('取消cap(保留50%与55分)', '名额规则', quota='nocap')
add('全市场按分取前37(无行业名额)', '名额规则', mode='market', topn=37, moderate=False)
add('全市场按分取前36', '名额规则', mode='market', topn=36, moderate=False)
add('取消行业名额+取消55门槛(全市场≥55)', '名额规则', mode='all55', threshold=55.0, moderate=False)
# combos
add('全市场前37+12因子等权', '组合情景', mode='market', topn=37, w={f: 100 / 12 for f in m.fids}, moderate=False)
add('全市场前37+TTM扣非', '组合情景', mode='market', topn=37, ov={6: f6_ttm()}, moderate=False)
add('估值40%+最低分60', '组合情景', w=val_total(40.0), threshold=60.0)
add('等权+最低分60', '组合情景', w={f: 100 / 12 for f in m.fids}, threshold=60.0)
add('护城河归零+全市场前37', '组合情景', mode='market', topn=37, w={**base_w, 9: 0, 10: 0, 11: 0, 12: 0}, moderate=False)
add('TTM扣非+最低分60', '组合情景', ov={6: f6_ttm()}, threshold=60.0)
add('TTM扣非+护城河归零', '组合情景', ov={6: f6_ttm()}, w={**base_w, 9: 0, 10: 0, 11: 0, 12: 0}, moderate=False)
add('溢价归零+护城河归零', '组合情景', ov={6: f6_premium0()}, w={**base_w, 9: 0, 10: 0, 11: 0, 12: 0}, moderate=False)

print('[scenarios] total =', len(SC))

# ---------- run all ----------
RESULTS = {}
rows = []
for sc in SC:
    kw = dict(weights=sc['w'], overrides=sc['ov'], fill=sc['fill'], threshold=sc['threshold'],
              quota=sc['quota'], mode=sc['mode'], topn=sc['topn'], bonus_mode=sc['bonus'], penalty_mode=sc['penalty'])
    r = run(m, **kw)
    RESULTS[sc['name']] = r
    mt = metrics(m, B, r)
    rows.append(dict(sc, **{k: mt[k] for k in ('n', 'symdiff', 'top10_overlap', 'top15_overlap', 'spearman_all',
                                               'kendall_all', 'kendall_base37', 'mean_abs_dscore', 'max_abs_dscore')},
                     removed='|'.join(m.names(mt['removed'])), added='|'.join(m.names(mt['added'])),
                     top3='|'.join(mt['top3']), top10_lost='|'.join(m.names(mt['top10_lost'])),
                     top10_new='|'.join(m.names(mt['top10_new'])),
                     top10='|'.join(m.names(r['top10']))))

# save csv
cols = ['name', 'group', 'n', 'symdiff', 'removed', 'added', 'top10_overlap', 'top15_overlap', 'top10_lost', 'top10_new',
        'top3', 'spearman_all', 'kendall_all', 'kendall_base37', 'mean_abs_dscore', 'max_abs_dscore', 'top10', 'note', 'root', 'moderate']
with open(OUT / 'scenarios.csv', 'w', encoding='utf-8-sig', newline='') as f:
    wr = csv.DictWriter(f, fieldnames=cols, extrasaction='ignore')
    wr.writeheader()
    for r in rows:
        rr = dict(r)
        for k in ('spearman_all', 'kendall_all', 'kendall_base37', 'mean_abs_dscore', 'max_abs_dscore'):
            rr[k] = round(rr[k], 4) if rr[k] is not None else ''
        wr.writerow(rr)
print('[saved] scenarios.csv')

# ---------- root 7 verification ----------
exp = {'default': (37, 0, ['格力电器', '中国太保', '招商银行']), 'moat0': (33, 8, ['格力电器', '中国太保', '新华保险']),
       'cycle0': (37, 0, ['格力电器', '中国太保', '招商银行']), 'premium0': (37, 0, ['格力电器', '中国太保', '招商银行']),
       'ttm': (37, 2, ['格力电器', '宁德时代', '中国太保']), 'roe22': (37, 0, ['格力电器', '中国太保', '新华保险']),
       'threshold60': (31, 6, ['格力电器', '中国太保', '招商银行'])}
print('\n[root7 verification] name | n (root) | symdiff (root) | top3 (root) | OK')
for r in rows:
    if r['root']:
        e = exp[r['root']]
        ok = (r['n'] == e[0] and r['symdiff'] == e[1] and r['top3'].split('|') == e[2])
        print(f"  {r['name']:<16} n={r['n']}({e[0]}) symdiff={r['symdiff']}({e[1]}) top3={r['top3']} | {'OK' if ok else 'MISMATCH: '+str(e[2])}")
        print(f"      removed=[{r['removed']}] added=[{r['added']}] top10_overlap={r['top10_overlap']}")

# ---------- key scenario table ----------
print('\n[key scenarios] name | n | symdiff | top10 | top15 | top3 | rho_all | tau_all | removed -> added')
SHOW = ['默认', '护城河权重归零', '周期权重归零', '龙头溢价归零', 'PE仅用TTM扣非', 'ROE评分统一22%上限', '最低分改为60',
        '12因子等权(各8.33)', '四模块等权(各25%)', '质量↔估值模块权重互换', 'f0↔f6权重互换(12↔20)',
        '估值模块权重10%', '估值模块权重20%', '估值模块权重30%', '估值模块权重40%',
        'f6估值余量权重10%', 'f6估值余量权重25%', 'f6估值余量权重30%', '护城河组权重12%', '护城河组权重36%',
        '质量组权重30%', '质量组权重55%', '周期组权重10%', '周期组权重20%',
        '去掉估值余量f6', '去掉估值模块(f4+f6)', '去掉护城河模块', '去掉周期模块', '去掉质量模块',
        'bonus归零', 'penalty归零', 'bonus与penalty均归零', 'bonus加倍', 'penalty加倍', 'penalty减半',
        '无历史校准(历史权重0%)', '历史权重50%', '历史权重100%', 'ROE统一20%上限', 'ROE统一25%上限',
        '最低分50', '最低分53', '最低分57', '最低分60', '最低分65', '取消55分门槛',
        '统一每行业前3', '统一每行业前5', '取消cap(保留50%与55分)', '全市场按分取前37(无行业名额)',
        '取消行业名额+取消55门槛(全市场≥55)', '全市场前37+12因子等权', '全市场前37+TTM扣非',
        '估值40%+最低分60', '等权+最低分60', 'TTM扣非+最低分60']
by_name = {r['name']: r for r in rows}
for nm in SHOW:
    r = by_name.get(nm)
    if not r:
        print('  MISSING', nm); continue
    print(f"  {nm:<38} n={r['n']:>2} sd={r['symdiff']:>2} t10={r['top10_overlap']:>2} t15={r['top15_overlap']:>2} rho={r['spearman_all']:.3f} tau={r['kendall_all']:.3f} | -{r['removed'] or '-'} +{r['added'] or '-'}")

# ---------- threshold detail table ----------
print('\n[threshold]')
for t in (50, 52, 53, 54, 55, 56, 57, 58, 59, 60, 65):
    nm = '默认' if t == 55 else f'最低分{t:.0f}'
    r = by_name[nm]
    print(f"  {t}: n={r['n']:>2} added=[{r['added'] or '-'}]")

# ---------- market / quota detail ----------
print('\n[quota/market detail]')
for nm in ('统一每行业前3', '统一每行业前5', '取消cap(保留50%与55分)', '全市场按分取前37(无行业名额)', '全市场按分取前36', '取消行业名额+取消55门槛(全市场≥55)', '取消55分门槛'):
    r = by_name[nm]
    print(f"  {nm}: n={r['n']} top3={r['top3']} -{r['removed'] or '-'} +{r['added'] or '-'}")

# ---------- stability over moderate scenarios ----------
mod_names = [sc['name'] for sc in SC if sc['moderate']]
print('\n[stability] moderate scenarios =', len(mod_names), 'of', len(SC))
sel_freq = Counter(); top10_freq = Counter(); top3_freq = Counter(); ranks = defaultdict(list); scores = defaultdict(list)
for nm in mod_names:
    r = RESULTS[nm]
    for c in r['chosen']:
        sel_freq[c] += 1
    for c in r['top10']:
        top10_freq[c] += 1
    for c in r['top3']:
        top3_freq[c] += 1
    order = sorted(m.codes, key=lambda c: (-r['scores'][c], c))
    for i, c in enumerate(order, 1):
        ranks[c].append(i); scores[c].append(r['scores'][c])
nmod = len(mod_names)
stab = []
for c in m.codes:
    rr = sorted(ranks[c]); ss = scores[c]
    stab.append(dict(code=c, name=m.name(c), sector=m.sector(c), baseline_selected=int(c in set(B['chosen'])),
                     baseline_rank=B['order'].index(c) + 1, selected_count=sel_freq[c], selected_pct=100.0 * sel_freq[c] / nmod,
                     top10_pct=100.0 * top10_freq[c] / nmod, top3_pct=100.0 * top3_freq[c] / nmod,
                     rank_min=rr[0], rank_p10=rr[int(0.1 * (len(rr) - 1))], rank_median=statistics.median(rr),
                     rank_p90=rr[int(0.9 * (len(rr) - 1))], rank_max=rr[-1],
                     score_mean=statistics.mean(ss), score_sd=statistics.pstdev(ss), score_min=min(ss), score_max=max(ss)))
stab.sort(key=lambda x: (-x['selected_pct'], -x['top10_pct'], x['baseline_rank']))
with open(OUT / 'stability.csv', 'w', encoding='utf-8-sig', newline='') as f:
    wr = csv.DictWriter(f, fieldnames=list(stab[0].keys()))
    wr.writeheader()
    for r in stab:
        wr.writerow({k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items()})
print('[saved] stability.csv')
print('  selected in ALL moderate scenarios:', [x['name'] for x in stab if x['selected_count'] == nmod])
print('  selected in >=90%:', [f"{x['name']}({x['selected_pct']:.0f}%)" for x in stab if 90 <= x['selected_pct'] < 100])
print('  selected in 50-90%:', [f"{x['name']}({x['selected_pct']:.0f}%)" for x in stab if 50 <= x['selected_pct'] < 90])
print('  baseline-selected but <50%:', [f"{x['name']}({x['selected_pct']:.0f}%)" for x in stab if x['baseline_selected'] and x['selected_pct'] < 50])
print('  baseline-nonselected but >0%:', [f"{x['name']}({x['selected_pct']:.0f}%)" for x in stab if not x['baseline_selected'] and x['selected_pct'] > 0])
print('\n  top10 stability (>=20%):')
for x in sorted(stab, key=lambda z: (-z['top10_pct'], z['baseline_rank'])):
    if x['top10_pct'] >= 20 or x['baseline_rank'] <= 12:
        print(f"    {x['name']:<6} base#{x['baseline_rank']:>2} sel={x['selected_pct']:5.1f}% top10={x['top10_pct']:5.1f}% top3={x['top3_pct']:5.1f}% rank[{x['rank_min']},{x['rank_median']:.0f},{x['rank_max']}] score {x['score_mean']:.1f}±{x['score_sd']:.1f}")

# ---------- knife-edge lists ----------
print('\n[knife-edge: selected] score, margin over 55, within-sector margin to first excluded same-sector name, drop rate')
sel_sorted = sorted(B['chosen'], key=lambda c: B['scores'][c])
res = {}
for c in m.codes:
    res[c] = 0
for nm in mod_names:
    for c in B['chosen']:
        if c not in RESULTS[nm]['selected']:
            res[c] += 1
by_sec = defaultdict(list)
for c in sorted(m.codes, key=lambda x: (-B['scores'][x], x)):
    by_sec[m.sector(c)].append(c)
for c in sel_sorted[:16]:
    sec = m.sector(c)
    arr = by_sec[sec]
    idx = arr.index(c)
    nxt = arr[idx + 1] if idx + 1 < len(arr) else None
    nxt_txt = f"{m.name(nxt)} {B['scores'][nxt]:.2f} (差{B['scores'][c]-B['scores'][nxt]:.2f})" if nxt else '无'
    print(f"  {m.name(c):<6} score={B['scores'][c]:5.2f} 超55={B['scores'][c]-55:+5.2f} | 同行业下一位: {nxt_txt:<22} | 中等情景落选率 {100*res[c]/nmod:4.0f}%")

print('\n[knife-edge: excluded with score>=55] rank-in-sector, score, gap to last selected in sector, gap to 55')
for c in sorted([c for c in m.codes if not m.by[c]['selected'] and B['scores'][c] >= 55], key=lambda x: -B['scores'][x]):
    sec = m.sector(c); arr = by_sec[sec]; q = quota_for(len(arr), m.sel, 'base')
    last_sel = arr[q - 1]
    print(f"  {m.name(c):<6} {sec:<8} score={B['scores'][c]:5.2f} 行业第{arr.index(c)+1}/{q} 距守门 {m.name(last_sel)} {B['scores'][last_sel]:.2f} 差 {B['scores'][last_sel]-B['scores'][c]:.2f} | 超55={B['scores'][c]-55:+.2f}")
print('\n[nearest excluded below 55]')
for c in sorted([c for c in m.codes if not m.by[c]['selected'] and B['scores'][c] < 55], key=lambda x: -B['scores'][x])[:7]:
    print(f"  {m.name(c):<6} {m.sector(c):<8} score={B['scores'][c]:5.2f} (差{55-B['scores'][c]:.2f})")

# ---------- high-price selected ----------
print('\n[high-price / low-f6 selected]')
sel = B['chosen']
above = [c for c in sel if m.by[c]['price_status'] == '高于区间']
below = [c for c in sel if m.by[c]['price_status'] == '低于区间']
inr = [c for c in sel if m.by[c]['price_status'] == '区间内']
def agg(codes, key):
    v = [m.by[c][key] for c in codes if m.by[c].get(key) is not None]
    return sum(v) / len(v) if v else None
# nonval share per company
nonval = {}
for c in m.codes:
    s = m.by[c]
    wp = s['weight_present']
    val = 0.0
    for fid in (4, 6):
        fv = s.get(f'factor{fid}')
        if fv is not None:
            val += fv * m.weights[fid] / wp
    nonval[c] = 1 - val / s['score'] if s['score'] else None
for label, codes in (('高于区间', above), ('区间内', inr), ('低于区间', below)):
    print(f"  {label}: n={len(codes)} mean_score={agg(codes,'score'):.2f} mean_f6={agg(codes,'factor6'):.1f} mean_f0={agg(codes,'factor0'):.1f} mean_gap={100*agg(codes,'fair_gap'):+.1f}% mean_nonval_share={100*statistics.mean([nonval[c] for c in codes]):.1f}%")
print('  above-range names & f6 & nonval% & top3:', [(m.name(c), round(m.by[c]['factor6'], 1), round(100 * nonval[c], 1)) for c in above])
# TTM effect on high-price names
ttm_f6 = f6_ttm(); prem0_f6 = f6_premium0()
print('\n  TTM f6 shift for high-price selected:')
for c in sorted(above, key=lambda x: -B['scores'][x]):
    print(f"    {m.name(c):<6} f6 {m.by[c]['factor6']:5.1f} -> {ttm_f6[c]:5.1f} (delta {ttm_f6[c]-m.by[c]['factor6']:+6.1f}) | premium0 f6 {prem0_f6[c]:5.1f} (delta {prem0_f6[c]-m.by[c]['factor6']:+5.1f})")

# ---------- top5 driver decomposition ----------
print('\n[top5 driver decomposition]')
for c in B['top3'] + B['chosen'][3:5]:
    s = m.by[c]; wp = s['weight_present']
    def modpts(fids):
        return sum((s.get(f'factor{fid}') or 0) * m.weights[fid] / wp for fid in fids)
    Q = modpts([0, 1, 2, 3, 7]); V = modpts([4, 6]); M = modpts([9, 10, 11, 12]); C = modpts([8])
    print(f"  {m.name(c):<6} score={B['scores'][c]:5.2f} Q={Q:5.2f}({100*Q/s['score']:.1f}%) V={V:5.2f}({100*V/s['score']:.1f}%) M={M:5.2f}({100*M/s['score']:.1f}%) C={C:4.2f} bonus={s['bonus']:.0f} pen={s['penalty']:.0f} | V detail f6={20.0*(s['factor6']/100):.1f} f4={8.0*(s['factor4']/100):.2f} | f0={12.0*(s['factor0']/100):.2f}")

# extras
extras = {
    'n_scenarios': len(SC), 'n_moderate': nmod,
    'root_expected': exp,
    'ttm_f6': {c: round(v, 2) for c, v in ttm_f6.items() if abs(v - m.by[c]['factor6']) > 0.5},
    'premium0_f6': {c: round(v, 2) for c, v in prem0_f6.items() if abs(v - m.by[c]['factor6']) > 0.01},
    'nonval_share': {c: round(100 * nonval[c], 1) for c in m.codes},
    'above_range': [m.name(c) for c in above], 'below_range': [m.name(c) for c in below], 'in_range': [m.name(c) for c in inr],
}
(OUT / 'extras.json').write_text(json.dumps(extras, ensure_ascii=False, indent=1), encoding='utf-8')
print('\n[done]')
