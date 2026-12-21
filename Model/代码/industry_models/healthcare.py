from . import forecast
from .base import IndustryModel
from .common import sotp_segments


class Cro(IndustryModel):
    sector = '医疗研发外包'
    family = 'growth'
    method = '收入与现金利润率分阶段折现'
    forecast_sectors = ('医疗研发外包',)

    def forecast(self, env):
        return forecast.revenue(env)

    def legacy_method(self, ctx, lines, items):
        lines.extend(['', '医疗研发外包按收入与现金利润率分阶段 DCF 估值，风险主要来自订单、海外监管和产能利用。'])

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            if inputs.get('method') == 'ev_ebitda':
                assert stock['code'] == '300759.SZ', stock['code']
                assert len(inputs.get('cases') or []) == 3 and inputs.get('ebitda', 0) > 0, stock['code']
                continue
            assert inputs.get('method') == 'revenue', stock['code']
            assert inputs.get('anchor') is not None, stock['code']


class MedicalDevices(IndustryModel):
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


class InnovativeDrugs(IndustryModel):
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


class Tcm(IndustryModel):
    sector = '中药'
    family = 'cash'
    method = '经营现金流 DCF（未做品牌/流通分部）'
    special_without_forecast = True

    def inputs(self, stock, profile, asof, conflict_review=False):
        start, normal, core_term, note = super().inputs(stock, profile, asof, conflict_review)
        if stock['code'] == '600332.SH':
            note = ('中药现金锚：三年与五年 FCF 中位 70%／30%（FCF 异常时用扣非口径）；白云山合并口径医药商业占营收约 73%、毛利率 5.87%，'
                    '合并现金流与净利被商业板块主导，未启用分部 SOTP 时仅作参考，待分部数据齐后改用专项 SOTP')
        return start, normal, core_term, note

    def forecast(self, env):
        if env.code == '000538.SZ':
            return forecast.cash_bridge(env)
        return None

    def apply_special(self, env, forecast, special):
        result = sotp_segments(forecast, special, '分部 SOTP：品牌中药/化药/天然饮品正常化净利×PE＋医药商业净利×PE；商业板块占营收约 73%，不给品牌 PE')
        if result is not None:
            return result
        return forecast if forecast else None

    def legacy_method(self, ctx, lines, items):
        lines.extend(['', '中药采用三年与五年每股 FCF 中位数按 70%／30% 混合，再作永续增长折现。历史 PE/PB 用于观察。白云山默认沿用现金锚，分部 SOTP 仅在专项数据齐全时启用。'])

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            code = stock['code']
            if code == '000538.SZ':
                assert inputs.get('method') == 'cash_bridge', code
                assert inputs.get('cash_balance') is not None, code
            elif code == '600332.SH':
                if inputs:
                    assert inputs.get('method') == 'segments_pe', code
                    assert len(inputs.get('segments_values') or []) == 3, code
                    assert inputs['anchor'] == inputs['segments_values'][1], code
                    assert inputs.get('partial') is True, code
                else:
                    assert stock.get('val_normal') is not None, code
            else:
                assert not inputs, code
