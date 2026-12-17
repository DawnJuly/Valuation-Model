# -*- coding: utf-8 -*-
"""Valuation-Model data audit: model.json vs source snapshots (THS / EM / regulator / leaders)."""
import csv, gzip, json, math, sys
from datetime import date, timedelta
from pathlib import Path
from statistics import median, mean

P = Path(r'D:\Files\02_Projects\Valuation-Model')
R = P / 'share-finance'
D = R / '投资模型' / '数据'
CACHE = R / '数据' / '采集缓存' / 'finance' / 'ths'
OUT = Path(__file__).resolve().parent / 'out'
OUT.mkdir(exist_ok=True)

def load(name): return json.loads((D / name).read_text(encoding='utf-8'))
m = load('model.json'); ths = load('同花顺输入-2026-12-16.json'); em = load('东财核验-2026-12-16.json')  # full file
ttmfile = load('龙头TTM核验-2026Q3.json'); peers = load('同行扣非年报-2025.json')
pool = load('细分赛道同行池.json')
stocks = {s['code']: s for s in m['stocks']}
asof = m['asof']; period = m['periods']['ttm']
R_ = {'market': [], 'ttm': [], 'annual': [], 'dividend': [], 'leader': [], 'regulator': [], 'other': []}
def rec(kind, **kw): R_[kind].append(kw); return kw

def table(code, kind):
    with gzip.open(CACHE / f'{code}-{kind}.json.gz', 'rt', encoding='utf-8') as f:
        return {r['REPORT_DATE'][:10]: r for r in json.load(f)}
def fld(rows, day, key):
    raw = rows.get(day, {}).get('THS_' + key)
    try: return float(raw) if raw not in (None, '', '--', '-') else None
    except (TypeError, ValueError): return None
def ago(stamp, n):
    y = stamp.year - (stamp.month <= n); mo = stamp.month - n
    if mo <= 0: mo += 12
    return date(y, mo, min(stamp.day, 28))
def ttm(rows, day, key):
    d = date.fromisoformat(day); latest = fld(rows, day, key)
    if d.month == 12: return latest
    prior = fld(rows, ago(d, 1).isoformat(), key); annual = fld(rows, f'{d.year-1}-12-31', key)
    return annual + latest - prior if None not in (annual, latest, prior) else None
def ratio(a, b): return a / b if a is not None and b not in (None, 0) else None
def med(vals, n):
    v = [x for x in vals if x is not None]
    return median(v[:n]) if len(v) >= n else None
def common_equity(debt, day):
    row = debt.get(day, {})
    raw = row.get('THS_parent_holder_equity_total'); eqv = float(raw) if raw not in (None, '', '--', '-') else None
    other = 0
    for name in ('other_equity_tools', 'other_equity_instruments'):
        raw = row.get('THS_' + name)
        val = float(raw) if raw not in (None, '', '--', '-') else None
        if val is not None: other = val; break
    return eqv - other if eqv is not None else None
def share_at(code, day):
    series = ths['shares'].get(code, {})
    valid = [k for k in series if k <= day and series[k]]
    return series[max(valid)] if valid else None

