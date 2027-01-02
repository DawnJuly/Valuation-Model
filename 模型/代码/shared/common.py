"""Shared financial-anchor helpers used by industry modules."""
import math
from statistics import median


def positive(value):
    return value is not None and value > 0


def mix(*pairs):
    observed = [(value, weight) for value, weight in pairs if value is not None]
    return sum(value * weight for value, weight in observed) / sum(weight for _, weight in observed) if observed else None


def annual_years(stock, key):
    years = [row[key] for row in stock['annual_finance'] if row.get(key) is not None]
    return median(years) if len(years) >= 3 else None


def bounded(value, floor, ceiling):
    return max(floor, min(ceiling, value))


def value_or_zero(value):
    return value if value is not None else 0


def clip(value):
    return max(0.0, min(100.0, value))


def roe_grade(model, roe):
    """Long-term return factor with the module's ROE cap."""
    return None if roe is None else clip(roe / model.roe_cap * 100)


def insurance_factor2(model, solvency):
    """Solvency buffer factor from the module's configured range."""
    low, high = model.score_rules()['insurance']['range']
    return clip((solvency - low) / (high - low) * 100)


def bank_factor2(model, capital, npl, provision):
    """Bank buffer factor from the module's capital, NPL and provision ranges."""
    buffer = model.score_rules()['bank_buffer']
    capital_range, npl_range, provision_range = buffer['capital'], buffer['npl'], buffer['provision']
    weights = buffer['weights']
    parts = (
        clip((capital - capital_range[0]) / (capital_range[1] - capital_range[0]) * 100),
        clip((npl_range[1] - npl) / (npl_range[1] - npl_range[0]) * 100),
        clip((provision - provision_range[0]) / (provision_range[1] - provision_range[0]) * 100),
    )
    return sum(weight * part for weight, part in zip(weights, parts))


def equity_cash_flow(fcf, expense, financing):
    """按净借款为零估计付息后现金。融资支出合计含股息，只作列报证据。"""
    if (not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                for v in (fcf, expense, financing)) or expense < 0 or financing < 0):
        return None
    return fcf - expense


def interest_cash_adjustment(stock, pnl, debt, share):
    """扣除与超额现金同比例重复计入的利息，避免现金加回与盈利/经营现金双计。

    仅对股权现金流路径使用：利润表财务利息收入按超额现金占扣受限后现金的
    比例归因，并从盈利中扣除税后部分；经营现金流量表中的经营利息收入按同
    比例从股权现金中扣除。投资性定期存款利息不在经营现金流内，只通过盈利
    端扣除。该调整与超额现金同源，不把与超额现金无关的利息归因于现金。
    """
    from history import field, ttm
    if share is None:
        share = stock.get('cash_parent_share')
    share = 1.0 if share is None else bounded(float(share), 0.0, 1.0)
    if stock.get('sector') in ('银行', '保险', '证券', '高速公路'):
        return None
    restricted = stock.get('restricted_cash_deduct_yi')
    if restricted is None:
        raise ValueError(f"{stock['code']} 缺少受限资金扣减依据")
    day = stock['period']
    gross_cash = sum(field(debt, day, k) or 0.0 for k in ('cash', 'trade_financial_assets')) / 1e8 - restricted
    if gross_cash <= 0:
        return None
    interest_debt = sum(field(debt, day, k) or 0.0 for k in (
        'short_term_loans', 'year_non_current_debt', 'long_term_loan', 'bonds_payable', 'lease_debt')) / 1e8
    excess = max(0.0, gross_cash - 0.04 * (stock.get('rev') or 0.0) - interest_debt)
    ratio = min(1.0, excess / gross_cash)
    if ratio <= 0:
        return None
    fin_income = ttm(pnl, day, 'financial_interest_income')
    op_income = ttm(pnl, day, 'interest_income')
    if not fin_income or fin_income <= 0:
        return None
    fin_income = fin_income / 1e8
    op_income = max(0.0, (op_income or 0.0) / 1e8)
    tax = ttm(pnl, day, 'income_tax_expense')
    pretax = ttm(pnl, day, 'profit_total')
    effective_tax = bounded(tax / pretax, 0.0, 0.35) if tax is not None and pretax and pretax > 0 else 0.0
    return {
        'ratio': ratio,
        'gross_cash_after_restricted_yi': gross_cash,
        'excess_cash_yi': excess,
        'financial_interest_income_yi': fin_income,
        'operating_interest_income_yi': op_income,
        'effective_tax': effective_tax,
        'share': share,
        'earnings_deduction_yi': fin_income * ratio * (1 - effective_tax) * share,
        'cash_deduction_yi': op_income * ratio * share,
        'basis': '按超额现金占扣受限后现金比例归因利息；盈利端扣税后全部利息收入，经营现金端扣经营利息收入',
    }


