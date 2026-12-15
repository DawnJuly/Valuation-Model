# -*- coding: utf-8 -*-
"""verify_files_v2.py — .3 cross-file consistency: root xlsx vs model.json (and formulas)."""
import json, math, sys, io, statistics, datetime
import openpyxl
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

MODEL = r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json'
XLSX = r'D:\Files\06_财报\投资优先级与估值模型.xlsx'
d = json.load(open(MODEL, encoding='utf-8'))
S = d['stocks']; byc = {s['code']: s for s in S}
wb = openpyxl.load_workbook(XLSX, data_only=True, read_only=True)
try:
    wbf = openpyxl.load_workbook(XLSX, data_only=False, read_only=True)
except Exception as e:
    wbf = None; print('formula wb load failed', e)

_cache = {}
def cellv(ws, r, c):
    t = ws.title
    if t not in _cache:
        _cache[t] = [list(row) for row in wb[t].iter_rows(values_only=True)]
    g = _cache[t]
    if r - 1 < len(g) and c - 1 < len(g[r - 1]):
        return g[r - 1][c - 1]
    return None

def missing(v):
    return v is None or (isinstance(v, str) and v.strip() == '')
def norm(v):
    if isinstance(v, (datetime.datetime, datetime.date)):
        return v.strftime('%Y-%m-%d')
    if isinstance(v, str):
        return v.strip()
    return v
def numeq(a, b, rel=1e-9, ab=1e-7):
    try: a = float(a); b = float(b)
    except Exception: return False
    if math.isnan(a) or math.isnan(b): return False
    return math.isclose(a, b, rel_tol=rel, abs_tol=ab)

mism = []
notes_diff = []
def add(sec, field, key, exp, got):
    mism.append((sec, field, key, exp, got))
def cmp_num(sec, field, key, exp, got, rel=1e-9, ab=1e-7):
    if missing(exp) and missing(got): return
    if missing(exp) or missing(got):
        add(sec, field, key, exp, got); return
    if not numeq(exp, got, rel, ab):
        add(sec, field, key, exp, got)
def cmp_str(sec, field, key, exp, got):
    e = norm(exp); g = norm(got)
    if missing(e) and missing(g): return
    if e != g: add(sec, field, key, exp, got)
def cmp_mixed(sec, field, key, exp, got, rel=1e-9, ab=1e-7):
    if isinstance(exp, bool):
        e = str(exp); g = str(got) if isinstance(got, bool) else norm(got)
        if e != g: add(sec, field, key, exp, got)
    elif isinstance(exp, (int, float)) and not isinstance(exp, bool):
        cmp_num(sec, field, key, exp, got, rel, ab)
    else:
        cmp_str(sec, field, key, exp, got)

def report(sec):
    rows = [m for m in mism if m[0] == sec]
    print(f'== {sec}: {len(rows)} mismatches')
    for m in rows[:15]:
        print('   ', m[1], m[2], '| exp=', repr(m[3])[:90], '| got=', repr(m[4])[:90])
    return len(rows)

# ---------- structural ----------
exp_sheets = ["投资优先级","行业排名","权重","行业估值","企业估值","行业周期展望","公司周期评分","公司护城河评分","龙头核验","财务指标","数据核验","来源","计算底稿"]
print('sheets ok:', wb.sheetnames == exp_sheets, '| hidden:', [n for n in wb.sheetnames if wb[n].sheet_state != 'visible'])
print('sheets loaded')

# ---------- 投资优先级 ----------
ws = wb['投资优先级']
top = sorted([s for s in S if s['selected']], key=lambda s: s['global_rank'])
print('top count', len(top), '| selected count', sum(1 for s in S if s['selected']), '| A5:', cellv(ws, 5, 2))
cmp_str('top', 'A5 text', '', '2026-12-14 收盘。37 家入选，最低 55 分。', cellv(ws, 5, 2))
for i, s in enumerate(top):
    r = 8 + i
    exp = [s['global_rank'], s['sector'], s['code'], s['name'], s['score'], s['rank'], s['price'], s['fair_plo'], s['fair_phi'], s['price_status'], s['pe'], s['pb'], s['pe_pos'], s['pb_pos'], s['div_yield']]
    for j, e in enumerate(exp):
        c = 2 + j
        got = cellv(ws, r, c)
        if j in (1, 2, 3, 9): cmp_str('top', f'col{c}', s['code'], e, got)
        elif j == 0: cmp_mixed('top', f'col{c}', s['code'], e, got)
        else: cmp_num('top', f'col{c}', s['code'], e, got)