# ---------- A. current snapshot TTM / annual / ratios ----------
for code, s in stocks.items():
    pnl = table(code, 'benefit'); debt = table(code, 'debt'); cash = table(code, 'cash')
    d = date.fromisoformat(period)
    exp = {
        'rev': ttm(pnl, period, 'operating_income_total') or ttm(pnl, period, 'operating_income'),
        'parent': ttm(pnl, period, 'parent_holder_net_profit'),
        'adj': ttm(pnl, period, 'index_deduct_holder_net_profit'),
        'cfo': ttm(cash, period, 'act_cash_flow_net'),
        'capex': ttm(cash, period, 'pay_fixed_assets_etc_cash'),
    }
    exp['fcf'] = (exp['cfo'] - exp['capex']) / 1e8 if None not in (exp['cfo'], exp['capex']) and s['sector'] not in ('银行', '保险') else None
    for k, v in exp.items():
        got = s.get(k)
        if v is not None and got is not None and abs(got - v / 1e8) > 1e-6:
            rec('ttm', code=code, name=s['name'], field=k, model=got, recomputed=v / 1e8, diff=got - v / 1e8)
    # balance sheet
    eq = fld(debt, period, 'parent_holder_equity_total'); asset = fld(debt, period, 'assets_total'); liab = fld(debt, period, 'total_debt')
    for k, v in (('eq', eq), ('asset', asset), ('liab', liab)):
        got = s.get(k)
        if v is not None and got is not None and abs(got - v / 1e8) > 1e-6:
            rec('ttm', code=code, name=s['name'], field=k, model=got, recomputed=v / 1e8, diff=got - v / 1e8)
    sh = s.get('shares')
    if sh:
        bps = ratio(common_equity(debt, period), sh * 1e8)
        if s.get('bps') is not None and bps is not None and abs(s['bps'] - bps) > 1e-4:
            rec('ttm', code=code, name=s['name'], field='bps', model=s['bps'], recomputed=bps, diff=s['bps'] - bps)
        if s.get('eps5') is not None and s.get('adj5') is not None:
            eps5 = s['adj5'] / sh
            if abs(s['eps5'] - eps5) > 1e-4:
                rec('ttm', code=code, name=s['name'], field='eps5', model=s['eps5'], recomputed=eps5, diff=s['eps5'] - eps5)
    # roe / roa
    eq0 = fld(debt, '2025-09-30', 'parent_holder_equity_total'); a0 = fld(debt, '2025-09-30', 'assets_total')
    if s.get('roe') is not None and None not in (eq0, eq):
        roe = s['parent'] * 1e8 / ((eq0 + eq) / 2)
        if abs(s['roe'] - roe) > 1e-5: rec('ttm', code=code, name=s['name'], field='roe', model=s['roe'], recomputed=roe, diff=s['roe'] - roe)
    if s.get('roa') is not None and None not in (a0, asset):
        net = ttm(pnl, period, 'net_profit'); roa = net / ((a0 + asset) / 2) if net is not None else None
        if roa is not None and abs(s['roa'] - roa) > 1e-5: rec('ttm', code=code, name=s['name'], field='roa', model=s['roa'], recomputed=roa, diff=s['roa'] - roa)
    # annual finance recompute from THS cache
    annual = [f'{y}-12-31' for y in range(2025, 2020, -1)]
    adj_list = [fld(pnl, day, 'index_deduct_holder_net_profit') for day in annual]
    roe_list, fcf_list, conv_list = [], [], []
    for day, a in zip(annual, adj_list):
        par = fld(pnl, day, 'parent_holder_net_profit'); before = fld(debt, ago(date.fromisoformat(day), 1).isoformat(), 'parent_holder_equity_total'); after = fld(debt, day, 'parent_holder_equity_total')
        ocf = fld(cash, day, 'act_cash_flow_net'); capex = fld(cash, day, 'pay_fixed_assets_etc_cash')
        roe_list.append(ratio(par, (before + after) / 2) if None not in (before, after) else None)
        fcf_list.append((ocf - capex) / 1e8 if None not in (ocf, capex) else None)
        conv_list.append(ratio(ocf, par))
    af = s.get('annual_finance') or []
    for i, row in enumerate(af):
        y = row['year']
        exp_adj = adj_list[i] / 1e8 if adj_list[i] is not None else None
        if exp_adj is not None and row.get('adj') is not None and abs(row['adj'] - exp_adj) > 1e-6: rec('annual', code=code, name=s['name'], field=f'annual_finance[{y}].adj', model=row['adj'], recomputed=exp_adj)
        exp_roe = roe_list[i]
        if exp_roe is not None and row.get('roe') is not None and abs(row['roe'] - exp_roe) > 1e-5: rec('annual', code=code, name=s['name'], field=f'annual_finance[{y}].roe', model=row['roe'], recomputed=exp_roe)
        exp_fcf = fcf_list[i] if s['sector'] not in ('银行', '保险') else None
        if exp_fcf is not None and row.get('fcf') is not None and abs(row['fcf'] - exp_fcf) > 1e-6: rec('annual', code=code, name=s['name'], field=f'annual_finance[{y}].fcf', model=row['fcf'], recomputed=exp_fcf)
    # medians
    for key, vals, n in (('roe5', roe_list, 5), ('roe3', roe_list, 3), ('adj5', [a / 1e8 if a is not None else None for a in adj_list], 5),
                         ('adj3annual', [a / 1e8 if a is not None else None for a in adj_list], 3),
                         ('fcf5', fcf_list if s['sector'] not in ('银行', '保险') else [], 5),
                         ('fcf3', fcf_list if s['sector'] not in ('银行', '保险') else [], 3),
                         ('cfo3pct', conv_list if s['sector'] not in ('银行', '保险') else [], 3)):
        got = s.get(key)
        if n == 5 and key in ('fcf5',) and s['sector'] in ('银行', '保险'):
            if got is not None: rec('annual', code=code, name=s['name'], field=key, model=got, recomputed=None)
            continue
        expv = med(vals, n)
        if expv is not None and got is not None and abs(got - expv) > 1e-5:
            rec('annual', code=code, name=s['name'], field=key, model=got, recomputed=expv, diff=got - expv)

