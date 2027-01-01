import common
import forecast
from base import IndustryModel


class ElectricPower(IndustryModel):
    sector = '电力'
    family = 'cash'
    method = '可分配现金流 DCF（扣非/现金代理）'

    def inputs(self, stock, profile, asof, conflict_review=False):
        earnings = stock['adj']
        recent = stock.get('adj3annual')
        fcf = stock.get('fcf')
        cash_midcycle = common.annual_years(stock, 'fcf')
        if stock.get('cash_parent_share') is not None:
            attribution = stock['cash_parent_share']
            if fcf is not None:
                fcf *= attribution
            if cash_midcycle is not None:
                cash_midcycle *= attribution
        conversion = profile['conversion']
        normalized_earnings = common.mix((earnings, 45), (recent, 55))
        normal = common.mix((cash_midcycle, 70), (
            normalized_earnings * conversion if normalized_earnings is not None else None, 30))
        start = fcf
        limitation = '经营现金流减资本开支，融资和维持性投资待验证'
        track = stock.get('valuation_track', stock['track'])
        if common.positive(normalized_earnings):
            earnings_proxy = normalized_earnings * conversion
            if track == '核电运营':
                normal = common.mix((cash_midcycle if common.positive(cash_midcycle) else None, 45), (earnings_proxy, 55))
                start = max(fcf, -2 * normal) if fcf is not None else None
                limitation = '核电建设期实际现金流承压；运营利润提供正常化代理，须核对投产与偿债'
            elif track == '火电及综合发电':
                normal = common.mix((cash_midcycle if common.positive(cash_midcycle) else None, 40), (earnings_proxy, 60))
                start = max(fcf, -2 * normal) if fcf is not None else None
                limitation = '火电用扣非与可用现金流估计；查煤电价差、利用小时以及环保支出'
            elif stock.get('associate_dominant'):
                normal = earnings_proxy
                start = earnings_proxy * .65
                limitation = '参股电站投资收益代理；实际可分配现金由收到股利及债务决定'
        if not common.positive(normal):
            limitation = '当前财务不足以确定持续现金流，缺少可比的资产及负债'
        return start, normal, None, limitation

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            assert stock['val_start'] is not None and stock['val_normal'] is not None, stock['code']
            if stock.get('valuation_track', stock['track']) == '核电运营':
                assert '核电' in stock['val_note'], stock['code']
            elif stock.get('valuation_track', stock['track']) == '火电及综合发电':
                assert '火电' in stock['val_note'], stock['code']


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
        tax, debt = profile['tax'], profile['debt_weight']
        cases = [stock['eq']]*3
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
            for j,(ke,g,shock) in enumerate(zip((high,(high+low)/2,low),growth,
                                                (-profile['down'],0,profile['up']),strict=True)):
                rate = ke*(1-debt)+debt*profile['debt_cost']*(1-tax)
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
        stock.update(val_start=baseline, val_normal=baseline, val_partial=False,
                     valuation_review_url=inputs['source'],
                     val_note=f"归母净资产{stock['eq']:.2f}亿元，按权益替换经营权账面值。"
                              f"经营路段年化权益现金流代理{baseline:.2f}亿元。"
                              "按剩余收费期折现，未核定路段保留账面值，不设续期终值。"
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
    method = '资本开支后经营现金流 DCF'

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            assert not stock.get('forecast_inputs'), stock['code']
            assert stock['val_normal'] is not None, stock['code']