for r in range(8 + len(top), 45):
    for c in range(2, 17):
        if not missing(cellv(ws, r, c)):
            add('top', f'stray row{r}', '', 'empty', cellv(ws, r, c))
n_top = report('top')

# ---------- 权重 ----------
ws = wb['权重']
for i, f in enumerate(d['factors']):
    r = 8 + i
    cmp_str('weight', 'name', f[0], f[0], cellv(ws, r, 2))
    cmp_num('weight', 'weight', f[0], f[1], cellv(ws, r, 3))
for i in range(8):
    r = 20 + i
    cmp_num('weight', 'extra weight', f'extra{i+1}', 0, cellv(ws, r, 3))
cmp_num('weight', 'C29 sum', '', 100, cellv(ws, 29, 3))
sel = d['selection']
for rr, k in [(30, 'ratio'), (31, 'cap'), (32, 'small_threshold'), (33, 'small_limit'), (34, 'min_score')]:
    cmp_num('weight', k, '', sel[k], cellv(ws, rr, 3))
rs = d['risk_settings']
for rr, k in [(40, 'long_bonus'), (41, 'earnings_penalty'), (42, 'correction_penalty'), (43, 'earnings_cutoff')]:
    cmp_num('weight', k, '', rs[k], cellv(ws, rr, 3))
# sum of factor weights
cmp_num('weight', 'sum(factors)', '', 100, sum(f[1] for f in d['factors']))
report('weight')

# ---------- helpers ----------
def quota_for(sector):
    n = sum(1 for s in S if s['sector'] == sector)
    return min(n, sel['cap'], sel['small_limit'] if n <= sel['small_threshold'] else math.ceil(n * sel['ratio']))

# ---------- 行业排名 ----------
ws = wb['行业排名']
fids = [0, 1, 2, 3, 4, 6, 7, 8, 9, 10, 11, 12]
ordered = sorted(S, key=lambda s: (s['sector'], s['rank']))
for i, s in enumerate(ordered):
    r = 8 + i
    k = s['code']
    cmp_str('rank', 'sector', k, s['sector'], cellv(ws, r, 2))
    cmp_str('rank', 'code', k, s['code'], cellv(ws, r, 3))
    cmp_str('rank', 'name', k, s['name'], cellv(ws, r, 4))
    cmp_num('rank', 'rank', k, s['rank'], cellv(ws, r, 5))
    cmp_num('rank', 'full_rank', k, s['full_rank'], cellv(ws, r, 6))
    cmp_num('rank', 'score', k, s['score'], cellv(ws, r, 7))
    cmp_num('rank', 'score_base', k, s['score_base'], cellv(ws, r, 8))
    cmp_num('rank', 'bonus', k, s['bonus'], cellv(ws, r, 9))
    cmp_num('rank', 'penalty', k, s['penalty'], cellv(ws, r, 10))
    drop_pen = (s['worst_drop'] is not None and s['worst_drop'] <= rs['earnings_cutoff'])
    exp_be = ('已核实会计差错更正' if s['correction'] else '') + ('；' if (s['correction'] and drop_pen) else '') + (('扣非骤降 ' + s['worst_period']) if drop_pen else '')
    cmp_str('rank', 'risk_note', k, exp_be, cellv(ws, r, 11))
    # informational: model risk_note format
    if s['risk_note'] is not None and s['risk_note'] != exp_be:
        notes_diff.append((k, s['risk_note'], exp_be))
    selstate = '已入选' if s['selected'] else ('低于最低分' if s['score'] < sel['min_score'] else '超过行业名额')
    cmp_str('rank', 'sel_state', k, selstate, cellv(ws, r, 12))
    cmp_num('rank', 'price', k, s['price'], cellv(ws, r, 13))
    cmp_num('rank', 'fair_plo', k, s['fair_plo'], cellv(ws, r, 14))
    cmp_num('rank', 'fair_phi', k, s['fair_phi'], cellv(ws, r, 15))
    cmp_str('rank', 'price_status', k, s['price_status'], cellv(ws, r, 16))
    cmp_num('rank', 'fair_gap', k, s['fair_gap'], cellv(ws, r, 17))
    cmp_num('rank', 'pe', k, s['pe'], cellv(ws, r, 18))
    cmp_num('rank', 'pb', k, s['pb'], cellv(ws, r, 19))
    cmp_num('rank', 'div_yield', k, s['div_yield'], cellv(ws, r, 20))
    for j, fid in enumerate(fids):
        cmp_num('rank', 'factor%d' % fid, k, s['factor%d' % fid], cellv(ws, r, 21 + j))
    cmp_num('rank', 'coverage', k, s['weight_coverage'], cellv(ws, r, 33))
    for j, fld in enumerate(['pe_pos','pb_pos','first','histn','pe_n','pb_n','pe25','pe75','pb25','pb75','early_n']):
        cmp_mixed('rank', fld, k, s[fld], cellv(ws, r, 34 + j))
    for j in range(8):
        if not missing(cellv(ws, r, 45 + j)):
            add('rank', 'extra%d' % (j+1), k, None, cellv(ws, r, 45 + j))
