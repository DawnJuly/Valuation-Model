# -*- coding: utf-8 -*-
"""Independent recomputation of .3 snapshot factors, anchors, fair values, scores and ranks from raw snapshot fields.
Does NOT import model code. Reads only model.json. Outputs a text report to stdout.
"""
import json, math, statistics, sys
from datetime import date
from pathlib import Path

MODEL = Path('D:/Files/06_财报/a_share_finance/投资模型/数据/model.json')
d = json.loads(MODEL.read_text(encoding='utf-8'))
S = d['stocks']; sec = d['sectors']; facs = d['factors']; ids = d['factor_ids']; sel = d['selection']
risk = d['risk_settings']; asof = date.fromisoformat(d['asof']); hw = d.get('horizon_weights', [30,40,30])
FIN = {'银行', '保险'}
W = {fid: f[1] for fid, f in zip(ids, facs)}
TOTAL = sum(f[1] for f in facs)

def clip(x, lo=0.0, hi=100.0): return max(lo, min(hi, x))
def pos(x): return isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0
def num(x): return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
def ratio(a, b): return a / b if num(a) and num(b) and b > 0 else None
def ago(stamp, years):
    try: return stamp.replace(year=stamp.year - years)
    except ValueError: return stamp.replace(year=stamp.year - years, day=28)
def median(xs):
    xs = [x for x in xs if num(x)]
    return statistics.median(xs) if xs else None
def blend(*pairs):
    v = [(x, w) for x, w in pairs if num(x)]
    return sum(x * w for x, w in v) / sum(w for _, w in v) if v else None

issues = []
def chk(tag, code, got, exp, tol=1e-7):
    if exp is None or got is None:
        if exp is None and got is None: return
        issues.append(f'{tag} {code}: got={got!r} exp={exp!r}')
        return
    try:
        if abs(got - exp) > tol:
            issues.append(f'{tag} {code}: got={got!r} exp={exp!r} diff={got-exp:.2e}')
    except TypeError:
        issues.append(f'{tag} {code}: got={got!r} exp={exp!r}')

# ---------- per-stock recomputation ----------
R = {}
for s in S:
    c = s['code']; sec_name = s['sector']; out = {}
    ann = s.get('annual_finance') or []
    adj3 = [x['adj'] for x in ann[:3] if num(x.get('adj'))]
    observed = [x for x in adj3]
    adj3med = s.get('adj3annual')
    # factor0
    roe_anchor = s.get('roe_anchor')
    scale = 0.17 if sec_name == '银行' else 0.20 if sec_name == '保险' else 0.22
    out['factor0'] = clip(roe_anchor / scale * 100) if num(roe_anchor) else None
    # factor1
    if len(observed) >= 2:
        f_a = sum(1 for x in observed if x > 0) / len(observed)
        spread = (statistics.pstdev(observed) / adj3med) if pos(adj3med) else 1.0
        out['factor1'] = 60 * f_a + 0.4 * clip(100 * (1 - spread))
    else:
        out['factor1'] = None
    # factor2
    if sec_name == '银行':
        cap = s.get('capital'); npl = s.get('npl')
        out['factor2'] = (clip((cap - .08) / .08 * 100) + clip((.025 - npl) / .021 * 100)) / 2 if num(cap) and num(npl) else None
    elif sec_name == '保险':
        sol = s.get('f2_solvency')
        out['factor2'] = clip((sol - 1) / 1.5 * 100) if num(sol) else None
    else:
        cfo3 = s.get('cfo3pct')
        cash = clip((cfo3 - .5) * 100) if num(cfo3) else None
        fcfs = [x['fcf'] for x in ann[:3] if num(x.get('fcf'))]
        fcf_grade = 100 * sum(1 for x in fcfs if x > 0) / len(fcfs) if len(fcfs) >= 2 else None
        out['factor2'] = blend((cash, 1), (fcf_grade, 1))
    # factor3
    g3 = s.get('growth3')
    out['factor3'] = clip((g3 + .15) / .35 * 100) if num(g3) else None
    # factor4
    dy = s.get('div_yield')
    out['factor4'] = clip(100 * dy / .08) if num(dy) else None
    # fair values (PB/PE recomputed; PS/FCF not derivable from slim fields -> compare to any stored fair_m*)
    typ = sec[sec_name][0]; rlo, rhi, glo, ghi = sec[sec_name][1:5]
    roe = s.get('roe_anchor'); prem = s.get('premium') or 0; price = s.get('price')
    bps = s.get('bps'); fcf_a = s.get('fcf_anchor'); fcf5 = s.get('fcf5'); sh = s.get('shares'); rev = s.get('rev')
    eps_a = ratio(s.get('anchor_profit', s.get('adj5')), sh)
    eps5 = ratio(s.get('adj5'), sh)
    anchor = {'PB': bps, 'PE': eps_a, 'PS': ratio(rev, sh), 'FCF': ratio(fcf_a if num(fcf_a) else fcf5, sh)}.get(typ)
    fair_lo = fair_hi = None
    if typ in ('PB', 'PE') and num(roe) and pos(anchor) and 0 < rlo <= rhi and glo <= ghi and rlo > min(ghi, .8 * roe):
        vals = []
        for r in (rlo, rhi):
            for raw_g in (glo, ghi):
                g = min(raw_g, .8 * roe)
                m = (roe - g) / (r - g) if typ == 'PB' else (1 - g / roe) * (1 + g) / (r - g)
                vals.append(m * anchor)
        fair_lo, fair_hi = min(vals), max(vals)
        # historical blend: same logic as refresh_prices.update_prices_and_scores L103-116
        h = d['valuation_history'][sec_name]
        mult = h[3:5] if typ == 'PB' else h[1:3]
        current = s.get('pb') if typ == 'PB' else s.get('pe')
        active = bool(s.get('history_applied')) and pos(current) and all(pos(m) for m in mult)
        if active:
            w = d['historical_weight']
            fund_lo = (1 - w) * fair_lo + w * max(.6 * fair_lo, min(1.4 * fair_lo, price * mult[0] / current))
            fund_hi = (1 - w) * fair_hi + w * max(.6 * fair_hi, min(1.4 * fair_hi, price * mult[1] / current))
            fair_lo, fair_hi = fund_lo, fund_hi
        fair_lo, fair_hi = fair_lo * (1 + prem), fair_hi * (1 + prem)
    out['fair_lo_expected'] = fair_lo; out['fair_hi_expected'] = fair_hi
    # factor6 from snapshot fair values
    flo, fhi = s.get('fair_plo'), s.get('fair_phi')
    out['factor6'] = clip(100 * ((flo + fhi) / (2 * price) - .5)) if num(flo) and num(fhi) and pos(price) else None
    # factor7
    sig = [max(-.25, min(.25, x)) for x in (s.get('q_yoy'), s.get('ytd_cagr2')) if num(x)]
    out['factor7'] = clip(50 + 200 * sum(sig) / len(sig)) if sig else None
    # factor8
    cs, cm, cl = s.get('cycle_short'), s.get('cycle_medium'), s.get('cycle_long')
    out['factor8'] = (cs * 30 + cm * 40 + cl * 30) / 100 if all(num(x) for x in (cs, cm, cl)) else None
    # factor9-12
    ms = s.get('moat_scores') or []
    for j, k in enumerate(['intangible', 'switching', 'network', 'cost']):
        out['factor' + str(9 + j)] = ms[j] if j < len(ms) else None
    R[c] = out