# ---------- B. prices / market / multiples ----------
fb = ths.get('price_fallback', {})
print('fallback count', len(fb), 'asof price equals fallback price:', sum(abs((fb.get(c) or {}).get('price', -1) - s['price']) < 1e-9 for c, s in stocks.items() if c in fb))
for code, s in stocks.items():
    day = asof.replace('-', '')
    p_ths = ths['prices'].get(code, {}).get(day)
    emrows = {r['SECURITY_CODE']: r for r in em['market']}
    emrow = emrows.get(code[:6], {})
    if p_ths is not None and abs(p_ths - s['price']) > 1e-9:
        rec('market', code=code, name=s['name'], field='price vs THS close', model=s['price'], source=p_ths)
    if 'em_close' in s and s.get('em_close') is not None:
        if abs(s['price'] - s['em_close']) > 0.005:
            rec('market', code=code, name=s['name'], field='price vs EM close', model=s['price'], source=s['em_close'], diff=s['price'] - s['em_close'])
    sh_ths_series = ths['shares'].get(code, {})
    sh_ths = share_at(code, asof)
    if sh_ths and abs(s['shares'] - sh_ths / 1e8) > 1e-6:
        rec('market', code=code, name=s['name'], field='shares vs THS', model=s['shares'], source=sh_ths / 1e8)
    if s.get('em_shares'):
        if abs(s['shares'] - s['em_shares']) / s['shares'] > 1e-4:
            rec('market', code=code, name=s['name'], field='shares vs EM', model=s['shares'], source=s['em_shares'], diff_pct=s['shares'] / s['em_shares'] - 1)
        emcap = emrow.get('TOTAL_MARKET_CAP'); emcap = emcap / 1e8 if emcap else None; mkt_em = None
        if emcap and abs(emcap / s['market'] - 1) > 0.001:
            rec('market', code=code, name=s['name'], field='market vs EM TOTAL_MARKET_CAP', model=s['market'], source=emcap, diff_pct=s['market'] / emcap - 1)
    calc_mkt = s['price'] * s['shares']
    if abs(calc_mkt / s['market'] - 1) > 5e-5:
        rec('market', code=code, name=s['name'], field='market vs price*shares', model=s['market'], recomputed=calc_mkt, diff_pct=s['market'] / calc_mkt - 1)
    for key, num, den in (('pe', s['market'], s['parent']), ('pe_calc', s['market'], s['parent']), ('pb', s['price'], s['bps']), ('pb_calc', s['price'], s['bps'])):
        ev = ratio(num, den)
        got = s.get(key)
        if ev is not None and got is not None and abs(got - ev) > max(1e-4, abs(ev) * 1e-6):
            rec('market', code=code, name=s['name'], field=key, model=got, recomputed=ev, diff=got - ev)
    if s.get('em_pe') is not None and s.get('pe') is not None and abs(s['em_pe'] / s['pe'] - 1) > 0.005:
        rec('market', code=code, name=s['name'], field='pe vs EM PE_TTM', model=s['pe'], source=s['em_pe'], diff_pct=s['em_pe'] / s['pe'] - 1)
    if s.get('em_pb') is not None and s.get('pb') is not None and abs(s['em_pb'] / s['pb'] - 1) > 0.01:
        rec('market', code=code, name=s['name'], field='pb vs EM PB_MRQ', model=s['pb'], source=s['em_pb'], diff_pct=s['em_pb'] / s['pb'] - 1)
    # pe_static / pe_dyn
    pnl = table(code, 'benefit'); prior = f'{int(period[:4])-1}-12-31'
    ann = fld(pnl, prior, 'parent_holder_net_profit'); ps = ratio(s['market'], ann / 1e8) if ann else None
    if ps is not None and s.get('pe_static') is not None and abs(ps - s['pe_static']) > 1e-4:
        rec('market', code=code, name=s['name'], field='pe_static', model=s['pe_static'], recomputed=ps)
    latest = fld(pnl, period, 'parent_holder_net_profit'); pdy = ratio(s['market'], (latest or 0) * 12 / int(period[5:7]) / 1e8) if latest else None
    if pdy is not None and s.get('pe_dyn') is not None and abs(pdy - s['pe_dyn']) > 1e-3:
        rec('market', code=code, name=s['name'], field='pe_dyn', model=s['pe_dyn'], recomputed=pdy)

