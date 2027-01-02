"""Shared forecast mechanics for owner-cycle, FCFF, revenue and bridge models."""
from datetime import date
from statistics import median

from common import bounded, equity_cash_flow, owner_earnings_detail, value_or_zero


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

    def equity_cash(self):
        """保持原表的 CFO、资本开支及 FCF 不变，单列股权折现所用的付息后代理。"""
        from cost_of_capital import COST_OF_DEBT, DEBT_KEYS
        estimated = {}
        def net(day, fcf):
            expense = self.at(self.pnl, day, 'financial_interest_expenses')
            financing = self.at(self.cash, day, 'pay_dividends_profits_interest_cash')
            if expense is None and financing is not None and fcf is not None:
                debt = sum(self._field(self.debt, day, k) or 0. for k in DEBT_KEYS)
                if debt > 0:
                    expense = debt * COST_OF_DEBT
                    estimated[day] = expense / 1e8
            return equity_cash_flow(fcf, None if expense is None else expense / 1e8, financing)

        series = [net(f"{row['year']}-12-31", row.get('fcf')) for row in self.stock['annual_finance'][:5]]
        def center(n, minimum):
            values = [x for x in series[:n] if x is not None]
            return median(values) if len(values) >= minimum else None

        return dict(ttm=net(self.period, self.stock.get('fcf')), annual=series,
                    median3=center(3, 2), median5=center(5, 3), estimated=estimated)

    def cash_share(self):
        """Parent attribution share, matching audit.cash_quality."""
        fractions = []
        for day in self.annual[:3]:
            income = self._field(self.pnl, day, 'net_profit')
            parent = self._field(self.pnl, day, 'parent_holder_net_profit')
            portion = parent / income if income and parent is not None else None
            if portion is not None and 0 < portion <= 1:
                fractions.append(portion)
        if len(fractions) >= 2:
            share = median(fractions)
        else:
            parent = self._field(self.debt, self.period, 'parent_holder_equity_total')
            total = self._field(self.debt, self.period, 'holder_equity_total')
            share = parent / total if total and parent is not None else None
        if share is None or share <= 0:
            raise ValueError(f'{self.code} 缺少现金归属依据')
        return min(1.0, share)

    def interest_cash_credit(self):
        """按超额现金比例归因利息，供所有者收益与现金端同步扣除。"""
        from common import interest_cash_adjustment
        return interest_cash_adjustment(self.stock, self.pnl, self.debt, self.cash_share())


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


def minority_share(env):
    """Economic minority interest from the last three annual profit shares.

    A book-equity share is not comparable with an enterprise cash-flow valuation
    when subsidiaries earn returns far above or below the parent.  The rule uses
    the median minority share of net profit over the last three annual reports;
    it applies only when all three observations are valid and the median lies in
    a non-trivial range.  Otherwise the book minority interest remains in the
    bridge.  Independent investments stay outside this adjustment because the
    caller adds their value directly to parent equity.
    """
    shares = []
    window = env.annual[:3]
    if len(window) < 3:
        return None
    for day in window:
        net = env._field(env.pnl, day, 'net_profit')
        parent = env._field(env.pnl, day, 'parent_holder_net_profit')
        if net is None or net <= 0 or parent is None or not 0 <= parent <= net:
            return None
        shares.append(1 - parent / net)
    share = median(shares)
    if not 0.05 <= share <= 0.50:
        return None
    return {'share': share, 'samples': shares, 'basis': '近三年少数股东损益占净利润比例中位'}


