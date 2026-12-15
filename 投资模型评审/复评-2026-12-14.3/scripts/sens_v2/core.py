"""Core static analysis for the 2026-12-14.3 sensitivity re-review (task-9).
Run: python core.py
Outputs: out/baseline_contrib.csv, out/contrib_shares.csv, out/corr_pearson.csv, out/corr_spearman.csv,
         out/vif_pca_reg.csv, out/oldnew.csv, out/core.json
"""
import json, math, statistics, csv, sys
from collections import defaultdict, Counter
try:
    import numpy as np
except Exception as e:
    np = None
    print('numpy missing', e)

from senlib import *
import senlib

m = M(load_model())
d = m.d
B = run(m)

# ---------------- 0. baseline verification ----------------
maxerr = max(abs(B['scores'][c] - s['score']) for c, s in m.by.items())
assert maxerr < 1e-9, maxerr
sel_check = set(B['chosen']) == {c for c, s in m.by.items() if s['selected']}
rank_check = all(B['chosen'].index(c) + 1 == s['global_rank'] for c, s in m.by.items() if s['selected'])
full_order = sorted(m.codes, key=lambda c: (-B['scores'][c], c))
full_check = all(full_order.index(c) + 1 == s['full_rank'] for c, s in m.by.items())
# price status
ps_bad = []
for c, s in m.by.items():
    price, lo, hi = s['price'], s['fair_plo'], s['fair_phi']
    st = '低于区间' if price < lo else '高于区间' if price > hi else '区间内'
    if st != s['price_status']:
        ps_bad.append((s['name'], st, s['price_status']))
gap_bad = [s['name'] for c, s in m.by.items() if abs(s['fair_gap'] - ((s['fair_plo'] + s['fair_phi']) / 2 / s['price'] - 1)) > 1e-9]
f6_bad = [s['name'] for c, s in m.by.items() if abs(s['factor6'] - clip(100 * ((s['fair_plo'] + s['fair_phi']) / 2 / s['price'] - 0.5))) > 1e-9]
print(f'[baseline] score maxerr={maxerr:.2e} sel_ok={sel_check} global_rank_ok={rank_check} full_rank_ok={full_check} price_status_bad={ps_bad[:3]} gap_bad={gap_bad[:3]} f6_bad={f6_bad[:3]}')
print(f'[baseline] selected={sum(s["selected"] for s in m.stocks)} n={B["n"]} top3={m.names(B["top3"])}')

# contribution points per stock
CP = {}
MODP = {}
for c in m.codes:
    s = m.by[c]
    wp = B['wp'][c]
    cp = {}
    for fid in m.fids:
        v = m.F[fid][c]
        cp[fid] = 0.0 if v is None else v * m.weights[fid] / wp
    CP[c] = cp
    MODP[c] = {mod: sum(cp[fid] for fid in m.fids if factor_module(fid) == mod) for mod in MODULE_ORDER}
    chk = sum(cp.values()) + B['bonus'][c] - B['penalty'][c] - B['scores'][c]
    assert abs(chk) < 1e-9, (c, chk)

# ---------------- 1. contributions ----------------
def mean(xs):
    return sum(xs) / len(xs) if xs else float('nan')

def pct(x):
    return 100.0 * x

sel = B['chosen']
top15 = B['top15']
non = [c for c in m.codes if c not in B['selected']]

# variance decomposition (population)
def var(xs):
    mu = mean(xs)
    return sum((x - mu) ** 2 for x in xs) / len(xs)

def cov(xs, ys):
    mx, my = mean(xs), mean(ys)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / len(xs)

def var_shares(codes, target='score'):
    y = [B['base'][c] if target == 'base' else B['scores'][c] for c in codes]
    vy = var(y)
    out = {}
    for fid in m.fids:
        x = [CP[c][fid] for c in codes]
        out[fid] = cov(x, y) / vy if vy else 0.0
    risk = [B['bonus'][c] - B['penalty'][c] for c in codes]
    out['risk'] = cov(risk, y) / vy if vy else 0.0
    return out

VS = {
    'all_base': var_shares(m.codes, 'base'), 'all_score': var_shares(m.codes, 'score'),
    'sel_base': var_shares(sel, 'base'), 'sel_score': var_shares(sel, 'score'),
    'non_base': var_shares(non, 'base'), 'non_score': var_shares(non, 'score'),
    'top15_base': var_shares(top15, 'base'), 'top15_score': var_shares(top15, 'score'),
}
# module variance shares
def module_var_shares(codes, target='score'):
    y = [B['base'][c] if target == 'base' else B['scores'][c] for c in codes]
    vy = var(y)
    return {mod: cov([MODP[c][mod] for c in codes], y) / vy for mod in MODULE_ORDER}

MVS = {k: module_var_shares(v, 'base' if k.endswith('base') else 'score')
       for k, v in [('all_base', m.codes), ('all_score', m.codes), ('sel_base', sel), ('sel_score', sel), ('non_base', non), ('non_score', non)]}

# mean contribution shares (share of score), by group
def mean_share(codes, fid):
    return mean([CP[c][fid] / B['scores'][c] for c in codes])

def agg_share(codes, fid):
    return sum(CP[c][fid] for c in codes) / sum(B['scores'][c] for c in codes)

