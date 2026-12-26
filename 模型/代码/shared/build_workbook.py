"""Build the compact Excel workbook from a model snapshot.

The workbook is a presentation layer: every value is a static result from the
current snapshot.  Model logic, parameter changes and validation live in the
Python modules next to this file; this module only lays out the key outputs in
seven visible sheets.
"""

from __future__ import annotations

import math
import unicodedata

from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


SHEETS = ('投资优先级', '行业估值', '企业估值', '红利质量', '两地定价', '权重', '说明')

FONT = 'Microsoft YaHei'
TITLE_FONT = Font(name=FONT, size=16, bold=True, color='1F3864')
META_FONT = Font(name=FONT, size=10, color='404040')
NOTE_FONT = Font(name=FONT, size=10, color='595959')
HEAD_FONT = Font(name=FONT, size=10, bold=True, color='FFFFFF')
BODY_FONT = Font(name=FONT, size=10, color='222222')
LINK_FONT = Font(name=FONT, size=10, color='1F4E78', underline='single')
SECTION_FONT = Font(name=FONT, size=11, bold=True, color='1F3864')
HEAD_FILL = PatternFill('solid', fgColor='1F4E78')
SECTION_FILL = PatternFill('solid', fgColor='DCE6F1')
THIN = Side(style='thin', color='D9E2F3')
LINE = Border(bottom=THIN)

STATUS_STYLES = {
    '已入选': ('E2EFDA', '375623'),
    '已入选（红利扣分）': ('FFF2CC', '7F6000'),
    '估值待复核': ('FFF2CC', '7F6000'),
    '红利质量待核': ('FFF2CC', '7F6000'),
    '达标': ('E2EFDA', '375623'),
    '未达标': ('FCE4D6', 'C00000'),
    '待核': ('FFF2CC', '7F6000'),
    '低于最低分': ('F2F2F2', '7F7F7F'),
    '超过行业名额': ('F2F2F2', '7F7F7F'),
    '低于最低分（红利扣分）': ('FCE4D6', 'C00000'),
    '超过行业名额（红利扣分）': ('FCE4D6', 'C00000'),
    '低于区间': ('E2EFDA', '375623'),
    '区间内': ('DDEBF7', '1F4E78'),
    '高于区间': ('FCE4D6', 'C65911'),
    '估值缺失': ('EDEDED', '595959'),
}


def _text_width(text):
    """Approximate Excel display width: CJK characters count as two units."""
    return sum(2 if unicodedata.east_asian_width(ch) in ('W', 'F') else 1
               for ch in str(text))


def _line_count(text, width):
    capacity = max(1.0, width * 0.92)
    return sum(max(1, math.ceil(_text_width(part) / capacity))
               for part in str(text).split('\n'))


def _fit_height(text, width, minimum=20, line_height=14.5, padding=8):
    return max(minimum, _line_count(text, width) * line_height + padding)


def _space(price, value):
    """Return value/price - 1, or a dash when the comparison is unavailable."""
    if price in (None, 0) or value is None:
        return '—'
    return value / price - 1


def _status_cf(ws, column, first_row, last_row, values):
    for value in values:
        fill, color = STATUS_STYLES[value]
        ws.conditional_formatting.add(
            f'{column}{first_row}:{column}{last_row}',
            CellIsRule(operator='equal', formula=[f'"{value}"'],
                       fill=PatternFill('solid', fgColor=fill),
                       font=Font(name=FONT, size=10, bold=True, color=color)),
        )


def _gap_cf(ws, column, first_row, last_row):
    """Positive space (price below the reference) green; negative space orange."""
    ws.conditional_formatting.add(
        f'{column}{first_row}:{column}{last_row}',
        CellIsRule(operator='greaterThan', formula=['0'],
                   font=Font(name=FONT, size=10, bold=True, color='2E7D32')),
    )
    ws.conditional_formatting.add(
        f'{column}{first_row}:{column}{last_row}',
        CellIsRule(operator='lessThan', formula=['0'],
                   font=Font(name=FONT, size=10, color='C65911')),
    )


def _cell(ws, row, col, value, font=BODY_FONT, fmt=None, wrap=False,
          align='left', fill=None):
    cell = ws.cell(row=row, column=col, value=value)
    cell.font = font
    cell.alignment = Alignment(horizontal=align, vertical='center', wrap_text=wrap)
    if fmt:
        cell.number_format = fmt
    if fill:
        cell.fill = fill
    return cell


