import common
from base import IndustryModel


# 仅这些经逐家年报核对代码允许启用 ROE 口径复核；不再把整份配置字典当作全局开关。
BANK_ROE_REVIEW_CODES = frozenset({
    '000001.SZ', '600036.SH', '600919.SH', '601166.SH',
    '601288.SH', '601328.SH', '601398.SH', '601658.SH',
    '601939.SH', '601988.SH', '601998.SH',
})


class Banks(IndustryModel):
    sector = '银行'
    family = 'roy'
    roe_cap = 0.17
    method = '剩余收益'

    def inputs(self, stock, profile, asof, conflict_review=False):
        start = stock['roe']
        normal = common.mix((start, 65), (stock['roe3'], 35))
        limitation = '普通股净资产；同花顺归母 ROE 为代理，核对优先分派与信用成本'
        recent = [record['roe'] for record in stock['annual_finance'][:3]]
        if (stock['code'] in BANK_ROE_REVIEW_CODES and len(recent) == 3 and all(value is not None for value in recent)
                and start is not None and recent[0] < recent[1] < recent[2] and start < recent[1]):
            normal = common.mix((start, 85), (recent[0], 15))
            limitation = '近三年年报 ROE 逐年走低且最新滚动 ROE 低于上一年年报，用滚动 ROE 和最近年报加权'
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
        lines.append('银行优先看息差、信用风险与资本空间。经营现金流同时受存贷款及金融交易变动影响。正常化ROE通常取TTM 65%、三年均值35%；对近三年年报ROE逐年下降且TTM低于上一年年报的11家指定银行，取TTM 85%、最近年报15%，避免把下行周期简单平均成稳态。')
        ctx.table(['公司', '净息差或净利息收益率', '核心一级资本充足率', '不良贷款率', '拨备覆盖率', '监管指标公告'],
                  ([ctx.small(s), ctx.p(s['nim'], 2), ctx.p(s['capital'], 2), ctx.p(s['npl'], 2), ctx.p(s['provision'], 1),
                    ctx.web('三季报', s['bank_url'])] for s in items), lines)


class Insurance(IndustryModel):
    sector = '保险'
    family = 'roy'
    roe_cap = 0.20
    method = 'P/EV 主估值＋剩余收益交叉'

    def inputs(self, stock, profile, asof, conflict_review=False):
        return stock['roe'], stock['roe_anchor'], None, '剩余收益代理；寿险 P/EV 与 NBV 同口径后交叉核验'

    def score_rules(self):
        return {'roe_cap': self.roe_cap, 'bank_buffer': None, 'insurance': {'range': [1.0, 2.5]}}

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            solvency = stock.get('f2_solvency')
            assert solvency is not None and 1.0 <= solvency <= 3.5, stock['code']
            assert stock.get('f2_solvency_entity'), stock['code']
            assert stock.get('f2_solvency_date') == ctx.data['periods']['solvency'], stock['code']
            expected = common.insurance_factor2(self, solvency)
            assert abs(stock['factor2'] - expected) < 1e-6, (stock['code'], 'factor2', stock['factor2'], expected)

    def after_valuation(self, ctx, lines, items):
        ev = ctx.data.get('insurance_ev', {})
        lines.extend(['主估值为 P/EV：按2026H1 NBV同比与NBV利润率各给0/1/2分，目标倍数中值＝0.55＋0.10×合计分，三档±0.05倍。平安、国寿为A档0.80／0.85／0.90倍，新华、太保为C档0.60／0.65／0.70倍；倍数是透明规则，不是统计置信区间。EV停留于2026-06-30，未加至年末的时间价值；集团/寿险范围与NBVM派生代理限制横比。剩余收益（ROE 锚）仅作交叉，不参与计分。',
                      '对照使用同范围上市主体内含价值。人保仅披露寿险和健康险子公司的 EV，不能与集团市值直接相除；该人身险EV仅作P/EV备忘，主模型仍以剩余收益区间列示。'])
        ctx.table(['公司', '内含价值 亿元', 'P/EV（现价）', 'EV 估值区间 元', '剩余收益交叉 元', '主体', '财报'],
                  ([ctx.small(s), ctx.n(ev[s['code']]['amount']), ctx.n(s['val_ev_multiple']),
                    ctx.interval(s['fair_plo'], s['fair_phi']),
                    ctx.interval(s.get('val_ri_lo'), s.get('val_ri_hi')),
                    ev[s['code']]['scope'], ctx.web(ev[s['code']]['period'], ev[s['code']]['source'])]
                   for s in items if s['code'] in ev), lines)
        for s in items:
            if s['code'] not in ev:
                lines.append(f'{s["name"]} 无同范围上市主体内含价值，采用剩余收益区间 {ctx.interval(s["fair_plo"], s["fair_phi"])} 元。')

    def quality_note(self, ctx, lines, items):
        lines.append(f'评分采用 {ctx.data["periods"]["solvency"]} 披露的综合偿付率。上市主体水平另列作比较。')
        ctx.table(['公司', '计分主体', '综合偿付能力', '上市主体参考', '财务缓冲分', '公告'],
                  ([ctx.small(s), s['f2_solvency_entity'], ctx.p(s['f2_solvency'], 2), ctx.p(s.get('f2_group_solvency'), 2),
                    ctx.n(s['factor2'], 1), ctx.web('偿付能力原文', s['f2_solvency_url'])] for s in items), lines)
        ctx.table(['公司', '综合偿付能力 母公司或单体', '寿险子公司偿付能力', '财险综合成本率', '保险净投资收益率', '寿险新业务价值', '新业务价值同比'],
                  ([ctx.small(s), ctx.p(s['pdf_solvency'], 2), ctx.p(s['life_solvency'], 2), ctx.p(s['combined'], 2), ctx.p(s['insurance_return'], 2),
                    ctx.n(s['pdf_nbv'], 1), ctx.p(s['pdf_nbv_yoy'])] for s in items), lines)