# ---------- C. dividends ----------
start = (date.fromisoformat(asof).replace(year=date.fromisoformat(asof).year - 1) + timedelta(days=1)).isoformat()
end = asof
print('dividend window', start, end)
div_ths = ths['dividends']
all_ths = {c: [(e['date'], e['period'], e['cash_per_ten'], e['shares_per_ten'], e['notice'], e['plan']) for e in (ev or [])] for c, ev in div_ths.items()}
print('THS dividend codes', len(all_ths), 'events in window', sum(len(v) for v in all_ths.values()))
# check ths window only
outside = [(c, e[0]) for c, v in all_ths.items() for e in v if not (start <= e[0] <= end)]
if outside: print('THS events outside window', len(outside), outside[:5])
# model dividends vs THS+EM events
emdiv = em['dividends']
def em_in_window():
    out = []
    for e in emdiv:
        d = (e.get('EX_DIVIDEND_DATE') or '')[:10]
        if e.get('SECURITY_CODE') in {c[:6] for c in stocks} and start <= d <= end and e.get('ASSIGN_PROGRESS') == '实施分配':
            out.append([e['SECURITY_CODE'], d, (e.get('REPORT_DATE') or '')[:10], e.get('PRETAX_BONUS_RMB'), e.get('TOTAL_SHARES'), e.get('BONUS_IT_RATIO'), (e.get('NOTICE_DATE') or '')[:10]])
    return out
emw = em_in_window()
print('EM full events', len(emdiv), 'EM in-window implemented events', len(emw))
model_div_rows = {tuple([str(x[0])] + [str(v) for v in x[1:]]) for x in m['dividends']}
# representative set of model dividends as strings
def norm_row(row):
    return (str(row[0]), str(row[1])[:10], str(row[2])[:10], round(float(row[3]), 4) if row[3] is not None else None, round(float(row[4]), 0) if row[4] is not None else None, row[5], str(row[6])[:10])
