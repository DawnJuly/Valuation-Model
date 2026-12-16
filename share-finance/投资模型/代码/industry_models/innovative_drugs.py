"""创新药：商业化 DCF 加管线组合 rNPV，含恒瑞分部与百济现金桥接。"""
from . import forecast
from .base import IndustryModel


class Model(IndustryModel):
    sector = '创新药'
    family = 'pharma'
    method = '商业化 DCF＋管线组合 rNPV'
    forecast_sectors = ('创新药',)

    def forecast(self, env):
        if env.period != '2026-09-30':
            return {'method': 'unavailable'}
        if env.code == '600276.SH':
            return forecast.pharma_segments(env)
        if env.code == '688235.SH':
            return forecast.partial_revenue(env)
        return {'method': 'unavailable'}

    def apply_special(self, env, forecast, special):
        forecast = super().apply_special(env, forecast, special)
        if env.code == '688235.SH':
            cash = forecast['cash_usd_million'] * forecast['cash_availability']
            cash -= forecast['debt_usd_million'] + forecast['royalty_liability_usd_million']
            forecast['cash_adjustment'] = cash * forecast['usd_cny_assumption'] / 100 - .06 * env.revenue
        return forecast

    def legacy_method(self, ctx, lines, items):
        lines.extend(['', '创新药采用已上市产品分段 DCF 与管线组合 rNPV。恒瑞按创新药/仿制药分部现金流；百济按商业化收入与现金调整；管线按峰值、上市概率和折现计入。历史 PE/PB 用于对照。 ' + ctx.web(*ctx.data['macro_sources'][-2])])
        if ctx.data.get('review_policy'):
            ctx.table(['公司', '模型终值占比范围', '企业估值 元'],
                      ([ctx.small(s), f'{ctx.p(s["terminal_share_lo"])} 至 {ctx.p(s["terminal_share_hi"])}', ctx.interval(s['fair_plo'], s['fair_phi'])]
                       for s in items), lines)

    def audit(self, ctx):
        stocks = {s['code']: s for s in ctx.sector(self.sector)}
        assert set(stocks) == {'600276.SH', '688235.SH'}, sorted(stocks)
        assert (stocks['600276.SH'].get('forecast_inputs') or {}).get('method') == 'pharma_segments'
        assert (stocks['688235.SH'].get('forecast_inputs') or {}).get('method') == 'revenue'
        for code, stock in stocks.items():
            inputs = stock['forecast_inputs']
            assert inputs.get('pipeline_peak') is not None, code
            assert stock.get('val_pipeline_central') is not None, code
            assert 0 <= stock['terminal_share_lo'] <= 1 and 0 <= stock['terminal_share_hi'] <= 1, code
        assert stocks['688235.SH']['forecast_inputs'].get('cash_adjustment') is not None
