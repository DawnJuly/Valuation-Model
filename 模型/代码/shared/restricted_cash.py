"""Restricted cash deducted from the excess-cash bridge across valuation paths.

The dataset records restricted cash disclosed in the latest half-year report and
the September cash-minus-cash-equivalent difference.  The valuation deduction is
the smaller of the two: a half-year restriction that has been released by the
third quarter cannot still be deducted, while a large September difference that
comes from term deposits is not restricted cash.  Every non-financial company
must be covered; a missing row is an error rather than an implicit zero.
"""

from math import isclose
from datetime import date

from history import evidence


FINANCIAL_SECTORS = ('银行', '保险', '证券')


def restricted_cash(data):
    """Validate the restricted-cash table and apply the deduction to each stock."""
    document = evidence('受限资金.json')
    if document.get('asof') != data['asof']:
        raise ValueError('受限资金日期与模型收盘日不一致')
    stocks = {stock['code']: stock for stock in data['stocks']}
    rows = document.get('rows')
    if not isinstance(rows, list):
        raise ValueError('受限资金缺少明细')
    index = {}
    for row in rows:
        required = ('code', 'name', 'report_date', 'cash_diff_date', 'restricted_cash_yi',
                    'q3_cash_minus_ce_yi', 'deduct_yi', 'basis')
        if any(key not in row for key in required):
            raise ValueError('受限资金明细字段不完整')
        code = row['code']
        if code in index:
            raise ValueError(f'受限资金重复：{code}')
        if code not in stocks:
            raise ValueError(f'受限资金对应股票不存在：{code}')
        asof = date.fromisoformat(data['asof'])
        report_date = date.fromisoformat(row['report_date'])
        cash_diff_date = date.fromisoformat(row['cash_diff_date'])
        if report_date > cash_diff_date:
            raise ValueError(f'受限资金报告期晚于现金差额日：{code}')
        if cash_diff_date > asof:
            raise ValueError(f'受限资金现金差额日晚于估值日：{code}')
        if (asof - report_date).days > 240:
            raise ValueError(f'受限资金报告期距估值日超过240天：{code}')
        if (asof - cash_diff_date).days > 120:
            raise ValueError(f'受限资金现金差额日距估值日超过120天：{code}')
        if not row['basis']:
            raise ValueError(f'受限资金缺少依据：{code}')
        restricted = row['restricted_cash_yi']
        difference = row['q3_cash_minus_ce_yi']
        deduct = row['deduct_yi']
        if restricted < 0 or difference < 0 or deduct < 0:
            raise ValueError(f'受限资金金额无效：{code}')
        expected = min(restricted, difference)
        if not isclose(deduct, expected, rel_tol=0, abs_tol=1e-6):
            raise ValueError(f'受限资金扣减不等于受限额与三季度差额孰低：{code}')
        index[code] = row
    required_codes = {code for code, stock in stocks.items()
                      if stock['sector'] not in FINANCIAL_SECTORS}
    if set(index) != required_codes:
        missing = sorted(required_codes - set(index))
        extra = sorted(set(index) - required_codes)
        raise ValueError(f'受限资金未覆盖全部非金融公司：缺{missing}，多{extra}')
    for stock in data['stocks']:
        row = index.get(stock['code'])
        if row is None:
            continue
        stock['restricted_cash_yi'] = row['restricted_cash_yi']
        stock['restricted_cash_deduct_yi'] = row['deduct_yi']
        stock['restricted_cash_basis'] = row['basis']
    return index
