"""Industry rules for nonferrous metals, securities, apparel, energy equipment and ports."""
import forecast
from base import IndustryModel
from common import positive, sotp_segments


INVESTMENT_BASE = (.70, .85, 1.00)

NONFERROUS = {
    '金': (.87, .72, '2025 年金均价 3,431 美元/盎司高于中周期 2,800–3,200 美元，2025 年扣非按 0.87 折回；采矿为主'),
    '铜': (1.00, .74, '2025 年 LME 铜均价 9,945 美元/吨处于中周期 9,500–10,000 美元；需拆分矿产铜与冶炼加工'),
    '铝': (1.00, .76, '2025 年 A00 铝均价 20,700 元/吨处于中周期 20,500–21,500 元；氧化铝成本红利不永续'),
    '稀土': (1.00, .72, '2025 年氧化镨钕均价 48.95 万元/吨处于中周期 48–50 万元；不按 60 万元/吨以上外推'),
    '钴': (1.00, .68, '2025 年 MB 钴均价 16.08 美元/磅处于中周期 16–18 美元'),
    '锂': (1.00, .64, '碳酸锂中周期 8–10 万元/吨（2025 年均价 7.55 万元处于底部、2026 年回升）；2025 年与 2026 TTM 扣非各半近似中周期，再乘 0.64，不按 2026 高价永续'),
}

SECURITIES_CAP = {'综合券商': .095, '互联网券商': .13}


def _annual_finance_row(stock, year):
    for row in stock.get('annual_finance') or []:
        if row.get('year') == year:
            return row
    return {}


def _normalised_base(stock, track):
    """Normalised earnings base (亿元) and its description.

    General metals: 2025 annual deducted profit (2025 average prices are close to
    mid-cycle). Lithium: half 2025 annual + half 2026 TTM because 2025 was the
    price bottom and 2026 TTM the rebound; the blend approximates the 8-10万元/吨
    mid-cycle. Hongqiao: 2025 attributable profit (2025 deducted profit is a
    restructuring accounting figure and not comparable).
    """
    annual = _annual_finance_row(stock, 2025).get('adj')
    ttm = stock.get('adj_ttm')
    if ttm is None:
        ttm = stock.get('adj')
    if track == '锂':
        if annual is None or ttm is None:
            return None, '锂业周期锚缺少年度或滚动扣非利润'
        return .5 * (annual + ttm), f'2025 年扣非 {annual:.1f} 亿元与 2026 TTM 扣非 {ttm:.1f} 亿元各半'
    if stock['code'] == '002379.SZ':
        annual_parent = stock.get('annual_parent_2025') or _annual_finance_row(stock, 2025).get('parent')
        if positive(annual_parent):
            return annual_parent, f'2025 年归母 {annual_parent:.1f} 亿元'
        if positive(ttm):
            return ttm, f'2025 年归母缺失，暂以 2026 TTM 扣非 {ttm:.1f} 亿元'
        return stock.get('parent'), '2025 年归母缺失，暂以 TTM 归母'
    if annual is not None and annual > 0:
        return annual, f'2025 年扣非 {annual:.1f} 亿元'
    if ttm is None:
        return None, '年度与滚动利润不足以确定正常化基数'
    return ttm, f'2025 年扣非缺失或非正，暂以滚动扣非 {ttm:.1f} 亿元'


def _investment_value(env):
    base = env.cash_or_debt('long_term_equity_investment') + env.cash_or_debt('other_equity_tools_investment')
    if base <= 0:
        return None, ''
    values = [round(base * factor, 2) for factor in INVESTMENT_BASE]
    note = f'长期股权投资及其他权益工具投资账面 {base:.1f} 亿元按 0.70/0.85/1.00 情景折价加回'
    return values, note


