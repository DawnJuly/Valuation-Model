"""Uniform cost of capital from market evidence.

The model discount rate is the opportunity cost of the capital actually
employed, not a sector-wide PE band:

* equity cost follows CAPM with an adjusted market beta estimated from total
  returns (unadjusted close times the ex-rights reference factor) of the
  project's own daily price cache (equal-weight basket of all model stocks as
  the market proxy, 57-month window);
* debt cost uses a single long-run pre-tax cost of debt and the statutory tax
  rate;
* enterprise FCFF and expressway models use WACC with observed debt weights.
  Equity cash flow and residual income models use the CAPM cost of equity.
* the cost of equity is the plain CAPM rate for non-bank companies.  Banks add
  one sector-wide specific risk premium of 4.0 percentage points, because
  their low measured beta does not capture leverage, asset-quality and tail
  risks.  The premium is the published sector assumption in Huachuang
  Securities' 2027 bank strategy (Rf 1.54% + 0.77 x 4.93% + SRP 4% = 9.34%);
  it is a judgement parameter, not a consensus, and the audit reports results
  without it.  There is no sector-specific cost-of-equity floor calibrated to
  market prices.  The beta floor of 0.35 is only a data guard for extreme
  adjusted betas and does not bind on the current sample.

The sector band width is retained only as the scenario width around the CAPM
centre, so stress/recovery keep the meaning "same business, higher/lower
discount rate", without importing a PE-style absolute rate.
"""
from __future__ import annotations

import gzip
import json
import math
from datetime import date
from functools import lru_cache
from pathlib import Path
from statistics import median

RISK_FREE = 0.018
RISK_FREE_SPOT = 0.0156
RISK_FREE_BASIS = '1.8%为保守规范值，较2026-12-31十年期国债1.56%高约24bp'
EQUITY_PREMIUM = 0.060
COST_OF_DEBT = 0.030
TAX_RATE = 0.25
BETA_WINDOW_MONTHS = 57
BETA_RAW_WEIGHT = 0.67
BETA_FLOOR = 0.35
BETA_CAP = 1.80
# A raw beta outside this range is treated as a measurement outlier and
# replaced by the sector median raw beta (or the basket median when the sector
# has no other estimate).  The rule is symmetric and company-blind; on the
# 2026-12-31 sample it only replaces an estimate with a t-statistic below 1.
BETA_OUTLIER_LOW = 0.30
BETA_OUTLIER_HIGH = 2.50
# Securities carry leverage and cyclical tail risk that measured low betas do
# not fully capture.  The floor is set at the lower end of the sector's own
# CAPM costs (about 8.0%), is applied to every securities company, and is a
# judgement parameter rather than a market-implied calibration.  Banks use a
# separate risk premium instead of a floor; all other sectors have no floor.
SECTOR_COST_OF_EQUITY_FLOOR = {'证券': 0.080}
BETA_FLOOR_BASIS = 'β下限0.35仅为极端值数据护栏，当前样本未触发，不是统计置信界'
SECTOR_FLOOR_BASIS = ('证券业适用8.0%股权成本下限：券商杠杆、周期与尾部风险未被低β充分反映，'
                      '下限取同业有效CAPM股权成本的较低水平，属判断参数而非市场隐含校准；'
                      '其余行业不设股权成本下限；全样本审计同时报告取消该下限的反事实')
BETA_OUTLIER_BASIS = '原始β低于0.30或高于2.50视为估计异常，改用有效同行原始β中位数，无有效同行时取有效全池中位数；规则按数值统一触发，不按公司或行业设特例'
BETA_RETURN_BASIS = '月收益按总回报计算：未复权收盘×除权参考因子；个股与等权市场使用同一口径'
# Banks' low measured beta does not capture leverage, asset-quality and tail
# risks.  The 4.0pp premium is the sector assumption used by Huachuang
# Securities' 2027 banking strategy (Rf 1.54% + 0.77 x 4.93% + SRP 4% =
# 9.34%).  It is applied to every bank and to no other sector, and the audit
# reports both the with-premium and without-premium results.  It is a
# judgement parameter, not a market-implied calibration.
SECTOR_RISK_PREMIUM = {'银行': 0.04}
SECTOR_RISK_PREMIUM_BASIS = ('银行适用4.0个百分点行业特定风险溢价：低β未覆盖杠杆、资产质量与尾部风险；'
                             '取自华创证券2027年银行业策略的SRP假设，属判断参数；其余行业为0')
EX_RIGHTS_NAME = '除权参考.json.gz'
MIN_BETA_OBSERVATIONS = 36
MARKET_MIN_MEMBERS = 10
DEFAULT_KLINE = Path(__file__).resolve().parents[3] / '采集/数据/采集缓存/kline'