def _data_sheet(ws, title, meta, note, headers, rows, widths, formats=None,
                wrap_cols=(), row_height=18, align_cols=None, links=None,
                freeze='A6', autofilter=False):
    """Write a title block, one header row and a static table starting on row 5."""
    count = len(headers)
    last_col = get_column_letter(count)
    ws.sheet_view.showGridLines = False
    ws.sheet_view.zoomScale = 90
    ws.merge_cells(f'A1:{last_col}1')
    _cell(ws, 1, 1, title, TITLE_FONT)
    ws.row_dimensions[1].height = 26
    ws.merge_cells(f'A2:{last_col}2')
    _cell(ws, 2, 1, meta, META_FONT)
    if note:
        ws.merge_cells(f'A3:{last_col}3')
        _cell(ws, 3, 1, note, NOTE_FONT, wrap=True)
        ws.row_dimensions[3].height = _fit_height(note, sum(widths), minimum=30)
    ws.row_dimensions[4].height = 6
    for index, label in enumerate(headers, 1):
        cell = _cell(ws, 5, index, label, HEAD_FONT, wrap=True, align='center', fill=HEAD_FILL)
        cell.border = LINE
    header_lines = max(_line_count(label, widths[i]) for i, label in enumerate(headers))
    ws.row_dimensions[5].height = max(32, header_lines * 14.5 + 16)
    formats = formats or [None] * count
    align_cols = align_cols or {}
    for r_index, values in enumerate(rows, 6):
        height = row_height
        for c_index, value in enumerate(values, 1):
            wrap = c_index in wrap_cols
            cell = _cell(
                ws, r_index, c_index, value,
                fmt=formats[c_index - 1],
                wrap=wrap,
                align=align_cols.get(c_index, 'left'),
            )
            cell.border = LINE
            if wrap:
                height = max(height, _fit_height(value, widths[c_index - 1], minimum=row_height))
        ws.row_dimensions[r_index].height = height
    for index, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(index)].width = width
    last_row = 5 + len(rows)
    ws.freeze_panes = freeze
    if autofilter:
        ws.auto_filter.ref = f'A5:{last_col}{last_row}'
    for r_index, c_index, url in links or []:
        cell = ws.cell(row=r_index, column=c_index)
        if url:
            cell.hyperlink = url
            cell.font = LINK_FONT
    return last_row


def _reason(stock, selection):
    if stock.get('selected'):
        return '已入选（红利扣分）' if stock.get('dividend_quality_label') == '未达标' else '已入选'
    if stock.get('val_partial') or stock.get('price_status') == '估值缺失':
        return '估值待复核'
    if stock.get('factor13') is None or stock.get('dividend_quality_label') == '待核':
        return '红利质量待核'
    penalty = '（红利扣分）' if stock.get('dividend_quality_label') == '未达标' else ''
    if stock['score'] < selection['min_score']:
        return '低于最低分' + penalty
    return '超过行业名额' + penalty


def _add_priority(wb, data):
    ws = wb.create_sheet('投资优先级')
    stocks = data['stocks']
    ordered = sorted(stocks, key=lambda s: s['full_rank'])
    selection = data['selection']
    headers = (
        '全样本名次', '公司', '证券代码', '行业', '最终得分', '基础分',
        '加分合计', '风险扣分', '行业名次', '入选状态', '收盘价 元',
        '中性价 元', '中性价空间', '估值状态',
    )
    rows = []
    for stock in ordered:
        bonus = (stock.get('bonus') or 0) + (stock.get('ah_bonus') or 0) \
            + (stock.get('buyback_bonus') or 0) + (stock.get('leader_bonus') or 0)
        rows.append((
            stock['full_rank'], stock['name'], stock['code'], stock['sector'],
            stock['score'], stock['score_base'], bonus, stock['penalty'],
            stock['rank'], _reason(stock, selection), stock['price'],
            stock['val_central_final'], _space(stock['price'], stock['val_central_final']),
            stock['price_status'],
        ))
    formats = ['0', None, None, None, '0.00', '0.00', '0.00', '0.00', '0',
               None, '0.00', '0.00', '0.0%', None]
    align = {i: 'center' for i in (1, 3, 9, 10, 14)}
    align.update({i: 'right' for i in (5, 6, 7, 8, 11, 12, 13)})
    last_row = _data_sheet(
        ws, '投资优先级：全样本', (
            f"数据日期：{data['asof']}　|　财务数据截至：{data['periods']['ttm']}　|　"
            f"样本：{len(stocks)} 家公司 / {len(data['sectors'])} 个行业　|　"
            f"入选：{sum(1 for s in stocks if s.get('selected'))} 家"
        ),
        '按全样本名次排序。最终得分 = 基础分 + 加分合计 − 风险扣分；入选还须同时满足红利质量非待核、最低分与行业名额。'
        '“中性价空间”= 中性价 ÷ 收盘价 − 1，正数表示现价低于中性价，负数表示现价高于中性价。'
        '红利质量未达标需扣最严一档8分，达标后仍可入选；待核不入选。绿色“已入选”为研究跟踪池，琥珀色为已入选但红利扣分，'
        '浅红为红利质量未达标且未入选，黄色为估值待复核或红利质量待核，灰色为其他未入选；未入选公司保留原因。'
        '完整因子与加分明细见模型快照和「模型/说明」。',
        headers, rows,
        [11, 13, 12, 13, 10, 10, 10, 10, 10, 25, 11, 11, 11, 13],
        formats, row_height=19, align_cols=align,
        freeze='C6', autofilter=True,
    )
    _status_cf(ws, 'J', 6, last_row,
               ('已入选', '已入选（红利扣分）', '估值待复核', '红利质量待核',
                '低于最低分', '超过行业名额', '低于最低分（红利扣分）', '超过行业名额（红利扣分）'))
    _gap_cf(ws, 'M', 6, last_row)