def enterprise(env, adjust=None, revenue=None):
    """Normalized operating-profit FCFF. adjust may refine margin, note and source."""
    revenue = env.revenue if revenue is None else revenue
    current_loan = sum(env.cash_or_debt(key) for key in ('short_term_loans', 'year_non_current_debt',
                                                          'long_term_loan', 'bonds_payable', 'lease_debt'))
    restricted = env.stock.get('restricted_cash_deduct_yi')
    if restricted is None:
        raise ValueError(f'{env.code} 缺少受限资金扣减依据')
    surplus = max(0, env.cash_or_debt('cash') - restricted - .04 * revenue)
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
    if restricted > 0:
        note += f'；现金桥先扣受限货币资金{restricted:.2f}亿元'
    economic = minority_share(env)
    if economic is not None:
        note += (f'；少数股东按{economic["basis"]}{economic["share"]:.1%}计价，'
                 f'账面少数股东权益{minority:.2f}亿元')
    forecast = {'revenue': revenue, 'method': 'enterprise', 'begin': env.ebit_margin, 'anchor': margin,
                'normal_five': five, 'normal_ten': long, 'normal_current': current,
                'normal_range': [min(five, long), max(five, long)] if five is not None and long is not None else None,
                'bridge': current_loan - surplus + minority,
                'minority_book': minority,
                'restricted_cash': restricted,
                'secondary': bounded(revenue * (margin or 0) * .75 / max(1, equity + current_loan - surplus + minority), .065, .28),
                'tax': .25, 'note': note}
    if economic is not None:
        forecast['economic_minority'] = economic
    resource = (env.data.get('resource_conversion') or {}).get(env.code)
    if resource and resource.get('proved_reserve_life_years', 999) < 15:
        cap = min(1.0, float(resource['median_fcf_to_nopat']))
        forecast['terminal_conversion_cap'] = cap
        forecast['resource_life'] = {
            'proved_reserve_life_years': resource['proved_reserve_life_years'],
            'report_date': resource['reserve_report_date'],
            'median_fcf_to_nopat': cap,
            'samples': resource['conversion_series'],
            'source': resource['source'],
            'basis': '证实储量寿命不足15年的资源类企业，终值FCF/NOPAT不高于近五年中位，防止永续期再投资率低于维持储量所需',
        }
        note += (f"；证实储量寿命{resource['proved_reserve_life_years']:.1f}年，"
                 f"终值 FCF/NOPAT 上限取近五年中位{cap:.1%}")
    if source:
        forecast['source'] = source
    return forecast


def owner_cycle(env, commercial=False, note=None):
    """Owner-earnings cash flow for cyclicals (autos, aquaculture, refiners).

    Every owner-cycle company uses the same owner-earnings anchor: the
    attributable blend of deducted profit and operating cash flow after
    capital expenditure. Start equals anchor, so there is no second
    conversion discount or peak-margin penalty. Excess cash is added
    separately by the valuation engine.
    """
    env.stock['equity_cash'] = env.equity_cash()
    share = env.cash_share()
    detail = owner_earnings_detail(env.stock, share)
    margin = None
    if detail and detail.get('owner') and env.revenue and detail['owner'] > 0:
        margin = detail['owner'] / env.revenue
    if margin is not None:
        forecast = {'revenue': env.revenue, 'method': 'owner_cycle',
                    'begin': margin, 'anchor': margin, 'owner_earnings': True,
                    'observed_cash': False, 'direct_cash_path': True,
                    'owner_earnings_components': detail,
                    'note': '中周期可分配现金＝归母扣非混合与归母经营现金流混合的加权；起点不再二次打折，超额现金单列'}
        if note:
            forecast['note'] = note
        return forecast
    return {'method': 'unavailable', 'note': '可分配现金缺少正的中周期锚，暂停折现',
            'owner_earnings_components': detail}


def revenue(env):
    """Eight-year revenue and cash-margin model for growth manufacturing."""
    flows = env.stock['equity_cash'] = env.equity_cash()
    margins = []
    for row, net in zip(env.stock['annual_finance'], flows['annual']):
        sales = env._field(env.pnl, f"{row['year']}-12-31", 'operating_income_total')
        if net is not None and sales and sales > 0:
            margins.append(net * 1e8 / sales)
    m = median(margins) if len(margins) >= 3 else None
    initial = flows['ttm'] / env.revenue if flows['ttm'] is not None else None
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
    forecast = {'revenue': env.revenue, 'method': 'revenue', 'begin': initial, 'anchor': normal,
                'observed_cash': initial is not None, 'cash_median': m, 'expected_margin': expected,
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
