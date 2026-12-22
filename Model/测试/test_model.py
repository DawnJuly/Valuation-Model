"""Merged model, forecast, cross-listing, refresh and report regression tests.

Merged 2026-12-20 from the five pre-cleanup test modules: workbook layout,
industry models, cross-listing, three-year price forecast and refresh
workflows. No assertions or coverage were dropped in the merge.
"""
import copy
import csv
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

REPO = Path(__file__).resolve().parents[2]
PACKAGE = REPO / 'Model'
SHARE = PACKAGE
MODEL = PACKAGE / '数据/model.json'
PROFILES = PACKAGE / '数据/行业估值方法.json'
CACHE = REPO / '采集/数据/采集缓存/finance/ths'
SOURCE = PACKAGE / '数据/行情股本与分红.json'
WORKBOOK = REPO / '投资优先级与估值模型.xlsx'

sys.path.insert(0, str(PACKAGE / '代码'))
sys.path.insert(0, str(REPO / '采集/代码'))
import audit
import segment_fcff
import generate_reports
import industry_valuation
import valuation_engines
from cross_listing import (DEFAULT_AH_POLICY, PAIRS, bonus, snapshot, tier)
import base, common, forecast, registry
from three_year_prices import (DEFAULT_Q10, DEFAULT_Q90, band, concentration, evaluate, fit_available,
                               interval_variants, month, earnings_yield, oracle_bounds, quantile,
                               report_lines, track_multiple, weighted_median)
from valuation_engines import cases_for


COMPACTED = ('行业排名', '行业估值', '企业估值', '财务指标')
NOTED = ('行业估值', '企业估值', '财务指标')

SECTORS = ['银行', '保险', '电力', '计算机设备', '高速公路', '航运', '化工', '家电', '煤炭',
           '汽车及零部件', '食品饮料', '白酒', '通信', '养殖', '医疗器械', '油气与石化',
           '动力电池', '医疗研发外包', '创新药', '中药', '电气设备',
           '有色金属', '证券', '服装', '能源及重型设备', '港口',
           '印制电路板', '集成电路封测', '玻璃玻纤', '合成树脂']


NEW_SECTORS = ['有色金属', '证券', '服装', '能源及重型设备', '港口']
NONFERROUS = {
    '601899.SH': '金', '603993.SH': '铜', '600362.SH': '铜', '002466.SZ': '锂', '002460.SZ': '锂',
    '002379.SZ': '铝', '601600.SH': '铝', '000807.SZ': '铝', '002532.SZ': '铝', '600219.SH': '铝',
    '603799.SH': '钴', '600111.SH': '稀土', '000831.SZ': '稀土',
}
NONFERROUS_CONVERSION = {'金': .72, '铜': .74, '铝': .76, '稀土': .72, '钴': .68, '锂': .64}
SECURITIES_CAP = {'综合券商': .095, '互联网券商': .13}



# ===== merged from workbook layout =====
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
        flagged_high, flagged_far, associated, invested = [], [], [], []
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
                self.assertNotIn('含投资组合加回', note, code)
            elif forecast.get('investment_value'):
                invested.append(code)
                self.assertIn('含投资组合加回', note, code)
                self.assertIn('其余非经营资产未计', note, code)
                self.assertNotIn('含联营权益', note, code)
            else:
                self.assertNotIn('含联营权益', note, code)
                self.assertNotIn('含投资组合加回', note, code)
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
        # The current snapshot exercises both infeasible bands, the associate note and
        # the investment-portfolio add-back note.
        self.assertEqual(flagged_high, ['000408.SZ'])
        self.assertEqual(flagged_far, ['601088.SH'])
        self.assertEqual(associated, ['000408.SZ'])
        self.assertEqual(invested, ['601298.SH'])

    def test_market_margin_normal_row_and_associate_value(self):
        _data, rows = self._market_margin_rows()
        notes = {stock['code']: (stock, forecast, note) for stock, forecast, note in rows}
        stock, forecast, note = notes['600309.SH']
        self.assertTrue(note.startswith('现价隐含正常营业利润率 16.07%'), note)
        self.assertNotIn('超出', note)
        self.assertIn('当前正常利润率 11.63%', note)
        self.assertNotIn('本行溢价', note)
        self.assertNotIn('含联营权益', note)
        # 藏格: >100% band, associate equity and premium-free wording all appear.
        stock, forecast, note = notes['000408.SZ']
        self.assertIn('现价隐含正常营业利润率 166.90%', note)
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


# ===== merged from industry models =====
def load():
    return json.loads(MODEL.read_text('utf8'))


class IndustryRegistryTest(unittest.TestCase):
    def test_all_30_industries_registered_and_match_profiles(self):
        profiles = json.loads(PROFILES.read_text('utf8'))
        self.assertEqual(len(SECTORS), 30)
        self.assertEqual(set(SECTORS), set(profiles))
        self.assertEqual(set(SECTORS), set(registry.SECTORS))
        self.assertEqual(set(SECTORS), set(registry.MODELS))
        for sector in SECTORS:
            model = registry.for_sector(sector)
            self.assertIsInstance(model, base.IndustryModel)
            self.assertEqual(model.sector, sector)
            self.assertEqual(model.family, profiles[sector]['family'], sector)
            self.assertTrue(model.method, sector)

    def test_new_sector_families_methods_and_caps(self):
        expected = {
            '有色金属': ('cycle', '正常化归母盈利折现（分品种中周期价格锚）', .20),
            '证券': ('roy', '剩余收益（PB-ROE，正常化 ROE）', .16),
            '服装': ('cash', '经营现金流 DCF／品牌服饰正常化盈利', .18),
            '能源及重型设备': ('cycle', '正常化营业利润 FCFF（煤机周期＋汽零分部）', .18),
            '港口': ('cash', '正常化营业利润 FCFF＋投资组合', .15),
        }
        profiles = json.loads(PROFILES.read_text('utf8'))
        for sector, (family, method, roe_cap) in expected.items():
            model = registry.for_sector(sector)
            self.assertEqual(model.family, family, sector)
            self.assertEqual(model.method, method, sector)
            self.assertEqual(profiles[sector]['method'], method, sector)
            self.assertEqual(profiles[sector]['family'], family, sector)
            self.assertEqual(model.roe_cap, roe_cap, sector)
            self.assertEqual(model.score_rules()['roe_cap'], roe_cap, sector)
        # 油运/干散货并入航运、电投能源并入煤炭、白云山并入中药，不新增 profile。
        self.assertEqual(registry.for_sector('航运').sector, '航运')
        self.assertEqual(registry.for_sector('煤炭').sector, '煤炭')
        self.assertEqual(registry.for_sector('中药').sector, '中药')

    def test_score_rules_live_in_industry_modules(self):
        bank = registry.for_sector('银行').score_rules()
        self.assertEqual(bank['roe_cap'], 0.17)
        self.assertEqual(bank['bank_buffer']['weights'], [0.4, 0.4, 0.2])
        self.assertEqual(bank['bank_buffer']['capital'], [0.08, 0.16])
        self.assertEqual(bank['bank_buffer']['npl'], [0.004, 0.025])
        self.assertEqual(bank['bank_buffer']['provision'], [1.5, 3.0])
        insurance = registry.for_sector('保险').score_rules()
        self.assertEqual(insurance['roe_cap'], 0.20)
        self.assertEqual(insurance['insurance']['range'], [1.0, 2.5])
        other = registry.for_sector('化工').score_rules()
        self.assertEqual(other['roe_cap'], 0.22)
        self.assertIsNone(other['bank_buffer'])
        self.assertIsNone(other['insurance'])
        for sector in NEW_SECTORS:
            rules = registry.for_sector(sector).score_rules()
            self.assertIsNone(rules['bank_buffer'], sector)
            self.assertIsNone(rules['insurance'], sector)

    def test_apply_score_rules_injects_stage_rules(self):
        data = load()
        registry.apply_score_rules(data)
        self.assertEqual(data['industry_valuation']['银行']['score']['roe_cap'], 0.17)
        self.assertEqual(data['industry_valuation']['保险']['score']['insurance']['range'], [1.0, 2.5])
        self.assertEqual(data['industry_valuation']['白酒']['score']['roe_cap'], 0.22)
        self.assertEqual(data['industry_valuation']['有色金属']['score']['roe_cap'], 0.20)
        self.assertEqual(data['industry_valuation']['证券']['score']['roe_cap'], 0.16)
        self.assertEqual(data['industry_valuation']['港口']['score']['roe_cap'], 0.15)


