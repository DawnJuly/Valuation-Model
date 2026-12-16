"""油气与石化：上游正常化营业利润 FCFF，综合炼化用股东现金流。"""
from . import forecast
from .base import IndustryModel


class Model(IndustryModel):
    sector = '油气与石化'
    family = 'cycle'
    method = '正常化营业利润 FCFF'
    forecast_sectors = ('油气与石化',)
    legacy_range = (0.085, 0.115)

    def forecast(self, env):
        if env.code == '600028.SH':
            return forecast.owner_cycle(env, note='综合炼化采用普通股盈利现金流；租赁、贸易融资、联营权益有待分部桥接')
        return forecast.enterprise(env)

    def cycle_note(self, ctx, lines, items):
        lines.extend(['油气供给情景按装运、库存和炼化价差判断，调整半年得分。'])
        ctx.table(['公司', '短期基准', '供给恢复', '供应受扰'],
                  ([ctx.small(s), s['cycle_short'], s['cycle_ease'], s['cycle_stress']] for s in items), lines)

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            expected = 'owner_cycle' if stock['code'] == '600028.SH' else 'enterprise'
            assert inputs.get('method') == expected, (stock['code'], inputs.get('method'), expected)
            assert inputs.get('anchor') is not None, stock['code']
