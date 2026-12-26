"""Shared forecast mechanics for owner-cycle, FCFF, revenue and bridge models."""
from datetime import date
from statistics import median

from common import bounded, value_or_zero


class ForecastEnv:
    """Audited THS cache access for one company at its snapshot period."""

    def __init__(self, data, stock, cache, revision, liquidity):
        from history import field, table_cache, ttm

        self.data = data
        self.stock = stock
        self.revision = revision
        self.liquidity = liquidity
        self.code = stock['code']
        self.sector = stock['sector']
        self.track = stock.get('valuation_track', stock['track'])
        self.period = stock['period']
        self.asof = date.fromisoformat(self.period)
        self.pnl = table_cache(cache, self.code, 'benefit')
        self.cash = table_cache(cache, self.code, 'cash')
        self.debt = table_cache(cache, self.code, 'debt')
        self._field = field
        self._ttm = ttm
        self.annual = sorted((key for key in self.pnl if key.endswith('-12-31') and key <= self.period), reverse=True)[:10]
        self.latest = self.basics(self.period)
        if self.latest is None:
            self.revenue = self.ebit_margin = self.adj_margin = self.cash_margin = None
        else:
            self.revenue, self.ebit_margin, self.adj_margin, self.cash_margin = self.latest

    def at(self, table, day, key):
        return self._ttm(table, day, key) if day == self.period else self._field(table, day, key)

    def ttm(self, table, day, key):
        return self._ttm(table, day, key)

    def basics(self, day):
        revenue = self.at(self.pnl, day, 'operating_income_total') or self.at(self.pnl, day, 'operating_income')
        if not revenue or revenue <= 0:
            return None
        op = self.at(self.pnl, day, 'operating_profit')
        ebit = None if op is None else op + sum(value_or_zero(self.at(self.pnl, day, key)) * sign for key, sign in (
            ('financial_interest_expenses', 1), ('financial_interest_income', -1),
            ('invest_income', -1), ('fair_changes_income', -1)))
        adj = self.at(self.pnl, day, 'index_deduct_holder_net_profit')
        ocf, capex = (self.at(self.cash, day, key) for key in ('act_cash_flow_net', 'pay_fixed_assets_etc_cash'))
        return (revenue / 1e8, None if ebit is None else ebit / revenue,
                None if adj is None else adj / revenue,
                None if None in (ocf, capex) else (ocf - capex) / revenue)

    def center(self, index, count):
        rows = [self.basics(day) for day in self.annual[:count]]
        observed = [row[index] for row in rows if row and row[index] is not None]
        return median(observed) if len(observed) >= min(3, count) else None

    def cash_or_debt(self, key):
        return value_or_zero(self._field(self.debt, self.period, key)) / 1e8


def _normalized_margin(five, long, current, latest_annual):
    """Continuous normalized EBIT margin for the enterprise FCFF model.

    The weights move continuously with the observed margin:
      * below 0.6x the five-year median, the current-margin weight fades to
        zero (0.80/0.20 five-year/long-run at 0.4x or lower);
      * within [0.6x, 1.6x], weights are 0.70/0.15/0.15;
      * above 1.6x, the current margin is capped at 1.6x until the latest
        annual margin also exceeds 1.6x, then the current weight rises
        smoothly from 0.15 toward 0.25 (and long-run from 0.15 to 0.20) as
        the lower of TTM and annual margins approaches 2.0x.
    This removes the previous downward jump just below 1.6x while still
    preventing a single cyclical peak from dominating the anchor.
    """
    if five is None or long is None:
        return None
    if current is None or five <= 0:
        return .80 * five + .20 * long
    low, high = .6 * five, 1.6 * five
    if current < low:
        ramp = bounded((current - .4 * five) / (.2 * five), 0.0, 1.0)
        w_now = .15 * ramp
        w_long = .20 - .05 * ramp
        return (1 - w_now - w_long) * five + w_long * long + w_now * current
    if current <= high:
        return .70 * five + .15 * long + .15 * current
    if latest_annual is not None and latest_annual > high:
        ramp = bounded((min(current, latest_annual) - high) / (.4 * five), 0.0, 1.0)
    else:
        ramp = 0.0
    w_now = .15 + .10 * ramp
    w_long = .15 + .05 * ramp
    w_five = 1 - w_now - w_long
    # 单期高点不能越过年报支撑，2 倍封顶；年报刚跨过 1.6 倍时保持连续。
    now = min(current, latest_annual, 2 * five) if ramp > 0 else high
    return w_five * five + w_long * long + w_now * now


