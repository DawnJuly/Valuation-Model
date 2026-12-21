from . import forecast
from .base import IndustryModel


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
    method = '中周期净利率与股东现金流'
    forecast_sectors = ('汽车及零部件',)

    def forecast(self, env):
        return forecast.owner_cycle(env, commercial=True)

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            assert inputs.get('method') == 'owner_cycle', stock['code']
            assert inputs.get('anchor') is not None, stock['code']


class Electrical(IndustryModel):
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
            inputs = stock.get('forecast_inputs') or {}
            if code == '600875.SH' and inputs.get('method') == 'ev_ebitda':
                assert len(inputs.get('cases') or []) == 3 and inputs.get('ebitda', 0) > 0, code
                continue
            assert inputs.get('method') == 'revenue', code


class Batteries(IndustryModel):
    sector = '动力电池'
    family = 'growth'
    method = '收入与现金利润率分阶段折现'
    forecast_sectors = ('动力电池',)

    def forecast(self, env):
        if env.code == '300014.SZ':
            from segment_fcff import forecast_for_env
            return forecast_for_env(env)
        return forecast.revenue(env)

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            if stock['code'] == '300014.SZ':
                assert inputs.get('method') == 'segment_fcff', stock['code']
                assert len(inputs.get('cases') or []) == 3, stock['code']
                continue
            assert inputs.get('method') == 'revenue', stock['code']
            assert inputs.get('anchor') is not None, stock['code']


class HomeAppliances(IndustryModel):
    sector = '家电'
    family = 'growth'
    method = '盈利锚 DCF（未做内需/出口分部）'

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            assert not stock.get('forecast_inputs'), stock['code']
            assert stock['val_normal'] is not None, stock['code']

def _segment_forecast(env):
    from segment_fcff import forecast_for_env
    return forecast_for_env(env)


class _SegmentFcff(IndustryModel):
    """资本密集型电子材料与电池公司：分部收入 FCFF＋EV/EBITDA 互检。"""
    family = 'growth'
    method = '分部收入 FCFF＋EV/EBITDA 互检'

    def forecast(self, env):
        return _segment_forecast(env)

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            assert inputs.get('method') == 'segment_fcff', stock['code']
            assert len(inputs.get('cases') or []) == 3, stock['code']
            assert len(inputs.get('ev_cases') or []) == 3, stock['code']


class PrintedCircuitBoard(_SegmentFcff):
    sector = '印制电路板'
    forecast_sectors = ('印制电路板',)


class IntegratedCircuitPackaging(_SegmentFcff):
    sector = '集成电路封测'
    forecast_sectors = ('集成电路封测',)


class GlassFiber(_SegmentFcff):
    sector = '玻璃玻纤'
    forecast_sectors = ('玻璃玻纤',)


class SyntheticResin(_SegmentFcff):
    sector = '合成树脂'
    forecast_sectors = ('合成树脂',)