model_set = {norm_row(r) for r in m['dividends']}
ths_set = {(c[:6], e[0], e[1], round(e[2], 4), None, None, e[4]) for c, v in all_ths.items() for e in v}
em_set = {(r[0], r[1], r[2], round(float(r[3]), 4) if r[3] is not None else None, None, r[5], r[6]) for r in emw}
missing_in_model = [r for r in list(ths_set | em_set) if r[:4] not in {(x[0], x[1], x[2], x[3]) for x in model_set}]
print('model dividend rows', len(m['dividends']), 'codes', len({str(r[0]) for r in m['dividends']}))
# THS-event-only & EM-event-only counts
ths_only = [r for r in ths_set if r[:4] not in {(x[0], x[1], x[2], x[3]) for x in em_set}]
em_only = [r for r in em_set if r[:4] not in {(x[0], x[1], x[2], x[3]) for x in ths_set}]
print('THS-only', len(ths_only), 'EM-only', len(em_only), 'sample EM-only', em_only[:4])
# dps recompute
for code, s in stocks.items():
    events = div_ths.get(code)
    if events is None:
        if s.get('dps') is not None: rec('dividend', code=code, name=s['name'], field='dps vs null THS', model=s['dps'])
        continue
    dps = sum(e['cash_per_ten'] / 10 / math.prod(1 + r['shares_per_ten'] / 10 for r in events if r['date'] >= e['date']) for e in events)
    if s.get('dps') is not None and abs(s['dps'] - dps) > 1e-6:
        rec('dividend', code=code, name=s['name'], field='dps', model=s['dps'], recomputed=dps)
    cnt = sum(e['cash_per_ten'] > 0 for e in events)
    if s.get('div_count') != cnt: rec('dividend', code=code, name=s['name'], field='div_count', model=s.get('div_count'), recomputed=cnt)
    if s.get('div_yield') is not None and s.get('price'):
        dy = dps / s['price']
        if abs(dy - s['div_yield']) > 1e-6: rec('dividend', code=code, name=s['name'], field='div_yield', model=s['div_yield'], recomputed=dy)
    if s.get('factor4') is not None and s.get('div_yield') is not None:
        f4 = max(0, min(100, 100 * s['div_yield'] / 0.08))
        if abs(f4 - s['factor4']) > 1e-4: rec('dividend', code=code, name=s['name'], field='factor4', model=s['factor4'], recomputed=f4)
# EM div yield recompute
for code, s in stocks.items():
    recs = [r for r in emw if r[0] == code[:6]]
    if not recs:
        exp = 0.0
    else:
        dist = [r for r in recs if r[5] and r[5] > 0]
        per = sum(float(r[3]) / 10 / math.prod(1 + float(d[5]) / 10 for d in dist if d[1] >= r[1]) for r in recs)
        exp = per / s['price'] if s.get('price') else None
    got = s.get('em_div_yield')
    if exp is not None and got is not None and abs(got - exp) > max(5e-5, abs(exp) * 0.01):
        rec('dividend', code=code, name=s['name'], field='em_div_yield', model=got, recomputed=exp, diff=got - exp)
    if exp == 0.0 and got not in (0, 0.0, None) and got > 1e-6:
        rec('dividend', code=code, name=s['name'], field='em_div_yield(no EM event)', model=got, recomputed=exp)
# bonus / special
bonus_ths = [(c, e[0], e[3]) for c, v in all_ths.items() for e in v if e[3]]
bonus_em = [(r[0], r[1], r[5]) for r in emw if r[5]]
print('THS bonus events', bonus_ths[:6], 'EM bonus events', bonus_em[:6])
# differences between ths and em div yield
diffdy = [(c, s['name'], s.get('div_yield'), s.get('em_div_yield')) for c, s in stocks.items() if s.get('div_yield') is not None and s.get('em_div_yield') is not None and abs(s['div_yield'] - s['em_div_yield']) > 0.005]
print('div_yield vs em_div_yield diff>0.5pct:', len(diffdy))
for x in diffdy: print('  ', x[0], x[1], 'ths', round(x[2], 4), 'em', round(x[3], 4))
print('EM-only events detail:', em_only)
print('missing in model:', missing_in_model[:10])

