import common
import forecast
from base import IndustryModel
from datetime import date


class ElectricPower(IndustryModel):
    sector = '电力'
    family = 'cash'
    method = '可分配现金流 DCF（扣非/现金代理）'

    def inputs(self, stock, profile, asof, conflict_review=False):
        earnings = stock['adj']
        recent = stock.get('adj3annual')
        fcf = stock.get('fcf')
        cash_midcycle = common.annual_years(stock, 'fcf')
        if stock.get('cash_parent_share') is not None:
            attribution = stock['cash_parent_share']
            if fcf is not None:
                fcf *= attribution
            if cash_midcycle is not None:
                cash_midcycle *= attribution
        conversion = profile['conversion']
        normalized_earnings = common.mix((earnings, 45), (recent, 55))
        normal = common.mix((cash_midcycle, 70), (
            normalized_earnings * conversion if normalized_earnings is not None else None, 30))
        start = fcf
        limitation = '经营现金流减资本开支，融资和维持性投资待验证'
        track = stock.get('valuation_track', stock['track'])
        if common.positive(normalized_earnings):
            earnings_proxy = normalized_earnings * conversion
            if track == '核电运营':
                normal = common.mix((cash_midcycle if common.positive(cash_midcycle) else None, 45), (earnings_proxy, 55))
                start = max(fcf, -2 * normal) if fcf is not None else None
                limitation = '核电建设期实际现金流承压；运营利润提供正常化代理，须核对投产与偿债'
            elif track == '火电及综合发电':
                normal = common.mix((cash_midcycle if common.positive(cash_midcycle) else None, 40), (earnings_proxy, 60))
                start = max(fcf, -2 * normal) if fcf is not None else None
                limitation = '火电用扣非与可用现金流估计；查煤电价差、利用小时以及环保支出'
            elif stock['code'] == '600674.SH':
                normal = earnings_proxy
                start = earnings_proxy * .65
                limitation = '参股电站投资收益代理；实际可分配现金由收到股利及债务决定'
        if not common.positive(normal):
            limitation = '当前财务不足以确定持续现金流，待复核资产及负债'
        return start, normal, None, limitation

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            assert stock['val_start'] is not None and stock['val_normal'] is not None, stock['code']
            if stock.get('valuation_track', stock['track']) == '核电运营':
                assert '核电' in stock['val_note'], stock['code']
            elif stock.get('valuation_track', stock['track']) == '火电及综合发电':
                assert '火电' in stock['val_note'], stock['code']


class Highway(IndustryModel):
    sector = '高速公路'
    family = 'toll'
    method = '有限期路产现金流'
    core_share = .69

    def inputs(self, stock, profile, asof, conflict_review=False):
        cfo = stock.get('cfo')
        maintenance = profile.get('maintenance_capex')
        if cfo is None or maintenance is None:
            return common.inputs_for(self, stock, profile, asof, conflict_review)
        normal = max(0.0, cfo - maintenance)
        expiry = date.fromisoformat(profile.get('core_expiry', '2032-06-30'))
        core_term = max(0, (expiry - date.fromisoformat(asof)).days / 365.25)
        share = profile.get('core_share', self.core_share)
        basis = profile.get('maintenance_basis', f'按 2025 年通行费收入的一定比例假设')
        note = (f'核心路产（沪宁、宁常、镇溧）收费期至 {expiry.isoformat()}；'
                f'股东现金流代理＝滚动经营现金流 {cfo:.2f} 亿−维持性资本开支 {maintenance:.1f} 亿={normal:.2f} 亿，'
                '未直接扣利息、还本、扩张资本开支或少数股东现金，是有限期情景而非逐路资产DCF；'
                f'维持性资本开支假设依据：{basis}；'
                f'核心路产收入占比 {share:.0%}（2025 通行费），其余路产按 {profile["horizon"]} 年收入加权期限情景')
        return normal, normal, core_term, note

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            assert stock['val_term'] is not None and 4 < stock['val_term'] < 7.5, stock['code']
            assert stock['val_start'] is not None and stock['val_normal'] is not None, stock['code']
            assert '维持性资本开支' in stock['val_note'] and '核心路产' in stock['val_note'], stock['code']


class Shipping(IndustryModel):
    sector = '航运'
    family = 'cycle'
    method = '中远海能：正常化 EV/EBITDA（油运周期）'
    forecast_sectors = ('航运',)
    legacy_range = (0.09, 0.125)

    def forecast(self, env):
        result = forecast.enterprise(env)
        bps = env.stock.get('bps')
        if env.track in ('油运', '干散货') and bps and bps > 0:
            result['note'] += (f'；每股账面净资产 {bps:.2f} 元供 PB 对照。'
                               '船队 NAV 尚需逐船市价、租约与净债务，估值采用中周期 FCFF。')
        return result

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            if inputs.get('method') == 'ev_ebitda':
                assert stock['code'] in ('600026.SH', '600428.SH'), stock['code']
                assert len(inputs.get('cases') or []) == 3 and inputs.get('ebitda', 0) > 0, stock['code']
                continue
            assert inputs.get('method') == 'enterprise', stock['code']
            assert inputs.get('anchor') is not None and inputs.get('bridge') is not None, stock['code']
            if stock.get('track') in ('油运', '干散货'):
                assert 'nav_floor' not in inputs, stock['code']


class Telecom(IndustryModel):
    sector = '通信'
    family = 'cash'
    method = '资本开支后经营现金流 DCF'

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            assert not stock.get('forecast_inputs'), stock['code']
            assert stock['val_normal'] is not None, stock['code']