for r in range(8 + len(ordered), 79):
    for c in range(2, 53):
        if not missing(cellv(ws, r, c)):
            add('rank', f'stray row{r}', '', 'empty', cellv(ws, r, c))
report('rank')

# ---------- 行业估值 ----------
ws = wb['行业估值']
secs = list(d['sectors'].keys())
excel_secs = [cellv(ws, r, 2) for r in range(8, 8 + len(secs))]
print('sector order same:', excel_secs == secs, '| excel:', excel_secs)
typ_label = {'PE': 'PE（扣非）', 'PS': 'PS（商业化）', 'FCF': 'P/FCF（混合）'}
for i, sec in enumerate(excel_secs):
    r = 8 + i
    sp = d['sectors'][sec]; typ = sp[0]
    vh = d['valuation_history'][sec]
    ss = [s for s in S if s['sector'] == sec]
    cmp_str('sector', 'typ', sec, typ_label.get(typ, typ), cellv(ws, r, 3))
    for j, idx in enumerate([1, 2, 3, 4]):
        cmp_num('sector', ['rlo','rhi','glo','ghi'][j], sec, sp[idx], cellv(ws, r, 4 + j))
    cmp_num('sector', 'mean_factor8', sec, statistics.mean([s['factor8'] for s in ss]), cellv(ws, r, 8))
    cmp_num('sector', 'count', sec, len(ss), cellv(ws, r, 9))
    cmp_num('sector', 'quota', sec, quota_for(sec), cellv(ws, r, 10))
    cmp_num('sector', 'fair_mlo_median', sec, statistics.median([s['fair_mlo'] for s in ss]), cellv(ws, r, 11))
    cmp_num('sector', 'fair_mhi_median', sec, statistics.median([s['fair_mhi'] for s in ss]), cellv(ws, r, 12))
    if typ == 'PB':
        cmp_num('sector', 'hist_center_lo', sec, vh[3], cellv(ws, r, 13))
        cmp_num('sector', 'hist_center_hi', sec, vh[4], cellv(ws, r, 14))
    else:
        cmp_num('sector', 'hist_center_lo', sec, vh[1], cellv(ws, r, 13))
        cmp_num('sector', 'hist_center_hi', sec, vh[2], cellv(ws, r, 14))
    cmp_str('sector', 'track', sec, sp[7], cellv(ws, r, 15))
    cmp_num('sector', 'mature_n', sec, vh[0], cellv(ws, r, 16))
    for j, idx in enumerate([1, 2, 3, 4]):
        cmp_num('sector', ['pe25','pe75','pb25','pb75'][j], sec, vh[idx], cellv(ws, r, 17 + j))
    if typ == 'PS':
        for j, v in enumerate([d['innov_margin'][0], d['innov_margin'][1], d['innov_reinvestment'], d['innov_growth'][0], d['innov_growth'][1]]):
            cmp_num('sector', 'innov%d' % j, sec, v, cellv(ws, r, 21 + j))
    else:
        for j in range(5):
            if not missing(cellv(ws, r, 21 + j)):
                add('sector', 'innov%d' % j, sec, None, cellv(ws, r, 21 + j))
    cmp_num('sector', 'selected_n', sec, sum(1 for s in ss if s['selected']), cellv(ws, r, 26))
