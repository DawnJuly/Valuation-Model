"""红利质量：五年支付率、连续分红与五年累计现金回报。

输入为 `行情股本与分红.json` 的 `dividend_history.companies[code]`，由
`采集/代码/collect_dividend_history.py` 采集。因子做四件事：
1. 要求最近五年年度支付率、五年平均支付率与五年累计支付率整体在 0–1 之间，
   仅容忍一次单年小幅超限（超过 100% 但低于 103%）；
2. 五年支付率相邻变动衡量稳定性，股价仅进入分红收益；
3. 2015 年以来连续现金分红年数进入因子，连续不足 3 年不达标；
4. 任一指标缺失或口径不完整，则该股红利质量待核，不进入研究池。

年度支付率允许一次小幅超限：五年内仅一年超过 100% 且低于 103%，不计为不达标；
五年内出现两次及以上超过 100%、任一年达到 103% 或以上、任一年为负，均为年度
支付率不达标。五年平均或累计支付率不在 0–1、连续分红不足 3 年同样不达标。
超限与连续性只触发一次风险扣分，不在因子内重复扣除。

支付率上限只能约束“分红不超过同期归母盈利”，不能单独证明没有举债分红；
自由现金流覆盖和债务变化不进入本因子，读者应结合现金流与治理风险另行判断。
"""

from __future__ import annotations

from math import isfinite, fsum


MIN_STREAK = 3
MINOR_OVER_LIMIT = 1.03
MAX_MINOR_OVER_YEARS = 1


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value) else None


YIELD_FLOOR = .03
YIELD_CAP = .08


def yield_score(value):
    if _number(value) is None:
        return None
    if value >= YIELD_CAP:
        return 100.0
    return max(0.0, (value - YIELD_FLOOR) * 100 / (YIELD_CAP - YIELD_FLOOR))


def annual_metrics(record, market, asof):
    """金额和总市值均为亿元。最近已结转报告年度作准入，三年平均只供对照。"""
    result = dict(div_yield=None, div_yield_3y=None, div_cash=None, div_count=None,
                  div_year=None, div_profit=None, div_cash_3y=None)
    if not isinstance(record, dict) or not (_number(market) and market > 0):
        return result
    years = record.get('window') or []
    if not years or type(years[-1]) is not int:
        return result
    end = years[-1]
    if asof and (not int(asof[:4]) - 2 <= end < int(asof[:4])
                 or (end == int(asof[:4])-2 and asof[5:] >= '07-01')):
        return result
    cash = record.get('cash_dividend') or {}
    amounts = [_number(cash.get(str(y))) for y in range(end - 2, end + 1)]
    last = amounts[-1]
    if last is None or last < 0:
        return result
    result.update(div_year=end, div_cash=last, div_yield=last / market,
                  div_count=record.get('cash_count', {}).get(str(end)),
                  div_profit=_number(record.get('parent_profit', {}).get(str(end))))
    if years[-3:] == list(range(end - 2, end + 1)) and all(x is not None and x >= 0 for x in amounts):
        result['div_cash_3y'] = fsum(amounts) / 3
        result['div_yield_3y'] = result['div_cash_3y'] / market
    return result


