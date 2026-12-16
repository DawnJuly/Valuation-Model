"""中药：经营现金流 DCF（未做品牌/流通分部）；云南白药走现金桥接。"""
from . import forecast
from .base import IndustryModel


class Model(IndustryModel):
    sector = '中药'
    family = 'cash'
    method = '经营现金流 DCF（未做品牌/流通分部）'

    def forecast(self, env):
        if env.code == '000538.SZ':
            return forecast.cash_bridge(env)
        return None

    def legacy_method(self, ctx, lines, items):
        lines.extend(['', '中药采用三年与五年每股 FCF 中位数按 70%／30% 混合，再作永续增长折现。历史 PE/PB 用于观察。'])

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            if stock['code'] == '000538.SZ':
                assert inputs.get('method') == 'cash_bridge', stock['code']
                assert inputs.get('cash_balance') is not None, stock['code']
            else:
                assert not inputs, stock['code']