class ForecastTest(unittest.TestCase):
    def test_liquidity_bridge_takes_priority_over_sector_forecast(self):
        data = load()
        data['conflict_revision'].setdefault('cash_bridge', {})['600309.SH'] = {
            'reserve_ratio': 0.1, 'financial_asset_factor': 0.95}
        valuation_engines.prepare(data, CACHE)
        item = next(s for s in data['stocks'] if s['code'] == '600309.SH')
        self.assertEqual(item['forecast_inputs']['method'], 'cash_bridge')

    def test_bridge_codes_need_liquidity_configuration(self):
        data = load()
        by_code = {s['code']: s for s in data['stocks']}
        for sector, code in (('食品饮料', '603288.SH'), ('中药', '000538.SZ')):
            model = registry.for_sector(sector)
            self.assertFalse(model.wants_forecast(by_code[code], liquidity=False))
            self.assertTrue(model.wants_forecast(by_code[code], liquidity=True))
        dummy = type('Env', (), {'code': '603288.SH', 'liquidity': None})()
        with self.assertRaises(ValueError):
            forecast.cash_bridge(dummy)
        # 海澜之家走现金家族正常化（非现金桥接）；雅戈尔专项 SOTP 由 special 驱动。
        apparel = registry.for_sector('服装')
        self.assertFalse(apparel.wants_forecast(by_code['600398.SH'], liquidity=False))
        self.assertNotIn('600398.SH', (data.get('conflict_revision') or {}).get('cash_bridge', {}))
        self.assertFalse(by_code['600398.SH'].get('forecast_inputs'))

    def test_score_helpers_use_module_rules(self):
        bank = registry.for_sector('银行')
        self.assertAlmostEqual(common.roe_grade(bank, 0.17), 100)
        self.assertAlmostEqual(common.roe_grade(bank, 0.085), 50)
        self.assertAlmostEqual(common.bank_factor2(bank, 0.16, 0.004, 3.0), 100)
        self.assertAlmostEqual(common.bank_factor2(bank, 0.08, 0.025, 1.5), 0)
        insurance = registry.for_sector('保险')
        self.assertAlmostEqual(common.insurance_factor2(insurance, 2.5), 100)
        self.assertAlmostEqual(common.insurance_factor2(insurance, 1.0), 0)

    def test_forecast_methods_and_special_cases(self):
        data = load()
        valuation_engines.prepare(data, CACHE)
        by_code = {s['code']: s for s in data['stocks']}
        expected = {
            '600309.SH': 'enterprise', '002601.SZ': 'enterprise', '601088.SH': 'enterprise',
            '601919.SH': 'enterprise', '600938.SH': 'enterprise', '601857.SH': 'enterprise',
            '600028.SH': 'owner_cycle', '002594.SZ': 'owner_cycle', '000333.SZ': None,
            '603288.SH': 'cash_bridge', '000538.SZ': 'cash_bridge', '600519.SH': None,
            '600276.SH': 'pharma_segments', '688235.SH': 'revenue',
            '002432.SZ': 'assets', '688271.SH': 'revenue', '300750.SZ': 'revenue',
            '600089.SH': 'segments_pe', '600406.SH': 'revenue', '600377.SH': None,
            # 现金流不适用的公司采用相对估值/NAV：有色三家为正常化PE或EV/EBITDA，雅戈尔为账面NAV，上港为核心PE+股权投资；
            # 青岛港/电投能源仍走 enterprise，海澜/白云山走现金锚。
            '601899.SH': None, '603993.SH': None, '600362.SH': None, '002466.SZ': None,
            '002460.SZ': 'normalized_pe', '002379.SZ': None, '601600.SH': None, '000807.SZ': None,
            '002532.SZ': None, '600219.SH': None, '603799.SH': None, '600111.SH': None,
            '000831.SZ': 'ev_ebitda', '600030.SH': None, '601211.SH': None, '300059.SZ': None,
            '600398.SH': None, '600332.SH': None,
            '600177.SH': 'book_nav', '601717.SH': 'segments_pe', '600018.SH': 'sotp_core_investments',
            '601298.SH': 'enterprise', '600026.SH': 'ev_ebitda', '600428.SH': 'ev_ebitda',
            '002128.SZ': 'enterprise', '600143.SH': 'ev_ebitda', '600160.SH': 'ev_ebitda',
            '600025.SH': 'ev_ebitda', '600875.SH': 'ev_ebitda', '300759.SZ': 'ev_ebitda',
            '002714.SZ': 'ev_ebitda', '300498.SZ': 'ev_ebitda', '600111.SH': 'ev_ebitda',
        }
        for code, method in expected.items():
            got = (by_code[code].get('forecast_inputs') or {}).get('method')
            self.assertEqual(got, method, code)
        self.assertEqual(by_code['600089.SH']['forecast_inputs']['method'], 'segments_pe')
        self.assertEqual(len(by_code['600089.SH']['forecast_inputs']['segments_values']), 3)
        self.assertEqual(by_code['600089.SH']['forecast_inputs']['anchor'],
                         by_code['600089.SH']['forecast_inputs']['segments_values'][1])
        self.assertIn('associate', by_code['000408.SZ']['forecast_inputs'])
        self.assertFalse(by_code['688235.SH']['forecast_inputs']['partial'])
        self.assertIn('service_sales', by_code['688271.SH']['forecast_inputs'])

        # 能源及重型设备：中创智领分部数据补齐后 partial=False，SOTP 三情景通过审计。
        energy = by_code['601717.SH']['forecast_inputs']
        self.assertFalse(energy['partial'])
        self.assertNotIn('数据缺口', energy['note'])
        self.assertEqual(len(energy['segments_values']), 3)
        self.assertEqual(energy['anchor'], energy['segments_values'][1])
        self.assertIn('SOTP', energy['note'])
        self.assertFalse((data.get('special_valuation', {}).get('601717.SH') or {}).get('data_missing'))

        # 雅戈尔改用账面NAV/PB；上港使用核心经营PE＋股权投资组合NAV，不再保留未完成旧专项。
        self.assertNotIn('600177.SH', data.get('special_valuation', {}))
        self.assertNotIn('600018.SH', data.get('special_valuation', {}))
        yago = by_code['600177.SH']['forecast_inputs']
        self.assertEqual(yago['method'], 'book_nav')
        self.assertFalse(yago.get('partial', False))
        self.assertEqual(len(yago['cases']), 3)
        self.assertAlmostEqual(yago['anchor'], by_code['600177.SH']['bps'], places=12)
        port = by_code['600018.SH']['forecast_inputs']
        self.assertEqual(port['method'], 'sotp_core_investments')
        self.assertGreater(port['core_profit'], 50)
        self.assertAlmostEqual(port['equity_investments'], 954.47, delta=.2)
        self.assertEqual(len(port['cases']), 3)

        # 青岛港：港口主业 enterprise + 投资组合三情景加回；中远海能/中远海特：enterprise + 每股净资产托底。
        port = by_code['601298.SH']['forecast_inputs']
        self.assertEqual(len(port['investment_value']), 3)
        self.assertAlmostEqual(port['investment_value'][2], 149.71, delta=0.02)
        self.assertAlmostEqual(port['investment_value'][0], round(port['investment_value'][2] * .70, 2), places=2)
        self.assertAlmostEqual(port['investment_value'][1], round(port['investment_value'][2] * .85, 2), places=2)
        self.assertIn('长期股权投资及其他权益工具投资账面', port['note'])
        self.assertIn('投资收益不进入永续现金流', port['note'])
        for code in ('600026.SH', '600428.SH'):
            f = by_code[code]['forecast_inputs']
            stock = by_code[code]
            self.assertEqual(f['method'], 'ev_ebitda', code)
            self.assertNotIn('nav_floor', f, code)
            self.assertEqual(len(f['cases']), 3)
            self.assertTrue(all(v > 0 for v in f['cases']), code)
            self.assertIn('正常化EV/EBITDA', f['note'], code)
            self.assertFalse(stock.get('val_partial'), code)

    def test_industry_method_descriptions_are_applied(self):
        data = load()
        valuation_engines.prepare(data, CACHE)
        for sector in SECTORS:
            self.assertEqual(data['industry_valuation'][sector]['method'],
                             registry.for_sector(sector).method, sector)

    def test_lithium_normalisation_requires_both_periods(self):
        stock = {'code': '002466.SZ', 'track': '锂', 'annual_finance': [], 'adj': 10}
        metals = registry.for_sector('有色金属')
        for annual, ttm in ((None, 10), (10, None), (-20, 10)):
            with self.subTest(annual=annual, ttm=ttm):
                stock.update(annual_finance=[{'year': 2025, 'adj': annual}], adj=ttm)
                self.assertEqual(metals.inputs(stock, {}, '2026-12-18')[:2], (None, None))

    def test_inputs_are_owned_by_industry_modules(self):
        data = load()
        profiles = json.loads(PROFILES.read_text('utf8'))
        by_code = {s['code']: s for s in data['stocks']}
        # Bank conflict-review rule is in Banks.inputs; other cash and growth use shared helpers.
        bank = registry.for_sector('银行')
        normal = bank.inputs(by_code['600036.SH'], profiles['银行'], data['asof'], False)[1]
        reviewed = bank.inputs(by_code['600036.SH'], profiles['银行'], data['asof'], True)[1]
        self.assertNotEqual(normal, reviewed)
        recent = by_code['600036.SH']['annual_finance'][0]['roe']
        self.assertAlmostEqual(reviewed, 0.85 * by_code['600036.SH']['roe'] + 0.15 * recent)
        start, normal, term, note = registry.for_sector('高速公路').inputs(
            by_code['600377.SH'], profiles['高速公路'], data['asof'], False)
        self.assertIsNotNone(term)
        self.assertGreater(term, 4)
        self.assertIn('核心路产', note)
        self.assertIn('维持性资本开支', note)
        self.assertEqual(registry.for_sector('高速公路').core_share, .69)
        self.assertAlmostEqual(normal, by_code['600377.SH']['cfo'] - 12.0, places=6)
        # 电力 track-specific cash proxies are owned by the power module.
        self.assertIn('核电', registry.for_sector('电力').inputs(
            by_code['003816.SZ'], profiles['电力'], data['asof'], False)[3])
        # 有色金属：按品种 2025 年正常化基数 × 价格折回 × 现金转化率；锂取 2025 与 2026 TTM 各半；宏桥取 2025 归母。
        metals = registry.for_sector('有色金属')
        relative_metals = {'002460.SZ', '600111.SH', '000831.SZ'}
        self.assertEqual({s['code'] for s in data['stocks'] if (s.get('forecast_inputs') or {}).get('method') in ('normalized_pe', 'ev_ebitda') and s['sector'] == '有色金属'}, relative_metals)
        for code, track in NONFERROUS.items():
            if code in relative_metals:
                continue  # overridden by explicit relative models; normalised-earnings inputs retained as research anchor only
            stock = by_code[code]
            start, normal, term, note = metals.inputs(stock, profiles['有色金属'], data['asof'], True)
            self.assertIsNone(term, code)
            self.assertIn('分品种中周期价格锚', note, code)
            annual = next(r['adj'] for r in stock['annual_finance'] if r['year'] == 2025)
            if track == '锂':
                base = .5 * annual + .5 * stock['adj']
            elif code == '002379.SZ':
                base = stock['annual_parent_2025']
            else:
                base = annual
            price_factor = .87 if track == '金' else 1.0
            anchor = base * price_factor
            conversion = NONFERROUS_CONVERSION[track]
            expected_normal = anchor * conversion
            self.assertAlmostEqual(normal, expected_normal, places=6, msg=code)
            expected_start = min(base, 1.5 * anchor) * conversion
            fcf = stock.get('fcf')
            if fcf and fcf > 0 and expected_start > 0:
                expected_start = min(expected_start, fcf * stock['cash_parent_share'])
            expected_start = max(-2 * expected_normal, min(1.5 * expected_normal, expected_start))
            self.assertAlmostEqual(start, expected_start, places=6, msg=code)
            self.assertEqual(stock['track'], track, code)
        self.assertIn('2025 年扣非 507.2 亿元', metals.inputs(
            by_code['601899.SH'], profiles['有色金属'], data['asof'], True)[3])
        self.assertIn('价格折回 0.87', metals.inputs(
            by_code['601899.SH'], profiles['有色金属'], data['asof'], True)[3])
        self.assertIn('2025 年归母 178.6 亿元', metals.inputs(
            by_code['002379.SZ'], profiles['有色金属'], data['asof'], True)[3])
        self.assertIn('2025 年扣非 3.6 亿元与 2026 TTM 扣非 58.2 亿元各半', metals.inputs(
            by_code['002466.SZ'], profiles['有色金属'], data['asof'], True)[3])
        self.assertIn('碳酸锂中周期', metals.inputs(
            by_code['002466.SZ'], profiles['有色金属'], data['asof'], True)[3])
        # 证券：PB-ROE 正常化 ROE，按赛道封顶，当前 ROE 作起点；国泰海通必须扣非口径。
        securities = registry.for_sector('证券')
        notes = {}
        for code in ('600030.SH', '601211.SH', '300059.SZ'):
            stock = by_code[code]
            start, normal, term, note = securities.inputs(stock, profiles['证券'], data['asof'], True)
            notes[code] = note
            cap = SECURITIES_CAP[stock['track']]
            self.assertIsNone(term, code)
            self.assertIn('PB-ROE', note, code)
            self.assertIn(f'上限 {cap:.1%}', note, code)
            self.assertLessEqual(normal, cap + 1e-12, code)
            self.assertAlmostEqual(normal, min(stock['roe_anchor'], cap), places=9, msg=code)
            self.assertAlmostEqual(start, min(stock['roe'], cap), places=9, msg=code)
        self.assertIn('国泰海通', notes['601211.SH'])
        self.assertIn('扣非 213.88 亿元', notes['601211.SH'])
        self.assertIn('不采用一次性收益', notes['601211.SH'])
        self.assertIn('合并海通一次性项', notes['601211.SH'])
        # 服装：海澜之家以 FCF 中位 70%＋扣非 30% 为现金锚（不走现金桥接）。
        apparel = registry.for_sector('服装')
        start, normal, term, note = apparel.inputs(by_code['600398.SH'], profiles['服装'], data['asof'], True)
        self.assertIsNone(term)
        self.assertIn('品牌服饰现金正常化', note)
        self.assertIn('FCF 中位 70%＋扣非 30%', note)
        self.assertIsNotNone(start)
        self.assertIsNotNone(normal)

    def test_enterprise_normalization_is_bounded_and_documented(self):
        data = load()
        valuation_engines.prepare(data, CACHE)
        by_code = {s['code']: s for s in data['stocks']}
        data2 = data
        triggered = set()
        custom = set()
        checked = 0
        for stock in data2['stocks']:
            f = stock.get('forecast_inputs') or {}
            if f.get('method') != 'enterprise':
                continue
            checked += 1
            code = stock['code']
            if '正常区间' not in f['note']:
                # 万华化学由化工模块按披露收入/毛利重算锚；藏格矿业追加联营权益说明；备注与默认公式不同。
                custom.add(code)
                continue
            self.assertEqual(len(f['normal_range']), 2, code)
            five, ten, current = f['normal_five'], f['normal_ten'], f['normal_current']
            env = forecast.ForecastEnv(data, stock, CACHE, data.get('conflict_revision') or {}, None)
            annual_margin = env.basics(env.annual[0])[1]
            sustained = (five and five > 0 and current > 1.6 * five
                         and annual_margin is not None and annual_margin > 1.6 * five)
            if sustained:
                triggered.add(code)
                expected = .55 * five + .20 * ten + .25 * current
                self.assertIn('连续两期高于 1.6×5 年中位', f['note'], code)
                self.assertIn('连续两期', f['note'], code)
            elif five is not None and ten is not None and current is not None and .6 * five <= current <= 1.6 * five:
                expected = .70 * five + .15 * ten + .15 * current
            else:
                expected = .80 * five + .20 * ten
                self.assertNotIn('连续两期高于 1.6×5 年中位', f['note'], code)
            self.assertAlmostEqual(f['anchor'], expected, places=9, msg=code)
        self.assertGreater(checked, 10)
        self.assertEqual(custom, {'600309.SH', '000408.SZ'})
        # 藏格矿业（000408）仅覆盖备注，锚仍为默认正常化公式。
        zangge = by_code['000408.SZ']['forecast_inputs']
        zfive, zten, zcur = zangge['normal_five'], zangge['normal_ten'], zangge['normal_current']
        zexpected = (.70 * zfive + .15 * zten + .15 * zcur if .6 * zfive <= zcur <= 1.6 * zfive
                     else .80 * zfive + .20 * zten)
        self.assertAlmostEqual(zangge['anchor'], zexpected, places=9)
        # 连续两期高利润率最小修复仍保留在企业模型；巨化股份最终采用EV/EBITDA，故不在企业分支触发集合中。
        self.assertEqual(triggered, set())
        giant = by_code['600160.SH']['forecast_inputs']
        self.assertEqual(giant['method'], 'ev_ebitda')
        self.assertGreater(giant['anchor'], 0.10)
        self.assertGreater(giant['ebitda'], 0)
        # 未触发的公司保持原公式（当前值在正常区间内才给 15% 权重）。
        for code in ('600096.SH', '002601.SZ', '601088.SH', '601919.SH'):
            f = by_code[code]['forecast_inputs']
            five, ten, current = f['normal_five'], f['normal_ten'], f['normal_current']
            if .6 * five <= current <= 1.6 * five:
                expected = .70 * five + .15 * ten + .15 * current
            else:
                expected = .80 * five + .20 * ten
            self.assertAlmostEqual(f['anchor'], expected, places=9, msg=code)

    def test_ri_book_grows_with_retained_earnings(self):
        data = load()
        profiles = json.loads(PROFILES.read_text('utf8'))
        stock = next(s for s in data['stocks'] if s['code'] == '600036.SH')
        sector = stock['sector']
        # 招行 ROE 高于折现率：留存越多，剩余收益价值越高。
        low_payout = copy.deepcopy(stock)
        low_payout['payout_proxy'] = 0.0
        high_payout = copy.deepcopy(stock)
        high_payout['payout_proxy'] = 0.9
        base = copy.deepcopy(stock)
        base_cases = industry_valuation.run_cases(base, profiles[sector], data['sectors'][sector],
                                                  data['asof'], True)
        rich = industry_valuation.run_cases(low_payout, profiles[sector], data['sectors'][sector],
                                            data['asof'], True)
        thin = industry_valuation.run_cases(high_payout, profiles[sector], data['sectors'][sector],
                                            data['asof'], True)
        self.assertGreater(rich[1], base_cases[1])
        self.assertGreater(base_cases[1], thin[1])
        full = dict(stock, payout_proxy=1.0)
        actual = industry_valuation.run_cases(full, profiles[sector], data['sectors'][sector], data['asof'], True)[1]
        _, low, high, g_low, g_high, *_ = data['sectors'][sector]
        r, g = (low + high) / 2, (g_low + g_high) / 2
        start, target = full['val_start'], full['val_normal']
        explicit = sum((start + (target - start) * t / 5 - r) / (1 + r)**t for t in range(1, 6))
        expected = full['bps'] * (1 + explicit + (target-r) / (r-g) / (1+r)**5)
        self.assertAlmostEqual(actual, expected)
        # 兴业 ROE 低于折现率：留存反而毁灭价值，账面增长应压低估值。
        low_roe = next(s for s in data['stocks'] if s['code'] == '601166.SH')
        keep = copy.deepcopy(low_roe)
        keep['payout_proxy'] = 0.0
        pay = copy.deepcopy(low_roe)
        pay['payout_proxy'] = 0.9
        keep_cases = industry_valuation.run_cases(keep, profiles[low_roe['sector']],
                                                  data['sectors'][low_roe['sector']], data['asof'], True)
        pay_cases = industry_valuation.run_cases(pay, profiles[low_roe['sector']],
                                                 data['sectors'][low_roe['sector']], data['asof'], True)
        self.assertLess(keep_cases[1], pay_cases[1])

    def test_disagreement_is_warned_and_no_company_is_unvalued(self):
        data = load()
        profiles = json.loads(PROFILES.read_text('utf8'))
        by_code = {s['code']: s for s in data['stocks']}
        self.assertEqual(len(data['stocks']), 118)
        for stock in data['stocks']:
            self.assertFalse(stock.get('val_partial'), stock['code'])
            self.assertFalse(stock.get('valuation_review_hold'), stock['code'])
            self.assertNotEqual(stock['price_status'], '估值缺失', stock['code'])
            self.assertTrue(all(v is not None and v >= 0 for v in
                                (stock['val_stress'], stock['val_central'], stock['val_recovery'])), stock['code'])
            self.assertIsNotNone(stock['val_central_final'], stock['code'])
            self.assertIsNotNone(stock['fair_plo'], stock['code'])
            self.assertIsNotNone(stock['fair_phi'], stock['code'])
        self.assertEqual(sum(s['selected'] for s in data['stocks']), 51)
        # A far-above-model market price only lowers the score and sets a warning.
        for code in ('000831.SZ',):
            stock = by_code[code]
            self.assertEqual(stock['forecast_inputs']['method'], 'ev_ebitda')
            self.assertGreaterEqual(stock['price'], 1.5 * stock['val_central_final'])
            self.assertTrue(stock['valuation_disagreement'])
            self.assertIn('估值分歧', stock['val_note'])
        # Every relative-method company has usable three scenarios and a published central value.
        relative = {code for code, stock in by_code.items()
                    if (stock.get('forecast_inputs') or {}).get('method') in
                    ('ev_ebitda', 'normalized_pe', 'book_nav', 'sotp_core_investments')}
        self.assertEqual(len(relative), 14)
        for code in relative:
            stock = by_code[code]
            self.assertGreater(stock['val_central_final'], 0, code)
        # A stale hold flag from an old snapshot is cleared by re-running its model.
        stale = copy.deepcopy(by_code['002432.SZ'])
        stale['valuation_review_hold'] = True
        stale['valuation_disagreement'] = False
        stale['val_note'] = '旧备注。'
        cases = industry_valuation.run_cases(stale, profiles[stale['sector']],
                                             data['sectors'][stale['sector']], data['asof'], True)
        self.assertTrue(all(v is not None for v in cases))
        self.assertFalse(stale.get('valuation_review_hold'))
        self.assertTrue(stale.get('valuation_disagreement'))
        self.assertNotIn('。。', stale['val_note'])

    def test_relative_valuation_formulas_and_parameters(self):
        data = load()
        specs = json.loads((PACKAGE / '数据/相对估值参数.json').read_text('utf8'))['估值参数']
        by_code = {s['code']: s for s in data['stocks']}
        self.assertEqual(len(specs), 14)
        counts = {}
        for code, spec in specs.items():
            stock = by_code[code]
            f = stock['forecast_inputs']
            method = spec['method']
            counts[method] = counts.get(method, 0) + 1
            self.assertEqual(f['method'], method, code)
            self.assertFalse(stock.get('val_partial'), code)
            self.assertFalse(stock.get('valuation_review_hold'), code)
            self.assertIsNotNone(stock['val_central_final'], code)
            self.assertTrue(all(stock[k] is not None and stock[k] >= 0 for k in ('val_stress', 'val_central', 'val_recovery')), code)
            if method == 'ev_ebitda':
                expected = [max(0.0, (f['ebitda'] * m - f['net_debt']) / stock['shares']) for m in spec['multiples']]
                self.assertEqual(f['multiples'], spec['multiples'], code)
                self.assertAlmostEqual(f['ebitda'], f['revenue'] * f['anchor'] + f['da'], places=8, msg=code)
                self.assertTrue(all(abs(a - b) < 1e-9 for a, b in zip(f['cases'], expected)), code)
            elif method == 'normalized_pe':
                self.assertAlmostEqual(f['normalized_profit'], .5 * (f['annual_profit'] + f['ttm_profit']), places=9)
                expected = [f['normalized_profit'] * m / stock['shares'] for m in spec['multiples']]
                self.assertTrue(all(abs(a - b) < 1e-9 for a, b in zip(f['cases'], expected)), code)
            elif method == 'book_nav':
                expected = [stock['bps'] * m for m in spec['multiples']]
                self.assertTrue(all(abs(a - b) < 1e-9 for a, b in zip(f['cases'], expected)), code)
            elif method == 'sotp_core_investments':
                expected = [(f['core_profit'] * pe + f['equity_investments'] * discount) / stock['shares']
                            for pe, discount in zip(spec['core_pe'], spec['portfolio_discount'])]
                self.assertTrue(all(abs(a - b) < 1e-9 for a, b in zip(f['cases'], expected)), code)
        self.assertEqual(counts, {'ev_ebitda': 11, 'normalized_pe': 1, 'book_nav': 1, 'sotp_core_investments': 1})

    def test_investment_value_is_added_to_port_scenarios(self):
        data = load()
        profiles = json.loads(PROFILES.read_text('utf8'))
        by_code = {s['code']: s for s in data['stocks']}
        stock = copy.deepcopy(by_code['601298.SH'])
        sector = stock['sector']
        cases = industry_valuation.run_cases(stock, profiles[sector], data['sectors'][sector],
                                             data['asof'], True)
        self.assertTrue(all(v is not None and v > 0 for v in cases))
        inv = stock['forecast_inputs']['investment_value']
        shares = stock['shares']
        plain = copy.deepcopy(stock)
        plain['forecast_inputs'].pop('investment_value')
        base_cases = industry_valuation.run_cases(plain, profiles[sector], data['sectors'][sector],
                                                  data['asof'], True)
        for i in range(3):
            self.assertAlmostEqual(cases[i], base_cases[i] + inv[i] / shares, places=6)
        self.assertAlmostEqual(cases[1], 9.5479, delta=0.02)
        # 缺少 investment_value 时港口审计必须报错，防止投资组合被静默漏加。
        broken = copy.deepcopy(stock)
        broken['forecast_inputs'].pop('investment_value')
        ctx = base.AuditContext(data={'stocks': [broken], 'special_valuation': {}},
                                stocks=[broken], cache=CACHE)
        with self.assertRaises(AssertionError):
            registry.for_sector('港口').audit(ctx)

    def test_shipping_cycle_ebitda_is_primary_without_book_floor(self):
        data = load()
        for code in ('600026.SH', '600428.SH'):
            stock = next(s for s in data['stocks'] if s['code'] == code)
            sector = stock['sector']
            parameters = data['sectors'][sector]
            profile = data['industry_valuation'][sector]
            f = stock['forecast_inputs']
            self.assertEqual(f['method'], 'ev_ebitda', code)
            self.assertGreater(f['net_debt'], 0, code)
            self.assertNotIn('nav_floor', f, code)
            self.assertTrue(all(v > 0 for v in f['cases']), code)
            self.assertEqual(len(f['cases']), 3, code)
            base = industry_valuation.run_cases(stock, profile, parameters, data['asof'])
            self.assertEqual(len(base), 3, code)
            self.assertFalse(stock.get('val_partial'), code)
    def test_securities_are_excluded_from_ocf_cash_quality(self):
        data = load()
        valuation_engines.prepare(data, CACHE)
        audit.cash_quality(data, CACHE)
        by_code = {s['code']: s for s in data['stocks']}
        for code in ('600030.SH', '601211.SH', '300059.SZ'):
            stock = by_code[code]
            self.assertEqual(stock['factor2'], 50, code)
            self.assertIsNone(stock['cash_parent_share'], code)
            self.assertIsNone(stock['cfo3pct'], code)
        # 有色/服装/白云山等非金融现金质量仍照常计算（无 forecast 的现金/周期家族）。
        for code in ('601899.SH', '600398.SH', '600332.SH'):
            stock = by_code[code]
            self.assertIsNotNone(stock['factor2'], code)
            self.assertIsNotNone(stock['cash_parent_share'], code)
        # 青岛港有 enterprise 预测，factor2 照算但不做归母现金占比折算。
        self.assertIsNotNone(by_code['601298.SH']['factor2'])
        self.assertIsNone(by_code['601298.SH']['cash_parent_share'])

    def test_cases_match_snapshot_for_representative_companies(self):
        data = load()
        by_code = {s['code']: s for s in data['stocks']}
        profiles = json.loads(PROFILES.read_text('utf8'))
        codes = ('600036.SH', '601318.SH', '600900.SH', '600519.SH', '603288.SH',
                 '600309.SH', '002594.SZ', '300750.SZ', '600276.SH', '000538.SZ',
                 '600377.SH', '000408.SZ', '600089.SH', '002432.SZ',
                 '601899.SH', '600362.SH', '002379.SZ', '600030.SH', '300059.SZ',
                 '600398.SH', '600177.SH', '601717.SH', '600018.SH', '601298.SH',
                 '600026.SH', '600428.SH', '002128.SZ', '600332.SH')
        for code in codes:
            stock = copy.deepcopy(by_code[code])
            sector = stock['sector']
            cases = industry_valuation.run_cases(stock, profiles[sector],
                                                 data['sectors'][sector], data['asof'],
                                                 bool(data.get('conflict_revision')))
            self.assertEqual(len(cases), 3, code)
            self.assertTrue(all(v is not None for v in cases), code)
            self.assertAlmostEqual(cases[1], stock['val_central'], delta=0.02, msg=code)


