"""Rebuild the compact Excel workbook and Markdown reports from a snapshot."""

import argparse
import json
import math
import shutil
import sys
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import load_workbook


SHARED = Path(__file__).resolve().parent
CODE = SHARED.parent
PACKAGE = CODE.parent
for _path in (CODE, SHARED, PACKAGE.parent / "采集" / "代码"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from batch_xlsx import atomic_path
from build_workbook import SHEETS, build as build_workbook
from cross_listing import DEFAULT_AH_POLICY, PAIRS, snapshot as cross_listing_snapshot
from generate_reports import generate
from refresh_prices import ago, industry_quota, update_prices_and_scores
from registry import apply_score_rules

WORKBOOK = '投资优先级与估值模型.xlsx'


def same_value(actual, expected, tol=1e-9):
    if expected is None:
        return actual in (None, '')
    if isinstance(expected, str):
        return actual == expected
    return isinstance(actual, (int, float)) and math.isclose(actual, expected, abs_tol=tol)


def expected_sheets(data):
    return SHEETS


def heading(sheet):
    return {cell.value: cell.column for cell in sheet[5] if cell.value}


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


def _space(price, value):
    if price in (None, 0) or value is None:
        return None
    return value / price - 1


def verify_snapshot(book, snapshot):
    """Check every displayed core result against the snapshot data model."""
    assert tuple(book.sheetnames) == SHEETS, book.sheetnames
    for sheet in book:
        assert sheet.sheet_state == 'visible', sheet.title
        assert not any(dim.hidden for dim in sheet.column_dimensions.values()), sheet.title
        formula = next((cell.coordinate for row in sheet.iter_rows() for cell in row
                        if isinstance(cell.value, str) and cell.value.startswith('=')), None)
        assert formula is None, (sheet.title, formula)

    stocks = snapshot['stocks']
    selection = snapshot['selection']
    top = sorted((s for s in stocks if s['selected']), key=lambda s: s['global_rank'])

    # 投资优先级：按全样本名次排列，逐家核对分数、加分和入选状态。
    priority = book['投资优先级']
    columns = heading(priority)
    assert priority.max_row == len(stocks) + 5, priority.max_row
    for row, stock in enumerate(sorted(stocks, key=lambda s: s['full_rank']), 6):
        assert priority.cell(row, columns['证券代码']).value == stock['code']
        assert priority.cell(row, columns['公司']).value == stock['name']
        assert priority.cell(row, columns['行业']).value == stock['sector']
        for label, expected, tol in (
            ('全样本名次', stock['full_rank'], 0),
            ('最终得分', stock['score'], 1e-7),
            ('基础分', stock['score_base'], 1e-7),
            ('风险扣分', stock['penalty'], 1e-7),
            ('行业名次', stock['rank'], 0),
            ('收盘价 元', stock['price'], 1e-7),
            ('中性价 元', stock['val_central_final'], 1e-7),
        ):
            actual = priority.cell(row, columns[label]).value
            assert math.isclose(actual, expected, abs_tol=tol), (stock['code'], label, actual, expected)
        bonus = sum((stock.get(key) or 0) for key in ('bonus', 'ah_bonus', 'buyback_bonus', 'leader_bonus'))
        assert math.isclose(priority.cell(row, columns['加分合计']).value, bonus, abs_tol=1e-7), stock['code']
        assert priority.cell(row, columns['入选状态']).value == _reason(stock, selection), stock['code']
        gap = priority.cell(row, columns['中性价空间']).value
        expected_gap = _space(stock.get('price'), stock.get('val_central_final'))
        if expected_gap is None:
            assert gap == '—', (stock['code'], gap)
        else:
            assert math.isclose(gap, expected_gap, abs_tol=1e-7), (stock['code'], gap, expected_gap)
        assert priority.cell(row, columns['估值状态']).value == stock['price_status'], stock['code']
    assert len(top) == sum(1 for s in stocks if s['selected'])

    # 行业估值：核对每个行业的公司数、名额、入选名单、参数与方法。
    industries = book['行业估值']
    counts = {name: sum(1 for s in stocks if s['sector'] == name) for name in snapshot['industry_valuation']}
    assert industries.max_row == len(snapshot['industry_valuation']) + 5, industries.max_row
    for row, (sector, profile) in enumerate(snapshot['industry_valuation'].items(), 6):
        assert industries.cell(row, 1).value == sector
        assert industries.cell(row, 2).value == counts[sector]
        assert industries.cell(row, 3).value == industry_quota(counts[sector], selection)
        members = sorted((s for s in stocks if s['sector'] == sector and s.get('selected')), key=lambda s: s['rank'])
        assert industries.cell(row, 4).value == ('、'.join(s['name'] for s in members) or '—')
        assert industries.cell(row, 5).value == profile.get('method', '—')
        raw = snapshot['sectors'][sector]
        for col, value in zip(range(6, 13), raw[1:5]):
            assert math.isclose(industries.cell(row, col).value, value, abs_tol=1e-9), (sector, col)
        for col, key in zip(range(10, 13), ('growth', 'down', 'up')):
            expected = '—' if key == 'growth' and profile.get('family') == 'roy' else profile[key]
            actual = industries.cell(row, col).value
            assert (actual == expected if isinstance(expected, str)
                    else math.isclose(actual, expected, abs_tol=1e-9)), (sector, key, actual, expected)
        assert industries.cell(row, 13).value == profile.get('drivers', '—')
        assert industries.cell(row, 14).value == (raw[7] if len(raw) > 7 and raw[7] else '—')
        assert industries.cell(row, 15).value == (profile.get('source_name') or profile.get('source') or '—')

    # 企业估值：按全样本名次核对每家公司核心数值与说明。
    valuation = book['企业估值']
    valuation_columns = heading(valuation)
    assert valuation.max_row == len(stocks) + 5, valuation.max_row
    for row, stock in enumerate(sorted(stocks, key=lambda s: s['full_rank']), 6):
        assert valuation.cell(row, valuation_columns['证券代码']).value == stock['code']
        for label, key, tol in (
            ('收盘价 元', 'price', 1e-7), ('压力价 元', 'val_stress', 1e-7),
            ('中性价 元', 'val_central_final', 1e-7), ('修复价 元', 'val_recovery', 1e-7),
            ('区间中值空间', 'fair_gap', 1e-7), ('PE TTM', 'pe', 1e-7),
            ('PE TTM 十年分位', 'pe_pos', 1e-7), ('PB', 'pb', 1e-7),
            ('PB 十年分位', 'pb_pos', 1e-7), ('ROE TTM', 'roe', 1e-7),
            ('股息率 TTM', 'div_yield', 1e-7), ('总市值 亿元', 'market', 1e-7),
        ):
            actual = valuation.cell(row, valuation_columns[label]).value
            assert math.isclose(actual, stock[key], abs_tol=tol), (stock['code'], key, actual, stock[key])
        gap = valuation.cell(row, valuation_columns['中性价空间']).value
        expected_gap = _space(stock.get('price'), stock.get('val_central_final'))
        if expected_gap is None:
            assert gap == '—', (stock['code'], gap)
        else:
            assert math.isclose(gap, expected_gap, abs_tol=1e-7), (stock['code'], gap, expected_gap)
        gross_cell = valuation.cell(row, valuation_columns['销售毛利率 TTM']).value
        if stock.get('gross') is None:
            assert gross_cell == '—', (stock['code'], gross_cell)
        else:
            assert math.isclose(gross_cell, stock['gross'], abs_tol=1e-7), (stock['code'], gross_cell, stock['gross'])
        assert valuation.cell(row, valuation_columns['估值状态']).value == stock['price_status']
        assert valuation.cell(row, valuation_columns['估值方法与说明']).value == (stock.get('val_note') or '—')

    # 红利质量：五年支付率、连续分红、累计现金回报与状态逐一核对。
    quality = book['红利质量']
    quality_columns = heading(quality)
    assert quality.max_row == len(stocks) + 5, quality.max_row
    for row, stock in enumerate(sorted(stocks, key=lambda s: s['full_rank']), 6):
        assert quality.cell(row, quality_columns['证券代码']).value == stock['code']
        for label, key, tol in (
            ('五年累计现金分红 亿元', 'dividend_5y', 1e-7),
            ('五年平均支付率', 'payout_avg', 1e-7),
            ('五年累计支付率', 'payout_cum', 1e-7),
            ('连续现金分红 年', 'dividend_streak', 0),
            ('五年累计股息率', 'dividend_cash_yield_5y', 1e-7),
            ('红利质量分', 'factor13', 1e-7),
        ):
            expected = stock.get(key)
            actual = quality.cell(row, quality_columns[label]).value
            if expected is None:
                assert actual == '—', (stock['code'], label, actual)
            else:
                assert math.isclose(actual, expected, abs_tol=tol), (stock['code'], label, actual, expected)
        assert quality.cell(row, quality_columns['红利质量状态']).value == (stock.get('dividend_quality_label') or '待核')
        assert quality.cell(row, quality_columns['入选状态']).value == ('已入选' if stock.get('selected') else '未入选')
        assert quality.cell(row, quality_columns['红利质量说明']).value == (stock.get('dividend_quality_note') or '—')
        if stock.get('selected'):
            assert stock.get('dividend_quality_label') in ('达标', '未达标'), stock['code']
        risk = snapshot.get('risk_settings') or {}
        if stock.get('dividend_quality_label') == '未达标':
            assert math.isclose(stock.get('dividend_penalty', 0), risk.get('dividend_penalty', 0),
                                abs_tol=1e-9), stock['code']
        else:
            assert not stock.get('dividend_penalty'), stock['code']

    # 两地定价：逐一核对同日价格、折算、分位、档位和加分。
    cross = snapshot.get('cross_listing') or []
    prices = book['两地定价']
    assert prices.max_row == max(5, len(cross) + 5), prices.max_row
    for row, expected in enumerate(cross, 6):
        assert len(expected) == 16, expected
        values = [prices.cell(row, col).value for col in range(1, 17)]
        for col, value in enumerate(expected, 0):
            if col == 12:
                assert (values[col] == '—' and value is None) or same_value(values[col], value, tol=1e-7), (row, col, values[col], value)
            elif isinstance(value, str):
                assert values[col] == value, (row, col, values[col], value)
            else:
                assert same_value(values[col], value, tol=1e-7), (row, col, values[col], value)

    # 权重：参数表与快照逐项一致，扩展因子明确为 0。
    weights = book['权重']
    labels = {weights.cell(r, 2).value: weights.cell(r, 3).value
              for r in range(6, weights.max_row + 1)}
    for factor in snapshot['factors']:
        assert math.isclose(labels[factor[0]], factor[1], abs_tol=1e-9), factor[0]
    assert labels['扩展因子'] == 0
    assert labels['合计'] == sum(f[1] for f in snapshot['factors'])
    assert labels['红利质量门槛'] == '未达标可扣分入选；待核不入选'
    names = {
        'ratio': '大组入选比例', 'cap': '单行业最多入选',
        'small_threshold': '小组公司数门槛', 'small_limit': '小组入选名额',
        'min_score': '总榜最低得分',
    }
    for key, label in names.items():
        assert math.isclose(labels[label], selection[key], abs_tol=1e-9), label
    risk_labels = {
        'long_bonus': '十年加分上限', 'earnings_penalty': '盈利骤降最高扣分',
        'correction_penalty': '重大会计更正扣分', 'earnings_cutoff': '盈利骤降起扣线',
        'bond_penalty': '发债扣分上限', 'reduction_penalty': '高位减持扣分上限',
        'disclosure_penalty': '披露数据更正扣分上限',
        'dividend_penalty': '红利质量未达标扣分',
    }
    for key, label in risk_labels.items():
        assert math.isclose(labels[label], snapshot['risk_settings'][key], abs_tol=1e-9), label
    assert labels['需低于自身中性价'] == ('是' if snapshot['ah_policy']['require_below_central'] else '否')
    assert book['说明']['A1'].value == '投资优先级与估值模型'
    return len(top)


def build(snapshot_path, output, write_snapshot=False):
    data = json.loads(snapshot_path.read_text(encoding='utf-8'))
    data.pop('model_version', None)
    data.setdefault('ah_policy', DEFAULT_AH_POLICY)
    if data.get('review_policy'):
        update_prices_and_scores(data, ago(date.fromisoformat(data['asof']), 5).isoformat())
    data['cross_listing'] = cross_listing_snapshot(data)
    if data['ah_policy'].get('enabled', True):
        expected_pairs = {s['code'] for s in data['stocks'] if s['code'][:6] in PAIRS}
        actual_pairs = {row[0] for row in data['cross_listing']}
        if len(data['cross_listing']) != len(expected_pairs) or actual_pairs != expected_pairs:
            raise ValueError(f"A/H 行情未覆盖全部 {len(expected_pairs)} 对，或未更新到 {data['asof']}；"
                             "请先运行 cross_listing.py --fetch")
    apply_score_rules(data)
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='investment-rebuild-') as temp:
        stage = Path(temp)
        staged_reports = stage / 'reports'
        generate(data, staged_reports)
        raw = stage / 'model.xlsx'
        build_workbook(data, raw)
        book = load_workbook(raw, data_only=True)
        try:
            selected = verify_snapshot(book, data)
        finally:
            book.close()
        with atomic_path(output / WORKBOOK) as candidate:
            shutil.copyfile(raw, candidate)
        for report in staged_reports.rglob('*.md'):
            target = output / report.relative_to(staged_reports)
            target.parent.mkdir(parents=True, exist_ok=True)
            with atomic_path(target) as candidate:
                shutil.copyfile(report, candidate)
    if write_snapshot:
        published = {k: v for k, v in data.items() if k != 'cross_listing'}
        with atomic_path(snapshot_path) as candidate:
            candidate.write_text(json.dumps(published, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    print(f"已生成 {len(data['stocks'])} 家公司、{selected} 家入选的工作簿及报告。输出目录 {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', type=Path, default=PACKAGE / '数据/model.json')
    parser.add_argument('--output', type=Path, default=PACKAGE.parent)
    parser.add_argument('--write-snapshot', action='store_true',
                        help='将刷新后的持久化快照写回 --snapshot 文件（不含临时跨市场行情）')
    args = parser.parse_args()
    build(args.snapshot.resolve(), args.output.resolve(), args.write_snapshot)


if __name__ == '__main__':
    main()