# ---------- D. leaders ----------
ttm_by = ttmfile
annual_em = {k: v for k, v in peers.items()}
lo = []
for track, L in m['leaders'].items():
    for side in ('first', 'second'):
        row = L.get(side) or []
        if len(row) < 2 or not row[0]: continue
        code6 = row[0][:6]
        a = row[2]
        exp = annual_em.get(code6, {}).get('DEDUCT_PARENT_NETPROFIT')
        expa = exp / 1e8 if exp is not None else None
        if expa is not None and a is not None and abs(a - expa) > 1e-5:
            rec('leader', track=track, side=side, code=row[0], field='annual vs EM 2025', model=a, source=expa)
        if expa is None and a is not None:
            rec('leader', track=track, side=side, code=row[0], field='annual present but no EM 2025 row', model=a, source=None)
        t = (L.get('ttm_first') if side == 'first' else L.get('ttm_second'))
        te = ttm_by.get('2026-09-30', {}).get(code6, {}).get('DEDUCT_PARENT_NETPROFIT')
        te = te / 1e8 if te is not None else None
        if te is not None and t is not None and abs(t - te) > 1e-5:
            rec('leader', track=track, side=side, code=row[0], field='ttm vs 龙头TTM核验', model=t, source=te)
    # ratio checks
    f, sc = L.get('first'), L.get('second')
    if f and sc and f[2] is not None and sc[2] not in (None, 0):
        r = f[2] / sc[2]
        if L.get('ratio') is not None and abs(L['ratio'] - r) > 1e-6:
            rec('leader', track=track, field='ratio', model=L['ratio'], recomputed=r)
    if L.get('ttm_first') is not None and L.get('ttm_second') not in (None, 0):
        r = L['ttm_first'] / L['ttm_second']
        if L.get('ttm_ratio') is not None and abs(L['ttm_ratio'] - r) > 1e-6:
            rec('leader', track=track, field='ttm_ratio', model=L['ttm_ratio'], recomputed=r)
    # premium rule: annual ratio >=2 -> 2% + 2% per extra full multiple capped 8%; only if both TTM positive and ttm_ratio>=2
    r = L.get('ratio'); tr = L.get('ttm_ratio')
    exp_prem = 0.0; status = ''
    if r is not None and r >= 2:
        exp_prem = min(0.08, 0.02 + 0.02 * (int(r) - 2)) if int(r) >= 2 else 0.0
        # alternative continuous: 0.02 + 0.02*(ratio-2) capped 8; compare both
        exp_prem_cont = min(0.08, 0.02 + 0.02 * (r - 2))
        status = 'ok'
        if not (tr is not None and tr >= 2 and (L.get('ttm_second') or 0) > 0 and (L.get('ttm_first') or 0) > 0):
            exp_prem = 0.0; status = 'TTM倍数低于2'
    else:
        status = '年报倍数未达标'
    if L.get('premium') is not None and abs(L['premium'] - exp_prem) > 1e-9:
        rec('leader', track=track, field='premium', model=L['premium'], recomputed=exp_prem, ratio=r, ttm_ratio=tr, status=L.get('premium_status'), annual_premium=L.get('annual_premium'))
    # annual_premium field check
    if L.get('annual_premium') is not None and r is not None:
        ap = min(0.08, 0.02 + 0.02 * (int(r) - 2)) if r >= 2 else 0.0
        if abs(L['annual_premium'] - ap) > 1e-9:
            rec('leader', track=track, field='annual_premium', model=L['annual_premium'], recomputed=ap, ratio=r)
print('leader check done')

# leader_members consistency
for track, members in m['leader_members'].items():
    for row in members:
        code = row['code'][:6]
        te = ttm_by.get('2026-09-30', {}).get(code, {}).get('DEDUCT_PARENT_NETPROFIT')
        te = te / 1e8 if te is not None else None
        if te is not None and row.get('ttm') is not None and abs(row['ttm'] - te) > 1e-6:
            rec('leader', track=track, code=row['code'], field='member ttm vs 龙头TTM核验', model=row['ttm'], source=te)
        if row.get('eastmoney') is not None and row.get('annual') is not None and abs(row['eastmoney'] - row['annual']) > 0.02:
            rec('leader', track=track, code=row['code'], field='member eastmoney vs THS annual', model=row['annual'], source=row['eastmoney'])