def _add_industries(wb, data):
    from refresh_prices import industry_quota

    ws = wb.create_sheet('行业估值')
    stocks = data['stocks']
    headers = (
        '行业', '公司数', '入选名额', '入选公司', '估值方法',
        '要求回报下限', '要求回报上限', '永续增长下限', '永续增长上限',
        '显式期增长', '压力下调', '修复上调', '核心驱动', '跟踪变量', '方法来源',
    )
    rows = []
    links = []
    for sector, profile in data['industry_valuation'].items():
        members = [s for s in stocks if s['sector'] == sector]
        picked = sorted((s for s in members if s.get('selected')), key=lambda s: s['rank'])
        raw = data.get('sectors', {}).get(sector, ('',) * 8)
        rlo, rhi, glo, ghi = raw[1:5]
        tracking = raw[7] if len(raw) > 7 else ''
        family = profile.get('family')
        growth = '—' if family == 'roy' else profile.get('growth')
        row_index = 6 + len(rows)
        rows.append((
            sector, len(members), industry_quota(len(members), data['selection']),
            '、'.join(s['name'] for s in picked) or '—',
            profile.get('method', '—'), rlo, rhi, glo, ghi,
            growth, profile.get('down'), profile.get('up'),
            profile.get('drivers', '—'), tracking or '—',
            profile.get('source_name') or profile.get('source') or '—',
        ))
        if profile.get('source'):
            links.append((row_index, 15, profile['source']))
    formats = [None, '0', '0', None, None, '0.0%', '0.0%', '0.0%', '0.0%',
               '0.0%', '0.0%', '0.0%', None, None, None]
    align = {2: 'center', 3: 'center'}
    align.update({i: 'right' for i in range(6, 13)})
    _data_sheet(
        ws, '行业估值：方法与关键假设', (
            f"{len(data['industry_valuation'])} 个行业　|　"
            f"公司数合计：{len(stocks)} 家　|　"
            f"数据日期：{data['asof']}"
        ),
        '回报与增长区间用于压力/修复情景；单家公司的专项方法（如保险 P/EV、上港 SOTP、'
        '宁沪高速有限期现金流等）以「企业估值」说明为准。点击“方法来源”可查看公开依据。',
        headers, rows,
        [12, 8, 8, 26, 34, 11, 11, 11, 11, 10, 10, 10, 46, 32, 30],
        formats, wrap_cols={4, 5, 13, 14, 15}, row_height=34,
        align_cols=align, links=links, freeze='B6', autofilter=True,
    )


