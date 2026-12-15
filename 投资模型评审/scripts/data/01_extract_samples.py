# -*- coding: utf-8 -*-
"""01) 抽样 6 家公司：THS 原始值 -> TTM/五年指标 -> 与 model.json 对比。
输出 out/01_samples.md 与 out/01_samples.json。
"""
import json, gzip, os, statistics, sys, io
from collections import OrderedDict

ROOT = r'D:\Files\06_财报\a_share_finance'
THS = os.path.join(ROOT, '数据', '采集缓存', 'finance', 'ths')
MODEL = os.path.join(ROOT, '投资模型', '数据', 'model.json')
PEER = os.path.join(ROOT, '投资模型', '数据', '同行扣非年报-2025.json')
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'out')
os.makedirs(OUT, exist_ok=True)

SAMPLES = [
    ('600036.SH', '招商银行', '银行'),
    ('601318.SH', '中国平安', '保险'),
    ('600519.SH', '贵州茅台', '白酒'),
    ('300750.SZ', '宁德时代', '动力电池'),
    ('600276.SH', '恒瑞医药', '创新药'),
    ('601919.SH', '中远海控', '航运'),
]
YEARS = [2021, 2022, 2023, 2024, 2025]
Q3 = '2026-09-30'
PREVQ3 = '2025-09-30'
LASTA = '2025-12-31'

def load_ths(code, table):
    p = os.path.join(THS, code + '-' + table + '.json.gz')
    if not os.path.exists(p):
        return {}
    with gzip.open(p, 'rt', encoding='utf-8') as f:
        data = json.load(f)
    return {r['REPORT_DATE'][:10]: r for r in data}

def num(rec, key):
    if rec is None:
        return None
    v = rec.get(key)
    if v is None or v == '':
        return None
    try:
        return float(v)
    except Exception:
        return None

def med_pos(vals):
    """复刻 refresh_prices.py 的 med(): 只取正值。"""
    v = [x for x in vals if x is not None and x > 0]
    return statistics.median(v) if v else None

model = json.load(open(MODEL, encoding='utf-8'))
peer = json.load(open(PEER, encoding='utf-8'))
stocks = {s['code']: s for s in model['stocks']}

