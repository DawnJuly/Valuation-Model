"""医疗研发外包：收入与现金利润率分阶段折现。"""
from . import forecast
from .base import IndustryModel


class Model(IndustryModel):
    sector = '医疗研发外包'
    family = 'growth'
    method = '收入与现金利润率分阶段折现'
    forecast_sectors = ('医疗研发外包',)

    def forecast(self, env):
        return forecast.revenue(env)

    def legacy_method(self, ctx, lines, items):
        lines.extend(['', '医疗研发外包按混合扣非 PE 估值。与创新药使用不同的折现及增长参数，风险主要来自订单、海外监管和产能利用。'])

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            assert inputs.get('method') == 'revenue', stock['code']
            assert inputs.get('anchor') is not None, stock['code']
