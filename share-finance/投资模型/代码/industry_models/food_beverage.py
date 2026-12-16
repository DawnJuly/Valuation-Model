"""食品饮料（非白酒）：经营现金流 DCF；海天用现金桥接。"""
from . import forecast
from .base import IndustryModel


class Model(IndustryModel):
    sector = '食品饮料'
    family = 'growth'
    method = '经营现金流 DCF（海天现金桥接）'

    def forecast(self, env):
        if env.code == '603288.SH':
            return forecast.cash_bridge(env)
        return None

    def group_note(self, ctx, lines, items):
        lines.extend(['', '本组包含乳品、啤酒、调味品、饮料和肉制品。白酒在独立组内排名。' + ctx.local('白酒行业报告', '../白酒/护城河与估值分析.md')])

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            if stock['code'] == '603288.SH':
                assert inputs.get('method') == 'cash_bridge', stock['code']
                assert inputs.get('cash_balance') is not None, stock['code']
            else:
                assert not inputs, stock['code']