def _add_valuations(wb, data):
    ws = wb.create_sheet('企业估值')
    headers = (
        '公司', '证券代码', '行业', '收盘价 元', '压力价 元', '中性价 元',
        '修复价 元', '区间中值空间', '中性价空间', '估值状态', 'PE TTM', 'PE TTM 十年分位',
        'PB', 'PB 十年分位', 'ROE TTM', '销售毛利率 TTM', '股息率 TTM',
        '总市值 亿元', '估值方法与说明',
    )
    rows = []
    for stock in sorted(data['stocks'], key=lambda s: s['full_rank']):
        def show(value, fallback='—'):
            return fallback if value is None else value

        rows.append((
            stock['name'], stock['code'], stock['sector'], stock['price'],
            stock['val_stress'], stock['val_central_final'], stock['val_recovery'],
            stock['fair_gap'], _space(stock['price'], stock['val_central_final']),
            stock['price_status'], stock['pe'],
            show(stock.get('pe_pos')), stock['pb'], show(stock.get('pb_pos')),
            show(stock.get('roe')), show(stock.get('gross')),
            show(stock.get('div_yield')), show(stock.get('market')),
            stock.get('val_note') or '—',
        ))
    formats = [None, None, None, '0.00', '0.00', '0.00', '0.00', '0.0%', '0.0%', None,
               '0.0', '0.00%', '0.00', '0.00%', '0.0%', '0.0%', '0.0%', '#,##0.0', None]
    align = {2: 'center', 10: 'center'}
    align.update({i: 'right' for i in range(4, 19) if i != 10})
    last_row = _data_sheet(
        ws, '企业估值：三档情景与核心指标', (
            f"样本：{len(data['stocks'])} 家　|　股价日期：{data['asof']}　|　"
            f"财务数据截至：{data['periods']['ttm']}　|　"
            f"PE TTM、ROE、毛利率、股息率均为 TTM；PB 为最新报告期普通股口径"
        ),
        '压力价、中性价、修复价是三种情景下的每股股权价值，不是目标价。“区间中值空间”='
        '（压力价+修复价）÷2÷收盘价−1；“中性价空间”= 中性价÷收盘价−1，负数表示现价高于中性价。'
        '底色：绿色=低于区间，蓝色=区间内，橙色=高于区间。'
        'PE TTM、PB 的十年历史分位采用同花顺 F10 官方日度序列，'
        '不足十年从上市后首个可得交易日起算；“销售毛利率 TTM”对银行、保险、证券不适用，显示“—”。'
        '最后一列保留各公司的估值方法、关键假设与边界；'
        '反向 DCF、银行 DDM、保险 NBV 与高速逐路复核不另设表，详见「模型/研究」。',
        headers, rows,
        [13, 12, 13, 10, 10, 10, 10, 11, 11, 11, 9, 11, 8, 10, 9, 10, 10, 12, 100],
        formats, wrap_cols={19}, row_height=30, align_cols=align,
        freeze='C6', autofilter=True,
    )
    _gap_cf(ws, 'I', 6, last_row)
    _status_cf(ws, 'J', 6, last_row, ('低于区间', '区间内', '高于区间', '估值缺失'))


def _add_cross_listing(wb, data):
    ws = wb.create_sheet('两地定价')
    headers = (
        'A股代码', 'A股公司', '港股代码', '港股简称', '交易日', 'A股收盘 元',
        '港股收盘 港元', '港元兑人民币', '港股折合人民币 元',
        'A股相对H股折溢价', 'A股中性价 元', '近三年观测月数',
        '历史折溢价分位', '估值提示', 'A/H档位', '相对价值加分',
    )
    rows = []
    for row in data.get('cross_listing', []):
        values = list(row)
        values[12] = '—' if values[12] is None else values[12]
        rows.append(tuple(values))
    formats = [None, None, None, None, None, '0.00', '0.00', '0.00000', '0.00',
               '0.00%', '0.00', '0', '0.0%', None, None, '0']
    align = {1: 'center', 3: 'center', 5: 'center', 12: 'center', 15: 'center'}
    align.update({i: 'right' for i in (6, 7, 8, 9, 10, 11, 13, 16)})
    _data_sheet(
        ws, '两地定价：A/H 相对价值', (
            f"同日 A/H 配对：{len(rows)} 对　|　交易日：{data['asof']}　|　"
            f"港股价格按港元兑人民币折算；相对价值加分合计 {sum((r[15] or 0) for r in rows):.0f} 分"
        ),
        'A股相对H股折溢价 = A股收盘 ÷（港股收盘（港元）× 港元兑人民币）− 1；'
        '正数表示A股相对H股溢价，负数表示A股折价。'
        'A/H 加分只在A股价格低于自身中性价时适用，不改变 A 股中性价；历史分位仅用近三年月度观测，'
        '不足 12 个月显示“—”。',
        headers, rows,
        [11, 12, 11, 14, 12, 10, 12, 12, 15, 15, 12, 11, 12, 26, 12, 11],
        formats, wrap_cols={14, 15}, row_height=20, align_cols=align,
        freeze='C6', autofilter=True,
    )


