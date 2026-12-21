"""Rebuild the investment workbook and Markdown reports from a model snapshot."""

import argparse
import csv
import json
import math
import shutil
import sys
from copy import deepcopy
from pathlib import Path
from datetime import date
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from lxml import etree
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

CODE = Path(__file__).resolve().parent
PACKAGE = CODE.parent
sys.path.insert(0, str(PACKAGE.parent / "采集" / "代码"))

from batch_finance import node_runtime, run_builder
from batch_xlsx import atomic_path, publish_workbook, serialize, sheet_tag
from generate_reports import generate
from cross_listing import DEFAULT_AH_POLICY, PAIRS, snapshot as cross_listing_snapshot
from industry_models import apply_score_rules
from refresh_prices import ago, update_prices_and_scores

WORKBOOK = '投资优先级与估值模型.xlsx'
AUDIT_SHEETS = {'投资优先级', '行业排名', '数据核验', '财务指标', '龙头核验'}
BASE_SHEETS = ('投资优先级', '行业排名', '行业估值', '企业估值')
TAIL_SHEETS = ('权重', '行业周期展望', '公司周期评分', '公司护城河评分', '龙头核验',
               '财务指标', '数据核验', '来源', '计算底稿')


FORECAST_FIELDS = ('代码','公司','赛道','起点','起点收盘','起点后复权价','三年目标折合起点元',
                   '三年目标后复权价','区间下限','区间上限','目标收益','历史基率','区间下限收益',
                   '区间上限收益','采用方法','区间来源')


def forecast_rows(data):
    path = PACKAGE / '数据/三年价格预测.csv'
    if not path.exists():
        raise FileNotFoundError('缺少 数据/三年价格预测.csv；请先运行 three_year_prices.py')
    with path.open(encoding='utf-8-sig') as stream:
        reader = csv.DictReader(stream)
        missing = [name for name in FORECAST_FIELDS if name not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f'三年价格预测列不完整：{missing}')
        rows = [r for r in reader if r['起点'] == data['asof']]
    if not rows:
        raise ValueError(f"三年价格预测没有起点 {data['asof']} 的记录；请先运行 three_year_prices.py")
    stocks = {s['code']: s for s in data['stocks']}
    if {r['代码'] for r in rows} != set(stocks) or len(rows) != len(stocks):
        raise ValueError('三年价格预测与估值快照的公司范围不一致')
    result = []
    for r in rows:
        stock = stocks[r['代码']]
        if stock['track'] != r['赛道'] or not math.isclose(stock['price'], float(r['起点收盘']), abs_tol=.005):
            raise ValueError(f"三年价格预测与快照不一致 {r['代码']}")
        values = [float(r[name]) for name in ('起点后复权价','三年目标折合起点元','三年目标后复权价',
                                              '区间下限','区间上限','目标收益','历史基率',
                                              '区间下限收益','区间上限收益')]
        adj, target, hfq, low, high, target_ret, up_prob, low_ret, high_ret = values
        if not (low <= target <= high and math.isclose(target, stock['price'], abs_tol=.005)):
            raise ValueError(f"三年价格预测区间或目标价异常 {r['代码']}")
        if not (0 <= up_prob <= 1 and math.isclose(target_ret, target / stock['price'] - 1, abs_tol=1e-6)):
            raise ValueError(f"三年价格预测收益口径异常 {r['代码']}")
        if not (math.isclose(low_ret, low / stock['price'] - 1, abs_tol=1e-4)
                and math.isclose(high_ret, high / stock['price'] - 1, abs_tol=1e-4)):
            raise ValueError(f"三年价格预测区间收益口径异常 {r['代码']}")
        if r['采用方法'] != '零漂移+历史区间' or r['区间来源'] not in ('赛道','全样本','默认'):
            raise ValueError(f"三年价格预测方法或区间来源异常 {r['代码']}: {r['采用方法']}/{r['区间来源']}")
        result.append([r['代码'], r['公司'], r['赛道'], r['起点'], float(r['起点收盘']), adj,
                       target, hfq, low, high, target_ret, up_prob, low_ret, high_ret,
                       r['采用方法'], r['区间来源']])
    return result


