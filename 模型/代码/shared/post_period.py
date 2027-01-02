"""Apply post-period dividends and capital events consistently to every valuation bridge."""

from datetime import date
from math import isclose

from history import evidence


def _stock_index(data):
    return {stock['code']: stock for stock in data['stocks']}


def _dividend_key(code, ex_date):
    return (code, ex_date)


def _validate(data, document):
    if document.get('asof') != data['asof']:
        raise ValueError('期后资本与分派日期与模型收盘日不一致')
    stocks = _stock_index(data)
    by_bare = {code.split('.')[0]: stock for code, stock in stocks.items()}
    if len(by_bare) != len(stocks):
        raise ValueError('股票代码前六位不唯一，无法核对期后分派')
    dividends = document.get('dividends')
    capital = document.get('capital')
    if not isinstance(dividends, list) or not isinstance(capital, list):
        raise ValueError('期后资本与分派缺少明细')
    rows = {}
    for row in dividends:
        required = ('code', 'ex_date', 'notice_date', 'shares', 'per_share', 'amount_yi',
                    'deduct_from_book', 'basis')
        if any(key not in row for key in required):
            raise ValueError('期后分红明细字段不完整')
        key = _dividend_key(row['code'], row['ex_date'])
        if key in rows:
            raise ValueError(f'期后分红重复：{key}')
        notice = date.fromisoformat(row['notice_date'])
        ex_date = date.fromisoformat(row['ex_date'])
        if notice > ex_date:
            raise ValueError(f'期后分红公告日晚于除息日：{key}')
        if row['shares'] <= 0:
            raise ValueError(f'期后分红股份基数无效：{key}')
        if type(row['deduct_from_book']) is not bool:
            raise ValueError(f'期后分红账面处理标志无效：{key}')
        if not row['basis']:
            raise ValueError(f'期后分红缺少依据：{key}')
        rows[key] = row
    expected = {}
    dividend_rows = {}
    for row in data['dividends']:
        code, ex_date, _, cash_per_ten, shares, _, notice = row
        stock = by_bare.get(code)
        if stock is None:
            continue
        if ex_date > data['asof']:
            raise ValueError(f'分红除息日晚于估值日：{code} {ex_date}')
        if ex_date > stock['period']:
            key = _dividend_key(stock['code'], ex_date)
            expected[key] = (cash_per_ten / 10.0, shares, notice)
            dividend_rows[key] = row
    if set(rows) != set(expected):
        missing = sorted(set(expected) - set(rows))
        extra = sorted(set(rows) - set(expected))
        raise ValueError(f'期后分红未完整覆盖模型实施记录：缺{missing}，多{extra}')
    for key, row in rows.items():
        code, ex_date = key
        stock = stocks.get(code)
        if stock is None:
            raise ValueError(f'期后分红对应股票不存在：{code}')
        per_share, share_count, notice = expected[key]
        if row['notice_date'] != notice:
            raise ValueError(f'期后分红公告日与实施记录不一致：{key}')
        if not isclose(row['shares'], share_count, rel_tol=0, abs_tol=1):
            raise ValueError(f'期后分红股份基数与实施记录不一致：{key}')
        if not isclose(row['per_share'], per_share, rel_tol=0, abs_tol=1e-9):
            raise ValueError(f'期后分红每股金额与实施记录不一致：{key}')
        amount = per_share * share_count / 1e8
        if not isclose(row['amount_yi'], amount, rel_tol=0, abs_tol=1e-5):
            raise ValueError(f'期后分红总额与实施记录不一致：{key}')
    events = {}
    for row in capital:
        required = ('code', 'event_date', 'kind', 'net_proceeds_yi', 'shares_after', 'evidence')
        if any(key not in row for key in required):
            raise ValueError('期后资本明细字段不完整')
        code = row['code']
        if code in events:
            raise ValueError(f'期后资本事件未合并：{code}')
        stock = stocks.get(code)
        if stock is None:
            raise ValueError(f'期后资本事件对应股票不存在：{code}')
        if not stock['period'] < row['event_date'] <= data['asof']:
            raise ValueError(f'期后资本事件不在报告期与估值日之间：{code}')
        if not row['evidence']:
            raise ValueError(f'期后资本事件缺少依据：{code}')
        if row['net_proceeds_yi'] <= 0 or row['shares_after'] <= 0:
            raise ValueError(f'期后资本事件金额或股本无效：{code}')
        if abs(stock['shares'] - row['shares_after'] / 1e8) > 0.01:
            raise ValueError(f'当前股本未反映期后资本事件：{code}')
        events[code] = row
    return rows, events


def apply_post_period(data):
    """Set per-share adjustments and book value after the report date."""
    document = evidence('期后资本与分派.json')
    dividends, capital = _validate(data, document)
    by_code = {}
    for (code, _), row in dividends.items():
        by_code.setdefault(code, []).append(row)
    for stock in data['stocks']:
        code = stock['code']
        share = stock.get('shares')
        if share is None or share <= 0:
            raise ValueError(f'{code} 缺少有效股本，不能应用期后分派')
        rows = by_code.get(code, [])
        event = capital.get(code)
        dividend_yi = sum(row['amount_yi'] for row in rows)
        book_yi = sum(row['amount_yi'] for row in rows if row['deduct_from_book'])
        capital_yi = event['net_proceeds_yi'] if event else 0.0
        stock['post_period_dividend_yi'] = dividend_yi
        stock['post_period_book_dividend_yi'] = book_yi
        stock['post_period_capital_yi'] = capital_yi
        stock['post_period_dividend_ps'] = dividend_yi / share
        stock['post_period_book_dividend_ps'] = book_yi / share
        stock['post_period_capital_ps'] = capital_yi / share
        if stock.get('bps') is None:
            stock.pop('book_value_ps', None)
        else:
            stock['book_value_ps'] = (stock['bps'] - stock['post_period_book_dividend_ps']
                                     + stock['post_period_capital_ps'])
        if 'cash_distributed' in stock and not isclose(
                stock['cash_distributed'], dividend_yi, rel_tol=0, abs_tol=1e-5):
            raise ValueError(f'{code} 现金流桥期后派现与资本分派底稿不一致')
    return data