def owner_earnings_detail(stock, share=None, current_only=False):
    """盈利已含利息。现金端逐期扣融资利息后取中位数，保留缺口。

    current_only 用于已确认结构性负增长的公司：历史中位会把下行前盈利带入
    永续期，改以TTM盈利与TTM经营现金作为当前盈利能力锚。"""
    if share is None:
        share = stock.get('cash_parent_share')
    share = 1.0 if share is None else bounded(float(share), 0.0, 1.0)
    flows = stock.get('equity_cash')
    if flows and flows.get('deposit_neutral'):
        flows = flows['deposit_neutral']
    if current_only:
        earnings = stock.get('adj')
        cash = ((flows.get('ttm') if flows is not None else stock.get('fcf')))
        cash = None if cash is None else cash * share
    else:
        earnings = mix((stock.get('adj'), 40), (stock.get('adj3annual'), 35), (stock.get('adj5'), 25))
        values = ([flows[k] for k in ('ttm','median3','median5')] if flows is not None
                  else [stock.get(k) for k in ('fcf','fcf3','fcf5')])
        cash = mix(*[(v * share, weight) for v, weight in zip(values, (40,35,25)) if v is not None])
    owner = mix((earnings, 60), (cash, 40)) if positive(earnings) else None
    credit = stock.get('interest_cash_credit')
    earnings_before = earnings
    cash_before = cash
    if credit:
        earnings = None if earnings is None else earnings - credit.get('earnings_deduction_yi', 0.0)
        cash = None if cash is None else cash - credit.get('cash_deduction_yi', 0.0)
        owner = mix((earnings, 60), (cash, 40)) if positive(earnings) else None
    return {'earnings': earnings, 'cash': cash, 'owner': owner, 'share': share,
            'weights': {'earnings': 0.60, 'cash': 0.40} if cash is not None else {'earnings': 1., 'cash': 0.},
            'basis': 'ttm' if current_only else 'multi_year',
            'before_interest_credit': {'earnings': earnings_before, 'cash': cash_before},
            'interest_credit': credit}


def owner_earnings(stock, share=None):
    detail = owner_earnings_detail(stock, share)
    return None if detail is None else detail['owner']


def bank_uses_recent_branch(stock):
    """Bank ROE anchor rule shared by the bank model and the generated report.

    The rule is evaluated from each bank's annual finance rows, never from a
    code list or company name: three declining annual ROEs and a TTM ROE below
    the prior annual figure switch the anchor to 85% TTM + 15% latest annual.
    """
    recent = [row.get('roe') for row in (stock.get('annual_finance') or [])[:3]]
    start = stock.get('roe')
    return (len(recent) == 3 and all(value is not None for value in recent)
            and start is not None and recent[0] < recent[1] < recent[2] and start < recent[1])


def insurance_tier_summary(stocks):
    """Summarise P/EV target bands from each insurer's attached NBV layer."""
    groups = {}
    for stock in stocks:
        layer = stock.get('nbv_layer') or {}
        try:
            key = tuple(float(layer[name]) for name in ('target_pev_low', 'target_pev_mid', 'target_pev_high'))
        except (KeyError, TypeError, ValueError):
            continue
        groups.setdefault((layer.get('tier') or '', key), []).append(stock['name'])
    parts = []
    for (tier, key), names in sorted(groups.items(), key=lambda item: (item[0][0], item[0][1])):
        label = f'{tier}档' if tier else ''
        parts.append(f"{label}{'/'.join(f'{value:.2f}' for value in key)}倍（{'、'.join(names)}）")
    return '；'.join(parts)


def inputs_for(model, stock, profile, asof, conflict_review=False):
    """Generic anchor inputs. Industry modules override this for special rules."""
    family = profile['family']
    start, normal, limitation = None, None, ''
    core_term = None
    if family == 'roy':
        start = stock['roe']
        normal = stock.get('roe_anchor')
        limitation = '剩余收益代理；保险 P/EV 与 NBV 同口径后交叉核验' if model.sector == '保险' else '普通股净资产；核实资本、信用成本与优先分派'
    else:
        structural_decline = bool(
            (stock.get('rev5_cagr') is not None and stock.get('rev5_cagr') < 0)
            and (stock.get('adj_yoy') is not None and stock.get('adj_yoy') < 0))
        detail = owner_earnings_detail(stock, current_only=structural_decline)
        if detail is not None and positive(detail['owner']):
            normal = start = detail['owner']
            limitation = '统一所有者收益＝归母扣非混合与归母经营现金流混合加权；超额现金在股权价值中单列'
            if structural_decline:
                limitation += '；近五年营业收入复合增速与滚动扣非归母净利润同比均为负，所有者收益改用TTM口径，避免把下行前盈利纳入永续期'
        if not positive(normal):
            limitation = '当前财务不足以确定持续现金流，缺少可比的资产及负债'
    return start, normal, core_term, limitation


def sotp_segments(forecast, special, default_note):
    """Sum-of-the-parts overlay: segment profit x scenario factors x multiples -> segments_pe."""
    base = dict(forecast or {})
    profit = special.get('forecast_attributable_profit')
    factors = special.get('profit_factors')
    multiples = special.get('multiples')
    names = special.get('segment_names') or []
    totals, detail = None, []
    if profit and factors and multiples and len(profit) == len(factors) == len(multiples):
        for index, (base_profit, factor, multiple) in enumerate(zip(profit, factors, multiples)):
            detail.append({'name': names[index] if index < len(names) else f'分部{index + 1}',
                           'values': [base_profit * factor[i] * multiple[i] for i in range(3)]})
        totals = [sum(item['values'][i] for item in detail) for i in range(3)]
    elif special.get('equity_values') and len(special['equity_values']) == 3:
        totals = list(special['equity_values'])
    elif special.get('segments'):
        values = [segment.get('values') for segment in special['segments']]
        if all(value and len(value) == 3 for value in values):
            totals = [sum(value[i] for value in values) for i in range(3)]
    if totals is None:
        return None
    note = (special.get('note') or default_note).rstrip('。；')
    if special.get('data_missing'):
        note = note + '；数据缺口：' + '、'.join(special['data_missing']) + '，相关分部为暂估，暂停估值'
    result = dict(base)
    result.update(method='segments_pe', segments_values=totals, begin=sum(profit) if profit else totals[0],
                  anchor=totals[1], partial=bool(special.get('data_missing')),
                  segment_names=names, segment_detail=detail, note=note)
    if special.get('forecast_source') or special.get('source'):
        result['source'] = special.get('forecast_source') or special.get('source')
    return result
