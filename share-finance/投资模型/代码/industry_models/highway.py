"""高速公路：有限期路产现金流（FCFE 代理）。"""
from datetime import date

from . import common
from .base import IndustryModel


class Model(IndustryModel):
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
        note = (f'核心路产（沪宁、宁常、镇溧）收费期至 {expiry.isoformat()}；'
                f'FCFE 代理=滚动经营现金流 {cfo:.2f} 亿−维持性资本开支 {maintenance:.1f} 亿={normal:.2f} 亿；'
                f'核心路产收入占比 {share:.0%}（2025 通行费），其余路产按 {profile["horizon"]} 年收入加权期限情景')
        return normal, normal, core_term, note

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            assert stock['val_term'] is not None and 4 < stock['val_term'] < 7.5, stock['code']
            assert stock['val_start'] is not None and stock['val_normal'] is not None, stock['code']
            assert '维持性资本开支' in stock['val_note'] and '核心路产' in stock['val_note'], stock['code']