def same_value(actual, expected, tol=1e-9):
    if expected is None:
        return actual in (None, '')
    if isinstance(expected, str):
        return actual == expected
    return isinstance(actual, (int, float)) and math.isclose(actual, expected, abs_tol=tol)


def expected_sheets(data):
    middle = (('三年价格预测',) if data.get('three_year_prices') else ())
    middle += (('两地定价',) if data.get('cross_listing') else ())
    extra = ('新增企业估值',) if data.get('expansion') else ()
    return BASE_SHEETS + extra + middle + TAIL_SHEETS


def heading(sheet):
    return {cell.value: cell.column for cell in sheet[7] if cell.value}


def verify_snapshot(book, snapshot):
    assert tuple(book.sheetnames) == expected_sheets(snapshot), book.sheetnames
    for row, expected in zip(list(book['两地定价'].values)[7:] if snapshot.get('cross_listing') else [],
                             snapshot.get('cross_listing', []), strict=True):
        assert len(expected) == 16 and row[1] == expected[0], (row[1], expected[0])
        assert same_value(row[10], expected[9]), (row[10], expected[9])
        assert same_value(row[11], expected[10]), (row[11], expected[10])
        assert row[12] == expected[11], (row[12], expected[11])
        assert same_value(row[13], expected[12]), (row[13], expected[12])
        assert row[14] == expected[13] and row[15] == expected[14], (row[14:16], expected[13:15])
        assert same_value(row[16], expected[15]), (row[16], expected[15])
    if snapshot.get('expansion'):
        rows = list(book['新增企业估值'].values)[7:]
        for actual, expected in zip(rows, snapshot['expansion']['rows'], strict=True):
            assert all(same_value(a, b) for a, b in zip(actual[1:], expected, strict=True)), expected[0]
    if snapshot.get('three_year_prices'):
        rows = list(book['三年价格预测'].values)[7:]
        assert len(rows) == len(snapshot['three_year_prices'])
        for row, expected in zip(rows, snapshot['three_year_prices'], strict=True):
            assert len(expected) == 16 and len(row) >= 17, (len(row), len(expected))
            for actual, value in zip(row[1:17], expected):
                assert same_value(actual, value), (row[1], actual, value)
    if snapshot.get('leader_members'):
        leader_sheet = book['龙头核验']
        columns = heading(leader_sheet)
        for row in range(8, leader_sheet.max_row + 1):
            leader = snapshot['leaders'][leader_sheet.cell(row, columns['细分赛道']).value]
            assert leader_sheet.cell(row, columns['溢价核验结果']).value == leader['premium_status']
            assert math.isclose(leader_sheet.cell(row, columns['龙头溢价']).value, leader['premium'], abs_tol=1e-10)
        for sheet in book:
            assert sheet.freeze_panes and sheet.freeze_panes.endswith('8'), sheet.title
            assert not sheet.sheet_view.showGridLines, sheet.title
            assert sheet['B2'].font.name == sheet['B7'].font.name == 'Microsoft YaHei', sheet.title
    stocks = snapshot['stocks']
    top = sorted((s for s in stocks if s['selected']), key=lambda s: s['global_rank'])
    sector_order={name:i for i,name in enumerate(dict.fromkeys(s['sector'] for s in stocks))}
    ordered = sorted(stocks, key=lambda s: (sector_order[s['sector']], s['rank']))
    ranking = book['行业排名']
    columns = heading(ranking)
    for row, stock in enumerate(ordered, 8):
        assert ranking.cell(row, 3).value == stock['code']
        for label, key in (('得分 /100','score'), ('估值下限 元','fair_plo'),
                           ('估值上限 元','fair_phi'), ('价格中值余量','fair_gap'),
                           ('近期扣非景气','factor7'), ('模型估值余量','factor6'),
                           ('现金转化／财务缓冲','factor2'), ('风险扣分','penalty'), ('十年加分','bonus')):
            value = ranking.cell(row, columns[label]).value
            expected = stock[key]
            assert (value in (None, '') if expected is None else
                    isinstance(value, (float, int)) and math.isclose(value, expected, abs_tol=1e-7)), (stock['code'], key, value, expected)
        assert ranking.cell(row, columns['估值状态']).value == stock['price_status']
        assert ranking.cell(row, columns['全样本名次']).value == stock['full_rank']
        for factor_id,spec in zip(snapshot['factor_ids'],snapshot['factors']):
            actual=ranking.cell(row,columns[spec[0]]).value
            expected=stock.get(f'factor{factor_id}')
            assert (actual in ('',None) if expected is None else math.isclose(actual,expected,abs_tol=1e-7)), (stock['code'],spec[0],actual,expected)
    shortlist = book['投资优先级']
    shortlist_columns = heading(shortlist)
    assert not {'全样本名次', '风险扣分', '十年加分', '价格中值余量', '有效权重'} & shortlist_columns.keys()
    assert shortlist.max_row == max(8, len(top) + 7), shortlist.max_row
    for row, stock in enumerate(top, 8):
        assert shortlist.cell(row, shortlist_columns['证券代码']).value == stock['code']
        assert math.isclose(shortlist.cell(row, shortlist_columns['得分 /100']).value, stock['score'], abs_tol=1e-7)
        assert stock.get('eligibility_score', stock['score']) >= snapshot['selection']['min_score']
    assert '价格关注' not in book.sheetnames
    for i, factor in enumerate(snapshot['factors'], 8):
        assert book['权重'].cell(i, 3).value == factor[1]
    valuation = book['企业估值']
    for row, stock in enumerate(stocks, 8):
        assert math.isclose(valuation.cell(row, 12).value, stock['premium'], abs_tol=1e-9)
        for col,key in ((6,'fund_lo'),(7,'fund_hi'),(20,'ttm_fund_lo'),(21,'ttm_fund_hi'),
                        (22,'terminal_share_lo'),(23,'terminal_share_hi')):
            if not snapshot.get('review_policy'):
                continue
            actual=valuation.cell(row,col).value
            expected=stock[key]
            assert (actual in ('',None) if expected is None else math.isclose(actual,expected,abs_tol=1e-7)), (stock['code'],key,actual,expected)
        if snapshot.get('industry_valuation'):
            for label,key in (('压力价 元','val_stress'),('中性价 元','val_central'),('修复价 元','val_recovery'),('P/EV 对照','val_ev_multiple'),
                              ('中性价（计分） 元','val_central_final')):
                actual=valuation.cell(row,heading(valuation)[label]).value
                expected=stock[key]
                assert (actual in ('',None) if expected is None else math.isclose(actual,expected,abs_tol=1e-7)), (stock['code'],key,actual,expected)
        if snapshot.get('special_valuation'):
            actual=valuation.cell(row,heading(valuation)['管线中性 rNPV 元']).value
            expected=stock.get('val_pipeline_central')
            assert (actual in ('',None) if expected is None else math.isclose(actual,expected,abs_tol=1e-7)), (stock['code'],actual,expected)
        if snapshot.get('conflict_revision'):
            columns=heading(valuation)
            assert (valuation.cell(row,columns['历史倍数与估值冲突']).value or '')==stock['valuation_conflict'],stock['code']
            adjustment=valuation.cell(row,columns['净调整 元／股']).value
            if stock.get('forecast_inputs',{}).get('method')=='cash_bridge':
                assert math.isclose(adjustment,stock['val_nonoperating_per_share'],abs_tol=1e-7),(stock['code'],adjustment)
            else:
                assert adjustment in ('',None),stock['code']
        if snapshot.get('audit_revision'):
            source=book['财务指标']
            labels=heading(source)
            for label,key in [('三年现金转化中位数','cfo3pct'),('估值现金归母比例','cash_parent_share'),
                              ('股息／归母每股盈利 TTM','payout_proxy'),('合并净利润 TTM 亿元','cash_net_ttm')]:
                expected=stock.get(key)
                value=source.cell(row,labels[label]).value
                assert (value in (None,'') if expected is None else math.isclose(value,expected,abs_tol=1e-7)),(key,stock['code'])
            assert source.cell(row,labels['股息覆盖提示']).value==stock['payout_flag']
            assert 0 <= stock['premium'] <= .08
        cycle=book['公司周期评分']
        for i,key in enumerate(('cycle_short','cycle_medium','cycle_long','factor8'),5):
            assert math.isclose(cycle.cell(row,i).value,stock[key],abs_tol=1e-9), (stock['code'],key)
    assert [book['财务指标'].cell(row, 3).value for row in range(8, 8 + len(stocks))] == [s['code'] for s in stocks]
    assert ranking.max_row == book['数据核验'].max_row == len(stocks) + 7
    assert book['计算底稿'].max_row == len(stocks) + len(snapshot['history']) + 13
    return len(top)


