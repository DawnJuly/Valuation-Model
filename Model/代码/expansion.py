"""新增五方向统一模型：分部收入情景 FCFF＋正常化 EV/EBITDA 互检。

本模块不再发布独立的「新增企业估值」表，而是向统一主模型提供 forecast_inputs：
- 营收权重来自 2025 年报分产品披露（东山精密取 2026 中报）；
- 压力/中性/修复 EBIT 率为公司 2016 年以来年报与 TTM 的历史低点/enterprise() 中枢/历史高点；
- 六年分部收入路径后按 Gordon 终值，扣有息债务、超额现金、长期股权投资与少数股东权益；
- EV/EBITDA 用同一正常化 EBIT 加 2025 年折旧摊销率，只作交叉核对，不替代 FCFF。
"""
import csv
from collections import defaultdict
from pathlib import Path
from statistics import median

from history import field
from industry_models.forecast import ForecastEnv, enterprise

PACKAGE = Path(__file__).resolve().parents[1]
DATA = PACKAGE / '数据'
COLLECTION = PACKAGE.parent / '采集/数据'
CACHE = COLLECTION / '采集缓存/finance/ths'
HEADINGS = ('代码', '公司', '行业', '财报期', '估值日', '收盘',
            'FCFF压力元', 'FCFF中性元', 'FCFF修复元', '中性FCFF较收盘',
            'EV/EBITDA压力元', 'EV/EBITDA中性元', 'EV/EBITDA修复元', '中性EV/EBITDA较收盘',
            '三年后复权基准元', 'TTM营收亿元', '当前EBIT率', '正常EBIT率', '压力EBIT率', '修复EBIT率',
            '折旧摊销率', '销售资本比', '净债务及少数权益减投资亿元', '中性FCFF终值占比',
            '中性边际ROIC', '三年分部收入年增速', 'FCFF提示')
# (base WACC, demand-growth shift per scenario shock). WACC is anchored to a
# 2026 China risk-free rate near 1.5%, ERP 5-6% and beta 0.9-1.3 plus a cyclical premium.
PARAMETERS = {'印制电路板': (.09, .05), '集成电路封测': (.09, .05),
              '玻璃玻纤': (.085, .05), '合成树脂': (.09, .05),
              '动力电池': (.095, .05)}
PERPETUAL = .02


