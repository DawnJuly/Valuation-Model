"""利息归因、储量寿命终值上限、高速增长边界与结构负增长的情景属性测试。"""
import copy
import json
import sys
import unittest
from pathlib import Path
from statistics import median
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[2]
PACKAGE = REPO / '模型'
MODEL = PACKAGE / '数据/model.json'
PROFILES = PACKAGE / '数据/行业估值方法.json'
RESOURCES = PACKAGE / '数据/资源储量与转化.json'
CACHE = REPO / '采集/数据/采集缓存/finance/ths'

sys.path.insert(0, str(PACKAGE / '代码'))
sys.path.insert(0, str(PACKAGE / '代码' / 'shared'))
import base
import common
import forecast
import industry_valuation
from history import field, table_cache, ttm

FINANCIAL_SECTORS = ('银行', '保险', '证券')


class ValuationAdjustmentPropertyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(MODEL.read_text(encoding='utf8'))
        cls.profiles = json.loads(PROFILES.read_text(encoding='utf8'))
        cls.resource_document = json.loads(RESOURCES.read_text(encoding='utf8'))
        cls.by_code = {stock['code']: stock for stock in cls.data['stocks']}
        cls.credit_stocks = [stock for stock in cls.data['stocks'] if stock.get('interest_cash_credit')]
        cls.cache_ready = CACHE.is_dir()

    def run_stock(self, stock):
        profile = self.profiles[stock['sector']]
        parameters = self.data['sectors'][stock['sector']]
        return industry_valuation.run_cases(copy.deepcopy(stock), profile, parameters, self.data['asof'])

    def test_interest_credit_recomputes_from_raw_cash_and_income(self):
        self.assertTrue(self.cache_ready, '缺少采集缓存，无法独立复核利息归因')
        tested = 0
        for stock in self.data['stocks']:
            code, sector = stock['code'], stock['sector']
            credit = stock.get('interest_cash_credit')
            owner_path = bool(stock.get('owner_cash_path'))
            if not owner_path:
                self.assertIsNone(credit, code)
                continue
            restricted = stock.get('restricted_cash_deduct_yi')
            self.assertIsNotNone(restricted, code)
            day = stock['period']
            pnl = table_cache(CACHE, code, 'benefit')
            debt = table_cache(CACHE, code, 'debt')
            gross = sum(field(debt, day, key) or 0.0 for key in ('cash', 'trade_financial_assets')) / 1e8 - restricted
            self.assertGreaterEqual(gross, 0.0, code)
            interest_debt = sum(field(debt, day, key) or 0.0 for key in (
                'short_term_loans', 'year_non_current_debt', 'long_term_loan',
                'bonds_payable', 'lease_debt')) / 1e8
            excess = max(0.0, gross - 0.04 * (stock.get('rev') or 0.0) - interest_debt)
            ratio = min(1.0, excess / gross) if gross > 0 else 0.0
            fin_income = ttm(pnl, day, 'financial_interest_income')
            fin_income = fin_income / 1e8 if fin_income and fin_income > 0 else 0.0
            if ratio <= 0.0 or fin_income <= 0.0:
                self.assertIsNone(credit, code)
                continue
            tested += 1
            self.assertIsNotNone(credit, code)
            op_income = max(0.0, (ttm(pnl, day, 'interest_income') or 0.0) / 1e8)
            tax = ttm(pnl, day, 'income_tax_expense')
            pretax = ttm(pnl, day, 'profit_total')
            effective_tax = (min(0.35, max(0.0, tax / pretax))
                             if tax is not None and pretax and pretax > 0 else 0.0)
            share = credit['share']
            self.assertTrue(0 < share <= 1, code)
            self.assertAlmostEqual(credit['gross_cash_after_restricted_yi'], gross, places=8, msg=code)
            self.assertAlmostEqual(credit['excess_cash_yi'], excess, places=8, msg=code)
            self.assertAlmostEqual(credit['ratio'], ratio, places=12, msg=code)
            self.assertAlmostEqual(credit['financial_interest_income_yi'], fin_income, places=8, msg=code)
            self.assertAlmostEqual(credit['operating_interest_income_yi'], op_income, places=8, msg=code)
            self.assertAlmostEqual(credit['effective_tax'], effective_tax, places=12, msg=code)
            self.assertAlmostEqual(credit['earnings_deduction_yi'],
                                   fin_income * ratio * (1 - effective_tax) * share, places=8, msg=code)
            self.assertAlmostEqual(credit['cash_deduction_yi'], op_income * ratio * share, places=8, msg=code)
            if stock.get('cash_parent_share') is not None:
                self.assertAlmostEqual(share, stock['cash_parent_share'], places=12, msg=code)
        self.assertEqual(tested, len(self.credit_stocks), '利息归因覆盖与快照字段不一致')
        self.assertGreaterEqual(tested, 10, '利息归因覆盖样本不足')

    def test_interest_credit_applies_once_on_equity_cash_paths_and_not_elsewhere(self):
        checked_generic = 0
        checked_owner = 0
        checked_other = 0
        for stock in self.credit_stocks:
            code = stock['code']
            credit = stock['interest_cash_credit']
            model = industry_valuation.for_sector(stock['sector'])
            method = (stock.get('forecast_inputs') or {}).get('method')
            profile = self.profiles[stock['sector']]
            common_generic = (method is None and bool(stock.get('owner_cash_path')))
            if common_generic:
                checked_generic += 1
                detail = common.owner_earnings_detail(stock, current_only=bool(stock.get('growth_guard')))
                self.assertAlmostEqual(detail['earnings'],
                                       detail['before_interest_credit']['earnings'] - credit['earnings_deduction_yi'],
                                       places=8, msg=code)
                self.assertAlmostEqual(detail['cash'],
                                       detail['before_interest_credit']['cash'] - credit['cash_deduction_yi'],
                                       places=8, msg=code)
                self.assertAlmostEqual(detail['owner'], detail['earnings'] * 0.6 + detail['cash'] * 0.4,
                                       places=8, msg=code)
                before = detail['before_interest_credit']
                self.assertAlmostEqual(
                    detail['owner'],
                    before['earnings'] * 0.6 + before['cash'] * 0.4
                    - credit['earnings_deduction_yi'] * 0.6 - credit['cash_deduction_yi'] * 0.4,
                    places=8, msg=f'{code} 利息归因只应扣一次')
                self.assertAlmostEqual(stock['val_normal'], detail['owner'], places=7, msg=code)
                components = stock.get('owner_earnings_components')
                self.assertIsNotNone(components, f'{code} 通用路径应落盘所有者收益组件')
                for key in ('earnings', 'cash', 'owner'):
                    self.assertAlmostEqual(components[key], detail[key], places=8, msg=f'{code} {key}')
                self.assertAlmostEqual(components['before_interest_credit']['earnings'],
                                       before['earnings'], places=8, msg=code)
                self.assertAlmostEqual(components['before_interest_credit']['cash'],
                                       before['cash'], places=8, msg=code)
                without = copy.deepcopy(stock)
                without.pop('interest_cash_credit', None)
                without.pop('owner_earnings_components', None)
                without.pop('central_dcf', None)
                values = self.run_stock(without)
                self.assertGreater(values[1], stock['val_central_final'], code)
                factor = ((stock['central_dcf']['explicit'] + stock['central_dcf']['terminal'])
                          / stock['val_normal'])
                credit_owner = 0.6 * credit['earnings_deduction_yi'] + 0.4 * credit['cash_deduction_yi']
                self.assertAlmostEqual(values[1] - stock['val_central_final'],
                                       factor * credit_owner, places=7,
                                       msg=f'{code} 利息归因对通用路径的估值影响应只计一次')
            elif method == 'owner_cycle':
                checked_owner += 1
                detail = common.owner_earnings_detail(stock)
                components = stock['forecast_inputs']['owner_earnings_components']
                for key in ('earnings', 'cash', 'owner'):
                    self.assertAlmostEqual(components[key], detail[key], places=8, msg=f'{code} {key}')
                before = detail['before_interest_credit']
                self.assertAlmostEqual(
                    components['owner'],
                    (before['earnings'] * 0.6 + before['cash'] * 0.4)
                    - credit['earnings_deduction_yi'] * 0.6 - credit['cash_deduction_yi'] * 0.4,
                    places=8, msg=f'{code} 归因只应扣一次')
                expected_margin = detail['owner'] / stock['forecast_inputs']['revenue']
                self.assertAlmostEqual(stock['val_normal'], expected_margin, places=10, msg=code)
                without = copy.deepcopy(stock)
                without.pop('interest_cash_credit', None)
                without.pop('central_dcf', None)
                values = self.run_stock(without)
                self.assertAlmostEqual(values[1], stock['val_central_final'], places=8, msg=code)
            else:
                checked_other += 1
                without = copy.deepcopy(stock)
                without.pop('interest_cash_credit', None)
                without.pop('central_dcf', None)
                values = self.run_stock(without)
                self.assertAlmostEqual(values[1], stock['val_central_final'], places=8, msg=code)
        self.assertGreaterEqual(checked_generic, 5)
        self.assertGreaterEqual(checked_owner, 3)
        self.assertEqual(checked_other, 0, '只有在通用或owner_cycle路径才保留利息归因')

    def test_short_reserve_life_caps_terminal_conversion_once(self):
        rows = {row['code']: row for row in self.resource_document['companies']}
        self.assertTrue(rows)
        for stock in self.data['stocks']:
            code = stock['code']
            f = stock.get('forecast_inputs') or {}
            if code not in rows:
                self.assertNotIn('resource_life', f, code)
                self.assertNotIn('terminal_conversion_cap', f, code)
                continue
            row = rows[code]
            self.assertEqual(f.get('method'), 'enterprise', code)
            self.assertEqual(stock['sector'], row['sector'], code)
            life = f['resource_life']['proved_reserve_life_years']
            self.assertAlmostEqual(life, row['proved_reserve_life_years'], places=9, msg=code)
            self.assertLess(life, 15, code)
            observed = [sample['fcf_to_nopat'] for sample in row['conversion_series']]
            self.assertEqual(len(observed), 5, code)
            expected_cap = min(1.0, median(observed))
            self.assertAlmostEqual(f['terminal_conversion_cap'], expected_cap, places=10, msg=code)
            self.assertAlmostEqual(f['resource_life']['median_fcf_to_nopat'], expected_cap, places=10, msg=code)
            free = copy.deepcopy(stock)
            free['forecast_inputs'].pop('terminal_conversion_cap', None)
            free['forecast_inputs'].pop('resource_life', None)
            free.pop('central_dcf', None)
            if expected_cap < 1.0:
                values = self.run_stock(free)
                self.assertGreater(values[1], stock['val_central_final'], code)

    def test_expressway_scenarios_keep_rate_order_and_growth_bound(self):
        profile = self.profiles['高速公路']
        traffic = profile['traffic_growth']
        tested = 0
        for stock in self.data['stocks']:
            if stock['sector'] != '高速公路':
                continue
            roads = stock.get('road_scenarios')
            if not roads:
                continue
            tested += 1
            self.assertEqual([row['case'] for row in roads], ['stress', 'central', 'recovery'], stock['code'])
            self.assertGreater(roads[0]['rate'], roads[1]['rate'], stock['code'])
            self.assertGreater(roads[1]['rate'], roads[2]['rate'], stock['code'])
            for index, row in enumerate(roads):
                self.assertAlmostEqual(row['growth'], min(traffic[index], row['rate'] - 0.02), places=12, msg=stock['code'])
                self.assertLessEqual(row['growth'], row['rate'] - 0.02 + 1e-12, stock['code'])
            self.assertLessEqual(stock['val_stress'], stock['val_central_final'], stock['code'])
            self.assertLessEqual(stock['val_central_final'], stock['val_recovery'], stock['code'])
            self.assertTrue(any(row['growth'] < traffic[index] for index, row in enumerate(roads)), stock['code'])
            self.assertIn('永续增长不超过折现率减2个百分点', stock.get('val_note') or '', stock['code'])
        self.assertGreaterEqual(tested, 1)

    def test_structural_decline_scenarios_differ_only_by_discount_rate(self):
        from cost_of_capital import scenario_parameters
        guarded = [stock for stock in self.data['stocks'] if stock.get('growth_guard')]
        self.assertTrue(guarded)
        for stock in guarded:
            code = stock['code']
            profile = self.profiles[stock['sector']]
            self.assertNotEqual(profile['family'], 'roy', code)
            detail = common.owner_earnings_detail(stock, current_only=True)
            self.assertEqual(detail['basis'], 'ttm', code)
            self.assertAlmostEqual(stock['val_normal'], detail['owner'], places=7, msg=code)
            self.assertEqual(stock['central_dcf']['growth'], 0.0, code)
            _, low_rate, high_rate, low_growth, high_growth, *_ = scenario_parameters(
                stock, self.data['sectors'][stock['sector']])
            for index, rate in enumerate((high_rate, (low_rate + high_rate) / 2, low_rate)):
                explicit = sum(stock['val_normal'] / (1 + rate) ** year for year in range(1, 6))
                terminal = stock['val_normal'] / rate / (1 + rate) ** 5
                expected = ((explicit + terminal) / stock['shares']
                            + (stock.get('excess_cash_ps') or 0.0)
                            + (stock.get('post_period_capital_ps') or 0.0))
                actual = (stock['val_stress'], stock['val_central_final'], stock['val_recovery'])[index]
                self.assertAlmostEqual(actual, expected, places=8, msg=f'{code} {index}')
            central = stock['central_dcf']
            self.assertEqual(central['years'], 5, code)
            self.assertAlmostEqual(
                central['explicit'],
                sum(stock['val_normal'] / (1 + (low_rate + high_rate) / 2) ** y for y in range(1, 6)) / stock['shares'],
                places=8, msg=code)

    def test_cash_share_fails_closed_without_any_attribution(self):
        fake = SimpleNamespace(code='TEST', annual=[], _field=lambda table, day, key: None,
                               period='2026-09-30', debt={})
        with self.assertRaisesRegex(ValueError, '缺少现金归属依据'):
            forecast.ForecastEnv.cash_share(fake)


if __name__ == '__main__':
    unittest.main()