def source_links(book):
    links = []
    for sheet, label in (
        ('来源', '网址'), ('数据核验', '季报公告原址'), ('公司护城河评分', '最近财报公告'),
        ('财务指标', '偿付能力公告'), ('财务指标', '会计更正公告'),
        ('财务指标', '银行监管指标公告'),
        ('数据核验', '同花顺分红原址'), ('数据核验', '同花顺股本原址'),
        ('龙头核验', '复核公告'), ('企业估值', '估值复核公告'),
        ('行业估值', '方法来源'), ('公司护城河评分', '年报证据原页'),
        ('企业估值', '内含价值公告'), ('数据核验', '替代收盘来源'),
        ('龙头核验', '同花顺赛道页'),
    ):
        ws = book[sheet]
        column = heading(ws).get(label)
        if column is None:
            continue
        for row in range(8, ws.max_row + 1):
            cell = ws.cell(row, column)
            if cell.value:
                links.append({'sheet': sheet, 'cell': cell.coordinate, 'url': cell.value})
    return links


def archive_layout(linked, final, filters, hidden):
    with ZipFile(linked) as source, ZipFile(final, 'w') as output:
        changes = {}
        workbook = etree.fromstring(source.read('xl/workbook.xml'))
        for sheet in workbook.find(sheet_tag('sheets')):
            if sheet.get('name') == '计算底稿':
                sheet.set('state', 'hidden')
        changes['xl/workbook.xml'] = serialize(workbook)
        names = [sheet.get('name') for sheet in workbook.find(sheet_tag('sheets'))]
        for index, title in enumerate(names, 1):
            ref = filters.get(index)
            folded = set(hidden.get(title, []))
            if not (ref or folded):
                continue
            name = f'xl/worksheets/sheet{index}.xml'
            sheet = etree.fromstring(source.read(name))
            if ref:
                element = sheet.find(sheet_tag('autoFilter'))
                if element is None:
                    element = etree.Element(sheet_tag('autoFilter'))
                    sheet.insert(list(sheet).index(sheet.find(sheet_tag('sheetData'))) + 1, element)
                element.set('ref', ref)
            if folded:
                columns = sheet.find(sheet_tag('cols'))
                for spec in list(columns):
                    first, last = int(spec.get('min')), int(spec.get('max'))
                    if not any(first <= i <= last for i in folded):
                        continue
                    for i in range(first, last + 1):
                        entry = deepcopy(spec)
                        entry.set('min', str(i))
                        entry.set('max', str(i))
                        if i in folded:
                            entry.set('hidden', '1')
                            entry.set('outlineLevel', '1')
                        spec.addprevious(entry)
                    columns.remove(spec)
            changes[name] = serialize(sheet)
        for item in source.infolist():
            output.writestr(item, changes[item.filename] if item.filename in changes else source.read(item.filename))