class AuditTest(unittest.TestCase):
    def test_current_snapshot_passes_full_and_industry_audit(self):
        data = load()
        audit.audit(data, CACHE)
        ctx = base.AuditContext(data=data, stocks=data['stocks'], cache=CACHE)
        for sector in SECTORS:
            registry.for_sector(sector).audit(ctx)

    def test_industry_audit_detects_bank_buffer_tamper(self):
        data = load()
        bank = next(s for s in data['stocks'] if s['sector'] == '银行')
        bank['factor2'] = (bank['factor2'] or 0) + 1
        ctx = base.AuditContext(data=data, stocks=data['stocks'], cache=CACHE)
        with self.assertRaises(AssertionError):
            registry.for_sector('银行').audit(ctx)

    def test_industry_audit_detects_insurance_entity_tamper(self):
        data = load()
        item = next(s for s in data['stocks'] if s['sector'] == '保险')
        item['f2_solvency_entity'] = ''
        ctx = base.AuditContext(data=data, stocks=data['stocks'], cache=CACHE)
        with self.assertRaises(AssertionError):
            registry.for_sector('保险').audit(ctx)

    def test_industry_audit_detects_chemical_associate_missing(self):
        data = load()
        item = next(s for s in data['stocks'] if s['code'] == '000408.SZ')
        item['forecast_inputs'].pop('associate')
        ctx = base.AuditContext(data=data, stocks=data['stocks'], cache=CACHE)
        with self.assertRaises(AssertionError):
            registry.for_sector('化工').audit(ctx)

    def test_energy_equipment_sotp_complete_passes_audit(self):
        data = load()
        item = next(s for s in data['stocks'] if s['code'] == '601717.SH')
        self.assertEqual(item['forecast_inputs']['method'], 'segments_pe')
        self.assertFalse(item['forecast_inputs']['partial'])
        self.assertFalse((data.get('special_valuation', {}).get('601717.SH') or {}).get('data_missing'))
        ctx = base.AuditContext(data=data, stocks=data['stocks'], cache=CACHE)
        registry.for_sector('能源及重型设备').audit(ctx)

    def test_industry_audit_detects_energy_equipment_partial_mismatch(self):
        data = load()
        item = next(s for s in data['stocks'] if s['code'] == '601717.SH')
        item['forecast_inputs']['partial'] = True
        ctx = base.AuditContext(data=data, stocks=data['stocks'], cache=CACHE)
        with self.assertRaises(AssertionError):
            registry.for_sector('能源及重型设备').audit(ctx)

    def test_industry_audit_detects_securities_cap_tamper(self):
        data = load()
        item = next(s for s in data['stocks'] if s['code'] == '300059.SZ')
        item['val_normal'] = .20
        ctx = base.AuditContext(data=data, stocks=data['stocks'], cache=CACHE)
        with self.assertRaises(AssertionError):
            registry.for_sector('证券').audit(ctx)

    def test_industry_audit_detects_nonferrous_note_tamper(self):
        data = load()
        item = next(s for s in data['stocks'] if s['code'] == '601899.SH')
        item['val_note'] = '普通 FCFF 估值。'
        ctx = base.AuditContext(data=data, stocks=data['stocks'], cache=CACHE)
        with self.assertRaises(AssertionError):
            registry.for_sector('有色金属').audit(ctx)


