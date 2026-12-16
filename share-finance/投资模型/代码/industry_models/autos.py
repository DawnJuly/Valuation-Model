"""汽车及零部件：中周期净利率与股东现金流。"""
from . import forecast
from .base import IndustryModel


class Model(IndustryModel):
    sector = '汽车及零部件'
    family = 'cycle'
    method = '中周期净利率与股东现金流'
    forecast_sectors = ('汽车及零部件',)

    def forecast(self, env):
        return forecast.owner_cycle(env, commercial=True)

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            assert inputs.get('method') == 'owner_cycle', stock['code']
            assert inputs.get('anchor') is not None, stock['code']
