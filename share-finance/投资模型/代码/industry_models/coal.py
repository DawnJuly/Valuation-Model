"""煤炭：正常化营业利润 FCFF。"""
from . import forecast
from .base import IndustryModel


class Model(IndustryModel):
    sector = '煤炭'
    family = 'cycle'
    method = '正常化营业利润 FCFF'
    forecast_sectors = ('煤炭',)
    legacy_range = (0.082, 0.112)

    def forecast(self, env):
        return forecast.enterprise(env)

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            assert inputs.get('method') == 'enterprise', stock['code']
            assert inputs.get('anchor') is not None and inputs.get('bridge') is not None, stock['code']