class ReportTest(unittest.TestCase):
    def test_reports_include_industry_specific_sections(self):
        data = load()
        with tempfile.TemporaryDirectory() as tmp:
            generate_reports.generate(data, tmp)
            out = Path(tmp) / '行业报告'
            report = (out / '护城河与估值分析.md').read_text('utf8')
            sections = report.split('<a id="sector-')[1:]
            texts = dict(part.split('"></a>', 1) for part in sections)
            self.assertEqual(set(texts), set(SECTORS))
            self.assertIn('内含价值', texts['保险'])
            self.assertIn('P/EV 法', texts['保险'])
            self.assertIn('终值占比', texts['电力'])
            self.assertIn('高情景终值占比超过 75%', texts['电力'])
            self.assertIn('低 PB 与周期底部筛选', texts['化工'])
            self.assertIn('藏格矿业分部估值', texts['化工'])
            self.assertIn('油气供给情景', texts['油气与石化'])
            self.assertIn('净息差或净利息收益率', texts['银行'])
            self.assertIn('五粮液的近 12 个月股息', texts['白酒'])
            self.assertIn('本组包含乳品', texts['食品饮料'])
            self.assertIn('商业化 DCF＋管线组合 rNPV', texts['创新药'])
            # 特色行业专项说明
            self.assertIn('分品种中周期价格锚', texts['有色金属'])
            self.assertIn('PB-ROE', texts['证券'])
            self.assertIn('正常化 ROE', texts['证券'])
            self.assertIn('品牌服饰现金正常化', texts['服装'])
            self.assertIn('账面NAV/PB', texts['服装'])
            self.assertIn('煤机周期正常化', texts['能源及重型设备'])
            self.assertIn('SOTP', texts['能源及重型设备'])
            self.assertIn('港口主业 FCFF', texts['港口'])
            self.assertIn('核心经营PE＋股权投资NAV', texts['港口'])
            self.assertIn('股权投资账面或组合中值亿元', texts['港口'])
            review = (Path(tmp) / 'Model/研究/估值复核.md').read_text('utf8')
            for stock in data['stocks']:
                self.assertEqual(review.count(stock['name'] + ' ' + stock['code'] + ' |'), 1)
            summary = (Path(tmp) / '投资优先级汇总.md').read_text('utf8')
            self.assertIn('当前快照敏感性检验', summary)
            self.assertIn('30 个行业估值与入选', summary)
            self.assertIn('印制电路板', texts)
            self.assertIn('集成电路封测', texts)
            self.assertIn('玻璃玻纤', texts)
            self.assertIn('合成树脂', texts)
            self.assertIn('估值余量排序（全样本）', summary)


# ===== merged from cross listing =====
def clip(value):
    return max(0.0, min(100.0, value))


class CrossListingPolicyTest(unittest.TestCase):
    def test_tier_boundaries(self):
        self.assertEqual(tier(-0.0500), '深度折价')
        self.assertEqual(tier(-0.0499), '折价')
        self.assertEqual(tier(-0.0300), '折价')
        self.assertEqual(tier(-0.0299), '平价区间')
        self.assertEqual(tier(0.0300), '平价区间')
        self.assertEqual(tier(0.0301), 'A股溢价')

    def test_bonus_requires_discount_and_below_central(self):
        self.assertEqual(bonus(-0.060, True), 2.0)
        self.assertEqual(bonus(-0.050, True), 2.0)
        self.assertEqual(bonus(-0.049, True), 1.0)
        self.assertEqual(bonus(-0.030, True), 1.0)
        self.assertEqual(bonus(-0.029, True), 0.0)
        self.assertEqual(bonus(-0.060, False), 0.0)   # 折价但已达中性价（如药明）
        self.assertEqual(bonus(0.100, True), 0.0)     # A 股溢价
        self.assertEqual(bonus(None, True), 0.0)

    def test_policy_can_be_disabled_or_customised(self):
        self.assertEqual(bonus(-0.060, True, {**DEFAULT_AH_POLICY, 'enabled': False}), 0.0)
        relaxed = {**DEFAULT_AH_POLICY, 'require_below_central': False}
        self.assertEqual(bonus(-0.060, False, relaxed), 2.0)
        custom = {**DEFAULT_AH_POLICY, 'discount': -0.02, 'deep': -0.04,
                  'discount_bonus': 0.5, 'deep_bonus': 1.5}
        self.assertEqual(bonus(-0.025, True, custom), 0.5)
        self.assertEqual(bonus(-0.045, True, custom), 1.5)
        self.assertEqual(bonus(-0.060, True), 2.0)    # 不改默认策略


class CurrentSnapshotTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = json.loads(MODEL.read_text(encoding='utf-8'))
        cls.rows = snapshot(cls.model)
        cls.stocks = {s['code']: s for s in cls.model['stocks']}
        cls.policy = cls.model.get('ah_policy') or DEFAULT_AH_POLICY

    def test_snapshot_covers_all_pairs(self):
        self.assertEqual(len(self.rows), len(PAIRS))
        self.assertEqual(len(self.rows), 47)
        self.assertEqual(len({r[0] for r in self.rows}), 47)
        for row in self.rows:
            self.assertEqual(len(row), 16)
            self.assertIsInstance(row[13], str)  # 评审提示（flag）
            self.assertEqual(row[14], tier(row[9]))
            self.assertEqual(row[15], bonus(row[9], row[10] is not None and row[5] < row[10], self.policy))

    def test_seven_hong_kong_pairs_and_scores(self):
        expected = {'601600.SH': ('02600', 5.935), '601717.SH': ('00564', 12.51),
                    '601298.SH': ('06198', 8.305), '601899.SH': ('02899', 24.64),
                    '603993.SH': ('03993', 11.26), '600026.SH': ('01138', 14.75),
                    '601211.SH': ('02611', 11.53)}
        rows = {row[0]: row for row in self.rows}
        for code, (hk_code, hk_price) in expected.items():
            row = rows[code]
            stock = self.stocks[code]
            self.assertEqual((row[2], row[6]), (hk_code, hk_price))
            self.assertEqual(row[4], self.model['asof'])
            self.assertAlmostEqual(row[9], row[5]/(hk_price*row[7])-1)
            self.assertAlmostEqual(stock['ah_spread'], row[9])
            self.assertEqual(stock['ah_bonus'], row[15])
            self.assertEqual(row[15], 0)
            self.assertGreaterEqual(row[11], 34)
            self.assertIsNotNone(row[12])
            self.assertGreaterEqual(row[12], 0)
            self.assertLessEqual(row[12], 1)

    def test_partial_collection_keeps_existing_pairs(self):
        import cross_listing as cross
        from unittest.mock import patch
        model = {
            'asof': '2026-12-21',
            'stocks': [{'code': '600026.SH', 'name': '中远海能'},
                       {'code': '601600.SH', 'name': '中国铝业'}],
            'history': [['601600.SH', '中国铝业', '2026-11-30', 7.0],
                        ['601600.SH', '中国铝业', '2026-12-21', 7.73]],
        }
        old = ['600026.SH', '01138', '中远海能', '中远海能', '2026-12-21', '16.49', '14.75', '0.85618']
        def quote(url, params):
            if url.startswith(cross.FX):
                return {'rates': {'2026-11-30': {'CNY': .86}, '2026-12-21': {'CNY': .85}}}
            interval = params['param'].split(',')[1]
            date, close = ('2026-11-30', 5.8) if interval == 'month' else ('2026-12-21', 5.935)
            return {'data': {'hk02600': {interval: [[date, 5.8, close, 6, 5, 100]],
                                        'qt': {'hk02600': ['', '中国铝业']}}}}
        with TemporaryDirectory() as folder:
            path = Path(folder)/'pairs.csv'
            with path.open('w', encoding='utf-8-sig', newline='') as handle:
                writer = csv.writer(handle)
                writer.writerow(('A代码','港股代码','A简称','港股简称','日期','A股元','港股港元','元每港元'))
                writer.writerow(old)
            with patch.object(cross, 'FILE', path), patch.object(cross, 'PAIRS', {'600026': '01138', '601600': '02600'}), patch.object(cross, 'request', side_effect=quote):
                cross.collect(model, ['601600'])
            with path.open(encoding='utf-8-sig', newline='') as handle:
                rows = list(csv.reader(handle))[1:]
            self.assertEqual(rows[0], old)
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[-1][4:], ['2026-12-21', '7.73', '5.935', '0.85618'])

    def test_bonus_only_when_below_central(self):
        discounted = [r for r in self.rows if r[9] <= -0.03]
        self.assertEqual(len(discounted), 3)
        expected = {'300750.SZ': 2.0, '603259.SH': 0.0, '600036.SH': 1.0}
        self.assertEqual({r[0]: r[15] for r in discounted}, expected)
        for row in self.rows:
            if row[15] > 0:
                self.assertLess(row[5], row[10], row[0])  # A 收盘必须低于含溢价中性价

    def test_equity_events_require_evidence_and_actual_cancellation(self):
        from refresh_prices import capital_adjustments
        end = '2026-12-21'
        event = dict(kind='回购注销', confirmed=True, url='source', published=end, date='2026-06-21',
                     market_buyback=True, cancelled=100, before=10000)
        self.assertEqual(capital_adjustments([event,event],end), ({},1))
        for changes in (dict(date='2026-06-20'), dict(date=None), dict(market_buyback=False),
                        dict(cancelled=99), dict(confirmed=False), dict(url=''), dict(published='2026-12-22')):
            self.assertEqual(capital_adjustments([dict(event,**changes)],end), ({},0))
        pledge=dict(event,kind='质押',date='2025-12-21')
        risks=[pledge,pledge,dict(pledge,kind='司法拍卖'),dict(pledge,kind='流通增加',date='2025-12-20')]
        self.assertEqual(capital_adjustments(risks,end), ({'质押':.5,'司法拍卖':2},0))
        self.assertEqual(capital_adjustments([dict(pledge,clearly_positive=True)],end), ({'质押':.5},0))
        self.assertEqual(capital_adjustments([dict(pledge,clearly_positive=True,reason='核实依据')],end), ({},0))

    def test_graded_risk_boundaries(self):
        from refresh_prices import capital_adjustments, governance_score
        end = '2026-12-21'
        e = dict(confirmed=True, published=end, date=end, url='source', kind='发行或转股')
        for size, expected in [(.01,.5),(.5,1),(2,2),(5,4),(10,6)]:
            issued = dict(e, ratio_pct=size)
            points,_ = capital_adjustments([issued,issued],end)
            self.assertEqual(points['发行或转股'],expected)
        buy = dict(e,kind='回购注销',cancelled=300,before=10000,market_buyback=True)
        for price,expected in [(8,5),(10,4),(11,3)]:
            self.assertEqual(capital_adjustments([dict(buy,average_price=price)],end,central=10)[1],expected)
        s = dict(sector='电力',asset=100,liab=60,bond_risk=True,disclosure_risk=True,
                 capital_events=[dict(e,ratio_pct=12),dict(e,kind='质押',ratio_pct=3)],
                 risk_inputs=dict(bond_yi=9,material=True))
        governance_score(s,self.model['risk_settings'],end)
        self.assertEqual((s['ordinary_raw'],s['conduct_penalty']),(11,8))
        s['risk_inputs']['debt_distress']=dict(points=6,url='source',reason='偿债事项')
        governance_score(s,self.model['risk_settings'],end)
        self.assertEqual((s['bond_penalty'],s['conduct_penalty']),(0,14))

    def test_selection_for_every_company(self):
        stocks = self.model['stocks']
        self.assertEqual({s['name'] for s in stocks if s['buyback_bonus']}, {'美的集团','南山铝业'})
        for s in stocks:
            n = sum(t['sector']==s['sector'] for t in stocks)
            quota = 3 if n<=6 else min(5,(n+1)//2)
            self.assertEqual(s['selected'],s['rank']<=quota and s['score']>=60,s['code'])
            self.assertEqual(s['ordinary_penalty'], min(6,s['equity_penalty']+s['bond_penalty']+s['reduction_penalty']))
            self.assertAlmostEqual(s['conduct_penalty'],s['ordinary_penalty']+s['disclosure_penalty']+s['distress_penalty'])
            if s['bond_risk'] and s['sector']!='银行':
                self.assertTrue(.5 <= s['bond_penalty'] <= 3)
            else:
                self.assertEqual(s['bond_penalty'],0)
        self.assertTrue(next(s for s in stocks if s['name']=='海尔智家')['selected'])

    def test_final_score_determines_rank_and_selection(self):
        for stock in self.model['stocks']:
            ah = stock.get('ah_bonus') or 0.0
            expected = clip(stock['score_base'] + stock['bonus'] + ah + stock['buyback_bonus'] - stock['penalty'])
            self.assertAlmostEqual(stock['score'], expected, places=9, msg=stock['code'])
            self.assertAlmostEqual(stock['eligibility_score'],
                                   expected, places=9,
                                   msg=stock['code'])
            self.assertEqual(stock.get('ah_bonus'), bonus(stock.get('ah_spread'),
                                                          stock.get('ah_below_central', False), self.policy))

    def test_current_bonus_values_and_selection(self):
        self.assertEqual(self.stocks['300750.SZ']['ah_bonus'], 2.0)
        self.assertEqual(self.stocks['600036.SH']['ah_bonus'], 1.0)
        self.assertEqual(self.stocks['603259.SH']['ah_bonus'], 0.0)
        self.assertEqual(sum(s['selected'] for s in self.model['stocks']), 51)
        self.assertEqual({s['code'] for s in self.model['stocks'] if s['selected'] and s['code'] in {
            '002463.SZ', '002916.SZ', '002938.SZ', '600183.SH', '002384.SZ', '300476.SZ', '002636.SZ',
            '600584.SH', '002156.SZ', '002185.SZ', '600176.SH', '002080.SZ', '605589.SH', '300014.SZ'}},
            {'002463.SZ','002916.SZ','600183.SH'})
        for code in ('600026.SH', '600428.SH'):
            self.assertFalse(self.stocks[code]['val_partial'])
            self.assertIsNotNone(self.stocks[code]['val_central_final'])
        self.assertEqual({s['code'] for s in self.model['stocks'] if s['selected'] and (s.get('forecast_inputs') or {}).get('method') in ('ev_ebitda', 'normalized_pe', 'book_nav', 'sotp_core_investments')}, {'600160.SH','600875.SH','600026.SH', '600428.SH', '600018.SH'})
        self.assertEqual(self.model['selection']['min_score'], 60)


class SegmentValuationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = json.loads(MODEL.read_text(encoding='utf-8'))
        cls.by_code = {s['code']: s for s in cls.model['stocks']}
        cls.segment_codes = {s['code'] for s in cls.model['stocks']
                             if (s.get('forecast_inputs') or {}).get('method') == 'segment_fcff'}
        cls.tables = segment_fcff.load_inputs()

    def diagnostics(self, stock):
        env = forecast.ForecastEnv(
            {}, {k: stock[k] for k in ('code', 'sector', 'track', 'period', 'shares', 'price')},
            CACHE, {}, None)
        return segment_fcff.compute_for_env(env, self.tables)

    def test_fourteen_companies_have_two_valuation_engines(self):
        self.assertEqual(len(self.segment_codes), 14)
        sectors = {self.by_code[c]['sector'] for c in self.segment_codes}
        self.assertEqual(sectors, {'印制电路板', '集成电路封测', '玻璃玻纤', '合成树脂', '动力电池'})
        for code in sorted(self.segment_codes):
            stock = self.by_code[code]
            inputs = stock['forecast_inputs']
            self.assertEqual(inputs['method'], 'segment_fcff', code)
            cases, ev = inputs['cases'], inputs['ev_cases']
            self.assertEqual(len(cases), 3, code)
            self.assertEqual(len(ev), 3, code)
            self.assertTrue(0 <= cases[0] <= cases[1] <= cases[2], code)
            self.assertTrue(0 <= ev[0] <= ev[1] <= ev[2], code)
            row = self.diagnostics(stock)
            self.assertTrue(0 < row['da_ratio'] < .30, code)
            self.assertTrue(0 < row['anchor'] * .80 * row['turnover'] < .50, code)
            self.assertLessEqual(row['low_margin'], row['anchor'], code)
            self.assertLessEqual(row['anchor'], row['high_margin'], code)
            self.assertAlmostEqual(ev[1], row['ev_cases'][1], places=9, msg=code)
            self.assertAlmostEqual(inputs['fcff_cases'][1], row['cases'][1][0], places=9, msg=code)
            if inputs.get('primary_engine') == 'ev_ebitda':
                self.assertAlmostEqual(cases[1], ev[1], places=9, msg=code)
                self.assertIn('EV/EBITDA为主估值', inputs['note'], code)
            else:
                self.assertAlmostEqual(cases[1], row['cases'][1][0], places=9, msg=code)
            if row['cases'][1][1] is not None:
                self.assertGreaterEqual(row['cases'][1][1], 0, code)

    def test_segment_rate_sensitivity_and_review_status(self):
        for code in self.segment_codes:
            stock = copy.deepcopy(self.by_code[code])
            sector = stock['sector']
            params = list(self.model['sectors'][sector])
            params[1] += .01
            params[2] += .01
            shifted = industry_valuation.run_cases(stock, self.model['industry_valuation'][sector],
                                                   params, self.model['asof'])
            if stock['forecast_inputs']['primary_engine'] == 'fcff':
                self.assertLess(shifted[1], stock['val_central'], code)
                self.assertIsNotNone(stock['terminal_share_lo'], code)
            else:
                self.assertLess(shifted[1], stock['val_central'], code)
                self.assertGreater(stock['terminal_share_lo'], 0, code)
        sample = self.by_code['300014.SZ']
        self.assertIn('优先核查', generate_reports.review_status(sample))
        self.assertEqual(generate_reports.review_status(dict(sample, val_partial=True)), '估值待复核')
        self.assertEqual(generate_reports.review_status(dict(sample, val_central=None)), '估值缺失')

    def test_segment_inputs_reconcile_to_disclosed_revenue(self):
        path = PACKAGE / '数据/公司分部收入假设.csv'
        with path.open(encoding='utf-8-sig', newline='') as stream:
            mix = list(csv.DictReader(stream))
        sectors = {code: self.by_code[code]['sector'] for code in self.segment_codes}
        totals = {}
        for row in mix:
            totals[row['代码']] = totals.get(row['代码'], 0.0) + float(row['基期收入亿元'])
            if row['代码'] == '002384.SZ':
                self.assertEqual(row['基期'], '2026H1')
            else:
                self.assertEqual(row['基期'], '2025年报')
        self.assertEqual(set(totals), set(sectors))
        for code, total in totals.items():
            if code == '002384.SZ':
                self.assertAlmostEqual(total, 277.9768397288, places=6)
                continue
            stock = {'code': code, 'sector': sectors[code], 'track': sectors[code], 'period': '2026-09-30'}
            env = forecast.ForecastEnv({}, stock, CACHE, {}, None)
            self.assertAlmostEqual(total, env.basics('2025-12-31')[0], places=6, msg=code)

    def test_depreciation_components_add_up(self):
        path = PACKAGE / '数据/公司折旧摊销基础数据.csv'
        with path.open(encoding='utf-8-sig', newline='') as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 14)
        parts = ('2025固定资产折旧亿元', '2025使用权资产折旧亿元', '2025无形资产摊销亿元',
                 '2025长期待摊费用摊销亿元', '2025投资性房地产折旧亿元')
        for row in rows:
            self.assertAlmostEqual(sum(float(row[key]) for key in parts),
                                   float(row['2025折旧摊销合计亿元']), places=8, msg=row['代码'])

    def test_workbook_has_one_unified_118_company_model(self):
        codes = self.segment_codes
        self.assertEqual(len(self.model['stocks']), 118)
        self.assertEqual(len(self.model['sectors']), 30)
        self.assertEqual(len(self.model['leaders']), 57)
        self.assertEqual(self.model['risk_settings']['bond_penalty'], 3)
        self.assertEqual(self.model['risk_settings']['reduction_penalty'], 5)
        self.assertEqual(self.model['risk_settings']['disclosure_penalty'], 2)
        book = load_workbook(WORKBOOK, data_only=True)
        try:
            self.assertNotIn('新增企业估值', book.sheetnames)
            self.assertEqual(len(book.sheetnames), 15)
            ranking = book['行业排名']
            rows = list(ranking.values)
            headers = list(rows[6])
            code_col = headers.index('证券代码') + 1
            self.assertEqual(len(rows) - 7, 118)
            ranked_codes = [row[code_col - 1] for row in rows[7:]]
            self.assertEqual(len(ranked_codes), 118)
            self.assertEqual(set(ranked_codes), set(self.by_code))
            self.assertTrue(codes <= set(ranked_codes))
            valuation = book['企业估值']
            val_rows = list(valuation.values)[7:]
            self.assertEqual(len(val_rows), 118)
            self.assertTrue(set(self.by_code) <= {row[2] for row in val_rows})
        finally:
            book.close()

    def test_segment_companies_join_main_ranking_with_risk_deductions(self):
        codes = self.segment_codes
        by_code = self.by_code
        for code in codes:
            stock = by_code[code]
            self.assertEqual(stock['forecast_inputs']['method'], 'segment_fcff', code)
            self.assertIn('rank', stock)
            self.assertIn('full_rank', stock)
            if stock['selected']:
                self.assertIn('global_rank', stock)
        expected_penalties = {'002463.SZ': 1.5, '002916.SZ': 2, '002938.SZ': 3.25, '600183.SH': 5,
                              '002384.SZ': 5.43413918462481,
                              '300476.SZ': 6, '002636.SZ': 2, '605589.SH': 4.25, '300014.SZ': 10}
        for code, penalty in expected_penalties.items():
            self.assertAlmostEqual(by_code[code]['penalty'], penalty, places=8, msg=code)
        for code in ('600584.SH', '002156.SZ', '002185.SZ', '600176.SH'):
            self.assertGreaterEqual(by_code[code]['penalty'], 5, code)
        self.assertEqual({code for code in codes if by_code[code]['selected']}, {'002463.SZ','002916.SZ','600183.SH'})
        self.assertEqual({code for code in codes if by_code[code].get('forecast_inputs', {}).get('primary_engine') == 'ev_ebitda'},
                         {'002384.SZ', '600584.SH', '002156.SZ', '002185.SZ'})
        self.assertAlmostEqual(by_code['600183.SH']['eligibility_score'], 60.78591137832521, places=6)
        self.assertIn('广新集团', by_code['600183.SH']['risk_note'])
        self.assertIn('警示函', by_code['300014.SZ']['risk_note'])


