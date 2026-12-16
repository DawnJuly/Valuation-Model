"""医疗器械：设备耗材 DCF 与投资型企业 NAV。"""
from . import forecast
from .base import IndustryModel


class Model(IndustryModel):
    sector = '医疗器械'
    family = 'growth'
    method = '设备耗材 DCF／投资型企业 NAV'
    forecast_sectors = ('医疗器械',)

    def inputs(self, stock, profile, asof, conflict_review=False):
        if stock['code'] == '002432.SZ':
            return None, None, None, '待复核金融资产、递延税和有息债务，经营与资产分部估值'
        return super().inputs(stock, profile, asof, conflict_review)

    def forecast(self, env):
        if env.code == '002432.SZ':
            if env.period == '2026-09-30':
                return forecast.assets(env)
            return {'method': 'unavailable'}
        return forecast.revenue(env)

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            if stock['code'] == '002432.SZ':
                assert inputs.get('method') == 'assets', stock['code']
                assert inputs.get('anchor') == 265.1334951063, stock['code']
                assert inputs.get('bridge') is not None, stock['code']
            else:
                assert inputs.get('method') == 'revenue', stock['code']
                if stock['code'] == '688271.SH':
                    assert inputs.get('service_sales') is not None, stock['code']
