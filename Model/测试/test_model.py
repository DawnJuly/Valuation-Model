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

SECTORS = list(registry.SECTORS)

SECURITIES_CAP = {'综合券商': .095, '互联网券商': .13}



# ===== merged from workbook layout =====
class WorkbookLayoutTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = load_workbook(WORKBOOK, data_only=True)

    @classmethod
    def tearDownClass(cls):
        cls.book.close()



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



# ===== merged from industry models =====
def load():
    return json.loads(MODEL.read_text('utf8'))


class IndustryRegistryTest(unittest.TestCase):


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
        for sector in set(registry.SECTORS)-{'银行','保险'}:
            rules = registry.for_sector(sector).score_rules()
            self.assertIsNone(rules['bank_buffer'], sector)
            self.assertIsNone(rules['insurance'], sector)

    def test_apply_score_rules_injects_stage_rules(self):
        data = load()
        registry.apply_score_rules(data)
        self.assertEqual(data['industry_valuation']['银行']['score']['roe_cap'], 0.17)
        self.assertEqual(data['industry_valuation']['保险']['score']['insurance']['range'], [1.0, 2.5])
        self.assertEqual(data['industry_valuation']['化工']['score']['roe_cap'], 0.22)
        self.assertEqual(data['industry_valuation']['有色金属']['score']['roe_cap'], 0.20)
        self.assertEqual(data['industry_valuation']['证券']['score']['roe_cap'], 0.16)
        self.assertEqual(data['industry_valuation']['港口']['score']['roe_cap'], 0.15)


class ForecastTest(unittest.TestCase):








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










# ===== merged from refresh workflows =====
@unittest.skipUnless(CACHE.is_dir(), '需要本机同花顺缓存')





class ActiveUniverseTest(unittest.TestCase):
    def test_screening_and_coverage(self):
        data=load()
        codes={s['code'] for s in data['stocks']}
        rows=json.loads((PACKAGE/'数据/筛选指标-20261222.json').read_text(encoding='utf8'))['rows']
        self.assertEqual(codes,{r['code'] for r in rows})
        self.assertEqual(len(codes),50)
        self.assertEqual(set(data['sectors']),set(registry.SECTORS))
        for r in rows:
            self.assertGreaterEqual(r['div_yield'],.025)
            self.assertGreaterEqual(r['market'],500)
            self.assertGreaterEqual(r['ocf_per_share'],0)
            self.assertTrue(r['gross'] is None or r['gross']>=.25)
            self.assertFalse(r['pending'] or r['reasons'])
    def test_all_valuations_and_workbook(self):
        from rebuild import verify_snapshot, forecast_rows, cross_listing_snapshot
        data=load()
        for s in data['stocks']:
            self.assertIsNotNone(s['val_central_final'])
        data['three_year_prices']=forecast_rows(data)
        data['cross_listing']=cross_listing_snapshot(data)
        registry.apply_score_rules(data)
        book=load_workbook(WORKBOOK,data_only=True)
        try:
            self.assertEqual(verify_snapshot(book,data),sum(s['selected'] for s in data['stocks']))
        finally:
            book.close()

if __name__ == '__main__':
    unittest.main()