class NonFerrousMetals(IndustryModel):
    """Commodity-price normalisation by track, cash conversion and miner/smelter spread."""

    sector = '有色金属'
    family = 'cycle'
    roe_cap = .20
    method = '正常化归母盈利折现（分品种中周期价格锚）'
    forecast_sectors = ()
    legacy_range = (.085, .115)

    def inputs(self, stock, profile, asof, conflict_review=False):
        track = stock.get('track') if stock.get('track') in NONFERROUS else stock.get('valuation_track')
        rule = NONFERROUS.get(track)
        if rule is None:
            return super().inputs(stock, profile, asof, conflict_review)
        price_factor, conversion, basis = rule
        base, base_note = _normalised_base(stock, track)
        if not positive(base):
            return None, None, None, basis + '；' + base_note + '；缺少正的正常化盈利，待复核'
        anchor = base * price_factor
        normal = anchor * conversion
        start = min(base, 1.5 * anchor) * conversion
        fcf = stock.get('fcf')
        share = stock.get('cash_parent_share')
        if positive(fcf) and positive(share):
            start = min(start, fcf * share)
        start = max(-2 * normal, min(1.5 * normal, start))
        factor_note = f' × 价格折回 {price_factor:.2f}' if price_factor != 1.0 else ''
        note = (f'分品种中周期价格锚：{basis}；{base_note}{factor_note}，正常化盈利 {anchor:.1f} 亿元，'
                f'× 现金转化率 {conversion:.0%} = 正常化现金利润 {normal:.1f} 亿元；起点现金利润 {start:.1f} 亿元。'
                '正的归母现金流代理可限制起点；负现金流尚需区分扩产与维持性支出；采矿和冶炼未分部建模')
        return start, normal, None, note

    def valuation_detail(self, ctx, lines, items):
        lines.extend(['', '### 分品种中周期价格锚与正常化盈利', '',
                      '有色金属按品种区分中周期价格锚：2025 年年度均价接近中周期（金 3,431 美元/盎司高于 2,800–3,200 美元、铜 9,945 美元/吨、铝 20,700 元/吨、氧化镨钕 48.95 万元/吨、钴 16.08 美元/磅），故正常化基数一般取 2025 年扣非：金按 0.87 折回；锂取 2025 年扣非与 2026 TTM 扣非各半（2025 为锂价底部、2026 为回升后 TTM，各半近似中周期 8–10 万元/吨）；宏桥控股取 2025 年归母（2025 年扣非为重组口径 -3.7 亿元，不可比）；再乘品种现金转化率（金 .72／铜 .74／铝 .76／稀土 .72／钴 .68／锂 .64）。按归母盈利估算股东现金流，采矿和冶炼未分部建模。', ''])
        rows = []
        for stock in items:
            track = stock.get('track') if stock.get('track') in NONFERROUS else stock.get('valuation_track')
            base = _normalised_base(stock, track)[0] if track in NONFERROUS else None
            rows.append([ctx.small(stock), stock['track'], ctx.n(base, 1), ctx.n(stock.get('val_start'), 1),
                         ctx.n(stock.get('val_normal'), 1), ctx.n(stock.get('val_central'), 2), ctx.n(stock.get('price'), 2),
                         '估值待复核' if stock.get('val_partial') else ('分歧' if stock.get('valuation_disagreement') else '—')])
        ctx.table(['公司', '品种', '正常化基数 亿元', '起点现金利润 亿元', '正常化现金利润 亿元', '中性价 元', '现价 元', '状态'], rows, lines)
        lines.append('')

    def audit(self, ctx):
        relative = {'002460.SZ': 'normalized_pe', '600111.SH': 'ev_ebitda', '000831.SZ': 'ev_ebitda'}
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            assert stock['track'] in NONFERROUS, stock['code']
            if stock['code'] in relative:
                assert inputs.get('method') == relative[stock['code']], stock['code']
                assert len(inputs.get('cases') or []) == 3, stock['code']
                assert all(stock.get(k) is not None for k in ('val_stress', 'val_central', 'val_recovery')), stock['code']
                continue
            assert not inputs, stock['code']
            assert stock.get('val_normal') is not None and stock.get('val_start') is not None, stock['code']
            assert '分品种中周期价格锚' in (stock.get('val_note') or ''), stock['code']


