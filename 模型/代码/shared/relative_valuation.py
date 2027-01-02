"""Relative and net-asset valuation for industries where cash-flow anchors fail.

Methods:
- ev_ebitda: normalised EBIT (five-year median or existing cycle anchor) plus
  latest annual D&A, an EV/EBITDA multiple range, less net debt + minorities.
- normalized_pe: equal-weight disclosed annual and TTM adjusted profit, multiplied by
  a target P/E range.
- book_nav: parent book value per share times a P/B range for a holding company.
- sotp_core_investments: after-tax core operating earnings (excluding investment
  income and fair-value gains) at a core P/E, plus the balance-sheet equity
  investment portfolio at a discount.

The parameters are explicit research judgement in 数据/相对估值参数.json and are
dispatched by industry, never by security code or company name. Raw financial
inputs come from the same audited cache used by the cash-flow models.
"""
from __future__ import annotations

import json
from pathlib import Path

from history import field

DATA = Path(__file__).resolve().parents[2] / '数据'
PARAMETERS = DATA / '相对估值参数.json'
METHOD_NAMES = {'ev_ebitda', 'normalized_pe', 'book_nav', 'sotp_core_investments'}


def load_specs():
    return json.loads(PARAMETERS.read_text(encoding='utf-8'))['估值参数']


def _yi(value):
    return 0.0 if value is None else float(value) / 1e8


def _balance_items(env):
    debt = sum(env.cash_or_debt(key) for key in (
        'short_term_loans', 'year_non_current_debt', 'long_term_loan', 'bonds_payable', 'lease_debt'))
    cash = env.cash_or_debt('cash')
    parent = env.cash_or_debt('parent_holder_equity_total')
    total = env.cash_or_debt('holder_equity_total')
    minority = max(0.0, total - parent) if total else max(0.0, env.cash_or_debt('assets_total') - env.cash_or_debt('total_debt') - parent)
    return debt, cash, minority


def _latest_da(env):
    annual = []
    for day in env.annual:
        value = field(env.cash, day, 'depreciation_etc')
        if value is not None and value > 0:
            annual.append((day, float(value) / 1e8))
            break
    if not annual:
        raise ValueError(f'{env.code} 缺少年度折旧摊销数据')
    annual_day, annual_da = annual[0]
    # 最近年报早于快照期时，用“最近年报 + 本期累计 − 上年同期累计”估计 TTM D&A，
    # 使 EBITDA 的折旧摊销与 TTM 收入处于同一观察窗口；累计数不可得时退回最近年报。
    if env.period > annual_day:
        ytd = []
        for day in env.cash:
            if not isinstance(day, str) or day <= annual_day or day > env.period or day.endswith('-12-31'):
                continue
            value = field(env.cash, day, 'depreciation_etc')
            if value is not None and value > 0:
                ytd.append((day, float(value) / 1e8))
        if ytd:
            cur_day, cur_da = max(ytd)
            prior_day = f'{int(cur_day[:4]) - 1}{cur_day[4:]}'
            prior = field(env.cash, prior_day, 'depreciation_etc')
            if prior is not None and prior > 0:
                ttm_da = annual_da + cur_da - float(prior) / 1e8
                if ttm_da > 0:
                    span = {'03': 'Q1', '06': 'H1', '09': '前三季度'}.get(cur_day[5:7], cur_day[5:7])
                    basis = (f'{annual_day[:4]}年报{annual_da:.2f}亿元＋{cur_day[:4]}年{span}{cur_da:.2f}亿元'
                             f'−{prior_day[:4]}年{span}{float(prior) / 1e8:.2f}亿元')
                    return cur_day, ttm_da, basis
    return annual_day, annual_da, f'{annual_day[:4]}年报'


