"""期后分派、受限资金、现金桥与经济少数股东的属性测试。"""
import copy
import json
import math
import sys
import unittest
from datetime import date
from pathlib import Path
from statistics import median
from types import SimpleNamespace
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]
PACKAGE = REPO / '模型'
MODEL = PACKAGE / '数据/model.json'
PROFILES = PACKAGE / '数据/行业估值方法.json'
POST_PERIOD = PACKAGE / '数据/期后资本与分派.json'
RESTRICTED = PACKAGE / '数据/受限资金.json'
INSURANCE = PACKAGE / '数据/保险内含价值.json'
ENVIRONMENT = PACKAGE / '数据/环境义务.json'
CACHE = REPO / '采集/数据/采集缓存/finance/ths'

sys.path.insert(0, str(PACKAGE / '代码'))
sys.path.insert(0, str(PACKAGE / '代码' / 'shared'))
import audit
import environmental_obligations as environment_module
import forecast
import industry_valuation
import post_period
import restricted_cash as restricted_cash_module
import valuation_engines
from industry_valuation import run_cases

FINANCIAL_SECTORS = ('银行', '保险', '证券')


class CashBridgePropertyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(MODEL.read_text(encoding='utf8'))
        cls.profiles = json.loads(PROFILES.read_text(encoding='utf8'))
        cls.post_document = json.loads(POST_PERIOD.read_text(encoding='utf8'))
        cls.restricted_document = json.loads(RESTRICTED.read_text(encoding='utf8'))
        cls.insurance_document = json.loads(INSURANCE.read_text(encoding='utf8'))
        cls.environment_document = json.loads(ENVIRONMENT.read_text(encoding='utf8'))
        cls.by_code = {s['code']: s for s in cls.data['stocks']}

    def test_post_period_events_cover_every_dividend_and_apply_once(self):
        # 期后已除息的全额扣股权桥；账面价值（RI/高速）只扣报告期末尚未计提的部分；
        # 期后募资按当前股本加回账面与股权桥。三个口径都由同一份底稿驱动。
        dividend_rows = {(row['code'], row['ex_date']): row for row in self.post_document['dividends']}
        capital_rows = {row['code']: row for row in self.post_document['capital']}
        bare = {s['code'].split('.')[0]: s for s in self.data['stocks']}
        self.assertEqual(len(dividend_rows), len(self.post_document['dividends']))
        seen = set()
        for code, ex_date, _, per_ten, raw_shares, _, _ in self.data['dividends']:
            stock = bare.get(code)
            if stock is None or ex_date <= stock['period']:
                continue
            key = (stock['code'], ex_date)
            self.assertIn(key, dividend_rows, key)
            row = dividend_rows[key]
            seen.add(key)
            self.assertAlmostEqual(row['per_share'], per_ten / 10.0, places=9)
            self.assertAlmostEqual(row['amount_yi'], per_ten / 10.0 * raw_shares / 1e8, places=5)
        self.assertEqual(seen, set(dividend_rows))
        for stock in self.data['stocks']:
            code = stock['code']
            rows = [row for (c, _), row in dividend_rows.items() if c == code]
            dividend_yi = sum(row['amount_yi'] for row in rows)
            book_yi = sum(row['amount_yi'] for row in rows if row['deduct_from_book'])
            capital_yi = capital_rows.get(code, {}).get('net_proceeds_yi', 0.0)
            self.assertAlmostEqual(stock['post_period_dividend_yi'], dividend_yi, places=4, msg=code)
            self.assertAlmostEqual(stock['post_period_book_dividend_yi'], book_yi, places=4, msg=code)
            self.assertAlmostEqual(stock['post_period_capital_yi'], capital_yi, places=6, msg=code)
            shares = stock['shares']
            self.assertAlmostEqual(stock['post_period_dividend_ps'], dividend_yi / shares, places=11, msg=code)
            self.assertAlmostEqual(stock['post_period_book_dividend_ps'], book_yi / shares, places=11, msg=code)
            self.assertAlmostEqual(stock['post_period_capital_ps'], capital_yi / shares, places=11, msg=code)
            if stock.get('bps') is not None:
                self.assertAlmostEqual(
                    stock['book_value_ps'],
                    stock['bps'] - stock['post_period_book_dividend_ps'] + stock['post_period_capital_ps'],
                    places=10, msg=code)
            if stock.get('cash_distributed') is not None:
                self.assertAlmostEqual(stock['cash_distributed'], dividend_yi, places=4, msg=code)
        # 两个不同扣减口径不能混为同一个数：工行/农行/神华已入账或现金桥口径不同。
        self.assertGreater(self.by_code['601398.SH']['post_period_capital_yi'], 0)
        self.assertEqual(self.by_code['601398.SH']['post_period_book_dividend_yi'], 0)
        self.assertGreater(self.by_code['600377.SH']['post_period_book_dividend_yi'], 0)
        self.assertIsNone(self.by_code['600377.SH'].get('cash_distributed'))

    def test_post_period_validation_fails_closed(self):
        missing = copy.deepcopy(self.post_document)
        missing['dividends'] = missing['dividends'][:-1]
        with patch.object(post_period, 'evidence', return_value=missing):
            with self.assertRaisesRegex(ValueError, '未完整覆盖'):
                post_period.apply_post_period(copy.deepcopy(self.data))
        wrong_amount = copy.deepcopy(self.post_document)
        wrong_amount['dividends'][0]['amount_yi'] += 1.0
        with patch.object(post_period, 'evidence', return_value=wrong_amount):
            with self.assertRaisesRegex(ValueError, '总额'):
                post_period.apply_post_period(copy.deepcopy(self.data))
        incomplete = copy.deepcopy(self.post_document)
        del incomplete['dividends'][0]['notice_date']
        with patch.object(post_period, 'evidence', return_value=incomplete):
            with self.assertRaisesRegex(ValueError, '字段不完整'):
                post_period.apply_post_period(copy.deepcopy(self.data))
        late_notice = copy.deepcopy(self.post_document)
        late_notice['dividends'][0]['notice_date'] = '2027-01-01'
        with patch.object(post_period, 'evidence', return_value=late_notice):
            with self.assertRaisesRegex(ValueError, '公告日晚于除息日'):
                post_period.apply_post_period(copy.deepcopy(self.data))
        wrong_shares = copy.deepcopy(self.post_document)
        wrong_shares['dividends'][0]['shares'] += 2.0
        with patch.object(post_period, 'evidence', return_value=wrong_shares):
            with self.assertRaisesRegex(ValueError, '股份基数与实施记录不一致'):
                post_period.apply_post_period(copy.deepcopy(self.data))
        zero_shares = copy.deepcopy(self.post_document)
        zero_shares['dividends'][0]['shares'] = 0.0
        with patch.object(post_period, 'evidence', return_value=zero_shares):
            with self.assertRaisesRegex(ValueError, '股份基数无效'):
                post_period.apply_post_period(copy.deepcopy(self.data))

    def test_excess_cash_keeps_negative_bridge_and_never_truncates(self):
        nonfinancial = [s for s in self.data['stocks'] if s['sector'] not in FINANCIAL_SECTORS]
        self.assertTrue(nonfinancial)
        for stock in self.data['stocks']:
            if stock['sector'] in FINANCIAL_SECTORS:
                self.assertIsNone(stock.get('excess_cash_amount'), stock['code'])
                self.assertIsNone(stock.get('excess_cash_ps'), stock['code'])
                continue
            before = stock['excess_cash_before_distribution_yi']
            distributed = stock.get('cash_distributed') or 0.0
            amount = stock['excess_cash_amount']
            self.assertGreaterEqual(before, 0.0, stock['code'])
            self.assertAlmostEqual(amount, before - distributed, places=6, msg=stock['code'])
            self.assertLessEqual(amount, before + 1e-9, stock['code'])
            self.assertAlmostEqual(stock['excess_cash_ps'], amount / stock['shares'], places=11, msg=stock['code'])
        def cash_dcf_method(stock):
            method = (stock.get('forecast_inputs') or {}).get('method')
            if stock['sector'] == '高速公路':
                return False
            return method in ('owner_cycle', 'revenue') or method is None
        negative = [s for s in nonfinancial if cash_dcf_method(s) and s['excess_cash_amount'] < 0]
        self.assertTrue(negative, '股权现金流路径期后派现超过可单列余额时应形成负股权桥')
        for stock in negative:
            self.assertGreater(stock['cash_distributed'], stock['excess_cash_before_distribution_yi'], stock['code'])
        for stock in nonfinancial:
            if not cash_dcf_method(stock):
                continue
            if stock['excess_cash_amount'] < 0:
                self.assertLess(stock['excess_cash_ps'], 0.0, stock['code'])
        for stock in nonfinancial:
            dcf = stock.get('central_dcf')
            if not dcf or (stock.get('forecast_inputs') or {}).get('method') == 'enterprise':
                continue
            self.assertAlmostEqual(
                stock['val_central'], dcf['explicit'] + dcf['terminal'] + dcf['bridge'], places=8, msg=stock['code'])
            if (stock.get('excess_cash_ps') or 0.0) < 0:
                self.assertAlmostEqual(
                    dcf['bridge'],
                    stock['excess_cash_ps'] + (stock.get('post_period_capital_ps') or 0.0),
                    places=10, msg=stock['code'])

    def test_enterprise_cash_distribution_is_deducted_exactly_once(self):
        tested = 0
        for stock in self.data['stocks']:
            forecast_inputs = stock.get('forecast_inputs') or {}
            if forecast_inputs.get('method') != 'enterprise' or not stock.get('cash_distributed'):
                continue
            tested += 1
            profile = copy.deepcopy(self.profiles[stock['sector']])
            parameters = self.data['sectors'][stock['sector']]
            with_d = run_cases(copy.deepcopy(stock), profile, parameters, self.data['asof'])[1]
            without_stock = copy.deepcopy(stock)
            without_stock['cash_distributed'] = 0.0
            without_d = run_cases(without_stock, profile, parameters, self.data['asof'])[1]
            self.assertAlmostEqual(
                with_d, without_d - stock['cash_distributed'] / stock['shares'], places=8, msg=stock['code'])
        self.assertGreaterEqual(tested, 1)

    def test_publication_hold_does_not_change_cash_data_or_derived_bridge(self):
        # 暂停发布只抑制排名和估值结果，不能删除或改写现金数据层，否则重放审计
        # 会把旧快照的现金派生字段误判为不一致。
        fields = ('cash_distributed', 'excess_cash_before_distribution_yi',
                  'excess_cash_amount', 'excess_cash_ps')
        self.assertTrue(CACHE.is_dir(), '需要本机同花顺缓存')
        base = copy.deepcopy(self.data)
        held = copy.deepcopy(self.data)
        for stock in held['stocks']:
            stock['publication_hold'] = '价格错期'
            stock['rank'] = None
            stock['val_central_final'] = None
        audit.cash_quality(base, CACHE)
        audit.cash_quality(held, CACHE)
        tested = 0
        for left, right in zip(base['stocks'], held['stocks'], strict=True):
            for field in fields:
                self.assertEqual(left.get(field), right.get(field), (left['code'], field))
            if left.get('cash_distributed'):
                tested += 1
        self.assertGreater(tested, 0)

    def test_ri_uses_book_value_and_insurance_main_value_is_independent_of_book_dividend(self):
        for stock in self.data['stocks']:
            if stock['sector'] not in FINANCIAL_SECTORS or stock.get('bps') is None:
                continue
            if math.isclose(stock['book_value_ps'], stock['bps'], abs_tol=1e-12):
                continue
            profile = copy.deepcopy(self.profiles[stock['sector']])
            parameters = self.data['sectors'][stock['sector']]
            actual = run_cases(copy.deepcopy(stock), profile, parameters, self.data['asof'])[1]
            base_stock = copy.deepcopy(stock)
            base_stock['book_value_ps'] = stock['bps']
            baseline = run_cases(base_stock, profile, parameters, self.data['asof'])[1]
            if stock['sector'] == '保险':
                # P/EV 主值使用已滚动至估值日并扣除6月30日后股息的EV，独立于账面股息；只有RI交叉随账面值变化。
                self.assertAlmostEqual(actual, baseline, places=8, msg=stock['code'])
                if stock.get('val_ri_lo') is not None:
                    self.assertNotAlmostEqual(stock['val_ri_lo'], base_stock.get('val_ri_lo'), places=6, msg=stock['code'])
            else:
                if stock['book_value_ps'] > stock['bps']:
                    self.assertGreater(actual, baseline, msg=stock['code'])
                else:
                    self.assertLess(actual, baseline, msg=stock['code'])

    def test_highway_equity_bridge_deducts_unaccrued_book_dividend(self):
        tested = 0
        for stock in self.data['stocks']:
            if stock['sector'] != '高速公路' or not (stock.get('post_period_book_dividend_ps') or 0):
                continue
            tested += 1
            profile = copy.deepcopy(self.profiles[stock['sector']])
            parameters = self.data['sectors'][stock['sector']]
            actual = run_cases(copy.deepcopy(stock), profile, parameters, self.data['asof'])[1]
            no_div = copy.deepcopy(stock)
            no_div['post_period_book_dividend_ps'] = 0.0
            baseline = run_cases(no_div, profile, parameters, self.data['asof'])[1]
            self.assertAlmostEqual(actual, baseline - stock['post_period_book_dividend_ps'], places=8, msg=stock['code'])
        self.assertGreaterEqual(tested, 1)

    def test_restricted_cash_covers_nonfinancial_and_fails_closed(self):
        rows = {row['code']: row for row in self.restricted_document['rows']}
        nonfinancial = {s['code'] for s in self.data['stocks'] if s['sector'] not in FINANCIAL_SECTORS}
        self.assertEqual(set(rows), nonfinancial)
        for code, row in rows.items():
            self.assertAlmostEqual(row['deduct_yi'], min(row['restricted_cash_yi'], row['q3_cash_minus_ce_yi']), places=6)
            self.assertAlmostEqual(self.by_code[code]['restricted_cash_deduct_yi'], row['deduct_yi'], places=9)
            if (self.by_code[code].get('forecast_inputs') or {}).get('method') == 'enterprise':
                self.assertAlmostEqual(
                    self.by_code[code]['forecast_inputs']['restricted_cash'], row['deduct_yi'], places=9, msg=code)
        for stock in self.data['stocks']:
            if stock['sector'] in FINANCIAL_SECTORS:
                self.assertNotIn('restricted_cash_deduct_yi', stock, stock['code'])
        truncated = copy.deepcopy(self.restricted_document)
        truncated['rows'] = truncated['rows'][:-1]
        with patch.object(restricted_cash_module, 'evidence', return_value=truncated):
            with self.assertRaisesRegex(ValueError, '未覆盖全部非金融公司'):
                restricted_cash_module.restricted_cash(copy.deepcopy(self.data))
        wrong = copy.deepcopy(self.restricted_document)
        row = wrong['rows'][0]
        row['deduct_yi'] = max(0.0, row['deduct_yi'] - 0.01) if row['deduct_yi'] > 0 else row['deduct_yi'] + 0.01
        with patch.object(restricted_cash_module, 'evidence', return_value=wrong):
            with self.assertRaisesRegex(ValueError, '孰低'):
                restricted_cash_module.restricted_cash(copy.deepcopy(self.data))
        stale_report = copy.deepcopy(self.restricted_document)
        stale_report['rows'][0]['report_date'] = '2025-12-31'
        with patch.object(restricted_cash_module, 'evidence', return_value=stale_report):
            with self.assertRaisesRegex(ValueError, '报告期距估值日超过240天'):
                restricted_cash_module.restricted_cash(copy.deepcopy(self.data))
        stale_difference = copy.deepcopy(self.restricted_document)
        stale_difference['rows'][0]['cash_diff_date'] = '2026-08-01'
        with patch.object(restricted_cash_module, 'evidence', return_value=stale_difference):
            with self.assertRaisesRegex(ValueError, '现金差额日距估值日超过120天'):
                restricted_cash_module.restricted_cash(copy.deepcopy(self.data))
        reversed_dates = copy.deepcopy(self.restricted_document)
        reversed_dates['rows'][0]['report_date'] = '2026-10-01'
        with patch.object(restricted_cash_module, 'evidence', return_value=reversed_dates):
            with self.assertRaisesRegex(ValueError, '报告期晚于现金差额日'):
                restricted_cash_module.restricted_cash(copy.deepcopy(self.data))

    def test_minority_share_requires_three_valid_observations_and_uses_median(self):
        def environment(table):
            return SimpleNamespace(
                annual=list(table.keys()), pnl={},
                _field=lambda pnl, day, key: table[day].get(key))
        valid = {
            '2025': {'net_profit': 100.0, 'parent_holder_net_profit': 80.0},
            '2024': {'net_profit': 100.0, 'parent_holder_net_profit': 70.0},
            '2023': {'net_profit': 100.0, 'parent_holder_net_profit': 60.0},
        }
        result = forecast.minority_share(environment(valid))
        self.assertAlmostEqual(result['share'], 0.3)
        self.assertEqual(len(result['samples']), 3)
        self.assertAlmostEqual(result['share'], median(result['samples']))
        cases = {
            'two_years': {k: valid[k] for k in ('2025', '2024')},
            'negative_net': {**valid, '2024': {'net_profit': -1.0, 'parent_holder_net_profit': 0.0}},
            'parent_above_net': {**valid, '2024': {'net_profit': 100.0, 'parent_holder_net_profit': 101.0}},
            'tiny': {**valid, '2025': {'net_profit': 100.0, 'parent_holder_net_profit': 99.0},
                      '2024': {'net_profit': 100.0, 'parent_holder_net_profit': 98.0},
                      '2023': {'net_profit': 100.0, 'parent_holder_net_profit': 97.0}},
            'large': {**valid, '2025': {'net_profit': 100.0, 'parent_holder_net_profit': 40.0},
                       '2024': {'net_profit': 100.0, 'parent_holder_net_profit': 45.0},
                       '2023': {'net_profit': 100.0, 'parent_holder_net_profit': 50.0}},
        }
        for name, table in cases.items():
            self.assertIsNone(forecast.minority_share(environment(table)), name)

    def test_economic_minority_replaces_book_minority_once_in_equity_bridge(self):
        tested = 0
        for stock in self.data['stocks']:
            f = stock.get('forecast_inputs') or {}
            if f.get('method') != 'enterprise' or not f.get('economic_minority'):
                continue
            tested += 1
            q = f['economic_minority']['share']
            self.assertGreaterEqual(q, 0.05)
            self.assertLessEqual(q, 0.50)
            self.assertEqual(len(f['economic_minority']['samples']), 3)
            self.assertAlmostEqual(q, median(f['economic_minority']['samples']), places=12)
            self.assertGreater(f['minority_book'], 0.0)
            profile = copy.deepcopy(self.profiles[stock['sector']])
            parameters = self.data['sectors'][stock['sector']]
            actual = run_cases(copy.deepcopy(stock), profile, parameters, self.data['asof'])[1]
            no_minority = copy.deepcopy(stock)
            no_minority['forecast_inputs'].pop('economic_minority')
            baseline = run_cases(no_minority, profile, parameters, self.data['asof'])[1]
            shares = stock['shares']
            distributed = stock.get('cash_distributed') or 0.0
            extras = (f.get('investment_value') or [0.0, 0.0, 0.0])[1]
            if f.get('associate'):
                extras += valuation_engines.associate_equity(f['associate'], 1)
            extras += (stock.get('post_period_capital_ps') or 0.0) * shares
            expected = ((1 - q) * (baseline * shares + distributed - extras + f['minority_book'])
                        - distributed + extras) / shares
            self.assertAlmostEqual(actual, expected, places=7, msg=stock['code'])
            self.assertLessEqual(stock['terminal_share_equity_lo'], 1.0, stock['code'])
        self.assertGreaterEqual(tested, 1)

    def test_insurance_ev_rolls_to_valuation_date_and_deducts_dividends_once(self):
        self.assertIn('_roll', self.insurance_document)
        rate = self.insurance_document['_roll']['rate']
        tested = 0
        for stock in self.data['stocks']:
            row = self.insurance_document.get(stock['code'])
            if stock['sector'] != '保险' or not row:
                continue
            tested += 1
            days = (date.fromisoformat(self.data['asof']) - date.fromisoformat(row['period'])).days
            dividend = 0.0
            for code, ex_date, _, per_ten, raw_shares, _, _ in self.data['dividends']:
                if code == stock['code'].split('.')[0] and row['period'] < ex_date <= self.data['asof']:
                    dividend += per_ten / 10.0 * raw_shares / 1e8
            rolled = row['amount'] * (1 + rate) ** (days / 365) - dividend
            self.assertAlmostEqual(stock['ev_roll_days'], days, msg=stock['code'])
            self.assertEqual(stock['ev_valuation_date'], self.data['asof'])
            self.assertAlmostEqual(stock['ev_disclosed_amount'], row['amount'], places=8)
            self.assertAlmostEqual(stock['ev_dividend_yi'], dividend, places=6, msg=stock['code'])
            self.assertAlmostEqual(stock['ev_amount'], rolled, places=6, msg=stock['code'])
            self.assertAlmostEqual(stock['ev_per_share'], rolled / stock['shares'], places=10, msg=stock['code'])
            layer = stock['nbv_layer']
            expected = [max(0.0, rolled / stock['shares'] * layer[key] + (stock.get('post_period_capital_ps') or 0.0))
                        for key in ('target_pev_low', 'target_pev_mid', 'target_pev_high')]
            self.assertAlmostEqual(stock['val_stress'], expected[0], places=8, msg=stock['code'])
            self.assertAlmostEqual(stock['val_central'], expected[1], places=8, msg=stock['code'])
            self.assertAlmostEqual(stock['val_recovery'], expected[2], places=8, msg=stock['code'])
            # 滚动后价值显著高于披露日EV原值乘同一目标倍数，说明时间价值与期间分红均已进入主值。
            self.assertNotAlmostEqual(stock['val_central'], max(0.0, row['amount'] / stock['shares'] * layer['target_pev_mid']),
                                      places=2, msg=stock['code'])
        self.assertEqual(tested, 3)
        invalid = copy.deepcopy(self.insurance_document)
        invalid.pop('_roll')
        with self.assertRaisesRegex(ValueError, '缺少滚动假设'):
            industry_valuation.attach_insurance_ev(copy.deepcopy(self.data), invalid)
        invalid = copy.deepcopy(self.insurance_document)
        invalid['_roll']['rate'] = 0.5
        with self.assertRaisesRegex(ValueError, '滚动假设无效'):
            industry_valuation.attach_insurance_ev(copy.deepcopy(self.data), invalid)

    def test_environmental_obligations_cover_enterprise_paths_and_deduct_once(self):
        rows = {row['code']: row for row in self.environment_document['companies']}
        enterprise = {s['code'] for s in self.data['stocks']
                      if (s.get('forecast_inputs') or {}).get('method') == 'enterprise'}
        self.assertEqual(set(rows), enterprise)
        tested = 0
        for stock in self.data['stocks']:
            code = stock['code']
            row = rows.get(code)
            if row is None:
                for key in ('environmental_obligation_yi', 'environmental_related_dta_yi',
                            'environmental_dedicated_assets_yi', 'environmental_remaining_yi'):
                    self.assertNotIn(key, stock, code)
                continue
            net = max(0.0, row['obligation_yi'] - row['related_dta_yi'] - row['dedicated_assets_yi'])
            self.assertAlmostEqual(stock['environmental_remaining_yi'], net, places=9, msg=code)
            profile = copy.deepcopy(self.profiles[stock['sector']])
            parameters = self.data['sectors'][stock['sector']]
            without = copy.deepcopy(stock)
            without['environmental_remaining_yi'] = 0.0
            with_value = run_cases(copy.deepcopy(stock), profile, parameters, self.data['asof'])[1]
            without_value = run_cases(without, profile, parameters, self.data['asof'])[1]
            q = ((stock.get('forecast_inputs') or {}).get('economic_minority') or {}).get('share', 0.0)
            self.assertAlmostEqual(with_value, without_value - net * (1 - q) / stock['shares'],
                                   places=8, msg=f'{code} 环境义务只应扣一次且按经济少数份额归母')
            # 提高1亿元环境义务，价值恰好下降归母份额对应金额。
            extra = copy.deepcopy(stock)
            extra['environmental_remaining_yi'] = net + 1.0
            extra_value = run_cases(extra, profile, parameters, self.data['asof'])[1]
            self.assertAlmostEqual(with_value - extra_value, (1 - q) / stock['shares'], places=8, msg=code)
            tested += 1
        self.assertEqual(tested, 6)
        missing = copy.deepcopy(self.environment_document)
        missing['companies'] = missing['companies'][:-1]
        with patch.object(environment_module, 'evidence', return_value=missing):
            with self.assertRaisesRegex(ValueError, '未覆盖全部企业现金流公司'):
                environment_module.environmental_obligations(copy.deepcopy(self.data))
        duplicate = copy.deepcopy(self.environment_document)
        duplicate['companies'].append(copy.deepcopy(duplicate['companies'][0]))
        with patch.object(environment_module, 'evidence', return_value=duplicate):
            with self.assertRaisesRegex(ValueError, '环境义务重复'):
                environment_module.environmental_obligations(copy.deepcopy(self.data))
        negative = copy.deepcopy(self.environment_document)
        negative['companies'][0]['obligation_yi'] = -1.0
        with patch.object(environment_module, 'evidence', return_value=negative):
            with self.assertRaisesRegex(ValueError, '环境义务金额无效'):
                environment_module.environmental_obligations(copy.deepcopy(self.data))
        stale = copy.deepcopy(self.environment_document)
        stale['companies'][0]['report_date'] = '2025-12-31'
        with patch.object(environment_module, 'evidence', return_value=stale):
            with self.assertRaisesRegex(ValueError, '环境义务报告期距估值日超过240天'):
                environment_module.environmental_obligations(copy.deepcopy(self.data))


if __name__ == '__main__':
    unittest.main()