for s in S:
    c = s['code']; out = R[c]
    for k in ['factor0','factor1','factor2','factor3','factor4','factor6','factor7','factor8','factor9','factor10','factor11','factor12']:
        chk(k, c, s.get(k), out[k])

# fair value consistency for PB/PE (stock-level fair_m * anchor * (1+premium) then blob)
for s in S:
    c = s['code']; sec_name = s['sector']; typ = sec[sec_name][0]
    if typ not in ('PB', 'PE'): continue
    prem = s.get('premium') or 0
    # reverse-engineer: fair_plo / (1+premium) = fund * anchor... compare with expected
    exp_lo = R[c]['fair_lo_expected']; exp_hi = R[c]['fair_hi_expected']
    got_lo, got_hi = s.get('fair_plo'), s.get('fair_phi')
    if exp_lo is None:
        if got_lo is not None or got_hi is not None:
            issues.append(f'fair {c}: expected None but got {got_lo},{got_hi}')
    else:
        for tag, got, exp in (('fair_plo', got_lo, exp_lo), ('fair_phi', got_hi, exp_hi)):
            if got is None or abs(got - exp) > max(1e-7, abs(exp) * 1e-9):
                issues.append(f'fair {c} {tag}: got={got!r} exp={exp!r} prem={prem} anchor/key={typ}')

# ---------- score / rank / selection ----------
scores = {}
for s in S:
    c = s['code']; out = R[c]
    valid = [(out['factor' + str(i)], W[i]) for i in ids if out['factor' + str(i)] is not None]
    wp = sum(w for _, w in valid)
    base = sum(v * w for v, w in valid) / wp if wp > 0 else None
    # risk
    years = s.get('years10'); positive = s.get('profitable10')
    if num(years) and years >= 8:
        if positive == 10: bonus = 3
        elif positive / years >= .9: bonus = 2
        elif positive / years >= .8: bonus = 1
        else: bonus = 0
    else:
        bonus = 0
    bonus = bonus * risk['long_bonus'] / 3
    pen = 0
    if s.get('correction'): pen += risk['correction_penalty']
    wd = s.get('worst_drop')
    if num(wd) and wd <= risk['earnings_cutoff']: pen += risk['earnings_penalty']
    score = clip(base + bonus - pen) if base is not None else None
    scores[c] = dict(base=base, wp=wp, bonus=bonus, pen=pen, score=score, coverage=wp / TOTAL)
    chk('score_base', c, s.get('score_base'), base)
    chk('score', c, s.get('score'), score)
    chk('bonus', c, s.get('bonus'), bonus)
    chk('penalty', c, s.get('penalty'), pen)
    chk('weight_present', c, s.get('weight_present'), wp)

