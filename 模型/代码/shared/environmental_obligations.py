"""Environmental reclamation and abandonment obligations in the enterprise bridge.

The obligation is a debt-like claim that the normalized enterprise FCFF does not
pay out in the explicit period.  Deduct the provision net of the related deferred
tax asset and any dedicated asset already excluded from available cash.  This
keeps restricted cash, dedicated deposits and the provision from being counted
twice.  Only enterprise-FCFF companies use the bridge; every such company must be
covered and a missing row is an error rather than an implicit zero.
"""

from datetime import date
from math import isfinite

from history import evidence


REPORT_MAX_AGE_DAYS = 240


def environmental_obligations(data):
    """Validate and attach the net environmental obligation to each stock."""
    document = evidence('环境义务.json')
    if document.get('asof') != data['asof']:
        raise ValueError('环境义务日期与模型收盘日不一致')
    rows = document.get('companies')
    if not isinstance(rows, list):
        raise ValueError('环境义务缺少明细')
    stocks = {stock['code']: stock for stock in data['stocks']}
    asof = date.fromisoformat(data['asof'])
    index = {}
    for row in rows:
        required = ('code', 'name', 'sector', 'report_date', 'obligation_yi',
                    'related_dta_yi', 'dedicated_assets_yi', 'basis', 'source')
        if any(key not in row for key in required):
            raise ValueError('环境义务明细字段不完整')
        code = row['code']
        if code in index:
            raise ValueError(f'环境义务重复：{code}')
        stock = stocks.get(code)
        if stock is None:
            raise ValueError(f'环境义务对应股票不存在：{code}')
        if row['sector'] != stock['sector'] or row['name'] != stock['name']:
            raise ValueError(f'环境义务行业或名称与股票样本不一致：{code}')
        report_date = date.fromisoformat(row['report_date'])
        if report_date > asof:
            raise ValueError(f'环境义务报告期晚于估值日：{code}')
        if (asof - report_date).days > REPORT_MAX_AGE_DAYS:
            raise ValueError(f'环境义务报告期距估值日超过240天：{code}')
        if not row['basis'] or not row['source']:
            raise ValueError(f'环境义务缺少依据：{code}')
        obligation = row['obligation_yi']
        dta = row['related_dta_yi']
        dedicated = row['dedicated_assets_yi']
        if any(isinstance(value, bool) or not isinstance(value, (int, float))
               or not isfinite(value) or value < 0
               for value in (obligation, dta, dedicated)):
            raise ValueError(f'环境义务金额无效：{code}')
        if dta > obligation + 1e-9:
            raise ValueError(f'环境义务对应递延所得税资产超过负债：{code}')
        net = max(0.0, obligation - dta - dedicated)
        if obligation == 0 and (dta or dedicated):
            raise ValueError(f'无环境义务却存在递延税资产或专项资产：{code}')
        index[code] = (row, net)
    required_codes = {code for code, stock in stocks.items()
                      if (stock.get('forecast_inputs') or {}).get('method') == 'enterprise'}
    if set(index) != required_codes:
        missing = sorted(required_codes - set(index))
        extra = sorted(set(index) - required_codes)
        raise ValueError(f'环境义务未覆盖全部企业现金流公司：缺{missing}，多{extra}')
    fields = ('environmental_obligation_yi', 'environmental_related_dta_yi',
              'environmental_dedicated_assets_yi', 'environmental_remaining_yi',
              'environmental_report_date', 'environmental_basis')
    for stock in data['stocks']:
        item = index.get(stock['code'])
        if item is None:
            for key in fields:
                stock.pop(key, None)
            continue
        row, net = item
        stock['environmental_obligation_yi'] = row['obligation_yi']
        stock['environmental_related_dta_yi'] = row['related_dta_yi']
        stock['environmental_dedicated_assets_yi'] = row['dedicated_assets_yi']
        stock['environmental_remaining_yi'] = net
        stock['environmental_report_date'] = row['report_date']
        stock['environmental_basis'] = row['basis']
    return index