def _ev_ebitda(env, spec, base):
    if spec.get('margin_source') == 'forecast_anchor' and base:
        margin, margin_basis = base['anchor'], '既有周期模型正常化EBIT率'
    else:
        margin, margin_basis = env.center(1, 5), '五个报告年度EBIT率中位'
    if margin is None or margin <= 0 or env.revenue is None:
        raise ValueError(f'{env.code} 正常化EBIT率或收入不可用')
    day, da, da_basis = _latest_da(env)
    if env.sector in ('有色金属','电力'):
        # 稀土配额及水文周期会改变单一五年窗口，使用更长历史约束中枢。
        long = env.center(1,10)
        if long and long > 0:
            margin = .60*margin+.40*long
            margin_basis += '占60%，十年可用中位占40%'
    ebitda = env.revenue * margin + da
    debt, cash, minority = _balance_items(env)
    capital = env.stock.get('post_period_capital_ps') or 0.0
    book_dividend = env.stock.get('post_period_book_dividend_ps') or 0.0
    net_debt = (debt - cash + minority + book_dividend * env.stock['shares']
                - capital * env.stock['shares'])
    multiples = list(spec['multiples'])
    cases = [max(0.0, (ebitda * multiple - net_debt) / env.stock['shares']) for multiple in multiples]
    da_label = 'TTM' if '＋' in da_basis else f'{day[:4]}年度'
    note = (f'周期正常化EV/EBITDA主估值：EBIT率{margin:.2%}（{margin_basis}），以TTM收入{env.revenue:.1f}亿元计正常化EBIT {env.revenue*margin:.1f}亿元；'
            f'加{da_label}折旧摊销{da:.1f}亿元（{da_basis}），正常化EBITDA {ebitda:.1f}亿元。减有息债务并加现金、扣少数股东权益后的净债务{net_debt:.1f}亿元，'
            f'目标EV/EBITDA {multiples[0]:.0f}/{multiples[1]:.0f}/{multiples[2]:.0f}倍。'
            + ('期后未计提股息已加回净债务、期后净募资已冲减净债务。' if book_dividend or capital else '')
            + '估值对正常化利润率和资本开支假设敏感。')
    return dict(method='ev_ebitda', revenue=env.revenue, begin=env.ebit_margin, anchor=margin,
                ebitda=ebitda, da=da, da_year=day, da_basis=da_basis, net_debt=net_debt, multiples=multiples,
                cases=cases, segments_values=cases, note=note)


def _normalized_pe(env, spec):
    annual = field(env.pnl, env.annual[0], 'index_deduct_holder_net_profit') if env.annual else None
    ttm = env.ttm(env.pnl, env.period, 'index_deduct_holder_net_profit')
    if annual is None or ttm is None:
        raise ValueError(f'{env.code} 正常化市盈率需要年度与滚动两期扣非利润')
    annual, ttm = _yi(annual), _yi(ttm)
    profit = .5 * (annual + ttm)
    if profit <= 0:
        raise ValueError(f'{env.code} 年度与TTM扣非等权的正常化盈利不为正')
    multiples = list(spec['multiples'])
    capital = env.stock.get('post_period_capital_ps') or 0.0
    cases = [profit * multiple / env.stock['shares'] + capital for multiple in multiples]
    note = (f'正常化市盈率主估值：{env.annual[0][:4]}年扣非{annual:.2f}亿元与TTM扣非{ttm:.2f}亿元各半，正常化归母{profit:.2f}亿元；'
            f'目标P/E {multiples[0]:.0f}/{multiples[1]:.0f}/{multiples[2]:.0f}倍。年度与滚动盈利等权近似中周期水平，'
            '不代表锂价会维持当前高位；若锂价再度回落，压力情景仍可能偏高。'
            + ('期后净募资按当前股本计入股权桥。' if capital else ''))
    return dict(method='normalized_pe', normalized_profit=profit, annual_profit=annual, ttm_profit=ttm,
                begin=env.adj_margin, anchor=profit, multiples=multiples,
                cases=cases, segments_values=cases, note=note)