report = []
results = {}
for code, name, sector in SAMPLES:
    b = load_ths(code, 'benefit'); c = load_ths(code, 'cash'); d = load_ths(code, 'debt')
    def pick(rec, *keys):
        for k in keys:
            v = num(rec, k)
            if v is not None:
                return v
        return None

    def flow(date, key):
        return num(b.get(date), key)

    def cash(date, key):
        return num(c.get(date), key)

    def bal(date, key):
        return num(d.get(date), key)

    def ttm(fn):
        a = fn(LASTA); q = fn(Q3); p = fn(PREVQ3)
        if a is None or q is None or p is None:
            return None
        return a + q - p

    # 营收：优先营业总收入(operating_income_total)，缺失回退 operating_income
    def rev_of(date):
        return pick(b.get(date), 'THS_operating_income_total', 'THS_operating_income')
    def parent_of(date):
        return flow(date, 'THS_parent_holder_net_profit')
    def adj_of(date):
        return flow(date, 'THS_index_deduct_holder_net_profit')
    def cfo_of(date):
        return cash(date, 'THS_act_cash_flow_net')
    def capex_of(date):
        return cash(date, 'THS_pay_fixed_assets_etc_cash')

    ttm_rev = ttm(rev_of); ttm_parent = ttm(parent_of); ttm_adj = ttm(adj_of)
    ttm_cfo = ttm(cfo_of); ttm_capex = ttm(capex_of)
    ttm_fcf = None if (ttm_cfo is None or ttm_capex is None) else ttm_cfo - ttm_capex

    eq = bal(Q3, 'THS_parent_holder_equity_total')
    asset = bal(Q3, 'THS_assets_total')
    liab = bal(Q3, 'THS_total_debt')
    minority = bal(Q3, 'THS_minority_equity')
    tools = bal(Q3, 'THS_other_equity_tools')
    shares = stocks[code]['shares']

    # 年度序列
    annual = OrderedDict()
    for y in YEARS:
        dt = str(y) + '-12-31'
        eq_cur = bal(dt, 'THS_parent_holder_equity_total')
        eq_prev = bal(str(y-1) + '-12-31', 'THS_parent_holder_equity_total')
        p = parent_of(dt); a = adj_of(dt); cf = cfo_of(dt); cx = capex_of(dt)
        fcf = None if (cf is None or cx is None) else cf - cx
        roe = None if (p is None or eq_cur is None or eq_prev is None) else p / ((eq_cur + eq_prev) / 2)
        annual[y] = dict(rev=rev_of(dt), parent=p, adj=a, cfo=cf, capex=cx, fcf=fcf,
                         eq=eq_cur, eq_prev=eq_prev, roe=roe,
                         asset=bal(dt, 'THS_assets_total'), liab=bal(dt, 'THS_total_debt'),
                         minority=bal(dt, 'THS_minority_equity'), tools=bal(dt, 'THS_other_equity_tools'),
                         eps=num(b.get(dt), 'THS_basic_eps'))
    roe5 = med_pos([annual[y]['roe'] for y in YEARS])
    adj5 = med_pos([annual[y]['adj'] for y in YEARS])
    fcf5 = med_pos([annual[y]['fcf'] for y in YEARS])
    eps5 = None if (adj5 is None or not shares) else adj5 / 1e8 / shares
    bps_exp = None if eq is None else (eq - (tools or 0)) / 1e8 / shares

    # 与 model 对比
    s = stocks[code]
    ttm_np = ttm(lambda dt: flow(dt, 'THS_net_profit'))
    asset_prev = bal(PREVQ3, 'THS_assets_total')
    eq_prev = bal(PREVQ3, 'THS_parent_holder_equity_total')
    exp = dict(rev=ttm_rev / 1e8 if ttm_rev is not None else None,
               parent=ttm_parent / 1e8 if ttm_parent is not None else None,
               adj=ttm_adj / 1e8 if ttm_adj is not None else None,
               cfo=ttm_cfo / 1e8 if ttm_cfo is not None else None,
               capex=ttm_capex / 1e8 if ttm_capex is not None else None,
               fcf=ttm_fcf / 1e8 if ttm_fcf is not None else None,
               eq=eq / 1e8 if eq is not None else None,
               asset=asset / 1e8 if asset is not None else None,
               liab=liab / 1e8 if liab is not None else None,
               roe5=roe5, adj5=adj5 / 1e8 if adj5 is not None else None,
               fcf5=fcf5 / 1e8 if fcf5 is not None else None,
               eps5=eps5, bps=bps_exp,
               roe=(ttm_parent / ((eq + eq_prev) / 2)) if (ttm_parent is not None and eq and eq_prev) else None,
               roa=(ttm_np / ((asset + asset_prev) / 2)) if (ttm_np is not None and asset and asset_prev) else None,
               net_profit_ttm=ttm_np / 1e8 if ttm_np is not None else None)

    diffs = {}
    for k in ['rev', 'parent', 'adj', 'cfo', 'capex', 'fcf', 'eq', 'asset', 'liab', 'roe5', 'adj5', 'fcf5', 'eps5', 'bps', 'roe', 'roa']:
        mv = s.get(k); ev = exp.get(k)
        if ev is None and mv is None:
            diffs[k] = None
            continue
        if ev is None or mv is None:
            diffs[k] = dict(model=mv, calc=ev, note='one_side_none')
            continue
        diffs[k] = dict(model=mv, calc=ev, diff=mv - ev, rel=(mv - ev) / ev if ev else None)

    # 交叉源：东财 2025 年报扣非；model 中 2026Q3 的东财值
    em2025 = peer.get(code.split('.')[0], {}).get('DEDUCT_PARENT_NETPROFIT')
    cross = dict(
        em2025_adj=em2025 / 1e8 if em2025 is not None else None,
        ths2025_adj=annual[2025]['adj'] / 1e8 if annual[2025]['adj'] is not None else None,
        model_adjem=s.get('adjem'), model_q3em=s.get('q3em'),
        model_q3ths=s.get('q3ths'), model_adjths=s.get('adjths'),
        model_assets_em=s.get('assets_em'),
    )
    results[code] = dict(name=name, sector=sector, annual={str(y): annual[y] for y in YEARS},
                         ttm=dict(rev=ttm_rev, parent=ttm_parent, adj=ttm_adj, cfo=ttm_cfo, capex=ttm_capex, fcf=ttm_fcf,
                                  net_profit=ttm_np, eq=eq, asset=asset, liab=liab, minority=minority, tools=tools, shares=shares),
                         exp=exp, diffs=diffs, cross=cross)
    report.append((code, name, sector, annual, exp, diffs, cross, s))