def _add_dividend_quality(wb, data):
    ws = wb.create_sheet('红利质量')
    headers = (
        '公司', '证券代码', '行业', '全样本名次', '五年累计现金分红 亿元',
        '五年平均支付率', '五年累计支付率', '连续现金分红 年', '五年累计股息率',
        '红利质量分', '红利质量状态', '入选状态', '红利质量说明',
    )
    rows = []
    for stock in sorted(data['stocks'], key=lambda s: s['full_rank']):
        def show(value):
            return '—' if value is None else value

        rows.append((
            stock['name'], stock['code'], stock['sector'], stock['full_rank'],
            show(stock.get('dividend_5y')), show(stock.get('payout_avg')),
            show(stock.get('payout_cum')), show(stock.get('dividend_streak')),
            show(stock.get('dividend_cash_yield_5y')), show(stock.get('factor13')),
            stock.get('dividend_quality_label') or '待核',
            '已入选' if stock.get('selected') else '未入选',
            stock.get('dividend_quality_note') or '—',
        ))
    formats = [None, None, None, '0', '#,##0.00', '0.0%', '0.0%', '0',
               '0.0%', '0.0', None, None, None]
    align = {2: 'center', 4: 'center', 8: 'center', 10: 'right', 11: 'center', 12: 'center'}
    align.update({i: 'right' for i in (5, 6, 7, 9)})
    last_row = _data_sheet(
        ws, '红利质量：五年支付率、连续分红与累计现金回报', (
            f"样本：{len(data['stocks'])} 家　|　年度窗口：2021–2025　|　"
            f"股价日期：{data['asof']}　|　分红只含已实施现金分红"
        ),
        '五年平均支付率 = 五个年度“现金分红÷归母净利润”的算术平均；五年累计支付率 = 五年累计现金分红 ÷ '
        '五年累计归母净利润；连续现金分红 = 2015–2025 年每年均有现金分红。'
        '年度支付率允许一次小幅超限：五年内仅一年超过100%但低于103%，不计未达标；'
        '五年内两次及以上超过100%、任一年达到103%或以上、任一年为负，或五年平均、累计支付率不在0–1，或连续分红不足3年，即未达标；'
        '未达标不直接排除，按最严一档扣8分后仍可入选；待核不进入研究池。'
        '因子分 = 支付率约束 50 分 + 连续性 25 分（满 10 年封顶）+ 五年累计股息率 25 分（满 15% 封顶）；'
        '未达标仍保留因子得分，数据缺失不记 0 分。支付率上限只约束分红不超过盈利，不等同于自由现金流覆盖。',
        headers, rows,
        [13, 12, 13, 10, 14, 11, 11, 11, 11, 10, 11, 10, 68],
        formats, wrap_cols={13}, row_height=22, align_cols=align,
        freeze='C6', autofilter=True,
    )
    _status_cf(ws, 'K', 6, last_row, ('达标', '未达标', '待核'))