# ---------- E. bank / insurance regulator ----------
reg_sol = load('保险偿付能力-2026H1.json'); reg_life = load('保险寿险口径-2026H1.json')
for code, s in stocks.items():
    if s['sector'] == '保险':
        lf = reg_life.get(code, {}); grp = reg_sol.get(code, {})
        exp_f2 = max(0, min(100, (lf.get('ratio', 0) - 1) / (2.5 - 1) * 100)) if lf else None
        if exp_f2 is not None and s.get('factor2') is not None and abs(s['factor2'] - exp_f2) > 1e-4:
            rec('regulator', code=code, name=s['name'], field='factor2 vs 寿险口径', model=s['factor2'], recomputed=exp_f2, life=lf.get('ratio'))
        # compare display fields
        for fldname, jname, val in (('life_solvency', '寿险口径', lf.get('ratio')), ('solvency', '集团偿付', grp.get('ratio')), ('pdf_solvency', '集团偿付', grp.get('ratio'))):
            got = s.get(fldname)
            if got is not None and val is not None and abs(got - val) > 1e-6:
                rec('regulator', code=code, name=s['name'], field=fldname, model=got, source=val, source_json=jname, diff=got - val)
        if not lf:
            rec('regulator', code=code, name=s['name'], field='no life solvency json', model=s.get('life_solvency'))
bankreg = load('银行监管指标-2026Q3.json')
for code, s in stocks.items():
    if s['sector'] == '银行':
        r = bankreg.get(code)
        if not r:
            rec('regulator', code=code, name=s['name'], field='no bank regulator row', model=None); continue
        for fldname in ('capital', 'npl', 'provision', 'nim'):
            got = s.get(fldname); val = r.get(fldname)
            if val is not None and got is not None and abs(got - val) > 1e-9:
                rec('regulator', code=code, name=s['name'], field=fldname, model=got, source=val, diff=got - val)
        f2 = 0.4 * max(0, min(1, (s['capital'] - 0.08) / (0.16 - 0.08))) * 100 + 0.4 * max(0, min(1, (0.025 - s['npl']) / (0.025 - 0.004))) * 100 + 0.2 * max(0, min(1, (s['provision'] - 1.5) / (3.0 - 1.5))) * 100
        if s.get('factor2') is not None and abs(s['factor2'] - f2) > 1e-3:
            rec('regulator', code=code, name=s['name'], field='factor2 vs bank rules', model=s['factor2'], recomputed=f2)

# ---------- F. valuation special checks ----------
# insurance EV ranges
evj = load('保险内含价值-2026H1.json')
for code, s in stocks.items():
    if s['sector'] == '保险' and code in evj:
        ev = evj[code]['amount']; sh = s['shares']
        lo_ = ev * 0.55 / sh; hi_ = ev * 0.95 / sh
        if s.get('fair_plo') is not None and abs(s['fair_plo'] - lo_) > 0.05:
            rec('other', code=code, name=s['name'], field='fair_plo vs 0.55*EV/shares', model=s['fair_plo'], recomputed=lo_, EV=ev, shares=sh, scope=evj[code]['scope'])
        if s.get('fair_phi') is not None and abs(s['fair_phi'] - hi_) > 0.05:
            rec('other', code=code, name=s['name'], field='fair_phi vs 0.95*EV/shares', model=s['fair_phi'], recomputed=hi_, EV=ev, shares=sh, scope=evj[code]['scope'])
# 万华 2026Q3 revenue/cost vs hardcoded 1184.488 / 983.133
s = stocks['600309.SH']; pnl = table('600309.SH', 'benefit')
raw = pnl.get('2026-09-30', {})
fields = {k: v for k, v in raw.items() if 'cost' in k.lower() or 'income' in k.lower()}
print('600309 2026Q3 pnl fields:', fields)
print('600309 model rev', s['rev'], 'forecast_inputs', json.dumps(s.get('forecast_inputs'), ensure_ascii=False)[:400])
# 000858 history vs restatement original
print('600309 THS benefit keys', list(raw.keys())[:20])

# ---------- output ----------
summary = {}
for k, v in R_.items():
    summary[k] = len(v)
print('\n=== anomaly counts', summary)
for k in R_:
    for x in R_[k][:12]:
        print(k, json.dumps(x, ensure_ascii=False)[:260])
(OUT / '01_consistency.json').write_text(json.dumps(R_, ensure_ascii=False, indent=1), encoding='utf-8')