"""Shared financial-anchor helpers used by industry modules."""
from datetime import date
from statistics import median


def positive(value):
    return value is not None and value > 0


def mix(*pairs):
    observed = [(value, weight) for value, weight in pairs if value is not None]
    return sum(value * weight for value, weight in observed) / sum(weight for _, weight in observed) if observed else None


def annual_years(stock, key):
    years = [row[key] for row in stock['annual_finance'] if row.get(key) is not None]
    return median(years) if len(years) >= 3 else None


def annuity(rate, growth, years):
    return (1 - ((1 + growth) / (1 + rate)) ** years) / (rate - growth)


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
        earnings = stock['adj']
        recent, midcycle = stock.get('adj3annual'), annual_years(stock, 'adj')
        cash_midcycle = annual_years(stock, 'fcf')
        fcf = stock.get('fcf')
        if stock.get('cash_parent_share') is not None:
            attribution = stock['cash_parent_share']
            if fcf is not None:
                fcf *= attribution
            if cash_midcycle is not None:
                cash_midcycle *= attribution
        conversion = profile['conversion']
        if family == 'pharma' and not positive(earnings):
            return None, None, None, '商业化仍未稳定盈利，等待项目级 rNPV 与现金跑道'
        if family == 'cycle':
            anchor = mix((midcycle, 70), (recent, 30))
            if stock.get('valuation_track', stock['track']) in ('商用车', '汽车零部件') and positive(recent) and positive(earnings):
                anchor = mix((anchor, 65), (min(earnings, recent * 1.5), 35))
            if positive(anchor):
                normal = anchor * conversion
                start = earnings * conversion if earnings is not None else None
                if positive(fcf) and positive(start):
                    start = min(start, fcf)
                elif fcf is not None and fcf < 0:
                    start = min(start, fcf) if start is not None else fcf
                if start is not None:
                    start = max(-2 * normal, min(1.5 * normal, start))
            limitation = '年报扣非正常化为现金代理；用产品价差、产能及实际现金流更新'
        elif family == 'cash':
            normalized_earnings = mix((earnings, 45), (recent, 55))
            normal = mix((cash_midcycle, 70), (
                normalized_earnings * conversion if normalized_earnings is not None else None, 30))
            start = fcf
            limitation = '经营现金流减资本开支，融资和维持性投资待验证'
        else:
            current_cash = earnings * conversion if earnings is not None else None
            reference_cash = recent * conversion if recent is not None else None
            normal = mix((current_cash, 65), (reference_cash, 35))
            start = current_cash
            if positive(current_cash) and fcf is not None:
                start = mix((current_cash, 60), (max(-current_cash, min(1.25 * current_cash, fcf)), 40))
            if positive(earnings) and positive(midcycle) and earnings < .7 * midcycle:
                normal = min(normal, 1.3 * current_cash)
            limitation = '持续扣非及现金验证；分部现金流尚未逐项估计'
            if family == 'pharma':
                normal = mix((normal, 65), (cash_midcycle, 35))
                limitation = '已商业化价值代理；待拆授权收入及未上市管线 rNPV'
            if family == 'toll':
                expiry = date(2032, 6, 30)
                core_term = max(0, (expiry - date.fromisoformat(asof)).days / 365.25)
                limitation = '核心路产公告期限；现金占比45%代理，其他路产期限为情景输入'
        if not positive(normal):
            limitation = '当前财务不足以确定持续现金流，待复核资产及负债'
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
        note = note + '；数据缺口：' + '、'.join(special['data_missing']) + '，相关分部为暂估，估值待复核'
    result = dict(base)
    result.update(method='segments_pe', segments_values=totals, begin=sum(profit) if profit else totals[0],
                  anchor=totals[1], partial=bool(special.get('data_missing')),
                  segment_names=names, segment_detail=detail, note=note)
    if special.get('forecast_source') or special.get('source'):
        result['source'] = special.get('forecast_source') or special.get('source')
    return result