DEBT_KEYS = ('short_term_loans', 'year_non_current_debt', 'long_term_loan', 'bonds_payable', 'lease_debt')
FINANCIAL_SECTORS = ('银行', '证券', '保险')


def _number(value):
    if value is None or value == '' or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def monthly_closes(path):
    """Return {YYYY-MM: month-end close} from the unadjusted local K-line cache."""
    if not path.is_file():
        return {}
    try:
        with gzip.open(path, 'rt', encoding='utf-8') as handle:
            payload = json.load(handle)
    except (OSError, ValueError):
        return {}
    closes = {}
    for row in payload.get('bars') or []:
        if not row or len(row) < 5:
            continue
        day = str(row[0])[:10]
        price = _number(row[4])
        if len(day) >= 7 and price is not None and price > 0:
            closes[day[:7]] = price
    return closes


def load_factors(kline_dir, asof, prices=None):
    """Return {code: [(date, cumulative factor), ...]} from the ex-rights cache.

    Total-return beta needs the factor series.  A missing, unreadable or empty
    cache fails closed instead of silently reverting to price-only returns; a
    stock without its own factor row is rejected by estimate_betas.
    """
    path = Path(kline_dir) / EX_RIGHTS_NAME
    if not path.is_file():
        raise ValueError(f'缺少除权参考因子缓存: {path}')
    try:
        with gzip.open(path, 'rt', encoding='utf-8') as handle:
            payload = json.load(handle)
    except (OSError, ValueError) as exc:
        raise ValueError(f'除权参考因子缓存不可读: {path}') from exc
    rows = payload.get('rows') if isinstance(payload, dict) else None
    if not isinstance(rows, dict) or not rows:
        raise ValueError(f'除权参考因子缓存为空或格式错误: {path}')
    if payload.get("asof") != asof:
        raise ValueError(f"除权参考与估值日不一致 {asof}")
    result = {}
    for code, row in rows.items():
        if not isinstance(row, dict) or not row.get("factors"):
            raise ValueError(f"{code} 缺少除权参考")
        if prices and prices.get(code) is not None and row.get("price") != prices[code]:
            raise ValueError(f"{code} 除权参考与收盘价不符")
        factors = []
        for day, value in row["factors"]:
            factor = _number(value)
            if (date.fromisoformat(day).isoformat() != day or day > asof or
                    (factors and day <= factors[-1][0]) or factor is None or factor <= 0):
                raise ValueError(f"{code} 除权因子日期或数值异常")
            factors.append((day, factor))
        stamps = {d for d, _ in factors}
        if any(factors[0][0] < day <= asof and day not in stamps for day in row.get('events', ())):
            raise ValueError(f"{code} 已知除权日缺少因子")
        result[code] = factors
    return result


@lru_cache(maxsize=64)
def _monthly(raw, code, asof, price):
    """缓存按压缩内容寻址，等长同时间戳替换也需重算。仅保留各月末点。"""
    payload = json.loads(gzip.decompress(raw))
    if payload.get("code", code) != code:
        raise ValueError(f"{code} 日线串号")
    last = ""
    closes = {}
    for row in payload["bars"]:
        day = row[0]
        if asof and day > asof:
            continue
        close = _number(row[4])
        if (day <= last or date.fromisoformat(day).isoformat() != day or
                close is None or close <= 0):
            raise ValueError(f"{code} 日线日期或收盘价异常")
        last = day
        closes[day[:7]] = (day, close)
    if not last or (asof and last != asof) or (price is not None and close != price):
        raise ValueError(f"{code} 日线末点与估值收盘不符")
    return tuple(closes.values())


def monthly_total_return_closes(path, factors=None, *, asof=None, price=None):
    """仅对月末收盘应用截至当日生效的累计因子。"""
    days = _monthly(path.read_bytes(), path.name.split(".json")[0], asof, price)
    ordered = factors or ()
    if ordered and ordered[0][0] > days[0][0]:
        raise ValueError(f"{path.name} 月价缺少起始除权因子")
    pointer = 0
    factor = 1.0
    closes = {}
    for day, close in days:
        while pointer < len(ordered) and ordered[pointer][0] <= day:
            factor = ordered[pointer][1]
            pointer += 1
        closes[day[:7]] = close * factor
    return closes


def monthly_returns(closes, months):
    """Simple close-to-close returns for consecutive months in *months*."""
    result = {}
    for previous, current in zip(months, months[1:]):
        y, m = map(int, previous.split('-'))
        if current != f'{y + (m == 12):04d}-{m % 12 + 1:02d}':
            continue
        if previous in closes and current in closes and closes[previous] > 0:
            result[current] = closes[current] / closes[previous] - 1
    return result


