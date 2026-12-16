"""银行：剩余收益 PB 与资本／不良／拨备缓冲。"""
from .base import IndustryModel
from . import common


class Model(IndustryModel):
    sector = '银行'
    family = 'roy'
    roe_cap = 0.17
    method = '剩余收益'

    def inputs(self, stock, profile, asof, conflict_review=False):
        start = stock['roe']
        normal = common.mix((start, 65), (stock['roe3'], 35))
        limitation = '普通股净资产；同花顺归母 ROE 为代理，核对优先分派与信用成本'
        recent = [record['roe'] for record in stock['annual_finance'][:3]]
        if (conflict_review and len(recent) == 3 and all(value is not None for value in recent)
                and start is not None and recent[0] < recent[1] < recent[2] and start < recent[1]):
            normal = common.mix((start, 85), (recent[0], 15))
            limitation = '三份年报 ROE 逐年走低且滚动 ROE 仍低于前两年，用滚动 ROE 和最近年报加权'
        return start, normal, None, limitation

    def score_rules(self):
        return {'roe_cap': self.roe_cap,
                'bank_buffer': {'capital': [0.08, 0.16], 'npl': [0.004, 0.025],
                                'provision': [1.5, 3.0], 'weights': [0.4, 0.4, 0.2]},
                'insurance': None}

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            capital, npl, provision = (stock.get(key) for key in ('capital', 'npl', 'provision'))
            assert capital is not None and 0 < capital < 1, stock['code']
            assert npl is not None and 0 < npl < 0.1, stock['code']
            assert provision is not None and 0 < provision < 10, stock['code']
            expected = common.bank_factor2(self, capital, npl, provision)
            assert abs(stock['factor2'] - expected) < 1e-6, (stock['code'], 'factor2', stock['factor2'], expected)

    def quality_note(self, ctx, lines, items):
        lines.append('银行优先看息差、信用风险与资本空间。经营现金流同时受存贷款及金融交易变动影响。')
        ctx.table(['公司', '净息差或净利息收益率', '核心一级资本充足率', '不良贷款率', '拨备覆盖率', '监管指标公告'],
                  ([ctx.small(s), ctx.p(s['nim'], 2), ctx.p(s['capital'], 2), ctx.p(s['npl'], 2), ctx.p(s['provision'], 1),
                    ctx.web('三季报', s['bank_url'])] for s in items), lines)