report('sector')

# ---------- 企业估值 ----------
ws = wb['企业估值']
typ_label2 = {'PS': 'PS', 'FCF': 'FCF'}
for i, s in enumerate(S):
    r = 8 + i
    k = s['code']; typ = d['sectors'][s['sector']][0]
    vh = d['valuation_history'][s['sector']]
    cmp_str('val', 'sector', k, s['sector'], cellv(ws, r, 2))
    cmp_str('val', 'code', k, s['code'], cellv(ws, r, 3))
    cmp_str('val', 'name', k, s['name'], cellv(ws, r, 4))
    cmp_num('val', 'price', k, s['price'], cellv(ws, r, 5))
    cmp_num('val', 'fund_lo', k, s['fund_lo'], cellv(ws, r, 6))
    cmp_num('val', 'fund_hi', k, s['fund_hi'], cellv(ws, r, 7))
    # H/I ref
    if s['history_applied']:
        if typ == 'PB':
            mlo, mhi, cur = vh[3], vh[4], s['pb']
        else:
            mlo, mhi, cur = vh[1], vh[2], s['pe']
        hlo = s['price'] * mlo / cur
        hhi = s['price'] * mhi / cur
        cmp_num('val', 'hist_lo', k, hlo, cellv(ws, r, 8))
        cmp_num('val', 'hist_hi', k, hhi, cellv(ws, r, 9))
    else:
        for c in (8, 9):
            if not missing(cellv(ws, r, c)):
                add('val', f'col{c} hist (inactive)', k, None, cellv(ws, r, c))
        hlo = hhi = None
    w = d['historical_weight']
    def blend(f, h):
        if h is None: return f
        return (1 - w) * f + w * max(0.6 * f, min(1.4 * f, h))
    jlo = blend(s['fund_lo'], hlo); jhi = blend(s['fund_hi'], hhi)
    cmp_num('val', 'adj_lo', k, jlo, cellv(ws, r, 10))
    cmp_num('val', 'adj_hi', k, jhi, cellv(ws, r, 11))
    cmp_num('val', 'premium', k, s['premium'], cellv(ws, r, 12))
    cmp_num('val', 'final_lo', k, s['fair_plo'], cellv(ws, r, 13))
    cmp_num('val', 'final_hi', k, s['fair_phi'], cellv(ws, r, 14))
    cmp_str('val', 'track', k, s['track'], cellv(ws, r, 15))
    status = '具备校准样本' if s['history_applied'] else (('模型使用不同倍数口径' if typ in ('PS','FCF') else ('公司未验证满 5 年' if s['first'] > '2021-12-14' else '同口径样本不足或倍数无效')))
    cmp_str('val', 'status', k, status, cellv(ws, r, 16))
    if typ == 'PE':
        cmp_num('val', 'eps_anchor', k, s['eps_anchor'], cellv(ws, r, 17))
    else:
        if not missing(cellv(ws, r, 17)):
            add('val', 'Q eps_anchor', k, None, cellv(ws, r, 17))
    cmp_num('val', 'earnings_ratio', k, s['earnings_ratio'], cellv(ws, r, 18))
    cmp_str('val', 'earnings_status', k, s['earnings_status'], cellv(ws, r, 19))
    # check final = min/max(adj)*(1+prem)
    cmp_num('val', 'final_lo_derive', k, min(jlo, jhi) * (1 + s['premium']), cellv(ws, r, 13))
    cmp_num('val', 'final_hi_derive', k, max(jlo, jhi) * (1 + s['premium']), cellv(ws, r, 14))