def build(snapshot_path, output, node_bin=None, node_modules=None, write_snapshot=False):
    data = json.loads(snapshot_path.read_text(encoding='utf-8'))
    data.setdefault('ah_policy', DEFAULT_AH_POLICY)
    if data.get('review_policy'):
        update_prices_and_scores(data,ago(date.fromisoformat(data['asof']),5).isoformat())
    if data.get('expansion_asof') == data['asof']:
        from expansion import HEADINGS, valuation_rows
        data['expansion'] = {'headers': HEADINGS, 'rows': valuation_rows(data['asof'])}
    data['three_year_prices'] = forecast_rows(data)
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
        (stage / 'model.json').write_text(json.dumps(data,ensure_ascii=False,allow_nan=False),encoding='utf-8')
        raw = stage / 'model.xlsx'
        run_builder(CODE / 'build_workbook.mjs', *node_runtime(node_bin, node_modules), stage, raw)
        book = load_workbook(raw, data_only=True)
        selected = verify_snapshot(book, data)
        layout = json.loads((stage / 'compact-layout.json').read_text(encoding='utf8'))
        for name, cells in layout.get('notes', {}).items():
            assert book[name][cells[0]].value == '专项备注', (name, cells[0])
            assert all(book[name][cell].value not in (None, '') for cell in cells[1:]), (name, cells)
        links = source_links(book) + layout['links']
        filters = {
            i: f'B7:{get_column_letter(book[name].max_column)}{book[name].max_row}'
            for i, name in enumerate(book.sheetnames, 1)
            if name in AUDIT_SHEETS
        }
        book.close()
        linked = stage / 'linked.xlsx'
        publish_workbook(raw, linked, links)
        with atomic_path(output / WORKBOOK) as candidate:
            archive_layout(linked, candidate, filters, layout['hidden'])
            with candidate.open('rb') as stream:
                final = load_workbook(stream)
                try:
                    assert final['计算底稿'].sheet_state == 'hidden'
                    assert tuple(final.sheetnames) == expected_sheets(data)
                    assert all(s.sheet_state == 'visible' for s in final if s.title != '计算底稿')
                    for name, columns in layout['hidden'].items():
                        for column in columns:
                            assert final[name].column_dimensions[get_column_letter(column)].hidden, (name, column)
                    assert all(final[l['sheet']][l['cell']].hyperlink.target == l['url'] for l in links)
                finally:
                    final.close()
        for report in staged_reports.rglob('*.md'):
            target = output / report.relative_to(staged_reports)
            target.parent.mkdir(parents=True, exist_ok=True)
            with atomic_path(target) as candidate:
                shutil.copyfile(report, candidate)
    if write_snapshot:
        published={k:v for k,v in data.items() if k not in ('cross_listing','three_year_prices','expansion')}
        with atomic_path(snapshot_path) as candidate:
            candidate.write_text(json.dumps(published,ensure_ascii=False,allow_nan=False),encoding='utf-8')
    print(f"已生成 {len(data['stocks'])} 家公司、{selected} 家入选的工作簿及行业报告。输出目录 {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', type=Path, default=PACKAGE / '数据/model.json')
    parser.add_argument('--output', type=Path, default=PACKAGE.parent)
    parser.add_argument('--node-bin', type=Path)
    parser.add_argument('--node-modules', type=Path)
    parser.add_argument('--write-snapshot', action='store_true', help='将刷新后的持久化快照写回 --snapshot 文件（不含临时行情与三年预测）')
    args = parser.parse_args()
    build(args.snapshot.resolve(), args.output.resolve(), args.node_bin, args.node_modules, args.write_snapshot)


if __name__ == '__main__':
    main()

