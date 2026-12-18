import json
import re
import sys
import unittest
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

REPO = Path(__file__).resolve().parents[3]
WORKBOOK = REPO / '投资优先级与估值模型.xlsx'
PACKAGE = REPO / 'share-finance/投资模型'
sys.path.insert(0, str(PACKAGE / '代码'))
from valuation_engines import cases_for
COMPACTED = ('行业排名', '行业估值', '企业估值', '财务指标')
NOTED = ('行业估值', '企业估值', '财务指标')


class WorkbookLayoutTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = load_workbook(WORKBOOK, data_only=True)

    @classmethod
    def tearDownClass(cls):
        cls.book.close()

    def test_sparse_columns_are_hidden_and_summarised(self):
        for name in COMPACTED:
            sheet = self.book[name]
            header_row = 7
            headers = {cell.column: cell.value for cell in sheet[header_row] if cell.value}
            note_column = max(headers)
            note_header = headers[note_column]
            if name in NOTED:
                self.assertEqual(note_header, '专项备注', name)
                data_end = note_column - 1
            else:
                self.assertNotEqual(note_header, '专项备注', name)
                data_end = note_column
            hidden = set()
            for column in range(2, data_end + 1):
                count = sum(1 for row in range(8, sheet.max_row + 1)
                            if sheet.cell(row, column).value not in (None, ''))
                if count <= 5:
                    hidden.add(column)
                    self.assertTrue(sheet.column_dimensions[get_column_letter(column)].hidden,
                                    (name, headers.get(column), count))
                else:
                    self.assertFalse(sheet.column_dimensions[get_column_letter(column)].hidden,
                                     (name, headers.get(column), count))
            if name not in NOTED:
                continue
            for row in range(8, sheet.max_row + 1):
                values = [sheet.cell(row, column).value for column in hidden]
                if any(value not in (None, '') for value in values):
                    self.assertNotIn(sheet.cell(row, note_column).value, (None, ''),
                                     (name, row))

    def test_sheet_order_follows_reading_flow(self):
        expected = ['投资优先级', '行业排名', '行业估值', '企业估值', '三年价格预测', '两地定价',
                    '权重', '行业周期展望', '公司周期评分', '公司护城河评分', '龙头核验',
                    '财务指标', '数据核验', '来源', '计算底稿']
        self.assertEqual(self.book.sheetnames, expected)

    def _market_margin_rows(self):
        data = json.loads((PACKAGE / '数据/model.json').read_text('utf8'))
        sheet = self.book['企业估值']
        notes = next(c.column for c in sheet[7] if c.value == '专项备注')
        rows = []
        for i, stock in enumerate(data['stocks'], 8):
            forecast = stock.get('forecast_inputs') or {}
            if forecast.get('method') != 'enterprise':
                continue
            rows.append((stock, forecast, sheet.cell(i, notes).value or ''))
        return data, rows

    def test_market_margin_brackets_observed_price_at_note_precision(self):
        data, rows = self._market_margin_rows()
        for stock, forecast, note in rows:
            match = re.search(r'现价隐含正常营业利润率 (-?[\d.]+)%', note)
            self.assertIsNotNone(match, stock['code'])
            margin = float(match.group(1)) / 100
            # A non-positive implied margin is flagged and cannot be bracketed:
            # cases_for treats anchor<=0 as unavailable.
            if margin <= 0:
                self.assertIn('不可实现', note, stock['code'])
                continue
            # Rounding to two percentage decimals yields half a basis point either side.
            prices = []
            for bound in (margin - .00005001, margin + .00005001):
                stock['forecast_inputs'] = dict(forecast, anchor=bound)
                prices.append(cases_for(stock, data['industry_valuation'][stock['sector']],
                                        data['sectors'][stock['sector']])[1])
            self.assertLessEqual(prices[0], stock['price'], stock['code'])
            self.assertGreaterEqual(prices[1], stock['price'], stock['code'])

    def test_market_margin_feasibility_labels_and_associate_scope(self):
        _data, rows = self._market_margin_rows()
        flagged_high, flagged_far, associated = [], [], []
        for stock, forecast, note in rows:
            code = stock['code']
            match = re.search(r'现价隐含正常营业利润率 (-?[\d.]+)%', note)
            self.assertIsNotNone(match, code)
            margin = float(match.group(1)) / 100
            anchor = forecast['anchor']
            self.assertIn('未加龙头溢价', note, code)
            self.assertIn('当前正常利润率', note, code)
            if forecast.get('associate'):
                associated.append(code)
                self.assertIn('含联营权益', note, code)
                self.assertIn('其他非经营资产仅计超额现金', note, code)
            else:
                self.assertNotIn('含联营权益', note, code)
                self.assertIn('非经营资产仅计超额现金', note, code)
            if margin >= 1:
                flagged_high.append(code)
                self.assertIn('超出可解释范围', note, code)
                self.assertIn('>100%', note, code)
                self.assertIn('经营资产不足以支撑现价', note, code)
            elif margin >= 2 * anchor and margin - anchor >= .1:
                flagged_far.append(code)
                self.assertIn('超出正常可实现范围', note, code)
                self.assertIn('经营资产不足以支撑现价', note, code)
            else:
                self.assertNotIn('超出', note, code)
                self.assertNotIn('不可实现', note, code)
            if stock.get('premium', 0) > 0:
                self.assertIn(f"本行溢价 {stock['premium']:.2%} 未计入", note, code)
            else:
                self.assertNotIn('本行溢价', note, code)
        # The current snapshot exercises both infeasible bands and the associate note.
        self.assertEqual(flagged_high, ['000408.SZ'])
        self.assertEqual(flagged_far, ['600160.SH', '601088.SH'])
        self.assertEqual(associated, ['000408.SZ'])

    def test_market_margin_normal_row_and_associate_value(self):
        _data, rows = self._market_margin_rows()
        notes = {stock['code']: (stock, forecast, note) for stock, forecast, note in rows}
        stock, forecast, note = notes['600309.SH']
        self.assertTrue(note.startswith('现价隐含正常营业利润率 16.37%'), note)
        self.assertNotIn('超出', note)
        self.assertIn('当前正常利润率 11.63%', note)
        self.assertNotIn('本行溢价', note)
        self.assertNotIn('含联营权益', note)
        # 藏格: >100% band, associate equity and premium-free wording all appear.
        stock, forecast, note = notes['000408.SZ']
        self.assertIn('现价隐含正常营业利润率 168.32%', note)
        self.assertIn('含联营权益 19.42 元/股', note)
        self.assertIn('超出可解释范围', note)

    def test_formula_length_within_excel_limit(self):
        # Excel rejects workbooks containing a formula longer than 8,192
        # characters; the published file must stay comfortably below the cap.
        book = load_workbook(WORKBOOK, data_only=False, read_only=True)
        over, longest = [], 0
        for sheet in book.worksheets:
            for row in sheet.iter_rows():
                for cell in row:
                    value = cell.value
                    if isinstance(value, str) and value.startswith('='):
                        length = len(value) - 1
                        longest = max(longest, length)
                        if length > 8192:
                            over.append((sheet.title, cell.coordinate, length))
        book.close()
        self.assertEqual(over, [])
        self.assertLess(longest, 8192)
        headers = [cell.value for cell in self.book['计算底稿'][7]]
        self.assertIn('现价隐含正常营业利润率（辅助）', headers)
        self.assertIn('反向估值可行性（辅助）', headers)

    def test_extension_factor_columns_are_hidden(self):
        for name in ('行业排名', '财务指标'):
            sheet = self.book[name]
            extension = [cell.column for cell in sheet[7]
                         if isinstance(cell.value, str) and cell.value.startswith('扩展因子 ')]
            self.assertEqual(len(extension), 8, name)
            for column in extension:
                self.assertTrue(sheet.column_dimensions[get_column_letter(column)].hidden,
                                (name, column))


if __name__ == '__main__':
    unittest.main()