groups = {'all71': m.codes, 'selected37': sel, 'top15': top15, 'top10': B['top10'], 'selected16_37': sel[15:], 'nonselected34': non}
SH = {}
for gname, codes in groups.items():
    SH[gname] = {
        'mean_share_score': {fid: mean_share(codes, fid) for fid in m.fids},
        'agg_share_score': {fid: agg_share(codes, fid) for fid in m.fids},
        'mean_share_base': {fid: mean([CP[c][fid] / B['base'][c] for c in codes]) for fid in m.fids},
        'mod_mean_share': {mod: mean([MODP[c][mod] / B['scores'][c] for c in codes]) for mod in MODULE_ORDER},
        'mod_agg_share': {mod: sum(MODP[c][mod] for c in codes) / sum(B['scores'][c] for c in codes) for mod in MODULE_ORDER},
        'mean_score': mean([B['scores'][c] for c in codes]),
    }

print('\n[1] factor variance shares (cov(c_i, base)/var(base) | cov(c_i, score)/var(score)):')
print(' fid  name                 w   all_base all_score  sel_base sel_score  non_base non_score')
for fid in m.fids:
    print(f' f{fid:<2} {m.fnames[fid]:<16} {m.weights[fid]:>4}  {100*VS["all_base"][fid]:>7.1f}% {100*VS["all_score"][fid]:>8.1f}%  {100*VS["sel_base"][fid]:>7.1f}% {100*VS["sel_score"][fid]:>8.1f}%  {100*VS["non_base"][fid]:>7.1f}% {100*VS["non_score"][fid]:>8.1f}%')
print(f' risk (bonus-penalty): all_score={100*VS["all_score"]["risk"]:+.1f}% sel_score={100*VS["sel_score"]["risk"]:+.1f}% non_score={100*VS["non_score"]["risk"]:+.1f}% top15_score={100*VS["top15_score"]["risk"]:+.1f}%')
print(' module variance shares (base):')
for k in ['all_base', 'sel_base', 'non_base']:
    print('  ', k, {mod: round(100 * v, 1) for mod, v in MVS[k].items()})
print(' module variance shares (score):')
for k in ['all_score', 'sel_score', 'non_score']:
    print('  ', k, {mod: round(100 * v, 1) for mod, v in MVS[k].items()})
print('\n mean contribution share of score:')
print(' group          ' + ' '.join(f'f{fid:<2}' for fid in m.fids) + '  | modules Q/V/M/C')
for gname in ['all71', 'selected37', 'top15', 'selected16_37', 'nonselected34']:
    row = ' '.join(f'{100*SH[gname]["mean_share_score"][fid]:>4.1f}' for fid in m.fids)
    mods = '/'.join(f'{100*SH[gname]["mod_mean_share"][mod]:.1f}' for mod in MODULE_ORDER)
    print(f' {gname:<14} {row}  | {mods}')
print('\n module mean share (Q/V/M/C) & mean score:')
for gname, codes in groups.items():
    print(f' {gname:<14} score={SH[gname]["mean_score"]:.2f} Q={100*SH[gname]["mod_mean_share"]["质量与增长"]:.1f} V={100*SH[gname]["mod_mean_share"]["估值与分红"]:.1f} M={100*SH[gname]["mod_mean_share"]["护城河"]:.1f} C={100*SH[gname]["mod_mean_share"]["周期"]:.1f}  (agg Q={100*SH[gname]["mod_agg_share"]["质量与增长"]:.1f} V={100*SH[gname]["mod_agg_share"]["估值与分红"]:.1f} M={100*SH[gname]["mod_agg_share"]["护城河"]:.1f} C={100*SH[gname]["mod_agg_share"]["周期"]:.1f})')

# selected vs non contribution point gaps
print('\n contribution point gap selected37 - nonselected34 (mean), and factor score gap:')
for fid in m.fids:
    g = mean([CP[c][fid] for c in sel]) - mean([CP[c][fid] for c in non])
    fs = mean([m.F[fid][c] for c in sel if m.F[fid][c] is not None]) - mean([m.F[fid][c] for c in non if m.F[fid][c] is not None])
    print(f' f{fid:<2} {m.fnames[fid]:<16} pts_gap={g:+.2f} score_gap={fs:+.1f}')
print('\n top15 - selected16_37 contribution point gap:')
for fid in m.fids:
    g = mean([CP[c][fid] for c in top15]) - mean([CP[c][fid] for c in sel[15:]])
    fs = mean([m.F[fid][c] for c in top15 if m.F[fid][c] is not None]) - mean([m.F[fid][c] for c in sel[15:] if m.F[fid][c] is not None])
    print(f' f{fid:<2} {m.fnames[fid]:<16} pts_gap={g:+.2f} score_gap={fs:+.1f}')