report('val')

# ---------- 龙头核验 ----------
ws = wb['龙头核验']
L = d['leaders']
tracks_sheet = [cellv(ws, r, 2) for r in range(8, 40) if not missing(cellv(ws, r, 2))]
print('leaders count', len(L), '| sheet tracks', len(tracks_sheet), '| set same:', set(tracks_sheet) == set(L.keys()), '| order same:', tracks_sheet == list(L.keys()))
row_of = {cellv(ws, r, 2): r for r in range(8, 40) if not missing(cellv(ws, r, 2))}
for tr, ld in L.items():
    r = row_of[tr]
    fst, snd = ld['first'], ld['second']
    cmp_str('leader', 'track', tr, tr, cellv(ws, r, 2))
    cmp_num('leader', 'sample', tr, ld['sample'], cellv(ws, r, 3))
    cmp_str('leader', 'first_code', tr, fst[0], cellv(ws, r, 4))
    cmp_str('leader', 'first_name', tr, fst[1], cellv(ws, r, 5))
    cmp_num('leader', 'first_profit', tr, fst[2], cellv(ws, r, 6))
    cmp_str('leader', 'first_src', tr, fst[3], cellv(ws, r, 7))
    cmp_str('leader', 'second_code', tr, snd[0], cellv(ws, r, 8))
    cmp_str('leader', 'second_name', tr, snd[1], cellv(ws, r, 9))
    cmp_num('leader', 'second_profit', tr, snd[2], cellv(ws, r, 10))
    cmp_str('leader', 'second_src', tr, snd[3], cellv(ws, r, 11))
    exp_ratio = fst[2] / snd[2] if fst[2] > 0 and snd[2] > 0 else None
    if exp_ratio is None:
        if not missing(cellv(ws, r, 12)): add('leader', 'ratio', tr, None, cellv(ws, r, 12))
    else:
        cmp_num('leader', 'ratio', tr, exp_ratio, cellv(ws, r, 12))
    cmp_num('leader', 'premium', tr, ld['premium'], cellv(ws, r, 13))
    cmp_num('leader', 'first_profit2', tr, fst[4], cellv(ws, r, 14))
    cmp_num('leader', 'second_profit2', tr, snd[4], cellv(ws, r, 15))
    cmp_str('leader', 'scope', tr, ld['scope'], cellv(ws, r, 16))
    cmp_num('leader', 'ttm_first', tr, ld['ttm_first'], cellv(ws, r, 17))
    cmp_num('leader', 'ttm_second', tr, ld['ttm_second'], cellv(ws, r, 18))
    cmp_num('leader', 'ttm_ratio', tr, ld['ttm_ratio'], cellv(ws, r, 19))
    cmp_str('leader', 'status', tr, ld['premium_status'], cellv(ws, r, 20))
    cmp_str('leader', 'ttm_period', tr, ld['ttm_period'], cellv(ws, r, 21))
report('leader')