# ---- 写 markdown ----
L = []
L.append('# 01 抽样核对：THS 原始值 → 重算 → model.json\n')
L.append('重算口径（与 generate_reports.py:287 及模型字段反推）：')
L.append('- TTM 流量 = 2025 年报 + 2026-09-30 累计 − 2025-09-30 累计；营收取 operating_income_total（营业总收入），缺失回退 operating_income。')
L.append('- 营收/归母/扣非/经营现金流/capex/FCF 单位亿元；fcf = cfo − capex。')
L.append('- roe = TTM 归母 / [(2025-09-30 归母权益 + 2026-09-30 归母权益)/2]；roa = TTM 净利润 / [(2025-09-30 总资产 + 2026-09-30 总资产)/2]。')
L.append('- 年度 ROE = 当年归母 / [(上年末 + 本年末归母权益)/2]；roe5/adj5/fcf5 为 2021–2025 五年 **仅正值** 中位数（复刻 refresh_prices.py med()）。')
L.append('- bps = (期末归母权益 − 其他权益工具) / 总股本；eps5 = adj5 / 最新总股本。\n')
for code, name, sector, annual, exp, diffs, cross, s in report:
    L.append('## ' + name + '（' + code + '，' + sector + '）\n')
    L.append('### 年度原值（亿元；ROE 为小数）\n')
    L.append('| 年度 | 营业总收入 | 归母净利 | 扣非归母 | 经营现金流 | capex | FCF | 归母权益(期末) | 总资产 | 总负债 | 少数股东权益 | 其他权益工具 | ROE |')
    L.append('|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|')
    def f(v):
        return '—' if v is None else format(v / 1e8, ',.2f')
    for y in YEARS:
        a = annual[y]
        L.append('| %d | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |' % (
            y, f(a['rev']), f(a['parent']), f(a['adj']), f(a['cfo']), f(a['capex']), f(a['fcf']),
            f(a['eq']), f(a['asset']), f(a['liab']), f(a['minority']), f(a['tools']),
            '—' if a['roe'] is None else '%.2f%%' % (a['roe'] * 100)))
    L.append('')
    L.append('### TTM 与快照对比（亿元）\n')
    L.append('| 字段 | 重算 | model | 差异 | 结论 |')
    L.append('|---|---:|---:|---:|---|')
    for k, lab in [('rev', 'rev 营业总收入'), ('parent', 'parent 归母'), ('adj', 'adj 扣非'), ('cfo', 'cfo 经营现金流'), ('capex', 'capex'), ('fcf', 'fcf'), ('eq', 'eq 归母权益'), ('asset', 'asset 总资产'), ('liab', 'liab 总负债'), ('roe', 'roe(TTM)'), ('roa', 'roa(TTM)'), ('roe5', 'roe5'), ('adj5', 'adj5'), ('fcf5', 'fcf5'), ('eps5', 'eps5'), ('bps', 'bps')]:
        dd = diffs[k]
        if dd is None:
            L.append('| %s | — | — | — | 双方皆空 |' % lab); continue
        if 'note' in dd:
            L.append('| %s | %s | %s | — | 仅一方有值 |' % (lab, ('%.6f' % dd['calc']) if isinstance(dd['calc'], float) else dd['calc'], ('%.6f' % dd['model']) if isinstance(dd['model'], float) else dd['model'])); continue
        ok = abs(dd['diff']) <= max(0.005, abs(dd['calc']) * 1e-6)
        L.append('| %s | %.6f | %.6f | %+.6f | %s |' % (lab, dd['calc'], dd['model'], dd['diff'], '一致' if ok else '**不一致**'))
    L.append('')
    L.append('交叉源：东财 2025 年报扣非 = %s 亿；THS 2025 扣非 = %s 亿；model 内嵌东财 2026Q3 归母 = %s（同花顺 %s，差 %s），东财扣非 = %s（同花顺 %s，差 %s），东财总资产 = %s。\n' % (
        cross['em2025_adj'], cross['ths2025_adj'], cross['model_q3em'], cross['model_q3ths'], s.get('q3diff'), cross['model_adjem'], cross['model_adjths'], s.get('adjdiff'), cross['model_assets_em']))
    roes = [annual[y]['roe'] for y in YEARS if annual[y]['roe'] is not None]
    L.append('五年 ROE 序列（%%）：%s → 正值中位 %.4f%%；五年扣非（亿）：%s → 中位 %s；五年 FCF（亿）：%s → 中位 %s。' % (
        ', '.join('%.2f' % (x * 100) for x in roes), (exp['roe5'] * 100 if exp['roe5'] else float('nan')),
        ', '.join(format(annual[y]['adj'] / 1e8, ',.2f') for y in YEARS), ('%.2f' % (exp['adj5'] * 1e8) if exp['adj5'] else '—'),
        ', '.join(format(annual[y]['fcf'] / 1e8, ',.2f') if annual[y]['fcf'] is not None else '—' for y in YEARS), ('%.2f' % (exp['fcf5'] * 100000000) if exp['fcf5'] else '—')))
    L.append('')

open(os.path.join(OUT, '01_samples.md'), 'w', encoding='utf-8').write('\n'.join(L))
json.dump(results, open(os.path.join(OUT, '01_samples.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('\n'.join(L))