# ranks per sector, selected, full rank, global rank, price status, fair gap
bysec = {}
for s in S: bysec.setdefault(s['sector'], []).append(s)
sel_all = []
for sec_name, arr in bysec.items():
    count = len(arr)
    quota = min(count, sel['cap'], sel['small_limit'] if count <= sel['small_threshold'] else math.ceil(count * sel['ratio']))
    for s in arr:
        sc = scores[s['code']]['score']
        def key(x):
            v = scores[x['code']]['score']; return (0, 0.0) if v is None else (1, v)
        s['_rank'] = 1 + sum(1 for t in arr if key(t) > key(s)) + sum(1 for t in arr if scores[t['code']]['score'] == sc and t['code'] < s['code'])
        s['_quota'] = quota
        s['_selected'] = sc is not None and s['_rank'] <= quota and sc >= sel['min_score']
        if s['_selected']: sel_all.append(s)
# full rank across all
for s in S:
    sc = scores[s['code']]['score']
    def key(x):
        v = scores[x['code']]['score']; return (0, 0.0) if v is None else (1, v)
    s['_full_rank'] = 1 + sum(1 for t in S if key(t) > key(s)) + sum(1 for t in S if scores[t['code']]['score'] == sc and t['code'] < s['code'])
sel_all.sort(key=lambda s: (-scores[s['code']]['score'], s['code']))
for i, s in enumerate(sel_all, 1):
    s['_global_rank'] = i
for s in S:
    c = s['code']
    chk('rank', c, s.get('rank'), s['_rank'])
    chk('full_rank', c, s.get('full_rank'), s['_full_rank'])
    chk('global_rank', c, s.get('global_rank'), s.get('_global_rank'))
    if bool(s.get('selected')) != s['_selected']:
        issues.append(f'selected-mismatch {c}: got={s.get("selected")!r} exp={s["_selected"]}')
    # price status / fair gap
    flo, fhi, price = s.get('fair_plo'), s.get('fair_phi'), s.get('price')
    if num(flo) and num(fhi) and pos(price):
        st = '低于区间' if price < flo else ('高于区间' if price > fhi else '区间内')
        gap = ((flo + fhi) / 2) / price - 1
    else:
        st = '估值缺失'; gap = None
    if (s.get('price_status') or '') != st: issues.append(f'price_status {c}: got={s.get("price_status")!r} exp={st!r}')
    if gap is None:
        if s.get('fair_gap') is not None: issues.append(f'fair_gap {c}: got={s.get("fair_gap")} exp=None')
    else:
        if s.get('fair_gap') is None or abs(s['fair_gap'] - gap) > 1e-9:
            issues.append(f'fair_gap {c}: got={s.get("fair_gap")} exp={gap}')

# ---------- selection / rank summary ----------
sel_snap = sorted([s for s in S if s.get('selected') is True], key=lambda s: s.get('global_rank') or 999)
print('snapshot selected:', len(sel_snap), 'recomputed:', len(sel_all))
print('top5:', [(s['code'], s['name'], round(scores[s['code']]['score'], 4)) for s in sel_snap[:5]])
above = [s for s in sel_snap if s.get('price_status') == '高于区间']
below = [s for s in sel_snap if s.get('price_status') == '低于区间']
within = [s for s in sel_snap if s.get('price_status') == '区间内']
print('status: above', len(above), 'below', len(below), 'within', len(within), 'missing', len(sel_snap) - len(above) - len(below) - len(within))
print('per-sector quota:', {k: (len(v), min(len(v), sel['cap'], sel['small_limit'] if len(v) <= sel['small_threshold'] else math.ceil(len(v) * sel['ratio']))) for k, v in bysec.items()})
print('per-sector selected:', {k: sum(1 for s in v if s.get('selected') is True) for k, v in bysec.items()})

# risk flags
print('correction stocks:', [(s['code'], s['name'], s.get('correction')) for s in S if s.get('correction')])
print('worst_drop<=cutoff:', [(s['code'], s['name'], round(s['worst_drop'], 4)) for s in S if num(s.get('worst_drop')) and s['worst_drop'] <= -.5])
print('bonus>0:', [(s['code'], s['name'], s['bonus'], s.get('years10'), s.get('profitable10')) for s in S if (s.get('bonus') or 0) > 0])
print('penalty>0:', [(s['code'], s['name'], s['penalty'], round(s.get('worst_drop') or 0, 4)) for s in S if (s.get('penalty') or 0) > 0])
print('score<55 selected?:', [(s['code'], round(scores[s['code']]['score'], 3)) for s in sel_snap if scores[s['code']]['score'] < 55])
print('rank/quota edge:', [(s['sector'], s['code'], s['_rank'], s['_quota'], round(scores[s['code']]['score'], 3), s['_selected']) for s in S if s['_rank'] in (s['_quota'], s['_quota'] + 1)])

# ---------- valuation_history / history checks ----------
print('\n--- issues:', len(issues))
for x in issues[:120]: print(' !', x)