def _covariance(xs, ys):
    if len(xs) < 2:
        return None
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (len(xs) - 1)


def estimate_betas(stocks, kline_dir, asof):
    """Estimate raw betas using total returns of the equal-weight model basket."""
    kline_dir = Path(kline_dir)
    factors = load_factors(kline_dir, asof, {s['code']: s.get('price') for s in stocks})
    missing = [stock['code'] for stock in stocks if not factors.get(stock['code'])]
    if missing:
        raise ValueError('除权参考因子未覆盖股票: ' + '、'.join(missing))
    per_stock_closes = {
        stock['code']: monthly_total_return_closes(kline_dir / f"{stock['code']}.json.gz", factors.get(stock['code']),
                                                         asof=asof, price=stock.get('price'))
        for stock in stocks
    }
    months = sorted({month for closes in per_stock_closes.values() for month in closes})
    months = [month for month in months if month <= asof[:7]]
    if len(months) < BETA_WINDOW_MONTHS + 1:
        window = months
    else:
        window = months[-(BETA_WINDOW_MONTHS + 1):]
    per_stock = {}
    for stock in stocks:
        per_stock[stock['code']] = monthly_returns(per_stock_closes[stock['code']], window)
    market = {}
    for month in window[1:]:
        values = [returns[month] for returns in per_stock.values() if month in returns]
        if len(values) >= MARKET_MIN_MEMBERS:
            market[month] = sum(values) / len(values)
    raw = {}
    observations = {}
    for stock in stocks:
        returns = per_stock[stock['code']]
        pairs = [(returns[month], market[month]) for month in market if month in returns]
        if len(pairs) < MIN_BETA_OBSERVATIONS:
            continue
        xs = [pair[0] for pair in pairs]
        ys = [pair[1] for pair in pairs]
        variance = _covariance(ys, ys)
        covariance = _covariance(xs, ys)
        if variance and variance > 0 and covariance is not None:
            raw[stock['code']] = covariance / variance
            observations[stock['code']] = len(pairs)
    # Sparse histories fall back to the sector median raw beta, then the whole
    # basket median, so a newly listed company cannot silently receive beta 1.0.
    sector_betas = {}
    for stock in stocks:
        if BETA_OUTLIER_LOW <= raw.get(stock['code'], -1) <= BETA_OUTLIER_HIGH:
            sector_betas.setdefault(stock['sector'], []).append(raw[stock['code']])
    peers = [x for values in sector_betas.values() for x in values]
    if not peers:
        raise ValueError('没有足够有效的月收益估计市场 β')
    overall = median(peers)
    sector_median = {sector: median(values) for sector, values in sector_betas.items() if values}
    return raw, observations, sector_median, overall, window, market