def enterprise(env, adjust=None, revenue=None):
    """Normalized operating-profit FCFF. adjust may refine margin, note and source."""
    revenue = env.revenue if revenue is None else revenue
    current_loan = sum(env.cash_or_debt(key) for key in ('short_term_loans', 'year_non_current_debt',
                                                          'long_term_loan', 'bonds_payable', 'lease_debt'))
    surplus = max(0, env.cash_or_debt('cash') - .04 * revenue)
    equity = env.cash_or_debt('parent_holder_equity_total')
    minority = max(0, env.cash_or_debt('holder_equity_total') - equity) if env.cash_or_debt('holder_equity_total') else max(
        0, env.cash_or_debt('assets_total') - env.cash_or_debt('total_debt') - equity)
    five = env.center(1, 5)
    long = env.center(1, 10)
    current = env.ebit_margin
    margin = five
    range_note = ''
    if five is not None and long is not None:
        # 当前利润率落在 5 年正常区间 [0.6x, 1.6x] 内时，给当前 15% 权重吸收结构性变化；
        # 超出区间时按 _normalized_margin 连续升降当前权重，并封顶单期周期峰值。
        latest = env.basics(env.annual[0]) if env.annual else None
        latest_annual = latest[1] if latest else None
        # 连续规则：TTM 高于 1.6×5 年中位但最近年报未同步时，当前利润率按 1.6×5 封顶；
        # 只有两期都高于该阈值，才按偏离幅度把当前权重由 15% 平滑升至最高 25%
        # （此时权重为 .55/.20/.25）。低利润率一侧同样平滑降至 0.80/.20。
        margin = _normalized_margin(five, long, current, latest_annual)
        low, high = min(five, long), max(five, long)
        normal_high = 1.6 * five
        shown = '—' if current is None else f'{current:.1%}'
        high_note = ''
        if five > 0 and current is not None:
            if current > normal_high:
                if latest_annual is not None and latest_annual > normal_high:
                    high_note = (f'；当前 TTM 与最近年报（{latest_annual:.1%}）均高于 1.6×5 年中位，'
                                 '按两者超出幅度把当前权重由 15% 平滑提高（最高 25%）')
                else:
                    high_note = ('；当前 TTM 高于 1.6×5 年中位，但最近年报未同步，'
                                 '超出部分按 1.6×5 年中位封顶计入，当前权重保持 15%')
            elif current < .6 * five:
                high_note = '；当前 TTM 低于 0.6×5 年中位，当前权重按偏离幅度平滑降至 0'
        range_note = (f'；当前 TTM 经营利润率 {shown}，5 年中位 {five:.1%}、10 年中位 {long:.1%}，'
                      f'正常区间 {low:.1%}–{high:.1%}，锚 {margin:.1%}{high_note}')
    note = '以现有收入规模和历史经营利润率估计周期中枢；企业价值扣净融资负债及少数股东权益' + range_note
    source = None
    if adjust is not None:
        margin, note, source = adjust(margin, env.ebit_margin, env.revenue)
    forecast = {'revenue': revenue, 'method': 'enterprise', 'begin': env.ebit_margin, 'anchor': margin,
                'normal_five': five, 'normal_ten': long, 'normal_current': current,
                'normal_range': [min(five, long), max(five, long)] if five is not None and long is not None else None,
                'bridge': current_loan - surplus + minority,
                'secondary': bounded(revenue * (margin or 0) * .75 / max(1, equity + current_loan - surplus + minority), .065, .28),
                'tax': .25, 'note': note}
    if source:
        forecast['source'] = source
    return forecast


def owner_cycle(env, commercial=False, note=None):
    """Mid-cycle net margin and owner cash flow for autos, aquaculture and refiner."""
    margin = env.center(2, 5)
    long = env.center(2, 10)
    if margin is not None and long is not None:
        margin = .85 * margin + .15 * long
    revision = env.revision
    if commercial and revision and env.track in ('商用车', '汽车零部件'):
        recent = env.center(2, 3)
        if recent is not None and margin is not None:
            margin = .60 * margin + .40 * recent
    if revision and margin is not None and margin > 0 and env.adj_margin is not None:
        start = env.cash_margin if env.cash_margin is not None else env.adj_margin * env.data['industry_valuation'][env.sector]['conversion']
        start = bounded(start, -2 * margin, max(.12, 2 * margin))
    elif margin is not None and margin > 0 and env.adj_margin is not None:
        actual_cash = env.cash_margin if env.cash_margin is not None else env.adj_margin
        start = min(env.adj_margin, actual_cash)
        start = bounded(start, -2 * margin, 1.35 * margin)
    else:
        start = None
    forecast = {'revenue': env.revenue, 'method': 'owner_cycle', 'begin': start, 'anchor': margin,
                'observed_cash': env.cash_margin is not None,
                'note': '近年与十年扣非净利率按当前收入统一量纲；亏损和现金压力在显式期保留'}
    if revision:
        forecast.update(direct_cash_path=True, note='实际现金率过渡到中周期净利率乘可分配率；起点现金率不再二次打折')
    if note:
        forecast['note'] = note
    return forecast