class Securities(IndustryModel):
    """PB-ROE residual income with normalised ROE caps by business model."""

    sector = '证券'
    family = 'roy'
    roe_cap = .16
    method = '剩余收益（PB-ROE，正常化 ROE）'
    forecast_sectors = ()
    legacy_range = (.09, .125)

    def inputs(self, stock, profile, asof, conflict_review=False):
        track = stock.get('track') or stock.get('valuation_track')
        cap = SECURITIES_CAP.get(track) or SECURITIES_CAP.get(stock.get('valuation_track')) or .095
        current = stock.get('roe')
        anchor = stock.get('roe_anchor') or current
        if not positive(anchor):
            return None, None, None, '正常化 ROE 缺失，待核验净资产与扣非利润'
        normal = min(anchor, cap)
        start = min(current, cap) if positive(current) else normal
        note = (f'PB-ROE 剩余收益：正常化 ROE 取 {normal:.1%}（{track} 上限 {cap:.1%}；当前（TTM）ROE {current:.1%}、'
                f'三年/五年锚 {anchor:.1%}），起点 ROE {start:.1%}；2025 年成交额与两融为高基数，不预测成交量与投资收益周期')
        if stock['code'] == '601211.SH':
            note += ('；国泰海通 2025 年归母含合并海通一次性项（278.09 亿元；扣非 213.88 亿元），'
                     '正常化 ROE 取三年/五年中位锚并封顶，不采用一次性收益')
        if (current and current > cap) or anchor > cap:
            binding = []
            if current and current > cap:
                binding.append(f'起点由TTM {current:.1%}压到{start:.1%}')
            if anchor > cap:
                binding.append(f'锚由{anchor:.1%}压到{normal:.1%}')
            note += '；正常化上限生效（'+ '、'.join(binding) +'），高ROE能否持续是主要分歧'
        return start, normal, None, note

    def quality_note(self, ctx, lines, items):
        lines.extend(['', '### 正常化 ROE 与 PB-ROE 剩余收益', '',
                      '证券以 PB-ROE 剩余收益为主口径：正常化 ROE 封顶综合券商 9.5%、互联网券商 13.0%，起点 ROE 取当前（TTM）ROE（封顶），账面按留存收益复利增长；2025 年日均股基成交额 2.05 万亿元（+70%）、两融均值 2.08 万亿元（+33%）为高基数，不预测成交量与自营投资收益周期。国泰海通 2025 年归母含合并海通一次性项（278.09 亿元；扣非 213.88 亿元），正常化 ROE 以三年/五年中位锚为准并封顶，不采用一次性收益。东财当前 PB 与 ROE 隐含的成长预期高于正常化假设，若现价明显高于模型中性值以分歧提示呈现，不调参迎合。', ''])
        rows = []
        for stock in items:
            cap = SECURITIES_CAP.get(stock.get('track')) or .095
            rows.append([ctx.small(stock), stock.get('track'), ctx.p(stock.get('roe')), ctx.p(stock.get('roe_anchor')), ctx.p(cap),
                         ctx.p(stock.get('val_normal')), ctx.p(stock.get('val_start')), ctx.n(stock.get('pb'), 2),
                         ctx.n(stock.get('val_central'), 2), ctx.n(stock.get('price'), 2),
                         '估值待复核' if stock.get('val_partial') else ('分歧' if stock.get('valuation_disagreement') else '—')])
        ctx.table(['公司', '赛道', '当前（TTM）ROE', '三年/五年锚', '上限', '正常化 ROE', '起点 ROE', 'PB', '中性价 元', '现价 元', '状态'], rows, lines)
        lines.append('')

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            assert not (stock.get('forecast_inputs') or {}), stock['code']
            assert stock.get('val_start') is not None and stock.get('val_normal') is not None, stock['code']
            cap = SECURITIES_CAP.get(stock.get('track')) or .095
            assert stock['val_normal'] <= cap + 1e-9, stock['code']
            assert 'PB-ROE' in (stock.get('val_note') or ''), stock['code']