def _add_weights(wb, data):
    ws = wb.create_sheet('权重')
    headers = ('类别', '项目', '权重 / 参数', '说明')
    rows = []
    formats = []
    for factor in data['factors']:
        name, weight, desc = factor[0], factor[1], factor[2]
        rows.append(('因子权重', name, weight, desc))
        formats.append('0')
    rows.append(('因子权重', '扩展因子', 0,
                 '预留扩展项，默认权重为 0，当前不参与计分。'))
    formats.append('0')
    rows.append(('因子权重', '合计', sum(f[1] for f in data['factors']),
                 '基础分按有效因子权重归一；缺失因子不按 0 分处理。'))
    formats.append('0')
    selection = data['selection']
    for label, key, fmt, desc in (
        ('大组入选比例', 'ratio', '0%', '关注公司数高于小组门槛时，按关注公司数乘以此比例并向上取整，再受单行业上限约束。'),
        ('单行业最多入选', 'cap', '0', '大组和小组共用这一上限。'),
        ('小组公司数门槛', 'small_threshold', '0', '关注公司数小于或等于该门槛时使用小组名额。'),
        ('小组入选名额', 'small_limit', '0', '小组公司数不超过门槛时最多入选家数。'),
        ('总榜最低得分', 'min_score', '0.0', '按所有加减分后的未四舍五入最终得分比较。'),
    ):
        rows.append(('选股规则', label, selection[key], desc))
        formats.append(fmt)
    rows.append(('选股规则', '红利质量门槛', '未达标可扣分入选；待核不入选',
                 '2021–2025年年度支付率超过100%但低于103%且仅1次的，不计未达标；'
                 '五年内2次及以上超过100%、任一年达到103%或以上、任一年为负，或五年平均、累计支付率不在0–1，或连续分红不足3年，即未达标；'
                 '不直接排除，按最严一档扣8分后仍可入选。数据缺失或口径不完整为待核，不进入研究池。'))
    formats.append(None)
    risk = data['risk_settings']
    rows.extend((
        ('加分规则', '十年加分上限', risk['long_bonus'],
         '上市满十年且历史盈利为正的公司可获加分，加分计入最终得分。'),
        ('加分规则', '回购注销规模分档', '1%–2%：+2；2%–3%：+3；≥3%：+4',
         '近半年单次已实施的市场回购实际注销股份，占注销前总股本达到 1% 时适用；按单次最高档。'
         '仅回购、拟注销或激励股回收不加分。'),
        ('加分规则', '回购注销价格调整', '均价≤0.8×中性价：再+1；均价>中性价：−1；缺价：仅+1',
         '以当前中性价评估回购；价格资料不全时规模分与价格分合并仅加 1 分。'),
    ))
    formats.extend(['0.0', None, None])
    for label, key, fmt, desc in (
        ('盈利骤降最高扣分', 'earnings_penalty', '0.0', '最新滚动期及最近年报的扣非同比降幅触发；取最严重档。'),
        ('重大会计更正扣分', 'correction_penalty', '0.0', '以已核实会计更正公告认定；与盈利骤降取较重项。'),
        ('红利质量未达标扣分', 'dividend_penalty', '0.0', '五年内2次及以上支付率超过100%、任一年达到103%或为负、平均或累计支付率越界、连续分红不足3年，按最严一档扣分；单年低于103%且仅1次可容忍；待核不入选。'),
        ('盈利骤降起扣线', 'earnings_cutoff', '0%', '超过起扣线的降幅每增加一单位扣分；与最高扣分联动。'),
        ('发债扣分上限', 'bond_penalty', '0.0', '按发债规模分档；与高位减持、普通股权事项合计封顶。'),
        ('高位减持扣分上限', 'reduction_penalty', '0.0', '按核实的高位成交占股本比例分档，按参数比例缩放。'),
        ('披露数据更正扣分上限', 'disclosure_penalty', '0.0', '年报数据错误、公告笔误、业绩预告修正等披露质量问题。'),
    ):
        rows.append(('风险扣分', label, risk[key], desc))
        formats.append(fmt)
    ah = data.get('ah_policy', {})
    if ah:
        rows.extend((
            ('A/H 相对价值加分', '折价门槛', ah.get('discount'), 'A股相对H股折价达到该幅度（负值）时考虑加分。'),
            ('A/H 相对价值加分', '深度折价门槛', ah.get('deep'), '折价达到该幅度（负值）时适用高档加分。'),
            ('A/H 相对价值加分', '一般折价加分', ah.get('discount_bonus'), '折价达到一般门槛且低于自身中性价时加分。'),
            ('A/H 相对价值加分', '深度折价加分', ah.get('deep_bonus'), '深度折价且低于自身中性价时加分。'),
            ('A/H 相对价值加分', '需低于自身中性价', '是' if ah.get('require_below_central') else '否',
             '仅折价但A股高于自身中性价时不加分。'),
        ))
        formats.extend(['0%', '0%', '0.0', '0.0', None])
    lp = data.get('leader_policy', {})
    if lp:
        rows.extend((
            ('真龙头加分', '认定倍数门槛', lp.get('multiple'), '同花顺细分方向内，第一/第二名扣非净利润达到该倍数时认定为真龙头（按规则判定）。'),
            ('真龙头加分', '真龙头加分', lp.get('bonus'), '真龙头核验通过后计入最终得分；不改变中性估值。'),
        ))
        formats.extend(['0.0', '0.0'])
    align = {1: 'center', 3: 'right'}
    last_row = _data_sheet(
        ws, '权重：评分因子、入选规则与风险参数', (
            f"评分因子 {len(data['factors'])} 项 + 1 个默认权重为 0 的扩展项　|　"
            f"权重合计：{sum(f[1] for f in data['factors'])}"
        ),
        '本表是当前参数的静态说明，不是公式输入区。加分与扣分可以并存后进入最终得分；'
        '调整模型参数或加减分规则后，请运行重建并重新核对所有公司和入选结果。',
        headers, rows,
        [18, 30, 34, 104],
        [None, None, None, None], wrap_cols={3, 4}, row_height=28, align_cols=align,
        freeze='B6', autofilter=True,
    )
    for row_index, fmt in enumerate(formats, 6):
        if fmt:
            ws.cell(row=row_index, column=3).number_format = fmt
    return last_row


def _snapshot_summary(data):
    stocks = data['stocks']
    picked = [stock for stock in stocks if stock.get('selected')]
    status = {name: sum(1 for stock in picked if stock['price_status'] == name)
              for name in ('低于区间', '区间内', '高于区间')}
    missing = sum(1 for stock in picked if stock['price_status'] == '估值缺失')
    below_central = sum(1 for stock in stocks
                        if _space(stock['price'], stock['val_central_final']) != '—'
                        and _space(stock['price'], stock['val_central_final']) > 0)
    picked_below = sum(1 for stock in picked
                       if _space(stock['price'], stock['val_central_final']) != '—'
                       and _space(stock['price'], stock['val_central_final']) > 0)
    text = (
        f"{len(stocks)} 家样本中 {len(picked)} 家入选研究池（同时受红利质量、最低分与行业名额约束）。"
        f"按三档区间，入选公司中 {status['低于区间']} 家低于压力价、"
        f"{status['区间内']} 家位于区间内、{status['高于区间']} 家高于修复价"
        + (f"、{missing} 家估值缺失" if missing else '') + "。"
        f"相对中性价，全样本 {below_central} 家现价低于中性价、"
        f"{len(stocks) - below_central} 家高于中性价；入选公司中 {picked_below} 家现价低于中性价。"
        "入选是按评分与行业名额形成的研究跟踪顺序，不代表买入建议；三档价是情景测算，不是目标价。"
    )
    return text


