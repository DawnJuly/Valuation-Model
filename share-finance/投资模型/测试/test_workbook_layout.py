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

    def test_market_margin_brackets_observed_price_at_note_precision(self):
        data = json.loads((PACKAGE / '数据/model.json').read_text('utf8'))
        sheet = self.book['企业估值']
        notes = next(c.column for c in sheet[7] if c.value == '专项备注')
        for i, stock in enumerate(data['stocks'], 8):
            forecast = stock.get('forecast_inputs') or {}
            if forecast.get('method') != 'enterprise':
                continue
            match = re.search(r'现价隐含正常营业利润率 (-?[\d.]+)%', sheet.cell(i, notes).value or '')
            self.assertIsNotNone(match, stock['code'])
            margin = float(match.group(1)) / 100
            # Rounding to two percentage decimals yields half a basis point either side.
            prices = []
            for bound in (margin - .00005001, margin + .00005001):
                stock['forecast_inputs'] = dict(forecast, anchor=bound)
                prices.append(cases_for(stock, data['industry_valuation'][stock['sector']],
                                        data['sectors'][stock['sector']])[1])
            self.assertLessEqual(prices[0], stock['price'], stock['code'])
            self.assertGreaterEqual(prices[1], stock['price'], stock['code'])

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
