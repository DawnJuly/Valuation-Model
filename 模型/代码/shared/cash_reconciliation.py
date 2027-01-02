"""从经营现金中分开内部保证金划转，并将账面现金桥推进至除息日。"""
from collections import defaultdict
from datetime import date
from math import isclose, isfinite
from statistics import median


def deposit_index(records, asof):
    """同一时点只能有一个可核实金额，未来披露不参与计算。"""
    result = {}
    for entry in records:
        day, notice = entry['period'], entry['notice']
        if date.fromisoformat(notice) > date.fromisoformat(asof):
            continue
        code, amount = entry['code'], entry['cfo_effect_yuan']
        expected = 'annual' if day.endswith('-12-31') else 'ytd_delta'
        items = result.setdefault(code, {})
        if (date.fromisoformat(day) > date.fromisoformat(notice) or day in items
                or notice > asof or entry['kind'] != expected or not entry['source'] or not entry['pages']
                or type(amount) not in (int, float) or not isfinite(amount)):
            raise ValueError(f'{code} {day} 经营保证金证据不完整或重复')
        items[day] = amount / 1e8
    return result


def deposit_neutral(stock, records):
    """要求完整可比的滚动期及五个年报。缺项保留原值，不将缺失当零。"""
    day = stock['period']
    if day not in records:
        return None
    last = int(day[:4]) - (not day.endswith('-12-31'))
    years = [last-i for i in range(5)]
    if [int(x['year']) for x in stock['annual_finance'][:5]] != years:
        return None
    dates = [f'{y}-12-31' for y in years]
    if not all(d in records for d in dates):
        return None
    flows = stock['equity_cash']
    if len(flows['annual']) != 5 or None in [flows['ttm'], *flows['annual']]:
        return None
    movements = [records[d] for d in dates]
    rolling = movements[0] + (0 if day == dates[0] else records[day])
    annual = [v-m for v, m in zip(flows['annual'], movements, strict=True)]
    return dict(ttm_effect=rolling, annual_effect=movements, ttm=flows['ttm']-rolling,
                annual=annual, median3=median(annual[:3]), median5=median(annual))


def distributed_cash(data, stock):
    """仅取期末后、估值日前已除息的普通股现金。两源匹配，按实施股本计总额。"""
    start, end, code = stock['period'], data.get('asof'), stock['code']
    if not end or end <= start:
        return 0.
    payments = (data.get('dividends_ths') or {}).get(code) or ()
    # 采集校验过报告期与合并实施方案，按除息日汇总以兼容同日多笔派息。
    primary, checks = defaultdict(float), defaultdict(float)
    seen = set()
    for event in payments:
        day, value = event['date'], event['cash_per_ten']
        if not start < day <= end or value == 0:
            continue
        key = (day, event.get('period'))
        if (key in seen or not event.get('notice') or event['notice'] > day
                or type(value) not in (int, float) or value < 0 or not isfinite(value)):
            raise ValueError(f'{code} {day} 期后除息记录异常')
        seen.add(key)
        primary[day] += value
    seen.clear()
    amount = 0.
    for row in data.get('dividends') or ():
        if row[0] != code.split('.')[0] or not start < row[1] <= end or row[3] == 0:
            continue
        day, fiscal, value, shares = row[1:5]
        if ((day, fiscal) in seen or not row[6] or row[6] > day or fiscal > day
                or not all(type(v) in (int, float) and isfinite(v) and v>0 for v in (value, shares))):
            raise ValueError(f'{code} {day} 分红基数或公告异常')
        seen.add((day, fiscal))
        checks[day] += value
        amount += value * shares / 1e9
    if (primary.keys() != checks.keys() or not isfinite(amount)
            or any(not isclose(value, checks[d], rel_tol=0, abs_tol=1e-9)
                   for d, value in primary.items())):
        raise ValueError(f'{code} 期后除息证据不一致')
    return amount
