from . import forecast
from .base import IndustryModel


class Baijiu(IndustryModel):
    sector = '白酒'
    family = 'growth'
    method = '盈利锚 DCF（未做量价/渠道分部）'

    def group_note(self, ctx, lines, items):
        lines.extend(['', '白酒单独排名，估值参数沿用拆分时的设置。可从报告末尾打开公司财报目录。'])

    def closing_note(self, ctx, lines, items):
        if ctx.data.get('review_policy'):
            lines.extend(['五粮液的近 12 个月股息含同一财年的中期和年度派息，持续性需结合盈利和现金覆盖判断。近期景气采用重述后可比单季同比；跨口径 CAGR 留空。', ''])

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            assert not stock.get('forecast_inputs'), stock['code']
            assert stock['val_normal'] is not None, stock['code']


class FoodBeverage(IndustryModel):
    sector = '食品饮料'
    family = 'growth'
    method = '经营现金流 DCF（海天现金桥接）'

    def forecast(self, env):
        if env.code == '603288.SH':
            return forecast.cash_bridge(env)
        return None

    def group_note(self, ctx, lines, items):
        lines.extend(['', '本组包含乳品、啤酒、调味品、饮料和肉制品。白酒在独立组内排名。'])

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            if stock['code'] == '603288.SH':
                assert inputs.get('method') == 'cash_bridge', stock['code']
                assert inputs.get('cash_balance') is not None, stock['code']
            else:
                assert not inputs, stock['code']


class Aquaculture(IndustryModel):
    sector = '养殖'
    family = 'cycle'
    method = '中周期净利率与股东现金流'
    forecast_sectors = ('养殖',)

    def forecast(self, env):
        return forecast.owner_cycle(env)

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            if inputs.get('method') == 'ev_ebitda':
                assert stock['code'] in ('002714.SZ', '300498.SZ'), stock['code']
                assert len(inputs.get('cases') or []) == 3 and inputs.get('ebitda', 0) > 0, stock['code']
                continue
            assert inputs.get('method') == 'owner_cycle', stock['code']
            assert inputs.get('anchor') is not None, stock['code']