# top15 table
print('\n[top15] rank name score | Q V M C | bonus pen | f6pts f6share | nonval_share | top3 factors')
top15_rows = []
for i, c in enumerate(top15, 1):
    s = m.by[c]
    mods = MODP[c]
    f6 = CP[c][6]
    nonval = 1 - (CP[c][4] + CP[c][6]) / B['scores'][c]
    top3 = sorted(m.fids, key=lambda fid: -CP[c][fid])[:3]
    ts = ', '.join(f'f{fid} {CP[c][fid]:.1f}({100*CP[c][fid]/B["scores"][c]:.1f}%)' for fid in top3)
    print(f' {i:>2} {s["name"]:<6} {B["scores"][c]:5.2f} | {mods["质量与增长"]:5.2f} {mods["估值与分红"]:5.2f} {mods["护城河"]:5.2f} {mods["周期"]:4.2f} | {B["bonus"][c]:.0f} {B["penalty"][c]:.0f} | {f6:4.1f} {100*f6/B["scores"][c]:5.1f}% | {100*nonval:5.1f}% | {ts}')
    top15_rows.append(dict(rank=i, name=s['name'], code=c, score=B['scores'][c], base=B['base'][c], bonus=B['bonus'][c], penalty=B['penalty'][c],
                           q=mods['质量与增长'], v=mods['估值与分红'], moat=mods['护城河'], cyc=mods['周期'], f6=f6, f6share=100*f6/B['scores'][c], nonval=100*nonval,
                           top3=ts))

# write baseline/contrib CSV (all 71 with points and shares)
with open(OUT / 'baseline_contrib.csv', 'w', encoding='utf-8-sig', newline='') as f:
    w = csv.writer(f)
    w.writerow(['code', 'name', 'sector', 'rank', 'full_rank', 'global_rank', 'selected', 'price_status', 'score', 'score_base', 'bonus', 'penalty', 'weight_present', 'weight_coverage'] +
               [f'f{fid}_score' for fid in m.fids] + [f'f{fid}_pts' for fid in m.fids] + [f'f{fid}_share_score' for fid in m.fids] +
               [f'{mod}_pts' for mod in MODULE_ORDER] + [f'{mod}_share' for mod in MODULE_ORDER])
    for c in sorted(m.codes, key=lambda c: (-B['scores'][c], c)):
        s = m.by[c]
        w.writerow([c, s['name'], s['sector'], s['rank'], s['full_rank'], s.get('global_rank'), int(bool(s['selected'])), s['price_status'], round(B['scores'][c], 6), round(B['base'][c], 6), B['bonus'][c], B['penalty'][c], B['wp'][c], round(B['wp'][c] / 100, 2)] +
                   [None if m.F[fid][c] is None else round(m.F[fid][c], 4) for fid in m.fids] +
                   [round(CP[c][fid], 6) for fid in m.fids] +
                   [round(100 * CP[c][fid] / B['scores'][c], 4) for fid in m.fids] +
                   [round(MODP[c][mod], 6) for mod in MODULE_ORDER] +
                   [round(100 * MODP[c][mod] / B['scores'][c], 4) for mod in MODULE_ORDER])

# selected-37 contribution shares table (for report appendix)
with open(OUT / 'selected_contrib_shares.csv', 'w', encoding='utf-8-sig', newline='') as f:
    w = csv.writer(f)
    w.writerow(['rank', 'name', 'code', 'sector', 'score', 'base', 'bonus', 'penalty', 'f6', 'price_status', 'fair_gap'] +
               [f'f{fid}_share%' for fid in m.fids] + ['bonus_share%', 'penalty_share%', 'Q_share%', 'V_share%', 'M_share%', 'C_share%', 'nonval_share%'])
    for i, c in enumerate(sel, 1):
        s = m.by[c]
        w.writerow([i, s['name'], c, s['sector'], round(B['scores'][c], 4), round(B['base'][c], 4), B['bonus'][c], B['penalty'][c], round(s['factor6'], 2), s['price_status'], round(100 * s['fair_gap'], 2)] +
                   [round(100 * CP[c][fid] / B['scores'][c], 2) for fid in m.fids] +
                   [round(100 * B['bonus'][c] / B['scores'][c], 2), round(100 * B['penalty'][c] / B['scores'][c], 2)] +
                   [round(100 * MODP[c][mod] / B['scores'][c], 2) for mod in MODULE_ORDER] +
                   [round(100 * (1 - (CP[c][4] + CP[c][6]) / B['scores'][c]), 2)])

# ---------------- 2. valuation distribution ----------------
def qs(xs, ps=(0, 5, 10, 25, 50, 75, 90, 95, 100)):
    a = sorted(xs)
    out = {}
    for p in ps:
        if p == 0:
            out[p] = a[0]
        elif p == 100:
            out[p] = a[-1]
        else:
            k = (len(a) - 1) * p / 100.0
            lo = int(math.floor(k)); hi = int(math.ceil(k))
            out[p] = a[lo] + (a[hi] - a[lo]) * (k - lo)
    return out

def desc(xs):
    return dict(n=len(xs), mean=mean(xs), sd=math.sqrt(var(xs)), mn=min(xs), mx=max(xs), **{f'p{p}': qs(xs)[p] for p in (5, 10, 25, 50, 75, 90, 95)})