# ===== merged from three-year prices =====
def quarter_ends(start_year, end_year):
    days = []
    for year in range(start_year, end_year + 1):
        for month_day in ('03-31', '06-30', '09-30', '12-31'):
            days.append(f'{year}-{month_day}')
    return days


def case(logret, target_m, track='样本'):
    return {'track': track, 'logret': logret, 'target_m': target_m, 'ret': math.exp(logret) - 1}


def two_code_setup():
    asof = '2024-03-31'
    ends = quarter_ends(2012, 2024)
    origin_ends = [d for d in ends if '2012-12-31' <= d <= '2020-12-31']
    quotes = {code: {day: base * 1.05 ** i for i, day in enumerate(ends)}
              for code, base in (('AAA', 10), ('BBB', 20))}
    history = []
    for code in ('AAA', 'BBB'):
        for day in origin_ends:
            history.append([code, code, day, quotes[code][day], None, 10, 1, None, '2000-01-01', '2000-01-01'])
        history.append([code, code, asof, quotes[code][asof], None, 10, 1, None, '2000-01-01', '2000-01-01'])
    data = {'asof': asof, 'stocks': [{'code': c, 'name': c, 'track': '样本'} for c in ('AAA', 'BBB')],
            'history': history}
    return data, quotes


def oracle_row(code, track, target, spot, ratio):
    row = [0.0] * 24
    row[0], row[1], row[3] = code, track, target
    row[4], row[5], row[6] = spot, spot, spot * ratio
    return row


def interval_rows():
    origins = quarter_ends(2005, 2021)
    pattern = (-0.6, -0.4, -0.1, 0.0, 0.2, 0.5, 0.9, 0.3)
    raw, cases = [], []
    for i, origin in enumerate(origins):
        target = f'{int(origin[:4]) + 3}{origin[4:]}'
        logret = pattern[i % len(pattern)]
        raw.append({'track': '样本', 'logret': logret, 'target_m': month(target),
                    'ret': math.exp(logret) - 1})
        row = [0.0] * 24
        row[2], row[3] = origin, target
        row[4], row[5], row[6] = 10.0, 10.0, 10.0 * math.exp(logret)
        row[8], row[13] = abs(10.0 - row[6]), math.exp(logret) - 1
        cases.append(row)
    return raw, cases