def revenue(env):
    """Eight-year revenue and cash-margin model for growth manufacturing."""
    m = env.center(3, 5)
    profit = env.center(2, 5)
    current = env.adj_margin
    conversion = env.data['industry_valuation'][env.sector]['conversion']
    expected = None
    if current is not None and profit is not None:
        expected = (.55 * current + .45 * profit) * conversion
        normal = .45 * expected + .55 * bounded(m, .35 * expected, 1.25 * expected) if m is not None and expected > 0 else expected
    else:
        normal = m
    baseline = env.ttm(env.pnl, env.asof.replace(year=env.asof.year - 1).isoformat(), 'operating_income_total')
    observed = env.revenue * 1e8 / baseline - 1 if baseline and baseline > 0 else None
    growth_limit = .035 if env.revenue > 2000 else .07
    forecast = {'revenue': env.revenue, 'method': 'revenue', 'begin': env.cash_margin, 'anchor': normal,
                'observed_cash': env.cash_margin is not None, 'cash_median': m, 'expected_margin': expected,
                'extra': bounded((observed - env.data['industry_valuation'][env.sector]['growth']) * .30, -.035, growth_limit)
                if observed is not None else 0,
                'note': '八年收入和现金利润率分别推演；研发及资本开支已压低历史现金流'}
    service = env.revision.get('service_split', {}).get(env.code)
    if service and service['period'] == env.period:
        forecast.update(service_sales=service['reported_service_sales'] * 12 / service['reported_months'],
                        service_margin=service['cash_margin'], service_growth=service['growth'],
                        source=service['source'], note='设备和装机后服务独立预测；服务先从集团现金率中拆出，防止重复相加')
    return forecast


def cash_bridge(env):
    """Operating cash flow DCF plus verifiable liquid assets less obligations."""
    if not env.liquidity:
        raise ValueError(f"{env.code} 缺少 cash_bridge 配置")
    operating_margin_3, operating_margin_5 = env.center(3, 3), env.center(3, 5)
    normal = operating_margin_3 if operating_margin_5 is None else operating_margin_5 if operating_margin_3 is None else .7 * operating_margin_3 + .3 * operating_margin_5
    obligations = sum(env.cash_or_debt(key) for key in ('short_term_loans', 'year_non_current_debt', 'long_term_loan',
                                                         'bonds_payable', 'lease_debt', 'minority_equity'))
    return {'revenue': env.revenue, 'method': 'cash_bridge', 'begin': env.cash_margin, 'anchor': normal,
            'cash_balance': env.cash_or_debt('cash'), 'trading_assets': env.cash_or_debt('trade_financial_assets'),
            'bridge': obligations, **env.liquidity,
            'note': '经营现金流折现后加可核对流动资产，扣营运现金储备、融资及少数股东权益。'}


def assets(env):
    """Financial-asset NAV plus a separately valued operating business."""
    funding = sum(env.cash_or_debt(key) for key in ('short_term_loans', 'year_non_current_debt', 'long_term_loan',
                                                     'bonds_payable', 'lease_debt', 'deferred_tax_debt', 'minority_equity'))
    return {'revenue': env.revenue, 'method': 'assets', 'begin': env.cash_or_debt('trade_financial_assets'),
            'anchor': 265.1334951063, 'bridge': funding - max(0, env.cash_or_debt('cash') - .15 * env.revenue),
            'partial': True,
            'source': 'https://static.cninfo.com.cn/finalpage/2026-10-30/1225645012.PDF#page=8',
            'note': '单列金融资产账面价值压力测试并扣债务税项；主营现金流与投资穿透仍待验证'}


def pharma_segments(env):
    """Listed innovative drugs, generics, licensing cash and pipeline rNPV."""
    return {'revenue': env.revenue, 'method': 'pharma_segments', 'innov_sales': 138.71 * 4 / 3, 'generic_sales': 76.05 * 4 / 3,
            'innovation_cash_margin': .235, 'generic_cash_margin': .14,
            'cash_adjustment': 427.9513 - 4.22 - .15 * (138.71 + 76.05) * 4 / 3,
            'license_payment': 1.75 * 7 * .85,
            'source': 'https://static.cninfo.com.cn/finalpage/2026-10-28/1225629197.PDF#page=4',
            'licensing_source': 'https://www.sec.gov/Archives/edgar/data/14272/000001427226000024/bmy-20260930.htm'}


def partial_revenue(env):
    """Listed-product only revenue model pending pipeline and net-cash reconciliation."""
    return {'revenue': env.revenue, 'method': 'revenue', 'partial': True, 'begin': .16, 'anchor': .185, 'extra': .05,
            'note': '按已商业化产品的收入及公司运营指引估算；未上市管线及净现金另行核对',
            'source': 'https://ir.beonemedicines.com/news/beone-medicines-announces-third-quarter-2026-financial-results-and-business-updates/090a271d-e1d2-4195-b14c-36ffab8c3614'}