f6_all = [m.by[c]['factor6'] for c in m.codes]
f6_sel = [m.by[c]['factor6'] for c in sel]
f6_top15 = [m.by[c]['factor6'] for c in top15]
gap_all = [m.by[c]['fair_gap'] for c in m.codes]
ratio_all = [(m.by[c]['fair_plo'] + m.by[c]['fair_phi']) / 2 / m.by[c]['price'] for c in m.codes]
print('\n[2] valuation distribution:')
print(' f6 all:', desc(f6_all))
print(' f6 selected:', desc(f6_sel))
print(' f6 top15:', desc(f6_top15))
print(' fair_gap all:', desc(gap_all))
print(' mid/price all:', desc(ratio_all))
print(' price all:', desc([m.by[c]['price'] for c in m.codes]))
print(' fair_mid all:', desc([(m.by[c]['fair_plo'] + m.by[c]['fair_phi']) / 2 for c in m.codes]))
for label, codes in [('all71', m.codes), ('selected37', sel), ('top15', top15), ('nonselected34', non)]:
    f6 = [m.by[c]['factor6'] for c in codes]
    st = Counter(m.by[c]['price_status'] for c in codes)
    print(f' {label}: f6==0(<=.5)={sum(1 for x in f6 if x<=.5)} <=5={sum(1 for x in f6 if x<=5)} <=10={sum(1 for x in f6 if x<=10)} <=20={sum(1 for x in f6 if x<=20)} >=90={sum(1 for x in f6 if x>=90)} >=95={sum(1 for x in f6 if x>=95)} ==100={sum(1 for x in f6 if x>=99.999)} ; status={dict(st)}')
print(' selected price_rank count:', sum(1 for c in sel if m.by[c].get('price_rank')), 'max rank', max(m.by[c].get('price_rank') or 0 for c in sel))
above = [c for c in sel if m.by[c]['price_status'] == '高于区间']
below = [c for c in sel if m.by[c]['price_status'] == '低于区间']
inr = [c for c in sel if m.by[c]['price_status'] == '区间内']
print(' selected above:', [(i + 1, m.by[c]['name'], round(B['scores'][c], 2), round(100 * m.by[c]['fair_gap'], 1), round(m.by[c]['factor6'], 1)) for i, c in enumerate(above)])
print(' selected below:', [(m.by[c]['name'], round(B['scores'][c], 2), round(100 * m.by[c]['fair_gap'], 1), round(m.by[c]['factor6'], 1)) for c in below])
print(' selected in-range:', [(m.by[c]['name'], round(B['scores'][c], 2), round(100 * m.by[c]['fair_gap'], 1), round(m.by[c]['factor6'], 1)) for c in inr])
print(' all high-price count:', sum(1 for c in m.codes if m.by[c]['price_status'] == '高于区间'), 'in-range:', sum(1 for c in m.codes if m.by[c]['price_status'] == '区间内'), 'below:', sum(1 for c in m.codes if m.by[c]['price_status'] == '低于区间'))

# low-f6 selected table
print('\n[low-f6 selected] rank name score f6 gap% | Q V M C | f0 f1 f2 f3 f4 f6 f7 f9-f12 | nonval_share | top3')
lowf6 = [c for c in sel if m.by[c]['factor6'] <= 25]
for c in lowf6:
    s = m.by[c]; mods = MODP[c]
    top3 = sorted(m.fids, key=lambda fid: -CP[c][fid])[:3]
    ts = ', '.join(f'f{fid} {100*CP[c][fid]/B["scores"][c]:.1f}%' for fid in top3)
    nonval = 100 * (1 - (CP[c][4] + CP[c][6]) / B['scores'][c])
    print(f' {s["global_rank"]:>2} {s["name"]:<6} {B["scores"][c]:5.2f} {s["factor6"]:5.1f} {100*s["fair_gap"]:6.1f} | {mods["质量与增长"]:5.1f} {mods["估值与分红"]:5.1f} {mods["护城河"]:5.1f} {mods["周期"]:4.1f} | ' + ' '.join(f'{m.F[fid][c]:5.1f}' for fid in [0,1,2,3,4,6,7]) + ' | ' + str(round(nonval,1)) + '% | ' + ts)

# ---------------- 3. correlation / VIF / PCA / regression ----------------
print('\n[3] correlations (pairwise; n=71 or 68 where f3 missing):')
pairs = []
for i, a in enumerate(m.fids):
    for b in m.fids[i + 1:]:
        r, n = pearson([m.F[a][c] for c in m.codes], [m.F[b][c] for c in m.codes])
        rho, _ = spearman([m.F[a][c] for c in m.codes], [m.F[b][c] for c in m.codes])
        pairs.append((a, b, r, rho, n))
pairs.sort(key=lambda t: -abs(t[2] if t[2] is not None else 0))
for a, b, r, rho, n in pairs[:18]:
    print(f' f{a:<2}~f{b:<2} {m.fnames[a]:<8}~{m.fnames[b]:<8} pearson={r:+.3f} spearman={rho:+.3f} n={n}')
