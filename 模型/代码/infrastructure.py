import common
import forecast
from base import IndustryModel


class ElectricPower(IndustryModel):
    sector = '电力'
    family = 'cash'
    method = '统一所有者收益 DCF（超额现金单列）'

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            assert stock['val_start'] is not None and stock['val_normal'] is not None, stock['code']
            assert stock['val_start'] == stock['val_normal'], stock['code']
            assert '所有者收益' in stock['val_note'], stock['code']


class Expressways(IndustryModel):
    """以归母净资产为起点，逐路段替换经营权账面值。"""
    sector = '高速公路'
    family = 'cash'
    method = '分路段通行费折现与归母净资产调整'

    @staticmethod
    def present_value(cash, rate, growth, months):
        """按年末分配折现，不足一年按存续月份在期末分配。"""
        if months <= 0:
            return 0.0
        years, tail = divmod(months, 12)
        ratio = (1 + growth) / (1 + rate)
        return cash * (sum(ratio ** year for year in range(1, years + 1))
                       + (tail / 12) * ratio ** (months / 12))

    def scenarios(self, stock, profile, parameters, asof):
        from datetime import date
        start = date.fromisoformat(asof)
        inputs = profile['concessions'].get(stock['code'])
        stock.update(val_start=None, val_normal=None, val_term=0, val_partial=True, road_values=[],
                     val_note='路产权属或财务数据待核')
        if not inputs or inputs['published'] > asof or not all(common.positive(stock.get(k)) for k in ('eq','shares')):
            return [None]*3
        rows = inputs['roads']
        if not rows or len({r['name'] for r in rows}) != len(rows):
            raise ValueError('路段缺失或重复')
        costs = sum(r['cost'] for r in rows)
        revenue = sum(r['receipts'] for r in rows)
        if not (0 <= inputs['amort'] <= costs and revenue > 0 and inputs['book'] > 0):
            raise ValueError('路产账面值或收入成本异常')
        _, low, high, *_ = parameters
        growth = [0]*3 if profile.get('zero_growth') else profile['traffic_growth']
        tax = profile['tax']
        base_equity = (stock['eq']
                       - (stock.get('post_period_book_dividend_ps') or 0.0) * stock['shares']
                       + (stock.get('post_period_capital_ps') or 0.0) * stock['shares'])
        cases = [base_equity]*3
        scenario_params = []
        for j,(rate,g,shock) in enumerate(zip((high,(high+low)/2,low),growth,
                                            (-profile['down'],0,profile['up']),strict=True)):
            # 收费期有限，但收尾期仍须保留正的实际价差；g 不得超过 r-2pp，
            # 否则低折现率情景会放大成数学假象。压力情景允许负增长，不设零下限。
            g = min(g, rate - 0.02)
            scenario_params.append((rate,g,shock))
        scenario_rates = [
            {'case': ('stress', 'central', 'recovery')[j], 'rate': rate, 'growth': g}
            for j,(rate,g,_) in enumerate(scenario_params)
        ]
        baseline = 0
        for row in rows:
            share, sales, cost = row['share'], row['receipts'], row['cost']
            if not (0 < share <= 1 and sales >= 0 and cost >= 0):
                raise ValueError('路段权益或金额越界')
            end = date.fromisoformat(row['end']) if row['end'] else None
            # 截止日报表中的已到期资产不再重估。待核路段按账面保留，不外推收费。
            book = inputs['book']*sales/revenue
            values = []
            amort = cost * inputs['amort']/costs
            # 参数中心已是按公司实际资本结构计算的 CAPM WACC，直接作为折现率，
            # 不再用固定 50% 债重二次加杠杆。
            for j,(rate,g,shock) in enumerate(scenario_params):
                gross = sales*(1+shock)
                cash = 2*(gross-cost+amort-max(0,gross-cost)*tax-gross*profile['reserve'])
                if not end or end <= start:
                    pv = None if not end else 0
                else:
                    # 收费截至批准日。按完整月及最后不足月的实际天数折算。
                    import calendar
                    months = 12*(end.year-start.year)+end.month-start.month
                    tail = end.day/calendar.monthrange(end.year,end.month)[1]-start.day/calendar.monthrange(start.year,start.month)[1]
                    span = max(0, months+tail)
                    full = int(span//12)*12
                    pv = self.present_value(cash,rate,g,full)
                    pv += cash*((span-full)/12)*((1+g)/(1+rate))**(span/12)
                    cases[j] += share*(pv-book)
                    if j==1:
                        baseline += cash*share
                values.append(pv)
            stock['road_values'].append(dict(**row, book=book, present=values))
        cases = [max(0,v/stock['shares']) for v in cases]
        adjustment_note = ''
        if book_dividend := stock.get('post_period_book_dividend_ps'):
            adjustment_note += (f"报告期后已除息但期末未计提的股息{book_dividend:.4f}元/股"
                                f"（约{book_dividend * stock['shares']:.2f}亿元）已从归母净资产扣除。")
        if capital := stock.get('post_period_capital_ps'):
            adjustment_note += (f"报告期后净募资约{capital * stock['shares']:.2f}亿元，"
                                "按当前股本计入归母净资产。")
        stock.update(val_start=baseline, val_normal=baseline, val_partial=False,
                     road_scenarios=scenario_rates,
                     valuation_review_url=inputs['source'],
                     val_note=f"归母净资产{stock['eq']:.2f}亿元，按权益替换经营权账面值。"
                              + adjustment_note +
                              f"经营路段年化权益现金流代理{baseline:.2f}亿元。"
                              "按剩余收费期折现，未核定路段保留账面值，不设续期终值。"
                              "各情景永续增长不超过折现率减2个百分点。"
                              "分摊成本、资本开支及杠杆为估计。")
        return cases

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            if not stock.get('val_partial') and not stock.get('publication_hold'):
                assert stock['val_term'] == 0 and stock['road_values']
                assert stock['val_stress'] <= stock['val_central'] <= stock['val_recovery']


class Telecom(IndustryModel):
    sector = '通信'
    family = 'cash'
    method = '统一所有者收益 DCF'

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            assert not stock.get('forecast_inputs'), stock['code']
            assert stock['val_normal'] is not None, stock['code']