class ThreeYearTest(unittest.TestCase):
    def test_hfq_loss_weights_high_price_origins(self):
        rows = [
            {'code':'A','target':'2021-12-31','adjusted':10,'actual_hfq':30},
            {'code':'B','target':'2022-12-30','adjusted':10,'actual_hfq':20},
            {'code':'A','target':'2023-12-29','adjusted':40,'actual_hfq':32},
        ]
        self.assertEqual(track_multiple(rows[:2]), 1)
        self.assertAlmostEqual(track_multiple(rows), .8)
        self.assertFalse(fit_available(rows[:2]))   # 只有 2 个到期年份
        self.assertTrue(fit_available(rows))        # 2 家公司、3 个到期年份

    def test_quantile_linear_interpolation(self):
        self.assertAlmostEqual(quantile([0, 10], .1), 1.0)
        self.assertAlmostEqual(quantile([1, 2, 3, 4], .5), 2.5)
        self.assertAlmostEqual(quantile([5], .9), 5)

    def test_band_only_uses_outcomes_matured_before_origin(self):
        matured = [case(-0.5 + i * 0.03, 100 + i, '白酒' if i % 2 else '银行') for i in range(30)]
        future = [case(5.0, 200, '白酒')] * 5
        sample = matured + future
        low, high, probability, source = band(sample, 200)
        self.assertEqual(source, '全样本')
        self.assertAlmostEqual(low, quantile([c['logret'] for c in matured], .10))
        self.assertAlmostEqual(high, quantile([c['logret'] for c in matured], .90))
        self.assertAlmostEqual(probability, sum(c['logret'] > 0 for c in matured) / 30)
        # 移走未来样本不影响区间；tracks 被合并而不是分开估计
        self.assertEqual(band(matured, 200), (low, high, probability, '全样本'))

    def test_band_falls_back_when_sample_small(self):
        sample = [case(0.1, 90 + i) for i in range(29)]
        self.assertEqual(band(sample, 130), (DEFAULT_Q10, DEFAULT_Q90, None, '默认'))
        sample.append(case(0.1, 129))  # 成熟样本达到 30 笔，切换为全样本
        self.assertEqual(band(sample, 130)[3], '全样本')

    def test_expanding_window_adds_only_past_targets(self):
        sample = [case(-0.2, 90 + i) for i in range(30)]
        self.assertEqual(band(sample, 120)[3], '全样本')
        self.assertEqual(band(sample, 100)[3], '默认')
        sample += [case(1.0, 125) for _ in range(30)]
        later = band(sample, 130)
        self.assertEqual(later[3], '全样本')
        self.assertLess(later[0], 0.5)  # 新加入的高收益样本尚不能进入更早窗口

    def test_evaluate_zero_drift_bands_and_return_units(self):
        code, asof = 'TEST', '2024-03-31'
        ends = quarter_ends(2012, 2024)
        origin_ends = [d for d in ends if '2012-12-31' <= d <= '2020-12-31']
        quotes = {code: {day: 10 * 1.05 ** i for i, day in enumerate(ends)}}
        history = []
        for day in origin_ends:
            history.append([code, '测试', day, quotes[code][day], None, 10, 1, None, '2000-01-01', '2000-01-01'])
        history.append([code, '测试', asof, quotes[code][asof], None, 10, 1, None, '2000-01-01', '2000-01-01'])
        data = {'asof': asof, 'stocks': [{'code': code, 'name': '测试', 'track': '样本'}], 'history': history}
        raw, cases, predictions = evaluate(data, quotes)
        self.assertEqual(len(raw), 33)
        self.assertEqual(len(cases), 33)
        for row in cases:
            self.assertEqual(len(row), 24)
            self.assertEqual(row[23], '否')              # 单一公司无同赛道倍数
            self.assertEqual(row[7], row[4])             # 零漂移预测=起点价
            self.assertEqual(row[6], row[9])             # 折合起点元实际值
            self.assertEqual(row[14], '是')              # 默认区间覆盖了 1.05**12 的涨幅
            # 33 个季度起点、3 年持有期，任一 origin 最多只有 21 笔已到期样本，故回测行全部用默认区间
            self.assertEqual(row[15], '默认')
        expected_log = 12 * math.log(1.05)
        self.assertAlmostEqual(cases[0][13], math.exp(expected_log) - 1, places=6)
        # 回测行均为默认区间（-55%~+65% 对数收益），不是全样本分位
        self.assertAlmostEqual(cases[-1][11], cases[-1][4] * math.exp(DEFAULT_Q10), places=2)
        self.assertAlmostEqual(cases[-1][12], cases[-1][4] * math.exp(DEFAULT_Q90), places=2)
        live = predictions[0]
        self.assertEqual(len(live), 16)
        self.assertEqual(live[0], code)
        self.assertEqual(live[3], asof)
        self.assertEqual(live[6], live[4])               # 目标价=起点收盘
        self.assertEqual(live[7], live[5])               # 后复权目标=起点后复权
        self.assertAlmostEqual(live[8], live[4] * 1.05 ** 12, places=2)
        self.assertAlmostEqual(live[9], live[4] * 1.05 ** 12, places=2)
        self.assertEqual(live[10], 0.0)
        self.assertAlmostEqual(live[12], 1.05 ** 12 - 1, places=6)  # 区间收益为简单收益
        self.assertEqual(live[14:], ['零漂移+历史区间', '全样本'])

    def test_candidate_uses_only_disclosed_months_and_correct_price_units(self):
        def row(day, pe, notice):
            return ['TEST', '样本', day, 10, None, pe, None, None, None, notice]
        history = [row(f'2019-{m:02}-28', 20, '2018-10-30') for m in range(1, 13)]
        history += [row('2020-01-30', 2, '2020-04-30'), row('2020-06-30', 1, '2019-12-30')]
        self.assertEqual(earnings_yield(history, '2020-03-31'), (.05, 12))
        self.assertEqual(earnings_yield(history[1:], '2020-03-31'), (None, 11))
        quotes = {'TEST': {'2019-12-28': 100, '2022-12-30': 130}}
        data = {'history':history,'asof':'2023-01-31','stocks':[{'code':'TEST','track':'样本'}]}
        _, cases, _ = evaluate(data, quotes)
        self.assertAlmostEqual(cases[0][18], 115)
        self.assertAlmostEqual(cases[0][19], 15)

    def test_fit_column_marks_tracks_with_two_companies_and_three_target_years(self):
        data, quotes = two_code_setup()
        _, cases, _ = evaluate(data, quotes)
        self.assertEqual(len(cases), 66)
        for row in cases:
            self.assertEqual(len(row), 24)
        by_origin = {}
        for row in cases:
            by_origin.setdefault(row[2], set()).add(row[23])
        # 2012-12 之前无已到期样本；2017-03 时只有 2015、2016 两个到期年；
        # 2017-06 起同赛道已有 2 家公司、3 个到期年，采用同赛道历史倍数
        self.assertEqual(by_origin['2012-12-31'], {'否'})
        self.assertEqual(by_origin['2017-03-31'], {'否'})
        self.assertEqual(by_origin['2017-06-30'], {'是'})
        self.assertEqual(by_origin['2020-12-31'], {'是'})
        self.assertEqual(sum(row[23] == '是' for row in cases), 30)

    def test_report_states_unmet_target_and_withdrawn_oracle(self):
        data, quotes = two_code_setup()
        _, cases, predictions = evaluate(data, quotes)
        profiles = {'样本': {'估值方法': '零漂移', '经营预测口径': '不变', '披露样例': 'AAA',
                            '来源': 'https://example.com/a', '研究来源': 'https://example.com/b'}}
        text = '\n'.join(report_lines(profiles, cases, predictions))
        self.assertIn('10 倍误差改善目标未实现', text)
        self.assertIn('不应作为承诺', text)
        self.assertNotIn('旧版 oracle', text)
        self.assertNotIn('旧模型', text)
        self.assertNotIn('308.73', text)
        self.assertNotIn('342.24', text)
        self.assertNotIn('11.32', text)
        self.assertNotIn('35.82', text)
        self.assertNotIn('8.42', text)
        self.assertNotIn('10.46', text)
        self.assertNotIn('任何不抄未来的因果模型更不可能达到', text)
        self.assertIn('两个候选同样差于零漂移', text)
        self.assertIn('## 三年收益分布', text)
        self.assertIn('赛道历史倍数拟合覆盖 30/66 个公司季（45.5%）', text)
        self.assertNotIn('| 赛道×起点 oracle |', text)
        self.assertNotIn('| 逐股 oracle |', text)
        all_hfq = sum(r[10] for r in cases) / len(cases)
        all_start = sum(r[8] for r in cases) / len(cases)
        self.assertIn(f'起点元 {all_start/10:.2f} 元', text)
        self.assertIn(f'后复权 {all_hfq/10:.2f} 元', text)

    def test_weighted_median_uses_weights_and_rejects_empty(self):
        self.assertEqual(weighted_median([(2.0, 1.0), (1.0, 3.0)]), 1.0)
        self.assertEqual(weighted_median([(0.5, 1.0), (2.0, 3.0)]), 2.0)
        self.assertEqual(weighted_median([(1.5, 2.0), (1.5, 2.0), (9.0, 1.0)]), 1.5)
        with self.assertRaises(ValueError):
            weighted_median([])

    def test_concentration_uses_spot_weights_and_price_buckets(self):
        rows = [('A', 100, 150, 0.5), ('B', 10, 8, -0.2), ('C', 20, 30, 0.5),
                ('D', 5, 5, 0.0), ('E', 40, 20, 0.5), ('F', 2, 2, 0.0)]
        cases = []
        for code, spot, realized, ret in rows:
            row = [0.0] * 24
            row[0], row[4], row[5], row[6] = code, spot, spot, realized
            row[8], row[10], row[13] = abs(spot - realized), abs(spot - realized), ret
            cases.append(row)
        conc = concentration(cases)
        self.assertEqual(conc['n'], 6)
        self.assertAlmostEqual(conc['spot'], 82 / 6)
        self.assertAlmostEqual(conc['median_spot'], 6.0)
        self.assertAlmostEqual(conc['mean_spot'], 29.5)
        self.assertAlmostEqual(conc['median_spot_price'], 15.0)
        self.assertEqual(conc['max_spot_price'], 100)
        self.assertEqual(conc['spot_top'][0][0], 'A')
        self.assertAlmostEqual(conc['spot_top1'], 50 / 82)
        self.assertAlmostEqual(conc['spot_top5'], 1.0)
        self.assertAlmostEqual(conc['spot_top10'], 1.0)
        self.assertAlmostEqual(conc['spot_ex_top1'], 6.4)
        self.assertAlmostEqual(conc['spot_ex_top5'], 0.0)
        self.assertAlmostEqual(conc['hfq_top1'], 50 / 82)
        self.assertAlmostEqual(conc['rel_spot_wtd'], 82 / 177)
        self.assertAlmostEqual(conc['rel_hfq_wtd'], 82 / 177)
        self.assertAlmostEqual(conc['rel_mean'], 1.7 / 6)
        self.assertAlmostEqual(conc['rel_median'], 0.35)
        self.assertAlmostEqual(conc['up_all'], 0.5)
        self.assertAlmostEqual(conc['log_mean'],
                               (2 * math.log(1.5) + abs(math.log(0.8)) + math.log(2)) / 6)
        buckets = {label: (count, share, avg, err_share)
                   for label, count, share, avg, err_share in conc['spot_buckets']}
        self.assertEqual(set(buckets), {'<10', '10-20', '20-50', '100-300'})
        self.assertEqual(buckets['<10'][0], 2)
        self.assertAlmostEqual(buckets['10-20'][2], 2.0)
        self.assertAlmostEqual(buckets['20-50'][2], 15.0)
        self.assertAlmostEqual(buckets['100-300'][2], 50.0)
        self.assertAlmostEqual(sum(row[4] for row in conc['spot_buckets']), 1.0)
        self.assertAlmostEqual(sum(row[4] for row in conc['hfq_buckets']), 1.0)

    def test_oracle_bounds_use_year_track_stock_factors_and_late_window(self):
        rows = [
            # 2019: year factor 2.0; L3 excludes 2019 (first target year, one origin per stock)
            oracle_row('A', 'T1', '2019-09-30', 10, 3.0),
            oracle_row('B', 'T1', '2019-09-30', 10, 2.0),
            oracle_row('C', 'T1', '2019-09-30', 10, 1.0),
            # 2020: year factor 1.0; T1 factor 2.0 (5 rows); T2 factor 1.0 (4 rows);
            # stock A has two rows -> factor 3.0; others fall back to the year factor
            oracle_row('A', 'T1', '2020-09-30', 10, 3.0),
            oracle_row('A', 'T1', '2020-09-30', 10, 3.0),
            oracle_row('B', 'T1', '2020-09-30', 10, 2.0),
            oracle_row('C', 'T1', '2020-09-30', 10, 1.0),
            oracle_row('D', 'T1', '2020-09-30', 10, 1.0),
            oracle_row('G', 'T2', '2020-09-30', 10, 1.0),
            oracle_row('H', 'T2', '2020-09-30', 10, 1.0),
            oracle_row('I', 'T2', '2020-09-30', 10, 1.0),
            oracle_row('J', 'T2', '2020-09-30', 10, 1.0),
            # 2021: year factor 1.0
            oracle_row('B', 'T1', '2021-09-30', 10, 2.0),
            oracle_row('C', 'T2', '2021-09-30', 10, 1.0),
            oracle_row('E', 'T2', '2021-09-30', 10, 1.0),
            oracle_row('F', 'T2', '2021-09-30', 10, 1.0),
        ]
        result = oracle_bounds(rows, last_year=2021)
        self.assertAlmostEqual(result['zero'][0], 90 / 16)
        self.assertAlmostEqual(result['zero'][1], 90 / 16)
        self.assertEqual(result['late_n'], 13)
        self.assertEqual(result['late_years'], (2020, 2021))
        self.assertAlmostEqual(result['zero_late'][0], 60 / 13)
        self.assertAlmostEqual(result['zero_late'][1], 60 / 13)
        self.assertAlmostEqual(result['l1'][0], 80 / 16)      # 20 + 50 + 10
        self.assertAlmostEqual(result['l1'][1], 80 / 16)
        self.assertAlmostEqual(result['l2'][0], 70 / 16)      # 20 + 40 + 10
        self.assertAlmostEqual(result['l2'][1], 70 / 16)
        self.assertAlmostEqual(result['l3'][0], 20 / 13)      # 10 + 10, 2019 excluded
        self.assertAlmostEqual(result['l3'][1], 20 / 13)
        self.assertLess(result['l3'][0], result['l1'][0])
        self.assertEqual(result['year_factor'], {2019: 2.0, 2020: 1.0, 2021: 1.0})
        by_year = {row['year']: row for row in result['per_year']}
        self.assertEqual(by_year[2019]['n'], 3)
        self.assertAlmostEqual(by_year[2019]['avg_ret'], 1.0)
        self.assertAlmostEqual(by_year[2019]['zero_spot'], 10.0)
        self.assertAlmostEqual(by_year[2019]['l3_spot'], 20 / 3)
        self.assertAlmostEqual(by_year[2019]['zero_hfq'], 10.0)
        self.assertEqual(by_year[2020]['n'], 9)
        self.assertAlmostEqual(by_year[2020]['avg_ret'], 5 / 9)
        self.assertAlmostEqual(by_year[2020]['zero_spot'], 50 / 9)
        self.assertAlmostEqual(by_year[2020]['l3_spot'], 10 / 9)
        self.assertEqual(by_year[2021]['n'], 4)
        self.assertAlmostEqual(by_year[2021]['zero_spot'], 2.5)
        self.assertAlmostEqual(by_year[2021]['l3_spot'], 2.5)
        self.assertEqual(result['recent_n'], 13)
        self.assertAlmostEqual(result['recent_zero'][0], 60 / 13)
        self.assertAlmostEqual(result['recent_l3'][0], 20 / 13)

    def test_interval_variants_match_expanding_band_and_stay_walk_forward(self):
        raw, cases = interval_rows()
        variants = interval_variants(cases, last_year=2024)
        self.assertEqual([row['label'] for row in variants],
                         ['现行：扩张窗口 10–90% 分位', '正态：均值 ± 1.2816σ',
                          '扩张窗口 15–85% 分位', '滚动 24 个月到期样本', '滚动 36 个月到期样本'])
        expected = []
        for row in cases:
            low, high, _, _ = band(raw, month(row[2]), '样本')
            expected.append((low <= math.log(row[6] / row[4]) <= high,
                             math.exp(high) - math.exp(low), int(row[3][:4])))
        current = variants[0]
        self.assertAlmostEqual(current['cover'], sum(hit for hit, _, _ in expected) / len(cases))
        self.assertAlmostEqual(current['width'], sum(width for _, width, _ in expected) / len(cases))
        late = [item for item in expected if item[2] >= 2023]
        self.assertEqual(len(late), 8)
        self.assertAlmostEqual(current['cover_recent'], sum(hit for hit, _, _ in late) / len(late))
        self.assertAlmostEqual(current['width_recent'], sum(width for _, width, _ in late) / len(late))
        self.assertTrue(0 < current['cover'] < 1)  # early origins use the default band and miss tails
        for row in variants:
            self.assertGreater(row['width'], 0.0)
            self.assertGreaterEqual(row['cover'], 0.0)
            self.assertLessEqual(row['cover'], 1.0)
            self.assertIsNotNone(row['cover_recent'])
        q15 = variants[2]
        self.assertLessEqual(q15['width'], current['width'] + 1e-12)
        self.assertLessEqual(q15['cover'], current['cover'] + 1e-12)
        normal = variants[1]
        self.assertGreater(normal['width'], 0.0)
        self.assertGreater(normal['cover'], 0.0)

    def test_report_includes_concentration_bounds_and_metric_advice(self):
        data, quotes = two_code_setup()
        asof = data['asof']
        data['stocks'].append({'code': 'CCC', 'name': '新赛道公司', 'track': '新赛道'})
        data['history'].append(['CCC', 'CCC', asof, 30, None, 10, 1, None, '2000-01-01', '2000-01-01'])
        quotes['CCC'] = {asof: 30}
        _, cases, predictions = evaluate(data, quotes)
        self.assertEqual(len(cases), 66)
        self.assertEqual(len(predictions), 3)
        profiles = {'样本': {'估值方法': '零漂移', '经营预测口径': '不变', '披露样例': 'AAA',
                            '来源': 'https://example.com/a', '研究来源': 'https://example.com/b'}}
        text = '\n'.join(report_lines(profiles, cases, predictions))
        for heading in ('## 误差集中度：均值 MAE 被谁主导', '## 事后上界：10 倍目标需要什么',
                        '## 同样本比较', '## 按赛道复核',
                        '## 三年区间', '## 赛道估值如何搭建', '## 指标建议：用什么衡量“预测改进”'):
            self.assertIn(heading, text)
        self.assertIn('后复权元 MAE 不适合作为唯一验收指标', text)
        self.assertIn('事后上界', text)
        self.assertIn('L3', text)
        self.assertIn('接近或低于目标', text)  # synthetic data: L3 factor is exact, error is zero
        self.assertIn('尚无到期三年样本的赛道：新赛道', text)
        self.assertIn('待补充（新赛道估值方法尚未入库', text)
        self.assertNotIn('样本外检验：严格时序下的负结果', text)
        self.assertNotIn('work/forecast', text)
        self.assertIn('互有胜负', text)  # synthetic: both candidates beat zero drift in spot terms
        for old in ('11.32', '35.82', '8.42', '10.46'):
            self.assertNotIn(old, text)


