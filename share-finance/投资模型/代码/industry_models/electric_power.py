"""电力：可分配现金流折现，区分核电、火电与参股电站。"""
from .base import IndustryModel
from . import common


class Model(IndustryModel):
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
            elif stock['code'] == '600674.SH':
                normal = earnings_proxy
                start = earnings_proxy * .65
                limitation = '参股电站投资收益代理；实际可分配现金由收到股利及债务决定'
        if not common.positive(normal):
            limitation = '当前财务不足以确定持续现金流，待复核资产及负债'
        return start, normal, None, limitation

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            assert stock['val_start'] is not None and stock['val_normal'] is not None, stock['code']
            if stock.get('valuation_track', stock['track']) == '核电运营':
                assert '核电' in stock['val_note'], stock['code']
            elif stock.get('valuation_track', stock['track']) == '火电及综合发电':
                assert '火电' in stock['val_note'], stock['code']