class Ports(IndustryModel):
    """Port main-business FCFF plus an investment-portfolio add-on."""

    sector = '港口'
    family = 'cash'
    roe_cap = .15
    method = '上港集团：核心经营 PE＋股权投资 NAV；青岛港：正常化营业利润 FCFF＋投资组合'
    forecast_sectors = ('港口',)
    legacy_range = (.085, .115)

    def forecast(self, env):
        result = forecast.enterprise(env)
        values, investment_note = _investment_value(env)
        if values:
            result['investment_value'] = values
            result['note'] = (result['note'] + '；港口主业按正常化营业利润 FCFF 估值（营业利润已剔除投资净收益与公允价值变动）；'
                              f'另加{investment_note}，投资收益不进入永续现金流。')
        return result

    def apply_special(self, env, forecast, special):
        result = sotp_segments(forecast, special, '分部 SOTP：港口主业正常化净利×11–13x＋银行/金融股权＋其他非经营净资产')
        if result is not None:
            return result
        if forecast and special.get('investment_value'):
            values = list(special['investment_value'])
            if len(values) == 3:
                base = dict(forecast)
                base['investment_value'] = values
                base['note'] = base.get('note', '') + '；专项投资组合情景：' + '/'.join(f'{value:.0f}' for value in values) + ' 亿元。'
                if special.get('source'):
                    base['source'] = special['source']
                return base
        return forecast or None

    def quality_note(self, ctx, lines, items):
        lines.extend(['', '### 港口主业 FCFF 与投资组合加回', '',
                      '青岛港按正常化营业利润 FCFF 估值（营业利润已剔除投资净收益与公允价值变动），再按长期股权投资及其他权益工具投资账面价值的 0.70／0.85／1.00 情景加回投资组合；投资收益不进入永续现金流。'
                      '上港集团为核心经营PE＋股权投资组合NAV：先按正常化核心利润率计算税后核心归母（已剔除投资净收益和公允价值变动），给10／12／14倍，再加长期股权投资账面价值的0.55／0.70／0.85倍。两段避免重复计价，但投资账面价值与可回收价值、核心利润率正常化仍是主要不确定性。', ''])
        rows = []
        for stock in items:
            f = stock.get('forecast_inputs') or {}
            if f.get('method') == 'sotp_core_investments':
                rows.append([ctx.small(stock), '核心经营PE＋股权投资NAV',
                             ctx.n(f.get('core_profit'), 1), ctx.n(f.get('equity_investments'), 1),
                             ctx.n(stock.get('val_central'), 2), ctx.n(stock.get('price'), 2),
                             '分歧' if stock.get('valuation_disagreement') else '—'])
            else:
                inv = f.get('investment_value') or []
                rows.append([ctx.small(stock), '港口主业FCFF＋投资组合', ctx.n(stock.get('val_normal'), 1),
                             '／'.join(ctx.n(value, 0) for value in inv) if inv else '—',
                             ctx.n(stock.get('val_central'), 2), ctx.n(stock.get('price'), 2),
                             '分歧' if stock.get('valuation_disagreement') else '—'])
        ctx.table(['公司', '方法', '正常化利润率或核心归母亿元', '股权投资账面或组合中值亿元', '中性价 元', '现价 元', '状态'], rows, lines)
        lines.append('')

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            code = stock['code']
            method = inputs.get('method')
            if method == 'sotp_core_investments':
                assert code == '600018.SH', code
                assert len(inputs.get('cases') or []) == 3, code
                assert stock.get('val_partial') is False, code
            elif method == 'enterprise':
                assert inputs.get('anchor') is not None and inputs.get('bridge') is not None, code
                if code == '601298.SH':
                    assert len(inputs.get('investment_value') or []) == 3, code
            else:
                raise AssertionError((code, method))