def assess(record, market, asof=None):
    """Return factor13, quality status and latest-five-year dividend diagnostics."""
    result = {
        'dividend_5y': None,
        'payout_avg': None,
        'payout_cum': None,
        'dividend_streak': None,
        'dividend_cash_yield_5y': None,
        'dividend_quality_ok': False,
        'dividend_quality_label': '待核',
        'dividend_quality_note': '未取得近五年分红与归母净利润数据',
        'factor13': None,
    }
    if not isinstance(record, dict):
        return result
    if record.get('window') == []:
        result['dividend_quality_note'] = '；'.join(record.get('invalid_reasons') or ['无可用分红窗口'])
        return result
    payout_avg = _number(record.get('payout_avg'))
    payout_cum = _number(record.get('payout_cum'))
    dividend_5y = _number(record.get('dividend_5y'))
    streak = _number(record.get('streak'))
    streak = int(streak) if streak is not None and streak >= 0 else None
    cap = _number(market)
    cash_yield = dividend_5y / cap if dividend_5y is not None and cap is not None and cap > 0 else None
    result.update(dividend_5y=dividend_5y, payout_avg=payout_avg, payout_cum=payout_cum,
                  dividend_streak=streak, dividend_cash_yield_5y=cash_yield)
    invalid = [str(item) for item in record.get('invalid_reasons') or []]
    missing = []
    if payout_avg is None:
        missing.append('五年平均支付率缺失')
    if payout_cum is None:
        missing.append('五年累计支付率缺失')
    if streak is None:
        missing.append('连续分红年数缺失')
    if dividend_5y is None or dividend_5y < 0:
        missing.append('五年累计分红金额缺失或为负')
    if cap is None or cap <= 0:
        missing.append('总市值缺失或非正')
    annual_payout = {}
    payout_detail = record.get('payout')
    if not isinstance(payout_detail, dict):
        missing.append('年度支付率明细缺失')
    else:
        end = max([int(y) for y in payout_detail if str(y).isdigit()], default=0) + 1
        years = record.get('window', list(range(end-5, end)))
        if years != list(range(end-5, end)) or (asof and not int(asof[:4])-1 <= end <= int(asof[:4])):
            missing.append('支付率窗口不连续、过期或超前')
        result['dividend_window'] = years
        for year in range(end - 5, end):
            value = _number(payout_detail.get(str(year)))
            if value is None:
                missing.append(f'{year}年支付率缺失')
            else:
                annual_payout[str(year)] = value
    if missing or invalid:
        result['dividend_quality_note'] = '待核：' + '；'.join(missing + invalid)
        return result
    over = [(year, value) for year, value in annual_payout.items() if value > 1]
    negative = [(year, value) for year, value in annual_payout.items() if value < 0]
    severe_over = [(year, value) for year, value in over if value >= MINOR_OVER_LIMIT]
    minor_over = [(year, value) for year, value in over if value < MINOR_OVER_LIMIT]
    # 单年小幅超限（<103%）且五年仅一次可容忍；负支付率、达到 103% 或多次超过 100% 仍不达标。
    annual_ok = not negative and not severe_over and len(over) <= MAX_MINOR_OVER_YEARS
    payout_ok = annual_ok and 0 <= payout_avg <= 1 and 0 <= payout_cum <= 1
    streak_ok = streak >= MIN_STREAK
    ok = payout_ok and streak_ok
    # 比较相邻财年的支付率变化，绝对变化达到一百个百分点的年度对子得零分。
    ratios = list(annual_payout.values())
    score = 25 * fsum(max(0,1-abs(a-b)) for a,b in zip(ratios,ratios[1:]))

    def _fmt(items):
        return '、'.join(f'{year}年 {100 * value:.1f}%' for year, value in items)

    reasons = []
    if len(over) >= 2:
        reasons.append(f'五年内{len(over)}个年度支付率超过100%：' + _fmt(over))
    elif severe_over:
        reasons.append('年度支付率超过100%且达到103%：' + _fmt(severe_over))
    if negative:
        reasons.append('年度支付率为负：' + _fmt(negative))
    if not 0 <= payout_avg <= 1:
        reasons.append('五年平均支付率 %.1f%% 不在0–1' % (100 * payout_avg))
    if not 0 <= payout_cum <= 1:
        reasons.append('五年累计支付率 %.1f%% 不在0–1' % (100 * payout_cum))
    if not streak_ok:
        reasons.append('连续现金分红不足 %d 年（当前 %d 年）' % (MIN_STREAK, streak))
    detail = ('五年平均支付率 %.1f%%、累计支付率 %.1f%%；连续现金分红 %d 年；'
              '五年累计现金分红 %.2f 亿元，占当前总市值 %.1f%%'
              % (100 * payout_avg, 100 * payout_cum, streak, dividend_5y, 100 * (cash_yield or 0)))
    exempt_text = ('单年小幅超过100%（<103%）且仅1次，免于扣分：' + _fmt(minor_over)
                   if minor_over and not negative and not severe_over and len(over) == 1 else '')
    note = detail if ok else '未达标：' + '；'.join(reasons)
    if exempt_text:
        note += '；' + exempt_text
    result.update(
        dividend_quality_ok=bool(ok),
        dividend_quality_label='达标' if ok else '未达标',
        dividend_quality_note=note,
        factor13=score,
    )
    return result


def attach(stock, record, asof=None):
    """Attach dividend-quality fields to a stock before ranking."""
    result = assess(record, stock.get('market'), asof)
    stock.update(annual_metrics(record, stock.get('market'), asof))
    shares = _number(stock.get('shares'))
    stock['dps'] = stock['div_cash'] / shares if shares and shares > 0 and stock['div_cash'] is not None else None
    stock['factor4'] = yield_score(stock['div_yield'])
    if not result.get('dividend_window'):
        stock.pop('dividend_window', None)
    if not record or not record.get('window'):
        stock.pop('dividend_fiscal_year', None)
        stock.pop('annual_payout', None)
    stock.update(result)
    stock['div_proposals'] = (record or {}).get('proposals')
    if record and record.get('window'):
        year = record['window'][-1]
        stock.update(dividend_fiscal_year=year, annual_payout=record['payout'].get(str(year)))
    return stock