print(' pairs |pearson|>0.5:', [(f'f{a}~f{b}', round(r, 3), round(rho, 3)) for a, b, r, rho, n in pairs if r is not None and abs(r) > 0.5])
print(' pairs |spearman|>0.5:', [(f'f{a}~f{b}', round(r, 3), round(rho, 3)) for a, b, r, rho, n in pairs if rho is not None and abs(rho) > 0.5])
# write matrices
for kind, fn in [('pearson', pearson), ('spearman', spearman)]:
    with open(OUT / f'corr_{kind}.csv', 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow([''] + [f'f{fid} {m.fnames[fid]}' for fid in m.fids])
        for a in m.fids:
            row = [f'f{a} {m.fnames[a]}']
            for b in m.fids:
                if a == b:
                    row.append(1.0)
                else:
                    row.append(round(fn([m.F[a][c] for c in m.codes], [m.F[b][c] for c in m.codes])[0], 4))
            w.writerow(row)

# complete cases for VIF/PCA/regression
complete = [c for c in m.codes if all(m.F[fid][c] is not None for fid in m.fids)]
print(f' complete cases={len(complete)}')
if np is not None:
    X = np.array([[m.F[fid][c] for fid in m.fids] for c in complete], dtype=float)
    Z = (X - X.mean(0)) / X.std(0, ddof=1)
    R = np.corrcoef(Z, rowvar=False)
    ev = np.linalg.eigvalsh(R)[::-1]
    print(' condition number of corr matrix:', round(float(ev[0] / ev[-1]), 1))
    Rinv = np.linalg.pinv(R)
    vif = np.diag(Rinv)
    print(' VIF: ' + ', '.join(f'f{fid}={vif[i]:.2f}' for i, fid in enumerate(m.fids)))
    evec = np.linalg.eigh(R)[1][:, ::-1]
    # orient each PC so that its largest-|loading| is positive
    for k in range(3):
        j = int(np.argmax(np.abs(evec[:, k])))
        if evec[j, k] < 0:
            evec[:, k] *= -1
    print(' PCA eigenvalues:', [round(float(x), 3) for x in ev])
    print(' PCA var%:', [round(100 * float(x) / len(m.fids), 1) for x in ev])
    print(' PCA cumulative%:', [round(100 * sum(float(x) for x in ev[:k + 1]) / len(m.fids), 1) for k in range(len(ev))])
    print(' effective number of factors (sum lambda)^2/sum lambda^2:', round(float(ev.sum() ** 2 / (ev ** 2).sum()), 2))
    for k in range(3):
        load = evec[:, k] * np.sqrt(ev[k])
        top = sorted(range(len(m.fids)), key=lambda i: -abs(load[i]))[:6]
        print(f' PC{k+1} ({100*ev[k]/len(m.fids):.1f}%): ' + ', '.join(f'f{m.fids[i]} {load[i]:+.2f}' for i in top))
    # objective vs subjective PCA
    for label, sub in [('objective f0-f4,f6,f7', [0, 1, 2, 3, 4, 6, 7]), ('subjective f8-f12', [8, 9, 10, 11, 12]), ('moat f9-f12', [9, 10, 11, 12]), ('valuation f4,f6', [4, 6])]:
        idx = [m.fids.index(fid) for fid in sub]
        Rs = R[np.ix_(idx, idx)]
        evs = np.linalg.eigvalsh(Rs)[::-1]
        print(f' PCA {label}: ev={[round(float(x),2) for x in evs]} var%={[round(100*float(x)/len(sub),1) for x in evs]} cum1={round(100*float(evs[0])/len(sub),1)} cum2={round(100*float(evs[:2].sum())/len(sub),1)}')

    # regressions: base on subsets of factor scores
    base_all = np.array([B['base'][c] for c in m.codes])
    base_c = np.array([B['base'][c] for c in complete])

    def r2(y, cols, subset_codes=None):
        if subset_codes is None:
            Xr = np.array([[m.F[fid][c] for fid in cols] for c in m.codes], dtype=float)
            yy = y
        else:
            Xr = np.array([[m.F[fid][c] for fid in cols] for c in subset_codes], dtype=float)
            yy = np.array([B['base'][c] for c in subset_codes], dtype=float)
        A = np.column_stack([np.ones(len(yy)), Xr])
        beta, *_ = np.linalg.lstsq(A, yy, rcond=None)
        pred = A @ beta
        return 1 - ((yy - pred) ** 2).sum() / ((yy - yy.mean()) ** 2).sum()

    regs = [
        ('f0 only', [0], None), ('f6 only', [6], None), ('f0+f6', [0, 6], None),
        ('f0+f4+f6', [0, 4, 6], None), ('valuation f4+f6', [4, 6], None),
        ('moat f9-f12', [9, 10, 11, 12], None), ('cycle f8', [8], None),
        ('subjective f8-f12', [8, 9, 10, 11, 12], None),
        ('quality f0,f1,f2,f3,f7', [0, 1, 2, 3, 7], complete),
        ('objective f0-f4,f6,f7', [0, 1, 2, 3, 4, 6, 7], complete),
        ('f0+f6+moat', [0, 6, 9, 10, 11, 12], None),
        ('all 12', m.fids, complete),
    ]
    print('\n regressions of score_base on factor scores (OLS, R^2):')
    for label, cols, sub in regs:
        print(f'  {label:<26} R2={r2(base_all, cols, sub):.3f}  (n={len(sub) if sub else len(m.codes)})')
    # module-score regression: weighted average score within each module
    def mod_score(c, mod):
        fids = [fid for fid in m.fids if factor_module(fid) == mod and m.F[fid][c] is not None]
        wsum = sum(m.weights[fid] for fid in fids)
        return sum(m.weights[fid] * m.F[fid][c] for fid in fids) / wsum if wsum else None
    Xm = np.array([[mod_score(c, mod) for mod in MODULE_ORDER] for c in m.codes], dtype=float)
    A = np.column_stack([np.ones(len(Xm)), Xm])
    beta, *_ = np.linalg.lstsq(A, base_all, rcond=None)
    pred = A @ beta
    print(' module-average-score regression R2:', round(float(1 - ((base_all - pred) ** 2).sum() / ((base_all - base_all.mean()) ** 2).sum()), 3), 'beta=', [round(float(b), 3) for b in beta])

# ---------------- 4. risk descriptive ----------------
print('\n[4] risk adjustments:')
print(' bonus counts:', Counter(m.by[c]['bonus'] for c in m.codes), 'sum bonus', round(sum(B['bonus'][c] for c in m.codes), 1))
print(' penalty counts:', Counter(m.by[c]['penalty'] for c in m.codes), 'sum penalty', round(sum(B['penalty'][c] for c in m.codes), 1))
print(' penalty>0:', [(m.by[c]['name'], m.by[c]['penalty'], round(B['base'][c], 2), round(B['scores'][c], 2), round(m.by[c]['score'], 2)) for c in m.codes if m.by[c]['penalty'] > 0])
print(' bonus=0:', [m.by[c]['name'] for c in m.codes if m.by[c]['bonus'] == 0])
print(' base<55 but score>=55:', [(m.by[c]['name'], round(B['base'][c], 2), round(B['scores'][c], 2)) for c in m.codes if B['base'][c] < 55 <= B['scores'][c]])
print(' base>=55 but score<55:', [(m.by[c]['name'], round(B['base'][c], 2), round(B['scores'][c], 2)) for c in m.codes if B['base'][c] >= 55 > B['scores'][c]])
print(' selected with base<55:', [(m.by[c]['name'], round(B['base'][c], 2), round(B['scores'][c], 2)) for c in sel if B['base'][c] < 55])
print(' non-selected with score>=55:', [(m.by[c]['name'], round(B['scores'][c], 2), m.by[c]['sector'], m.by[c]['rank']) for c in m.codes if (not m.by[c]['selected']) and B['scores'][c] >= 55])
print(' non-selected with score>=55, base vs bonus/penalty:', [(m.by[c]['name'], round(B['base'][c], 2), B['bonus'][c], B['penalty'][c]) for c in m.codes if (not m.by[c]['selected']) and B['scores'][c] >= 55])

# ---------------- 6. .2 vs .3 ----------------
print('\n[6] .2 vs .3:')
old = load_old()
o_by = {s['code']: s for s in old['stocks']}
o_codes = [s['code'] for s in old['stocks']]
o_w = {i: old['factors'][i][1] for i in range(len(old['factors']))}
# .2 factor ids: 0..12 positional; factor f5 weight 0
ids2 = list(range(len(old['factors'])))
o_F = {fid: {s['code']: s.get(f'factor{fid}') for s in old['stocks']} for fid in ids2}
def base_of(weights, F, codes, fids):
    out = {}
    for c in codes:
        valid = [(F[fid][c], weights[fid]) for fid in fids if F[fid][c] is not None and weights[fid] != 0]
        s = sum(w for _, w in valid)
        out[c] = sum(a * w for a, w in valid) / s if s else 0.0
    return out
o_base = base_of(o_w, o_F, o_codes, ids2)
o_score = {c: o_by[c]['score'] for c in o_codes}
o_check = max(abs(o_base[c] - o_score[c]) for c in o_codes)
o_sel = [c for c in o_codes if o_by[c]['selected']]
o_sel_sorted = sorted(o_sel, key=lambda c: (-o_score[c], c))
print(f' .2 selected={len(o_sel)} top3={[o_by[c]["name"] for c in o_sel_sorted[:3]]} scores={[round(o_score[c],2) for c in o_sel_sorted[:3]]} base-verify maxerr={o_check:.2e}')
print(' .2 top10:', [(o_by[c]['name'], round(o_score[c], 2)) for c in o_sel_sorted[:10]])
print(' .3 top10:', [(m.by[c]['name'], round(B['scores'][c], 2)) for c in sel[:10]])
o_full = sorted(o_codes, key=lambda c: (-o_score[c], c))
o_selected_rank = {c: i + 1 for i, c in enumerate(o_sel_sorted)}
b_selected_rank = {c: i + 1 for i, c in enumerate(sel)}
print(' selected overlap:', len(set(o_sel) & set(sel)), 'Jaccard', round(len(set(o_sel) & set(sel)) / len(set(o_sel) | set(sel)), 3))
print(' top10 overlap:', len(set(o_sel_sorted[:10]) & set(sel[:10])), 'top15 overlap:', len(set(o_sel_sorted[:15]) & set(sel[:15])))
print(' .2 top15:', [o_by[c]['name'] for c in o_sel_sorted[:15]])
print(' .3 top15:', [m.by[c]['name'] for c in sel[:15]])
print(' .2 removed (in .2 not .3):', [o_by[c]['name'] for c in o_sel if c not in set(sel)])
print(' .3 added (in .3 not .2):', [m.by[c]['name'] for c in sel if c not in set(o_sel)])
print(' rank corr all71: spearman=', round(spearman([o_score[c] for c in o_codes], [B['scores'][c] for c in o_codes])[0], 3), 'kendall=', round(kendall([o_score[c] for c in o_codes], [B['scores'][c] for c in o_codes]), 3))
common_sel = [c for c in o_sel if c in set(sel)]
print(' common selected=', len(common_sel))
moves = []
for c in common_sel:
    moves.append((c, o_selected_rank[c], b_selected_rank[c], b_selected_rank[c] - o_selected_rank[c], o_score[c], B['scores'][c]))
moves.sort(key=lambda t: -abs(t[3]))
print(' common selected rank moves (.2 rank -> .3 rank, d):')
for c, r2_, r3_, dr, s2, s3 in moves:
    print(f'  {m.by[c]["name"]:<6} {r2_:>2}->{r3_:<2} ({dr:+d}) score {s2:.2f}->{s3:.2f} ({s3-s2:+.2f})')
# decomposition for all 71
def decomp(c):
    f2 = {fid: o_F[fid][c] for fid in ids2}
    f3 = {fid: m.F[fid][c] for fid in m.fids}
    # old weights on new factors (same fids, map f5 ignored)
    w2 = {fid: o_w[fid] for fid in ids2}
    w3 = {fid: m.weights[fid] for fid in m.fids}
    def wavg(F, w, fids):
        valid = [(F[fid], w[fid]) for fid in fids if F[fid] is not None and w[fid] != 0]
        s = sum(x for _, x in valid)
        return sum(a * x for a, x in valid) / s if s else 0.0
    b2 = wavg(f2, w2, ids2)
    old_w_new_f = wavg({**f2, **f3}, w2, ids2)  # new factor scores, old weights (f5 present but 0 in old)
    b3 = wavg(f3, w3, m.fids)
    factor_effect = old_w_new_f - b2
    weight_effect = b3 - old_w_new_f
    risk = B['bonus'][c] - B['penalty'][c]
    return b2, b3, factor_effect, weight_effect, risk, b3 + risk - o_score[c]
dec = {c: decomp(c) for c in m.codes}
ds = sorted(m.codes, key=lambda c: -abs(B['scores'][c] - o_score[c]))
print('\n top 15 |score change| decomposition: factor effect (old weights) + weight effect + risk:')
for c in ds[:15]:
    b2, b3, fe, we, rk, chk = dec[c]
    print(f' {m.by[c]["name"]:<6} score {o_score[c]:6.2f}->{B["scores"][c]:6.2f} ({B["scores"][c]-o_score[c]:+6.2f}) = base {b2:.2f}->{b3:.2f} | factor {fe:+6.2f} weight {we:+5.2f} risk {rk:+5.1f}')
# factor contributions to factor effect for key stocks
print('\n factor-level contribution to factor effect for key names (old weights):')
for c in [c for c in m.codes if m.by[c]['name'] in ['中国人保', '中国平安', '宇通客车', '中远海控', '五粮液', '招商银行', '新华保险', '格力电器', '中国太保', '恒瑞医药', '中国人寿', '九安医疗', '江苏银行', '兴业银行', '中国神华', '国投电力', '山西汾酒']]:
    w2 = {fid: o_w[fid] for fid in ids2}
    W = sum(w2[fid] for fid in ids2 if o_F[fid][c] is not None and w2[fid] != 0)
    terms = []
    for fid in ids2:
        a = o_F[fid][c]; b = m.F.get(fid, {}).get(c)
        if a is None or b is None or w2[fid] == 0:
            continue
        dv = (b - a) * w2[fid] / W
        if abs(dv) >= 0.25:
            terms.append((dv, fid, a, b))
    terms.sort(key=lambda t: -abs(t[0]))
    print(f' {m.by[c]["name"]:<6} factor_effect={dec[c][2]:+.2f}: ' + '; '.join(f'f{fid} {a:.1f}->{b:.1f} ({dv:+.2f})' for dv, fid, a, b in terms[:6]))

# save oldnew.csv
with open(OUT / 'oldnew.csv', 'w', encoding='utf-8-sig', newline='') as f:
    w = csv.writer(f)
    w.writerow(['code', 'name', 'sector', 'selected_2', 'selected_3', 'score_2', 'score_3', 'dscore', 'rank2', 'rank3', 'drank', 'factor_effect', 'weight_effect', 'risk_effect', 'f0_2', 'f0_3', 'f6_2', 'f6_3', 'f2_2', 'f2_3'])
    for c in m.codes:
        b2, b3, fe, we, rk, chk = dec[c]
        w.writerow([c, m.by[c]['name'], m.by[c]['sector'], int(o_by[c]['selected']), int(m.by[c]['selected']), round(o_score[c], 4), round(B['scores'][c], 4),
                    round(B['scores'][c] - o_score[c], 4), o_full.index(c) + 1, full_order.index(c) + 1, full_order.index(c) - o_full.index(c),
                    round(fe, 4), round(we, 4), round(rk, 2), round(o_by[c]['factor0'], 2), round(m.by[c]['factor0'], 2), round(o_by[c]['factor6'], 2), round(m.by[c]['factor6'], 2), round(o_by[c]['factor2'], 2), round(m.by[c]['factor2'], 2)])

# ---------------- 7. history / backtest feasibility ----------------
print('\n[7] history / backtest:')
h = d['history']
fields = ['code', 'name', 'date', 'price', 'market_cap', 'PE_TTM', 'PB_MRQ', 'source', 'report_period', 'notice_date']
print(' rows:', len(h), 'codes:', len(set(x[0] for x in h)), 'date range:', min(x[2] for x in h), '..', max(x[2] for x in h))
print(' sources:', Counter(x[7] for x in h))
rc = Counter(x[0] for x in h)
print(' rows/code min/median/max:', min(rc.values()), statistics.median(rc.values()), max(rc.values()))
print(' first date by code: min', min(x[2] for x in h), '; codes whose first row after 2017-01-01:', sorted({m.by[c]['name']: min(x[2] for x in h if x[0] == c) for c in m.codes if min(x[2] for x in h if x[0] == c) > '2017-01-01'}.items())[:12])
print(' history_applied:', Counter(s.get('history_applied') for s in m.stocks))
print(' historical_weight:', d.get('historical_weight'), '; rows have fields:', fields)
print(' field null counts in history: price', sum(1 for x in h if x[3] is None), 'mcap', sum(1 for x in h if x[4] is None), 'PE', sum(1 for x in h if x[5] is None), 'PB', sum(1 for x in h if x[6] is None))
print(' max date:', max(x[2] for x in h), 'asof:', d['asof'], '-> no forward prices/returns after asof; no financial statement history; only current 71 names')
print(' dividends:', len(d.get('dividends', [])), 'overlap:', len(d.get('overlap', [])))

# save core.json summary
def rnd(dct):
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in dct.items()}

