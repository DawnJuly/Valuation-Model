"""保险：P/EV 主估值、剩余收益交叉与寿险偿付率。"""
from .base import IndustryModel
from . import common


class Model(IndustryModel):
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
        lines.extend(['主估值为 P/EV：目标 P/EV 0.55–0.95 倍 × 2026H1 内含价值；剩余收益（ROE 锚）作为交叉，不参与计分。',
                      '对照使用同范围上市主体内含价值。人保仅披露寿险和健康险子公司的 EV，集团市值对应的 P/EV 留空，以剩余收益区间列示。'])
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