# ---------- 财务指标 ----------
ws = wb['财务指标']
KEYS = ['sector','code','name','period','adj','parent','roe','roe3','adj3annual','annual2','annual1','annual0','fcf3','cfo3pct','ytd_cagr2','q_yoy','worst_drop','worst_period','correction','years10','profitable10','correction_note','correction_url','roe5','adj5','fcf5','cfo5pct','roe_anchor','fcf_anchor','eps5','eps_anchor','date','notice','market','price','pb','pe_dyn','pe','pe_static','div_yield','dps','div_count','roa','gross','net_margin','peg','leverage','rev','cfo','capex','fcf','fcfy','cover','capex_ratio','ps','pcfo','earn_yield','asset','liab','eq','shares','bps','growth3','ytd_yoy','roic_ytd','nim','capital','npl','provision','pdf_solvency','life_solvency','solvency','combined','insurance_return','pdf_nbv','pdf_nbv_yoy','pe_pos','pb_pos','pe_em_pct','pb_em_pct','pe25','pe75','pb25','pb75','first','histn','pe_n','pb_n','early_n','moat','f2_solvency','f2_solvency_date','f2_solvency_entity','f2_solvency_url','bank_url']
assert len(KEYS) == 95, len(KEYS)
STRKEYS = {'sector','code','name','period','worst_period','correction_note','correction_url','date','notice','first','moat','f2_solvency_date','f2_solvency_entity','f2_solvency_url','bank_url','f2_solvency_url','worst_period'}
for i, s in enumerate(S):
    r = 8 + i
    k = s['code']
    for j, key in enumerate(KEYS):
        c = 2 + j
        if key in ('annual2', 'annual1', 'annual0'):
            exp = s['annual_finance'][2 - (int(key[-1]) if key[-1] != '0' else 0)]['adj'] if False else None
            # annual0=2025, annual1=2024, annual2=2023
            idx = {'annual0': 0, 'annual1': 1, 'annual2': 2}[key]
            exp = s['annual_finance'][idx]['adj']
        elif key == 'correction':
            exp = s['correction']
        else:
            exp = s.get(key)
        got = cellv(ws, r, c)
        if key == 'correction':
            cmp_mixed('fin', key, k, exp, got)
        elif key in STRKEYS or isinstance(exp, str) or (exp is None and key not in KEYS):
            if key in ('correction_note','correction_url','worst_period','f2_solvency_date','f2_solvency_entity','f2_solvency_url','bank_url'):
                cmp_str('fin', key, k, exp, got)
            else:
                cmp_str('fin', key, k, exp, got)
        else:
            cmp_mixed('fin', key, k, exp, got)
    for j in range(8):
        if not missing(cellv(ws, r, 97 + j)):
            add('fin', 'extra%d' % (j+1), k, None, cellv(ws, r, 97 + j))
# headers
exp_hdr = [None]*0
for i in range(8):
    cmp_str('fin', 'extra header', str(i+1), '扩展因子 %d' % (i+1), cellv(ws, 7, 97 + i))
report('fin')

# ---------- 数据核验 ----------
ws = wb['数据核验']
from collections import defaultdict
ovg = defaultdict(list)
for row in d['overlap']:
    ovg[row[0]].append(row)
for v in ovg.values():
    v.sort(key=lambda x: x[1])
