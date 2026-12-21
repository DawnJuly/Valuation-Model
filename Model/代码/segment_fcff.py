"""分业务收入情景 FCFF 与正常化 EV/EBITDA 互检。

为采用分部收入路径的上市公司提供 forecast_inputs：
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
# (base WACC, demand-growth shift per scenario shock). WACC is anchored to a
# 2026 China risk-free rate near 1.5%, ERP 5-6% and beta 0.9-1.3 plus a cyclical premium.
PARAMETERS = {'印制电路板': (.09, .05), '集成电路封测': (.09, .05),
              '玻璃玻纤': (.085, .05), '合成树脂': (.09, .05),
              '动力电池': (.095, .05)}
PERPETUAL = .02
# 盈利和资本开支处于扩张拐点，FCFF的压力/中性值被折旧前利润和再投资周期压低；
# 这些公司以正常化EV/EBITDA为主估值，FCFF保留为现金转化交叉检查。
EV_PRIMARY = {'002384.SZ', '600584.SH', '002156.SZ', '002185.SZ'}


def read_rows(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def load_inputs():
    segments = defaultdict(list)
    for row in read_rows(DATA / '公司分部收入假设.csv'):
        segments[row['代码']].append((float(row['基期收入亿元']), float(row['前三年收入年增速假设'])))
    depreciation = {row['代码']: float(row['2025折旧摊销合计亿元']) for row in read_rows(DATA / '公司折旧摊销基础数据.csv')}
    multiples = {row['行业']: tuple(float(row[key]) for key in ('压力EV/EBITDA', '中性EV/EBITDA', '修复EV/EBITDA'))
                 for row in read_rows(DATA / '行业EV-EBITDA倍数.csv')}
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
    ev_primary = env.code in EV_PRIMARY and all(value > 0 for value in row['ev_cases'])
    primary = [(value, None) for value in row['ev_cases']] if ev_primary else result
    engine_note = (
        '当前折旧前利润处于扩张期、销售资本比和产能爬坡使FCFF被资本开支压低；以正常化EV/EBITDA为主估值，FCFF作现金转化交叉检查。'
        if ev_primary else
        '分部收入情景FCFF为主估值，正常化EV/EBITDA作企业价值交叉检查。'
    )
    note = (
        engine_note + f"当前 TTM 收入 {env.revenue:.2f} 亿元；正常 EBIT 率 {row['anchor']:.1%}，"
        f"压力/修复取历史低点/高点 {row['low_margin']:.1%}/{row['high_margin']:.1%}；"
        f"销售资本比 {row['turnover']:.2f}、折旧摊销率 {row['da_ratio']:.2%}；"
        f"中性边际 ROIC {row['anchor']*.8*row['turnover']:.1%}；三年分部收入年增速 {row['growth']:.1%}。"
        f"EV/EBITDA 三情景 {row['ev_cases'][0]:.2f}/{row['ev_cases'][1]:.2f}/{row['ev_cases'][2]:.2f} 元；"
        f"FCFF 三情景 {row['cases'][0][0]:.2f}/{row['cases'][1][0]:.2f}/{row['cases'][2][0]:.2f} 元。{row['flag']}。"
    )
    return dict(method='segment_fcff', revenue=env.revenue, bridge=row['bridge'],
                begin=env.ebit_margin, anchor=row['anchor'], tax=.20,
                primary_engine='ev_ebitda' if ev_primary else 'fcff',
                cases=[value for value, _ in primary],
                segments_values=[value for value, _ in primary],
                terminal_shares=[share for _, share in primary],
                ev_cases=row['ev_cases'], fcff_cases=[v for v, _ in result], note=note)