def attach(data, cache=None, kline_dir=None):
    """Attach per-stock cost of capital and model-level CAPM assumptions."""
    from history import table_cache

    kline_dir = Path(kline_dir) if kline_dir else DEFAULT_KLINE
    cache = Path(cache) if cache else None
    stocks = data['stocks']
    asof = data.get('asof') or max(stock['date'] for stock in stocks)
    raw, observations, sector_median, overall, window, market = estimate_betas(stocks, kline_dir, asof)
    params = {
        'risk_free': RISK_FREE,
        'risk_free_spot': RISK_FREE_SPOT,
        'risk_free_basis': RISK_FREE_BASIS,
        'equity_premium': EQUITY_PREMIUM,
        'cost_of_debt': COST_OF_DEBT,
        'tax_rate': TAX_RATE,
        'beta_window_months': BETA_WINDOW_MONTHS,
        'beta_raw_weight': BETA_RAW_WEIGHT,
        'beta_floor': BETA_FLOOR,
        'beta_cap': BETA_CAP,
        'beta_floor_basis': BETA_FLOOR_BASIS,
        'sector_cost_of_equity_floor': dict(SECTOR_COST_OF_EQUITY_FLOOR),
        'sector_floor_basis': SECTOR_FLOOR_BASIS,
        'sector_risk_premium': dict(SECTOR_RISK_PREMIUM),
        'sector_risk_premium_basis': SECTOR_RISK_PREMIUM_BASIS,
        'beta_outlier_low': BETA_OUTLIER_LOW,
        'beta_outlier_high': BETA_OUTLIER_HIGH,
        'beta_outlier_basis': BETA_OUTLIER_BASIS,
        'min_observations': MIN_BETA_OBSERVATIONS,
        'market_proxy': '模型样本等权月度收益组合',
        'beta_return_basis': BETA_RETURN_BASIS,
        'window_start': window[0] if window else None,
        'window_end': window[-1] if window else None,
        'market_months': len(market),
        'company_count': len(stocks),
    }
    data['cost_of_capital_params'] = params
    for stock in stocks:
        code = stock['code']
        if code in raw:
            raw_beta = raw[code]
            source = 'company_regression'
        elif stock['sector'] in sector_median:
            raw_beta = sector_median[stock['sector']]
            source = 'sector_median'
        else:
            raw_beta = overall
            source = 'basket_median'
        raw_estimate = raw_beta
        outlier_replaced = False
        if raw_beta < BETA_OUTLIER_LOW or raw_beta > BETA_OUTLIER_HIGH:
            raw_beta = sector_median.get(stock['sector'], overall)
            source = 'sector_median_outlier' if stock['sector'] in sector_median else 'basket_median_outlier'
            outlier_replaced = True
        raw_adjusted = BETA_RAW_WEIGHT * raw_beta + (1 - BETA_RAW_WEIGHT)
        adjusted = max(BETA_FLOOR, min(BETA_CAP, raw_adjusted))
        capm_ke = RISK_FREE + adjusted * EQUITY_PREMIUM
        srp = SECTOR_RISK_PREMIUM.get(stock['sector'], 0.0)
        ke = capm_ke + srp
        ke_floor = SECTOR_COST_OF_EQUITY_FLOOR.get(stock['sector'])
        if ke_floor is not None:
            ke = max(ke, ke_floor)
        beta_floor_binding = raw_adjusted < BETA_FLOOR
        beta_cap_binding = raw_adjusted > BETA_CAP
        sector_floor_binding = ke_floor is not None and ke_floor > capm_ke
        debt = 0.0
        if stock['sector'] not in FINANCIAL_SECTORS:
            tables = table_cache(cache, code, 'debt') if cache else {}
            for key in DEBT_KEYS:
                value = _number((tables.get(stock['period']) or {}).get('THS_' + key))
                if value:
                    debt += value / 1e8
        equity = _number(stock.get('market')) or 0.0
        total = equity + debt
        equity_weight = equity / total if total > 0 else 1.0
        wacc = equity_weight * ke + (1 - equity_weight) * COST_OF_DEBT * (1 - TAX_RATE) if total > 0 else ke
        stock['cost_of_capital'] = {
            'beta_raw': raw_beta,
            'beta_raw_estimate': raw_estimate,
            'beta_outlier_replaced': outlier_replaced,
            'beta_adjusted': adjusted,
            'beta_raw_adjusted': raw_adjusted,
            'beta_floor_binding': beta_floor_binding,
            'beta_cap_binding': beta_cap_binding,
            'beta_source': source,
            'beta_observations': observations.get(code, 0),
            'sector_cost_of_equity_floor': ke_floor,
            'sector_floor_binding': sector_floor_binding,
            'sector_risk_premium': srp,
            'sector_risk_premium_basis': SECTOR_RISK_PREMIUM_BASIS if srp else None,
            'capm_cost_of_equity': capm_ke,
            'risk_free': RISK_FREE,
            'equity_premium': EQUITY_PREMIUM,
            'cost_of_equity': ke,
            'cost_of_debt': COST_OF_DEBT,
            'tax_rate': TAX_RATE,
            'debt': debt,
            'equity_weight': equity_weight,
            'wacc': wacc,
        }
    return params


def scenario_parameters(stock, parameters):
    """Place every company on the same CAPM-centred scenario band.

    The central rate is the stock's CAPM WACC (enterprise FCFF and expressway
    models) or CAPM Ke (all equity cash-flow / residual-income models).  The
    stress and recovery cases use a uniform +-150bp rate spread and a uniform
    up to +-100bp perpetual-growth spread around the sector's historical long-run
    growth centre.  Sector-specific rate bands are no longer used: they made
    the scenario width depend on the industry label rather than on the
    company's risk.
    """
    coc = stock.get('cost_of_capital')
    if not coc:
        return list(parameters)
    method = (stock.get('forecast_inputs') or {}).get('method')
    uses_wacc = method == 'enterprise' or stock.get('sector') == '高速公路'
    center = coc.get('wacc') if uses_wacc else coc.get('cost_of_equity')
    if center is None or not math.isfinite(center):
        return list(parameters)
    out = list(parameters)
    out[1] = center - 0.015
    out[2] = center + 0.015
    growth_center = (float(parameters[3]) + float(parameters[4])) / 2
    # 非负边界同时收窄两端，零增长实验的中点必须仍为零。
    if not 0 <= parameters[3] <= parameters[4] or not math.isfinite(growth_center):
        raise ValueError("永续增长区间无效")
    width = min(growth_center, 0.01)
    out[3] = growth_center - width
    out[4] = growth_center + width
    return out