def _add_readme(wb, data):
    ws = wb.create_sheet('说明')
    ws.sheet_view.showGridLines = False
    ws.sheet_view.zoomScale = 95
    ws.column_dimensions['A'].width = 28
    ws.column_dimensions['B'].width = 124
    ws.merge_cells('A1:B1')
    _cell(ws, 1, 1, '投资优先级与估值模型', TITLE_FONT)
    ws.row_dimensions[1].height = 28
    ws.merge_cells('A2:B2')
    _cell(ws, 2, 1, (
        f"数据日期：{data['asof']}　|　财务数据截至：{data['periods']['ttm']}　|　"
        f"样本：{len(data['stocks'])} 家公司 / {len(data['sectors'])} 个行业　|　"
        f"入选：{sum(1 for s in data['stocks'] if s.get('selected'))} 家"
    ), META_FONT)
    ws.row_dimensions[2].height = 20
    row = 4
    _cell(ws, row, 1, '核心结论：本工作簿只列核心结果、假设和口径。', SECTION_FONT)
    row += 1
    summary = _snapshot_summary(data)
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
    _cell(ws, row, 1, summary, BODY_FONT, wrap=True)
    ws.row_dimensions[row].height = _fit_height(summary, 152, minimum=40)
    row += 1
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
    _cell(ws, row, 1, '模型定义与限制见《模型说明》，逐公司估值复核及专题研究见「模型/研究」，数据来源与字典见「模型/数据/README.md」。', BODY_FONT, wrap=True)
    ws.row_dimensions[row].height = _fit_height('模型定义与限制见《模型说明》，逐公司估值复核及专题研究见「模型/研究」，数据来源与字典见「模型/数据/README.md」。', 152, minimum=22)
    row += 2

    sections = [
        ('工作表', '内容', [
            ('投资优先级', f"{len(data['stocks'])} 家样本的最终得分、基础分、加分合计、风险扣分、行业名次、入选状态、收盘价、中性价、中性价空间和估值状态。"),
            ('行业估值', f"{len(data['sectors'])} 个行业的估值方法、要求回报与增长区间、压力/修复调整、核心驱动、跟踪变量和权威方法来源。"),
            ('企业估值', '每家公司收盘价、压力价、中性价、修复价、区间中值空间、中性价空间、估值状态、PE TTM、PE TTM 十年分位、PB、PB 十年分位、ROE TTM、销售毛利率 TTM、股息率 TTM、总市值及完整估值说明。'),
            ('红利质量', '每家公司五年累计现金分红、五年平均支付率、五年累计支付率、连续现金分红年数、五年累计股息率、红利质量分、达标状态和说明。'),
            ('两地定价', f"{len(data.get('cross_listing', []))} 对 A+H 公司同日价格、港元折算、A股相对H股折溢价、A股中性价、近三年历史分位、估值提示和 A/H 加分。"),
            ('权重', f"{len(data['factors'])} 个评分因子及权重、扩容预留的扩展因子、行业名额规则、加分规则（十年、回购注销、A/H、真龙头）和风险扣分参数。"),
            ('说明', '本页。'),
        ]),
        ('计分与入选', '', [
            ('最终得分', '有效因子加权基础分 + 加分合计 − 风险扣分，限定在 0–100。缺失因子按剩余有效权重归一，不记 0 分。'),
            ('加分合计', '十年加分 + A/H 相对价值加分 + 真龙头加分 + 回购注销加分。'),
            ('最低分与名额', '入选须同时满足：非“估值待复核”；红利质量非待核（未达标可扣分后参与）；最终得分不低于 60；在本行业名额内。'),
            ('行业名额', '关注公司不超过 6 家时最多 3 家；超过 6 家时按 50% 向上取整，并统一不超过 5 家。同分按证券代码升序。'),
            ('退出情形', '红利质量待核、未达到最低分、超过行业名额或估值待复核的公司留在全样本表内，并标明原因；红利质量未达标但排名达标的保留入选并标“已入选（红利扣分）”。'),
        ]),
        ('红利质量', '', [
            ('五年平均支付率', '2021–2025 年各年现金分红 ÷ 当年归母净利润，再取五年算术平均。任一年归母净利润为零或数据缺失标为待核；须在 0–1 之间。'),
            ('五年累计支付率', '2021–2025 年累计现金分红 ÷ 同期累计归母净利润；须在 0–1 之间。与平均值并列检查，避免单年大额分红被五年平均摊薄。'),
            ('五年累计分红', '仅含报告年度 2021–2025 且除息日不晚于数据日期的已实施现金分红，单位亿元；送转、回购、未实施预案不计入。'),
            ('连续分红', '2015–2025 年每年均有现金分红才算连续一年；断档后从最近连续年度重新起算。最近连续年数不足 3 年不达标。'),
            ('红利质量分', '支付率约束 50 分（年度支付率无负值、无达到103%、超过100%的年度不超过1次，且五年平均、累计均在0–1得50，否则得0）+ 连续性 25 分（连续 10 年封顶）+ 五年累计股息率 25 分（15% 封顶）。权重 2%。未达标仍保留已得因子分。'),
            ('扣分与准入', '未达标不直接排除，按最严一档扣8分后仍参与最低分和行业名额排序；待核不进入研究池、不占用行业名额。'),
            ('边界', '支付率上限只说明分红没有超过同期归母盈利，不能单独证明不存在举债分红；自由现金流覆盖、有息负债变化与分红可持续性仍需结合现金流和负债表判断。'),
        ]),
        ('三档估值与 A/H', '', [
            ('三档价', '压力价、中性价、修复价是不同情景下的每股股权价值，不是目标价。各方法的折现率、增长率、利润率或估值倍数假设见「企业估值」说明列。'),
            ('区间中值空间', '（压力价 + 修复价）÷ 2 ÷ 收盘价 − 1；用于判断现价相对压力—修复区间的位置，不等同于中性价空间。'),
            ('中性价空间', '中性价 ÷ 收盘价 − 1；正数表示现价低于中性价，负数表示现价高于中性价。与“区间中值空间”分列，避免把区间中点误读为中性估值。'),
            ('A股相对H股折溢价', 'A股收盘 ÷（港股收盘（港元）× 港元兑人民币）− 1。正数表示A股相对H股溢价，负数表示A股折价。'),
            ('A/H 加分', '仅在 A 股价格低于自身中性价时适用：折价 3% 至 5% 加 1 分，折价 5% 及以上加 2 分。历史分位至少需要 12 个月样本，不足显示“—”。'),
        ]),
        ('数据与边界', '', [
            ('数据日期', f"股价日期为 {data['asof']}；TTM 财务数据截至 {data['periods']['ttm']}。"),
            ('估值分位', 'PE TTM、PB 十年历史分位使用同花顺 F10 官方估值走势（PB 为最新报告期普通股口径）；东方财富仅作辅助核验，不参与评分。'),
            ('销售毛利率', 'TTM 销售毛利率 = 1 − TTM 营业成本 ÷ TTM 营业收入；银行、保险、证券不适用，显示“—”。'),
            ('币种与单位', '除港股价格标为港元外，金额均为人民币；总市值单位为亿元。'),
            ('阅读顺序', '先看「投资优先级」的入选状态和最终得分，再看「企业估值」的中性价空间与区间位置，随后用「行业估值」「权重」「两地定价」核对假设与依据。'),
            ('颜色与筛选', '绿色=已入选（优先级）或低于区间（估值）；琥珀色=已入选但红利扣分；黄色=估值待复核或红利质量待核；浅红=红利质量未达标且未入选（优先级）或未达标（红利质量）；蓝色=区间内；橙色=高于区间。结果表已冻结表头与关键列，并在第 5 行启用表头筛选；筛选默认显示全部记录，不隐藏行列。'),
            ('静态快照', '本工作簿不含公式，也不随原始数据自动刷新。更新数据、参数或专用假设后，请按模型说明重建，不要手工修改结果区。'),
            ('专题复核', '反向 DCF、银行 DDM、保险 NBV、宁沪高速逐路收费和高速情景区间不另设工作表，完整推导见「模型/研究」。'),
        ]),
    ]
    for left, right, items in sections:
        _cell(ws, row, 1, left, SECTION_FONT, fill=SECTION_FILL)
        _cell(ws, row, 2, right or '', SECTION_FONT, fill=SECTION_FILL)
        ws.row_dimensions[row].height = 22
        row += 1
        for label, text in items:
            _cell(ws, row, 1, label, BODY_FONT, wrap=True)
            _cell(ws, row, 2, text, BODY_FONT, wrap=True)
            ws.row_dimensions[row].height = max(
                _fit_height(label, 28, minimum=22),
                _fit_height(text, 124, minimum=22),
            )
            row += 1
        row += 1
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
    footer = '文档位置：模型说明「模型/说明/模型说明.md」　｜　研究与专题「模型/研究/README.md」　｜　代码与重建「模型/代码/README.md」'
    _cell(ws, row, 1, footer, NOTE_FONT)
    ws.row_dimensions[row].height = _fit_height(footer, 152, minimum=22)


def build(data, output):
    """Write the seven-sheet workbook to *output* and return the path."""
    from pathlib import Path

    output = Path(output)
    wb = Workbook()
    wb.remove(wb.active)
    _add_priority(wb, data)
    _add_industries(wb, data)
    _add_valuations(wb, data)
    _add_dividend_quality(wb, data)
    _add_cross_listing(wb, data)
    _add_weights(wb, data)
    _add_readme(wb, data)
    assert tuple(wb.sheetnames) == SHEETS, wb.sheetnames
    wb.save(output)
    wb.close()
    return output
