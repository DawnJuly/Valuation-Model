import forecast
from base import IndustryModel


class Computer(IndustryModel):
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


class Autos(IndustryModel):
    sector = '汽车及零部件'
    family = 'cycle'
    method = '统一所有者收益 DCF（三年显式）'
    forecast_sectors = ('汽车及零部件',)

    def forecast(self, env):
        return forecast.owner_cycle(env, commercial=True)

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            assert inputs.get('method') == 'owner_cycle', stock['code']
            assert inputs.get('anchor') is not None, stock['code']


class HomeAppliances(IndustryModel):
    sector = '家电'
    family = 'growth'
    method = '统一所有者收益 DCF（未做内需/出口分部）'

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            assert not stock.get('forecast_inputs'), stock['code']
            assert stock['val_normal'] is not None, stock['code']