periods = max(len(v) for v in ovg.values())
print('max overlap rows', periods, 'overlap total', len(d['overlap']))
for i, s in enumerate(S):
    r = 8 + i; k = s['code']
    close_gap = None if s['em_close'] is None else s['price'] - s['em_close']
    div_gap = None if (s['em_div_yield'] is None or s['div_yield'] is None) else s['div_yield'] - s['em_div_yield']
    bps_eq = None if (s['eq'] is None or s['shares'] is None or s['shares'] <= 0) else s['eq'] / s['shares']
    bps_gap = None if (bps_eq is None or s['bps'] is None) else s['bps'] - bps_eq
    fcf_check = None if any(s[x] is None for x in ('cfo', 'capex', 'fcf')) else s['cfo'] - s['capex']
    fcf_gap = None if (fcf_check is None or s['fcf'] is None) else s['fcf'] - fcf_check
    comp = [s['q3diff'], s['adjdiff'], s['assets_diff']]
    if close_gap is None or div_gap is None or any(v is None for v in comp):
        chk = '核对字段缺失'
    elif abs(close_gap) > 0.01:
        chk = '收盘价有差异'
    elif abs(div_gap) > 0.0001:
        chk = '股息率有差异'
    elif any(abs(v) > 0.01 for v in comp):
        chk = '财报差异超 1%'
    else:
        chk = '主要字段匹配'
    vals = [s['sector'], s['code'], s['name'], chk, s['period'], s['price'], s['em_close'], close_gap,
            s['div_yield'], s['em_div_yield'], div_gap, s['q3ths'], s['q3em'], s['q3diff'],
            s['adjths'], s['adjem'], s['adjdiff'], s['asset'], s['assets_em'], s['assets_diff'],
            s['pe'], s['em_pe'], s['pb'], s['em_pb'], s['shares'], s['em_shares'],
            s['bps'], bps_eq, bps_gap, s['fcf'], fcf_check, fcf_gap,
            s['notice'], s['pdf'], s['div_source'], s['share_source'],
            s['overlap_n'], s['overlap_pe'], s['overlap_pb']]
    strs = {0, 1, 2, 3, 4, 32, 33, 34, 35}
    for j, e in enumerate(vals):
        got = cellv(ws, r, 2 + j)
        if j in strs:
            cmp_str('audit', ['sector','code','name','check','period','notice','pdf','div_source','share_source'][strs and sorted(strs).index(j) if False else 0] if False else 'col%d' % (2+j), k, e, got)
        else:
            cmp_num('audit', 'col%d' % (2 + j), k, e, got)
    rows = ovg.get(k, [])
    # aggregate check
    cmp_num('audit', 'overlap_n_agg', k, len(rows), s['overlap_n'])
    if rows:
        pes = [abs(x[4]) for x in rows if x[4] is not None]
        pbs = [abs(x[7]) for x in rows if x[7] is not None]
        cmp_num('audit', 'overlap_pe_agg', k, statistics.median(pes) if pes else None, s['overlap_pe'])
        cmp_num('audit', 'overlap_pb_agg', k, statistics.median(pbs) if pbs else None, s['overlap_pb'])
    for pi in range(periods):
        off = 39 + pi * 9
        got = [cellv(ws, r, 2 + off + j) for j in range(9)]
        if pi < len(rows):
            exp = rows[pi][1:]
        else:
            exp = [None] * 9
        for j in range(9):
            name = ['date','recalc_pe','em_pe','pe_dev','recalc_pb','em_pb','pb_dev','period','notice'][j]
            if j in (0, 7, 8):
                cmp_str('audit', f'ov{pi+1}_{name}', k, exp[j], got[j])
            else:
                cmp_num('audit', f'ov{pi+1}_{name}', k, exp[j], got[j])
report('audit')

# ---------- 计算底稿 ----------
ws = wb['计算底稿']
fids = [0, 1, 2, 3, 4, 6, 7, 8, 9, 10, 11, 12]
for i, s in enumerate(S):
    r = 8 + i; k = s['code']
    typ = d['sectors'][s['sector']][0]
    selstate = '已入选' if s['selected'] else ('低于最低分' if s['score'] < sel['min_score'] else '超过行业名额')
    drop_pen = (s['worst_drop'] is not None and s['worst_drop'] <= rs['earnings_cutoff'])
    exp_be = ('已核实会计差错更正' if s['correction'] else '') + ('；' if (s['correction'] and drop_pen) else '') + (('扣非骤降 ' + s['worst_period']) if drop_pen else '')
    exp = [s['sector'], s['code'], s['name'], s['rank'], s['score'], s['weight_coverage'],
           ('是' if s['selected'] else None), (s['global_rank'] if s['selected'] else None),
           s['price'], s['fair_mlo'], s['fair_mhi'], s['fair_plo'], s['fair_phi'], s['fair_gap'], typ_label.get(typ, typ),
           s['pe'], s['pb'], s['pe_pos'], s['pb_pos'], s['div_yield']] + [s['factor%d' % f] for f in fids] + [None]*8 + \
          [s['first'], s['histn'], s['pe_n'], s['pb_n'], s['pe25'], s['pe75'], s['pb25'], s['pb75'], s['early_n'],
           s['price_status'], s['full_rank'], selstate, s['score_base'], s['bonus'], s['penalty'], exp_be]
    assert len(exp) == 56, len(exp)
    for j, e in enumerate(exp):
        c = 2 + j
        got = cellv(ws, r, c)
        if j in (0, 1, 2, 6, 14, 49, 51, 55):
            cmp_str('calc', 'col%d' % c, k, e, got)
        elif j in (3, 7, 40, 41, 42, 43, 44, 45, 46, 47, 48, 50):
            cmp_mixed('calc', 'col%d' % c, k, e, got)
        else:
            cmp_num('calc', 'col%d' % c, k, e, got)
