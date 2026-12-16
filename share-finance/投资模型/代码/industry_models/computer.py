"""计算机设备：收入与现金利润率分阶段折现。"""
from . import forecast
from .base import IndustryModel


class Model(IndustryModel):
    sector = '计算机设备'
    family = 'growth'
    method = '收入与现金利润率分阶段折现'
    forecast_sectors = ('计算机设备',)

    def forecast(self, env):
        return forecast.revenue(env)

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            assert inputs.get('method') == 'revenue', stock['code']
            assert inputs.get('anchor') is not None, stock['code']