summary = {
    'baseline': {'selected': B['n'], 'top3': m.names(B['top3']), 'top10': m.names(B['top10']), 'maxerr': maxerr},
    'var_base': {('f%d' % fid): round(100 * VS['all_base'][fid], 2) for fid in m.fids},
    'var_base_sel': {('f%d' % fid): round(100 * VS['sel_base'][fid], 2) for fid in m.fids},
    'var_score': {('f%d' % fid): round(100 * VS['all_score'][fid], 2) for fid in m.fids},
    'var_score_sel': {('f%d' % fid): round(100 * VS['sel_score'][fid], 2) for fid in m.fids},
    'risk_var_share': {'all': round(100 * VS['all_score']['risk'], 2), 'sel': round(100 * VS['sel_score']['risk'], 2), 'top15': round(100 * VS['top15_score']['risk'], 2)},
    'module_var_base': {k: {mod: round(100 * v, 2) for mod, v in MVS[k].items()} for k in ['all_base', 'sel_base', 'non_base']},
    'module_var_score': {k: {mod: round(100 * v, 2) for mod, v in MVS[k].items()} for k in ['all_score', 'sel_score', 'non_score']},
    'mean_share': {g: {('f%d' % fid): round(100 * SH[g]['mean_share_score'][fid], 2) for fid in m.fids} for g in ['all71', 'selected37', 'top15', 'selected16_37', 'nonselected34']},
    'mod_mean_share': {g: {mod: round(100 * SH[g]['mod_mean_share'][mod], 2) for mod in MODULE_ORDER} for g in ['all71', 'selected37', 'top15', 'selected16_37', 'nonselected34']},
    'valuation': {'f6_all': rnd(desc(f6_all)), 'f6_sel': rnd(desc(f6_sel)), 'gap_all': rnd(desc(gap_all)), 'ratio_all': rnd(desc(ratio_all)), 'price_all': rnd(desc([m.by[c]['price'] for c in m.codes]))},
    'status_selected': dict(Counter(m.by[c]['price_status'] for c in sel)),
    'status_all': dict(Counter(m.by[c]['price_status'] for c in m.codes)),
    'above': [(m.by[c]['name'], round(B['scores'][c], 2), round(100 * m.by[c]['fair_gap'], 1), round(m.by[c]['factor6'], 1)) for c in above],
    'below': [(m.by[c]['name'], round(B['scores'][c], 2), round(100 * m.by[c]['fair_gap'], 1), round(m.by[c]['factor6'], 1)) for c in below],
    'inrange': [(m.by[c]['name'], round(B['scores'][c], 2), round(100 * m.by[c]['fair_gap'], 1), round(m.by[c]['factor6'], 1)) for c in inr],
    'corr_pairs': [(f'f{a}~f{b}', round(r, 3), round(rho, 3)) for a, b, r, rho, n in pairs[:14]],
    'oldnew': {'selected_overlap': len(set(o_sel) & set(sel)), 'top10_overlap': len(set(o_sel_sorted[:10]) & set(sel[:10])), 'top15_overlap': len(set(o_sel_sorted[:15]) & set(sel[:15])),
               'removed': [o_by[c]['name'] for c in o_sel if c not in set(sel)], 'added': [m.by[c]['name'] for c in sel if c not in set(o_sel)],
               'rank_spearman': round(spearman([o_score[c] for c in o_codes], [B['scores'][c] for c in o_codes])[0], 3),
               'rank_kendall': round(kendall([o_score[c] for c in o_codes], [B['scores'][c] for c in o_codes]), 3)},
    'history': {'rows': len(h), 'codes': len(set(x[0] for x in h)), 'start': min(x[2] for x in h), 'end': max(x[2] for x in h), 'sources': dict(Counter(x[7] for x in h)), 'history_applied': sum(1 for s in m.stocks if s.get('history_applied'))},
}
(OUT / 'core.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
print('\nwritten', OUT / 'core.json')