def read_rows(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def load_inputs():
    segments = defaultdict(list)
    for row in read_rows(DATA / '新增公司分部假设.csv'):
        segments[row['代码']].append((float(row['基期收入亿元']), float(row['前三年收入年增速假设'])))
    depreciation = {row['代码']: float(row['2025折旧摊销合计亿元']) for row in read_rows(DATA / '新增公司折旧摊销.csv')}
    multiples = {row['行业']: tuple(float(row[key]) for key in ('压力EV/EBITDA', '中性EV/EBITDA', '修复EV/EBITDA'))
                 for row in read_rows(DATA / '新增公司相对估值参数.csv')}
    return segments, depreciation, multiples


def invested_capital(env, day):
    balance = lambda key: (field(env.debt, day, key) or 0) / 1e8
    financing = sum(balance(k) for k in ('short_term_loans', 'year_non_current_debt',
                                         'long_term_loan', 'bonds_payable', 'lease_debt'))
    revenue = env.basics(day)[0]
    surplus = max(0, balance('cash') - .04 * revenue)
    investments = balance('long_term_equity_investment') + balance('other_equity_tools_investment')
    bridge = financing - surplus - investments + balance('minority_equity')
    return balance('parent_holder_equity_total') + bridge, bridge


def observed_margin_range(env):
    """TTM plus annual EBIT margins since 2016: downside trough and cycle-peak scenario bounds."""
    observed = [env.ebit_margin]
    observed += [row[1] for row in (env.basics(day) for day in env.annual) if row and row[1] is not None]
    return min(observed), max(observed)


def scenario(parts, env, target_margin, turnover, bridge, shares, sector, shock):
    base_rate, demand_shift = PARAMETERS[sector]
    rate = base_rate - .015 * shock
    perpetual = PERPETUAL + .01 * shock
    flows = 0.0
    for year in range(1, 7):
        previous = sum(amount for amount, _ in parts)
        fade = max(0, (year - 3) / 3)
        parts = [(v * (1 + (1 - fade) * (h + shock * demand_shift) + fade * perpetual), h) for v, h in parts]
        revenue = sum(v for v, _ in parts)
        margin = env.ebit_margin + (target_margin - env.ebit_margin) * min(1, year / 4)
        nopat = revenue * margin * .80
        reinvestment = max(0, revenue - previous) / turnover
        flows += (nopat - reinvestment) / (1 + rate) ** year
    cash = revenue * (1 + perpetual) * target_margin * .80 - revenue * perpetual / turnover
    terminal = cash / (rate - perpetual) / (1 + rate) ** 6
    operations = flows + terminal
    return max(0.0, (operations - bridge) / shares), terminal / operations if operations > 0 else None


def relative_value(env, normal_margin, da_ratio, multiple, bridge, shares):
    """One-year normalised EV/EBITDA cross-check, before growth; not a substitute for FCFF."""
    ebitda = env.revenue * (normal_margin + da_ratio)
    return max(0.0, (ebitda * multiple - bridge) / shares)


def compute_for_env(env, tables):
    segments, depreciation, multiples = tables
    code, sector = env.code, env.sector
    mix = segments[code]
    if sector not in multiples or sector not in PARAMETERS:
        raise ValueError(f'{code} 缺少行业相对估值倍数或折现参数')
    annual = env.basics('2025-12-31')[0]
    total_mix = sum(amount for amount, _ in mix)
    if total_mix <= 0:
        raise ValueError(f'{code} 分部收入合计必须为正')
    # 2025 年报口径按全年收入缩放；东山精密改用 2026H1 分部权重，按当期收入缩放至同一 TTM。
    parts = [(amount * env.revenue / total_mix, growth) for amount, growth in mix]
    anchor = enterprise(env)['anchor']
    if anchor is None or anchor <= 0:
        raise ValueError(f'{code} 缺少可用的正常化 EBIT 率')
    low_margin, high_margin = observed_margin_range(env)
    turns = []
    for day in env.annual[:3]:
        capital, _ = invested_capital(env, day)
        if capital > 0:
            turns.append(env.basics(day)[0] / capital)
    if len(turns) < 3:
        raise ValueError(f'{code} 近三年销售资本比不足')
    turnover = median(turns)
    _, bridge = invested_capital(env, env.period)
    shares = env.stock['shares']
    cases = [scenario(parts, env, target, turnover, bridge, shares, sector, shock)
             for target, shock in ((low_margin, -1), (anchor, 0), (high_margin, 1))]
    da_ratio = depreciation[code] / annual
    ev_cases = [relative_value(env, anchor, da_ratio, multiple, bridge, shares)
                for multiple in multiples[sector]]
    growth = (sum(v * (1 + h) ** 3 for v, h in parts) / env.revenue) ** (1 / 3) - 1
    spot = env.stock['price']
    if cases[1][0] <= .05 * spot:
        flag = 'FCFF接近0，不作0元结论；以EV/EBITDA互检'
    elif cases[1][1] is not None and cases[1][1] > .90:
        flag = '终值占比>90%，价值依赖永续假设'
    else:
        flag = '正常'
    return dict(cases=cases, ev_cases=ev_cases, anchor=anchor, low_margin=low_margin,
                high_margin=high_margin, da_ratio=da_ratio, turnover=turnover, bridge=bridge,
                growth=growth, flag=flag, annual_revenue=annual)


def forecast_for_env(env):
    """Return the forecast_inputs consumed by valuation_engines.cases_for."""
    row = compute_for_env(env, load_inputs())
    result = row['cases']
    note = (
        f"统一双引擎：分部收入情景 FCFF 为主，正常化 EV/EBITDA 作互检（非目标价）。"
        f"当前 TTM 收入 {env.revenue:.2f} 亿元；正常 EBIT 率 {row['anchor']:.1%}，"
        f"压力/修复取历史低点/高点 {row['low_margin']:.1%}/{row['high_margin']:.1%}；"
        f"销售资本比 {row['turnover']:.2f}、折旧摊销率 {row['da_ratio']:.2%}；"
        f"中性边际 ROIC {row['anchor']*.8*row['turnover']:.1%}；三年分部收入年增速 {row['growth']:.1%}。"
        f"EV/EBITDA 三情景 {row['ev_cases'][0]:.2f}/{row['ev_cases'][1]:.2f}/{row['ev_cases'][2]:.2f} 元。"
        f"{row['flag']}。"
    )
    return dict(method='expansion_dual', revenue=env.revenue, bridge=row['bridge'],
                begin=env.ebit_margin, anchor=row['anchor'], tax=.20,
                cases=[value for value, _ in result],
                segments_values=[value for value, _ in result],
                terminal_shares=[share for _, share in result],
                ev_cases=row['ev_cases'], note=note)


def valuation_rows(asof):
    """Research/diagnostic table retained for audit; it is no longer a separate published workbook sheet."""
    segments, depreciation, multiples = load_inputs()
    stocks = {s['代码']: s for s in read_rows(COLLECTION / 'companies.csv')}
    market = {s['代码']: s for s in read_rows(DATA / '新增公司基准日股本.csv') if s['日期'] == asof}
    quotes = {s['代码']: s for s in read_rows(DATA / '新增公司复权行情.csv') if s['日期'] == asof}
    if set(segments) != set(market) or set(segments) != set(quotes) or set(segments) != set(depreciation):
        raise ValueError(f'新增公司需更新至 {asof} 的同步行情、股本、分部配置与折旧摊销')
    results = []
    for code in segments:
        stock = stocks[code]
        sector = stock['行业']
        period = '2026-09-30'
        snapshot = market[code]
        spot, shares = float(snapshot['收盘']), float(snapshot['总股本']) / 1e8
        if abs(float(quotes[code]['基准日未复权收盘']) - spot) > .011:
            raise ValueError(code + ' 基准日价格不一致')
        env = ForecastEnv({}, dict(code=code, sector=sector, track=sector, period=period,
                                   shares=shares, price=spot), CACHE, {}, None)
        row = compute_for_env(env, (segments, depreciation, multiples))
        cases, ev_cases = row['cases'], row['ev_cases']
        results.append([code, stock['公司'], sector, period, asof, spot,
                        *(x[0] for x in cases), cases[1][0] / spot - 1,
                        *ev_cases, ev_cases[1] / spot - 1,
                        float(quotes[code]['后复权收盘']), env.revenue, env.ebit_margin, row['anchor'],
                        row['low_margin'], row['high_margin'], row['da_ratio'], row['turnover'], row['bridge'],
                        cases[1][1], row['anchor'] * .80 * row['turnover'], row['growth'], row['flag']])
    return results


if __name__ == '__main__':
    import json
    asof = json.loads((DATA / 'model.json').read_text('utf-8'))['asof']
    rows = valuation_rows(asof)
    print(f'{len(rows)} 家新增公司的双引擎诊断已并入 Model/数据/model.json')
