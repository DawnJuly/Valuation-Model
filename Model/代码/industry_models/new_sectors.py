"""Industry rules for nonferrous metals, securities, apparel, energy equipment and ports."""
from . import forecast
from .base import IndustryModel
from .common import positive, sotp_segments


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
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            assert not inputs, stock['code']
            assert stock['track'] in NONFERROUS, stock['code']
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


class Apparel(IndustryModel):
    """Brand-apparel FCF anchor; Yageer is valued through segment SOTP."""

    sector = '服装'
    family = 'cash'
    roe_cap = .18
    method = '经营现金流 DCF／品牌服饰正常化盈利'
    forecast_sectors = ()
    legacy_range = (.095, .13)
    special_without_forecast = True

    def inputs(self, stock, profile, asof, conflict_review=False):
        start, normal, core_term, note = super().inputs(stock, profile, asof, conflict_review)
        if stock['code'] == '600398.SH':
            note = ('品牌服饰现金正常化：FCF 中位 70%＋扣非 30%；分红率约 91%，高分红依赖营运资金与供应商账期，'
                    '故以 FCF 而不以净利为现金锚')
        elif stock['code'] == '600177.SH':
            note = ('合并口径：时尚、地产与投资未分拆，FCF 受投资与地产波动；投资归母（宁波银行权益法）不以经营现金回流，'
                    '待专项 SOTP')
        return start, normal, core_term, note

    def apply_special(self, env, forecast, special):
        result = sotp_segments(forecast, special, '分部 SOTP：时尚正常化净利×PE＋投资（宁波银行等股权与金融资产）×PE＋地产；缺资产负债表字段时按利润法并标 partial')
        if result is not None:
            return result
        return forecast or None

    def quality_note(self, ctx, lines, items):
        lines.extend(['', '### 品牌服饰现金流正常化与 SOTP', '',
                      '海澜之家以三年与五年 FCF 中位数的 70%／30% 混合，再与扣非正常化盈利的 30% 加权（FCF 中位 70%＋扣非 30%），起点用 2025 年 FCF；分红率约 91% 且高分红依赖营运资金与供应商账期，故以 FCF 而非净利为现金锚。雅戈尔时尚、地产与投资未分拆时合并现金流失真，按专项分部 SOTP 估值并标 partial；缺投资/地产资产负债表字段时不硬撑。', ''])
        rows = []
        for stock in items:
            rows.append([ctx.small(stock), ctx.n(stock.get('val_start'), 1), ctx.n(stock.get('val_normal'), 1),
                         ctx.n(stock.get('val_central'), 2), ctx.n(stock.get('price'), 2),
                         '估值待复核' if stock.get('val_partial') else ('分歧' if stock.get('valuation_disagreement') else '—')])
        ctx.table(['公司', '起点 FCF 亿元', '正常化现金利润 亿元', '中性价 元', '现价 元', '状态'], rows, lines)
        rows = []
        for stock in items:
            f = stock.get('forecast_inputs') or {}
            for detail in f.get('segment_detail') or []:
                rows.append([ctx.small(stock), detail['name'], ctx.n(detail['values'][0], 1), ctx.n(detail['values'][1], 1),
                             ctx.n(detail['values'][2], 1)])
        if rows:
            lines.extend(['', '雅戈尔分部 SOTP（亿元，低／中／高；折回并除股本后为情景价）：'])
            ctx.table(['公司', '分部', '低 亿元', '中 亿元', '高 亿元'], rows, lines)
        lines.append('')

    def audit(self, ctx):
        codes = {stock['code'] for stock in ctx.sector(self.sector)}
        for stock in ctx.sector(self.sector):
            code = stock['code']
            inputs = stock.get('forecast_inputs') or {}
            if code == '600177.SH':
                if inputs:
                    special = (ctx.data.get('special_valuation') or {}).get(code) or {}
                    assert inputs.get('method') == 'segments_pe', code
                    assert len(inputs.get('segments_values') or []) == 3, code
                    assert inputs.get('partial') == bool(special.get('data_missing')), code
                    assert inputs['anchor'] == inputs['segments_values'][1], code
                else:
                    assert stock.get('val_normal') is not None, code
            else:
                assert not inputs, code
                assert stock.get('val_normal') is not None, code
        if '600398.SH' in codes:
            assert any(stock['code'] == '600398.SH' for stock in ctx.sector(self.sector))