def _book_nav(env, spec):
    bps = env.stock.get('book_value_ps')
    if bps is None:
        bps = env.stock.get('bps')
    if not bps or bps <= 0:
        raise ValueError(f'{env.code} 每股净资产不可用')
    multiples = list(spec['multiples'])
    cases = [bps * multiple for multiple in multiples]
    note = (f'账面净资产价值（NAV/PB）：{env.period}归母净资产{env.stock["eq"]:.1f}亿元，每股净资产{bps:.2f}元；'
            f'目标P/B {multiples[0]:.2f}/{multiples[1]:.2f}/{multiples[2]:.2f}倍。公司为品牌服饰、地产与股权投资并存的控股平台，'
            '投资资产按权益法/成本列入归母权益；用账面价值而非合并投资利润乘PE，以避免把一次性投资收益资本化。'
            + ('账面值已扣除期后已除息未计提股息并加回期后净募资。'
               if env.stock.get('post_period_book_dividend_ps') or env.stock.get('post_period_capital_ps') else ''))
    return dict(method='book_nav', begin=bps, anchor=bps, book_value_per_share=bps, multiples=multiples,
                cases=cases, segments_values=cases, note=note)


def _sotp_core_investments(env, spec):
    margin = env.center(1, 5)
    if margin is None or margin <= 0:
        raise ValueError(f'{env.code} 核心经营正常化利润率不可用')
    tax = float(spec.get('tax', .25))
    interest_expense = _yi(env.ttm(env.pnl, env.period, 'financial_interest_expenses'))
    interest_income = _yi(env.ttm(env.pnl, env.period, 'financial_interest_income'))
    net_interest = max(0.0, interest_expense - interest_income)
    parent = _yi(env.ttm(env.pnl, env.period, 'parent_holder_net_profit'))
    net_profit = _yi(env.ttm(env.pnl, env.period, 'net_profit'))
    attribution = max(0.0, min(1.0, parent / net_profit)) if net_profit > 0 else 1.0
    core_profit = (env.revenue * margin * (1 - tax) - net_interest * (1 - tax)) * attribution
    equity_investments = (_yi(field(env.debt, env.period, 'long_term_equity_investment'))
                          + _yi(field(env.debt, env.period, 'other_equity_tools_investment')))
    core_multiples = list(spec['core_pe'])
    discounts = list(spec['portfolio_discount'])
    capital = env.stock.get('post_period_capital_ps') or 0.0
    cases = [(core_profit * pe + equity_investments * discount) / env.stock['shares'] + capital
             for pe, discount in zip(core_multiples, discounts)]
    note = (f'核心经营PE＋股权投资NAV分部估值：五年EBIT率中位{margin:.2%}，扣除投资净收益与公允价值变动后的核心EBIT '
            f'{env.revenue*margin:.1f}亿元；按{tax:.0%}税率、实际净利息{net_interest:.1f}亿元和归母比例{attribution:.1%}得核心归母约{core_profit:.1f}亿元，'
            f'给{core_multiples[0]:.0f}/{core_multiples[1]:.0f}/{core_multiples[2]:.0f}倍。长期股权投资及其他权益投资账面{equity_investments:.1f}亿元，'
            f'按{discounts[0]:.2f}/{discounts[1]:.2f}/{discounts[2]:.2f}倍计入；两段合计后除股本。核心利润已剔除投资收益，避免重复计价。'
            + ('期后净募资按当前股本计入股权桥。' if capital else ''))
    return dict(method='sotp_core_investments', begin=env.ebit_margin, anchor=margin,
                normalized_margin=margin, core_profit=core_profit, equity_investments=equity_investments,
                core_pe=core_multiples, portfolio_discount=discounts,
                cases=cases, segments_values=cases, note=note)


def forecast(env, spec, base=None):
    method = spec['method']
    if method == 'ev_ebitda':
        return _ev_ebitda(env, spec, base)
    if method == 'normalized_pe':
        return _normalized_pe(env, spec)
    if method == 'book_nav':
        return _book_nav(env, spec)
    if method == 'sotp_core_investments':
        return _sotp_core_investments(env, spec)
    raise ValueError(f'{env.code} 未知相对估值方法 {method}')
