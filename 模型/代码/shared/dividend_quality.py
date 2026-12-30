"""红利质量：五年支付率、连续分红与五年累计现金回报。

输入为 `行情股本与分红.json` 的 `dividend_history.companies[code]`，由
`采集/代码/collect_dividend_history.py` 采集。因子做四件事：
1. 要求最近五年年度支付率、五年平均支付率与五年累计支付率整体在 0–1 之间，
   仅容忍一次单年小幅超限（超过 100% 但低于 103%）；
2. 最近五年累计现金分红金额进入因子，并按当前总市值折算为五年累计股息率；
3. 2015 年以来连续现金分红年数进入因子，连续不足 3 年不达标；
4. 任一指标缺失或口径不完整，则该股红利质量待核，不进入研究池。

年度支付率允许一次小幅超限：五年内仅一年超过 100% 且低于 103%，不计为不达标；
五年内出现两次及以上超过 100%、任一年达到 103% 或以上、任一年为负，均为年度
支付率不达标。五年平均或累计支付率不在 0–1、连续分红不足 3 年同样不达标。
未达标因子保留连续性、累计现金回报得分，但不再直接挡在池外，而是在总分中按
最严一档风险扣分（`risk_settings.dividend_penalty`）。只有待核公司不进入研究池。

支付率上限只能约束“分红不超过同期归母盈利”，不能单独证明没有举债分红；
自由现金流覆盖和债务变化不进入本因子，读者应结合现金流与治理风险另行判断。
"""

from __future__ import annotations

from math import isfinite


MIN_STREAK = 3
STREAK_SCORE_CAP = 10
CASH_YIELD_SCORE_CAP = 0.15
PAYOUT_WEIGHT = 50.0
STREAK_WEIGHT = 25.0
CASH_YIELD_WEIGHT = 25.0
MINOR_OVER_LIMIT = 1.03
MAX_MINOR_OVER_YEARS = 1


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value) else None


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
    score = (PAYOUT_WEIGHT if payout_ok else 0.0) \
        + STREAK_WEIGHT * min(streak, STREAK_SCORE_CAP) / STREAK_SCORE_CAP \
        + CASH_YIELD_WEIGHT * (min(max(cash_yield or 0.0, 0.0), CASH_YIELD_SCORE_CAP)
                               / CASH_YIELD_SCORE_CAP)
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
    if not result.get('dividend_window'):
        stock.pop('dividend_window', None)
    if not record or not record.get('window'):
        stock.pop('dividend_fiscal_year', None)
        stock.pop('annual_payout', None)
    stock.update(result)
    if record and record.get('window'):
        year = record['window'][-1]
        stock.update(dividend_fiscal_year=year, annual_payout=record['payout'].get(str(year)))
    return stock