class EnergyEquipment(IndustryModel):
    """Coal-machinery cycle normalisation; Zhongchuang Zhiling is valued through SOTP."""

    sector = '能源及重型设备'
    family = 'cycle'
    roe_cap = .18
    method = '正常化营业利润 FCFF（煤机周期＋汽零分部）'
    forecast_sectors = ('能源及重型设备',)
    legacy_range = (.09, .12)

    def forecast(self, env):
        result = forecast.enterprise(env)
        if env.code == '601717.SH':
            result['note'] = result['note'] + '；合并口径含煤机、汽车零部件与工业智能，煤机周期正常化后按整体 FCFF 估算；有专项时改用分部 SOTP。'
        return result

    def apply_special(self, env, forecast, special):
        result = sotp_segments(forecast, special, '分部 SOTP：煤机正常化净利×8–10x＋汽车零部件×10–14x＋工业智能及其他；煤机周期正常化后按整体 FCFF 估算')
        if result is not None:
            return result
        return forecast or None

    def valuation_detail(self, ctx, lines, items):
        lines.extend(['', '### 煤机周期正常化与分部 SOTP', '',
                      '煤机是资本品周期（订单—交付—更新）：2025 年原煤产量 48.3 亿吨（+1.2%）创新高，但煤炭开采洗选利润 -41.8%、液压支架产能利用率由 111.6% 降至 91.7%，2026 年煤企资本开支与订单承压。中创智领合并口径含煤机、汽车零部件与工业智能；煤机正常化净利 25–31 亿元、PE 8–10 倍，汽零净利 3.82 亿元（+48.63%）、PE 10–14 倍，工业智能及其他为残差。', ''])
        segment_rows, plain_rows = [], []
        for stock in items:
            f = stock.get('forecast_inputs') or {}
            detail = f.get('segment_detail') or []
            if detail:
                for d in detail:
                    segment_rows.append([ctx.small(stock), d['name'], ctx.n(d['values'][0], 1), ctx.n(d['values'][1], 1),
                                         ctx.n(d['values'][2], 1)])
            else:
                plain_rows.append([ctx.small(stock), ctx.p(stock.get('val_start')), ctx.p(stock.get('val_normal')),
                                   ctx.n(stock.get('val_central'), 2), ctx.n(stock.get('price'), 2)])
        if segment_rows:
            ctx.table(['公司', '分部', '低 亿元', '中 亿元', '高 亿元'], segment_rows, lines)
        if plain_rows:
            ctx.table(['公司', '起点经营利润率', '正常化经营利润率', '中性价 元', '现价 元'], plain_rows, lines)
        lines.append('')

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            code = stock['code']
            if inputs.get('method') == 'segments_pe':
                special = (ctx.data.get('special_valuation') or {}).get(code) or {}
                assert len(inputs.get('segments_values') or []) == 3, code
                assert inputs.get('partial') == bool(special.get('data_missing')), code
                assert inputs['anchor'] == inputs['segments_values'][1], code
            else:
                assert inputs.get('method') == 'enterprise', code
                assert inputs.get('anchor') is not None and inputs.get('bridge') is not None, code


class Ports(IndustryModel):
    """Port main-business FCFF plus an investment-portfolio add-on."""

    sector = '港口'
    family = 'cash'
    roe_cap = .15
    method = '正常化营业利润 FCFF＋投资组合'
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
                      '港口主业按正常化营业利润 FCFF 估值（营业利润已剔除投资净收益与公允价值变动），再按长期股权投资及其他权益工具投资账面价值的 0.70／0.85／1.00 情景加回投资组合；投资收益不进入永续现金流。上港集团 2025 年投资净收益约 78.5 亿元（其中联营企业约 76.8 亿元），含上海银行 8.57% 股权与邮储银行等；青岛港 2025 年投资净收益约 15.4 亿元。专项 SOTP 启用时按分部利润法并标 partial。', ''])
        rows = []
        for stock in items:
            f = stock.get('forecast_inputs') or {}
            inv = f.get('investment_value') or []
            shares = stock.get('shares') or 0
            mid_ps = inv[1] / shares if len(inv) == 3 and shares else None
            central = stock.get('val_central')
            rows.append([ctx.small(stock), ctx.p(stock.get('val_start')), ctx.p(stock.get('val_normal')),
                         '／'.join(ctx.n(value, 0) for value in inv) if inv else '—',
                         ctx.n(stock.get('val_central'), 2), ctx.n(stock.get('price'), 2),
                         ctx.p(mid_ps / central) if mid_ps is not None and central else '—',
                         '估值待复核' if stock.get('val_partial') else ('分歧' if stock.get('valuation_disagreement') else '—')])
        ctx.table(['公司', '起点经营利润率', '正常化经营利润率', '投资组合 低／中／高 亿元', '中性价 元', '现价 元', '投资组合占中性价', '状态'], rows, lines)
        lines.append('')

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            code = stock['code']
            if inputs.get('method') == 'segments_pe':
                special = (ctx.data.get('special_valuation') or {}).get(code) or {}
                assert len(inputs.get('segments_values') or []) == 3, code
                assert inputs.get('partial') == bool(special.get('data_missing')), code
                assert inputs['anchor'] == inputs['segments_values'][1], code
            else:
                assert inputs.get('method') == 'enterprise', code
                assert inputs.get('anchor') is not None and inputs.get('bridge') is not None, code
                assert len(inputs.get('investment_value') or []) == 3, code