# history rows
H = d['history']
print('history count', len(H), '| sheet rows 85..', 84 + len(H))
for i, row in enumerate(H):
    r = 85 + i
    exp = [row[0], row[1], row[2], row[3], row[4] / 1e8, row[5], row[6], row[7], row[8], row[9]]
    for j, e in enumerate(exp):
        got = cellv(ws, r, 2 + j)
        if j in (0, 1, 2, 7, 8, 9):
            cmp_str('calc', 'hist col%d' % (2 + j), row[0] + '@' + str(row[2]), e, got)
        else:
            cmp_num('calc', 'hist col%d' % (2 + j), row[0] + '@' + str(row[2]), e, got, rel=1e-7, ab=1e-7)
report('calc')

# ---------- formulas ----------
print('== formulas')
if wbf is not None:
    def ftext(v):
        return getattr(v, 'text', v)
    t = wbf['投资优先级']
    f_b8 = ftext(t.cell(8, 2).value); f_f8 = ftext(t.cell(8, 6).value); f_k8 = ftext(t.cell(8, 11).value)
    print('top B8:', str(f_b8)[:110])
    print('top F8:', str(f_f8)[:110])
    print('top K8:', str(f_k8)[:110])
    c = wbf['计算底稿']
    for col, want in [(5, 'COUNTIF'), (6, 'BB'), (7, 'ISNUMBER'), (8, '行业估值'), (9, 'COUNTIFS'), (27, '0.5'), (28, '50+200'), (52, 'COUNTIF'), (53, '已入选'), (54, 'SUM'), (55, 'C$40'), (56, 'C$42')]:
        f = str(ftext(c.cell(8, col).value))
        print('calc', openpyxl.utils.get_column_letter(col), 'ok' if want in f else 'MISSING ' + want, '|', f[:120])
    v = wbf['企业估值']
    for col in (6, 8, 9, 10, 12, 13):
        f = str(ftext(v.cell(63, col).value))
        print('val row63', openpyxl.utils.get_column_letter(col), '|', f[:130])
    sec = wbf['行业估值']
    for col in (8, 10, 11, 13, 26):
        f = str(ftext(sec.cell(8, col).value))
        print('sector row8', openpyxl.utils.get_column_letter(col), '|', f[:130])
    wf = wbf['权重']
    for r in (29, 30, 31, 32, 33, 34, 40, 41, 42, 43):
        print('weight C%d' % r, '|', str(ftext(wf.cell(r, 3).value))[:80])
    ld = wbf['龙头核验']
    for col in (12, 13):
        print('leader row8', openpyxl.utils.get_column_letter(col), '|', str(ftext(ld.cell(8, col).value))[:150])
    hr = wbf['行业排名']
    print('rank E8', str(ftext(hr.cell(8, 5).value))[:150])
    print('rank F8', str(ftext(hr.cell(8, 6).value))[:130])
    print('rank R8', str(ftext(hr.cell(8, 18).value))[:130])
else:
    print('formula workbook unavailable')

# ---------- 来源 ----------
ws = wb['来源']
print('== 来源 header', [cellv(ws, 7, c) for c in range(1, 4)])
srcs = []
for r in range(8, 60):
    a = cellv(ws, r, 2); b = cellv(ws, r, 3)
    if missing(a) and missing(b): break
    srcs.append((a, b))
print('last source row', 7 + len(srcs))
print('source count', len(srcs), '| all urls', all(isinstance(u, str) and u.startswith('http') for _, u in srcs))
ms = d.get('macro_sources', [])
def ms_url(m):
    if isinstance(m, (list, tuple)): return m[-1] if isinstance(m[-1], str) and m[-1].startswith('http') else None
    if isinstance(m, dict): return m.get('url')
    return None
urls = {u for _, u in srcs}
miss_ms = [m for m in ms if ms_url(m) and ms_url(m) not in urls]
print('macro_sources', len(ms), 'missing urls in 来源:', len(miss_ms))
print('== risk_note format diffs (model vs excel wording):', len(notes_diff))
for x in notes_diff[:15]: print('   ', x)
print('ALL DONE; total mismatches:', len(mism))
