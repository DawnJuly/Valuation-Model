"""电气设备：收入/现金利润率 DCF 与特变电工分部股权估值。"""
from . import forecast
from .base import IndustryModel


class Model(IndustryModel):
    sector = '电气设备'
    family = 'growth'
    method = '收入/现金利润率 DCF；特变集团分部 PE'
    forecast_sectors = ('电气设备',)

    def forecast(self, env):
        result = forecast.revenue(env)
        if env.code == '600089.SH':
            result.update(partial=True, note='电气、煤炭和硅料业务结构差异较大；集团现金流试算等待分部修正',
                          source='https://static.cninfo.com.cn/finalpage/2026-08-22/1225493638.PDF')
        return result

    def apply_special(self, env, forecast, special):
        forecast = super().apply_special(env, forecast, special)
        if env.code == '600089.SH':
            profit = forecast['forecast_attributable_profit']
            totals = [sum(earnings * factors[i] * multiples[i]
                          for earnings, factors, multiples in zip(profit, forecast['profit_factors'], forecast['multiples']))
                      for i in range(3)]
            forecast.update(method='segments_pe', begin=sum(profit), anchor=totals[1], segments_values=totals)
        return forecast

    def audit(self, ctx):
        stocks = {s['code']: s for s in ctx.sector(self.sector)}
        special = stocks.get('600089.SH', {})
        inputs = special.get('forecast_inputs') or {}
        assert inputs.get('method') == 'segments_pe', '600089.SH'
        assert len(inputs.get('segments_values') or []) == 3, '600089.SH'
        assert abs(inputs['anchor'] - inputs['segments_values'][1]) < 1e-9, '600089.SH'
        for code, stock in stocks.items():
            if code == '600089.SH':
                continue
            assert (stock.get('forecast_inputs') or {}).get('method') == 'revenue', code
