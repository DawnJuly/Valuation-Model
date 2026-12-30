"""煤炭及上游油气的合并口径权益法投资。公告核对用元，估值用亿元。"""
import json
from datetime import date
from math import isclose
from pathlib import Path

from common import bounded



EVIDENCE = Path(__file__).resolve().parents[2] / '数据' / '长期股权投资.json'
BOOK = 'long_term_equity_investment'


def _operating_only(result, reason):
    result.update(partial=True, source=None)
    result['note'] += f'。{reason}，仅列经营估值，长期股权投资未单独计值'
    return result


def apply(env, result):
    """只处理已剔除投资收益的经营 FCFF，保留原来的净债务及少数股东扣减。"""
    if result['method'] != 'enterprise' or result.get('associate') or 'investment_value' in result:
        raise ValueError(f'{env.code} 经营与参股估值口径冲突')
    from history import field
    evidence = json.loads(EVIDENCE.read_text(encoding='utf-8'))
    row = evidence.get(env.period, {}).get(env.code)
    if not row:
        return _operating_only(result, f'{env.period} 缺少同报告期持股核对表')
    detail_day = row['明细日期']
    if not 0 <= (env.asof - date.fromisoformat(detail_day)).days <= 92:
        return _operating_only(result, '持股明细与估值期相隔超过一个季度或存在未来数据')
    # 三季报仅给出合计。先与合并三表核对，防止误取母公司报表、单位错误或更正后沿用旧数。
    checks = (
        ('长投净额', env.debt, BOOK),
        ('投资收益', env.pnl, 'invest_income'),
        ('联营合营收益', env.pnl, 'associate_invest_income'),
        ('投资收现', env.cash, 'received_invest_income_cash'),
        ('少数股东权益', env.debt, 'minority_equity'),
    )
    for name, table, key in checks:
        amount = field(table, env.period, key)
        if amount is None or not isclose(amount, row[name], rel_tol=0, abs_tol=.01):
            return _operating_only(result, f'{env.period} 合并报表与持股核对表的{name}不符')
    excluded = env.ttm(env.pnl, env.period, 'invest_income')
    if excluded is None or any(field(env.pnl, day, 'invest_income') is None for day in env.annual):
        return _operating_only(result, '经营利润历史样本缺投资收益数据')

    factors = evidence['计入比例']
    groups = row['明细']
    names = [name for group in groups.values() for name in group]
    if len(set(names)) != len(names) or any(value < 0 for group in groups.values() for value in group.values()):
        raise ValueError(f'{env.code} 持股明细重复或净额为负')
    if any(len(f) != 3 or not 0 <= f[0] <= f[1] <= f[2] <= 1 for f in factors.values()):
        raise ValueError('长期股权投资计入比例错误')
    non_equity = row.get('非独立权益', 0)
    detail = field(env.debt, detail_day, BOOK)
    grouped = {level: sum(items.values()) for level, items in groups.items()}
    if detail is None or not isclose(sum(grouped.values()) + non_equity, detail, rel_tol=0, abs_tol=.01):
        return _operating_only(result, f'{detail_day} 长投分项与合并净额不符')
    current = field(env.debt, env.period, BOOK)
    if not 0 <= non_equity <= current or detail <= non_equity:
        raise ValueError(f'{env.code} 长投净额或非独立权益错误')
    # 按明细净额同比例缩减，不能识别的净增额不自行分配给原持股。
    scale = min(1., (current - non_equity) / (detail - non_equity))
    bases = {level: amount * scale / 1e8 for level, amount in grouped.items()}
    values = [sum(amount * factors[level][i] for level, amount in bases.items()) for i in range(3)]

    # NOPAT 不含投资收益，ROIC 同步扣除全部长投净账面（含不产生经营收益的股改流通权）。
    book = current / 1e8
    capital = env.cash_or_debt('parent_holder_equity_total') + result['bridge'] - book
    if capital <= 0:
        return _operating_only(result, '扣除长投后的经营资本非正')
    nopat = result['revenue'] * (result['anchor'] or 0) * (1 - result['tax'])
    result['holdings'] = {
        'period': env.period, 'detail_period': detail_day, 'detail_source': row['明细公告'],
        'book': book, 'non_equity': non_equity / 1e8, 'unallocated': max(0, current - detail) / 1e8,
        'scale': scale, 'bases': bases, 'factors': {k: factors[k] for k in bases},
        'excluded_income_ttm': excluded / 1e8, 'minority': row['少数股东权益'] / 1e8,
        'operating_capital': capital, 'secondary_before': result['secondary'], 'reason': row['说明'],
    }
    result.update(investment_value=values, secondary=bounded(nopat / capital, .065, .28), source=row['当期公告'])
    shown = '／'.join(f'{v:.2f}' for v in values)
    result['note'] += (f'。经营利润已剔除投资收益，经营资本扣除长投净额{book:.2f}亿元。'
                       f'按{detail_day}持股明细分档，以{env.period}净额为上限，'
                       f'长期股权投资分别计入{shown}亿元。' + row['说明'])
    return result


def report(ctx, lines, items):
    rows = []
    for stock in items:
        inputs = stock.get('forecast_inputs') or {}
        holding = inputs.get('holdings')
        if not holding:
            if inputs.get('partial') and inputs['method'] == 'enterprise':
                lines.extend([ctx.small(stock) + '　' + inputs['note'], ''])
            continue
        values = inputs['investment_value']
        rows.append([ctx.small(stock), ctx.n(holding['book']), ctx.n(holding['excluded_income_ttm']),
                     '／'.join(ctx.n(v) for v in values), ctx.n(values[1] / stock['shares']),
                     ctx.p(inputs['secondary']), holding['reason'],
                     ctx.web(holding['period'], inputs['source']) + ' · ' +
                     ctx.web(holding['detail_period'], holding['detail_source'])])
    if rows:
        lines.extend(['## 长期股权投资', '',
                      '经营利润已剔除投资收益。按合并长投净额调整经营资本，按盈利、分红及回收风险折价计入权益价值。'
                      '少数股东权益在合并权益桥扣一次，投资收现不再叠加。' +
                      ctx.local('逐项证据与折价假设', '../模型/研究/长期股权投资.md')])
        ctx.table(['公司', '长投净额 亿元', '剔除投资收益 TTM 亿元', '压力／中性／修复 亿元',
                   '中性贡献 元／股', '经营资本回报率', '持股风险', '公告'], rows, lines)