# ===== merged from refresh workflows =====
@unittest.skipUnless(CACHE.is_dir(), '需要本机同花顺缓存')
class RefreshWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.original = json.loads(MODEL.read_text(encoding='utf-8'))

    def run_cli(self, filename, output, *args):
        subprocess.run(
            [sys.executable, '-B', str(PACKAGE / '代码' / filename), '--snapshot', str(MODEL),
             '--output', str(output), *args],
            env={**os.environ, 'PYTHONIOENCODING': 'utf-8'}, check=True, capture_output=True, text=True,
            encoding='utf-8',
        )
        return json.loads(output.read_text(encoding='utf-8'))

    def test_reestimate_preserves_published_version_and_comparison_baseline(self):
        with TemporaryDirectory() as temp:
            result = self.run_cli('industry_valuation.py', Path(temp) / 'model.json')
        for key in ('model_version', 'prior_audit', 'previous_valuation'):
            self.assertEqual(result.get(key), self.original.get(key), key)

    def test_replaying_close_preserves_existing_monthly_valuations(self):
        with TemporaryDirectory() as temp:
            result = self.run_cli('refresh_prices.py', Path(temp) / 'model.json', '--ths', str(SOURCE))
        self.assertEqual(result['history'], self.original['history'])
        for old, new in zip(self.original['stocks'], result['stocks']):
            for key in ('pe_pos', 'pb_pos', 'em_close', 'em_div_yield'):
                self.assertEqual(old[key], new[key], (old['code'], key))

    def test_new_close_without_eastmoney_does_not_reuse_previous_quote(self):
        source = json.loads(SOURCE.read_text(encoding='utf-8'))
        day = source['asof'].replace('-', '')
        from datetime import date, timedelta
        next_day = (date.fromisoformat(source['asof']) + timedelta(days=1)).isoformat()
        source['asof'] = next_day
        source['price_fallback'] = {}
        for prices in source['prices'].values():
            prices[next_day.replace('-', '')] = prices[day]
        with TemporaryDirectory() as temp:
            path = Path(temp)
            ths = path / 'market.json'
            ths.write_text(json.dumps(source), encoding='utf-8')
            result = self.run_cli('refresh_prices.py', path / 'model.json', '--ths', str(ths))
        self.assertEqual(result['asof'], next_day)
        for old, new in zip(self.original['stocks'], result['stocks']):
            self.assertTrue(all(new.get(key) is None for key in
                                ('em_close', 'em_pe', 'em_pb', 'em_shares', 'em_div_yield')), new['code'])
            self.assertEqual(old.get('q3em'), new.get('q3em'))


class MarketAndGovernanceTests(unittest.TestCase):
    def test_all_stocks_matched_and_covered(self):
        data = load()
        source = json.loads(SOURCE.read_text('utf8'))
        gov = json.loads((PACKAGE/'数据/公司治理风险核查.json').read_text('utf8'))
        self.assertEqual(source['asof'], data['asof'])
        self.assertEqual(gov['asof'], data['asof'])
        self.assertEqual(set(gov['companies']), {s['code'] for s in data['stocks']})
        for s in data['stocks']:
            c = s['code']
            self.assertEqual(s['price'], source['sina_confirmed'][c])
            self.assertEqual(s['price'], source['tencent_confirmed'][c])
            self.assertEqual(s['date'], source['asof'])
            evidence = gov['companies'][c]
            self.assertGreater(evidence['screened'], 0)
            for k in ('bond','reduction','disclosure'):
                self.assertEqual(s[k+'_risk'], evidence[k]['flag'], c)
                if evidence[k]['flag']:
                    self.assertTrue(evidence[k].get('url') or evidence.get('url'), c)
            self.assertLessEqual(s['val_stress'], s['val_central'])
            self.assertLessEqual(s['val_central'], s['val_recovery'])

    def test_exit_multiple_and_delayed_pipeline(self):
        from valuation_engines import portfolio_rnpv
        from operations import operating_case, assumptions
        for c in assumptions():
            cases = [operating_case(c,i)['growth'] for i in (-1,0,1)]
            self.assertTrue(-1 < cases[0] < cases[1] < cases[2], c)
        for s in load()['stocks']:
            f = s.get('forecast_inputs') or {}
            if f.get('primary_engine')=='ev_ebitda':
                path=f['cash_paths'][1]
                rate=1+path['rate']
                value=f['exit_ebitda'][1]*f['exit_multiples'][1]
                for cash in reversed(path['annual_cash'][:3]):
                    value = (cash+value)/rate
                self.assertAlmostEqual(s['val_central'], (value-f['bridge'])/s['shares'])
            if f.get('pipeline_peak'):
                values=[portfolio_rnpv(f,.12,i) for i in range(3)]
                self.assertTrue(values[0] < values[1] < values[2])
                self.assertAlmostEqual(sum(x['weight'] for x in f['commercial_mix']),1.)

    def test_reverse_valuation_never_changes_snapshot(self):
        from research_checks import required
        data=load()
        original=copy.deepcopy(data['stocks'])
        for s in data['stocks']:
            if s['valuation_disagreement']:
                self.assertTrue(required(s,data))
        self.assertEqual(data['stocks'],original)


if __name__ == '__main__':
    unittest.main()
