"""Industry model registry, rules, forecast, audit and report regression tests."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
SHARE = PACKAGE.parent
sys.path.insert(0, str(PACKAGE / '代码'))
sys.path.insert(0, str(SHARE / '财报采集/代码'))

import check_revision
import generate_reports
import industry_valuation
import valuation_engines
from industry_models import base, common, forecast, registry

MODEL = PACKAGE / '数据/model.json'
PROFILES = PACKAGE / '数据/行业估值方法.json'
CACHE = SHARE / '数据/采集缓存/finance/ths'
SECTORS = ['银行', '保险', '电力', '计算机设备', '高速公路', '航运', '化工', '家电', '煤炭',
           '汽车及零部件', '食品饮料', '白酒', '通信', '养殖', '医疗器械', '油气与石化',
           '动力电池', '医疗研发外包', '创新药', '中药', '电气设备']


def load():
    return json.loads(MODEL.read_text('utf8'))


class IndustryRegistryTest(unittest.TestCase):
    def test_all_21_industries_registered_and_match_profiles(self):
        profiles = json.loads(PROFILES.read_text('utf8'))
        self.assertEqual(set(SECTORS), set(profiles))
        self.assertEqual(set(SECTORS), set(registry.SECTORS))
        self.assertEqual(set(SECTORS), set(registry.MODELS))
        for sector in SECTORS:
            model = registry.for_sector(sector)
            self.assertIsInstance(model, base.IndustryModel)
            self.assertEqual(model.sector, sector)
            self.assertEqual(model.family, profiles[sector]['family'], sector)
            self.assertTrue(model.method, sector)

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

    def test_apply_score_rules_injects_stage_rules(self):
        data = load()
        registry.apply_score_rules(data)
        self.assertEqual(data['industry_valuation']['银行']['score']['roe_cap'], 0.17)
        self.assertEqual(data['industry_valuation']['保险']['score']['insurance']['range'], [1.0, 2.5])
        self.assertEqual(data['industry_valuation']['白酒']['score']['roe_cap'], 0.22)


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

    def test_industry_method_descriptions_are_applied(self):
        data = load()
        valuation_engines.prepare(data, CACHE)
        for sector in SECTORS:
            self.assertEqual(data['industry_valuation'][sector]['method'],
                             registry.for_sector(sector).method, sector)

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

    def test_enterprise_normalization_is_bounded_and_documented(self):
        data = load()
        valuation_engines.prepare(data, CACHE)
        by_code = {s['code']: s for s in data['stocks']}
        for code in ('600160.SH', '600096.SH', '002601.SZ', '601088.SH'):
            forecast = by_code[code]['forecast_inputs']
            self.assertEqual(forecast['method'], 'enterprise', code)
            self.assertIn('正常区间', forecast['note'])
            self.assertEqual(len(forecast['normal_range']), 2, code)
            five, ten, current = forecast['normal_five'], forecast['normal_ten'], forecast['normal_current']
            expected = (.70 * five + .15 * ten + .15 * current if .6 * five <= current <= 1.6 * five
                        else .80 * five + .20 * ten)
            self.assertAlmostEqual(forecast['anchor'], expected, places=9, msg=code)
        # 巨化当前 TTM 经营利润率约 20.6%，在 5 年正常区间之上：当前值不进入中枢。
        giant = by_code['600160.SH']['forecast_inputs']
        self.assertGreater(giant['normal_current'], 1.6 * giant['normal_five'])
        self.assertAlmostEqual(giant['anchor'], .80 * giant['normal_five'] + .20 * giant['normal_ten'], places=9)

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
        self.assertAlmostEqual(base_cases[1], 54.80547534765835, delta=0.02)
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

    def test_extreme_disagreement_is_marked_review_only(self):
        data = load()
        profiles = json.loads(PROFILES.read_text('utf8'))
        by_code = {s['code']: s for s in data['stocks']}
        for code in ('600160.SH', '600143.SH', '300759.SZ', '600025.SH'):
            stock = copy.deepcopy(by_code[code])
            cases = industry_valuation.run_cases(stock, profiles[stock['sector']],
                                                 data['sectors'][stock['sector']], data['asof'], True)
            self.assertTrue(all(v is not None for v in cases), code)
            self.assertTrue(stock.get('valuation_review_hold'), code)
            self.assertTrue(stock.get('val_partial'), code)
            self.assertIn('估值待复核', stock['val_note'], code)
        for code in ('600096.SH', '600276.SH', '000538.SZ', '600377.SH'):
            stock = copy.deepcopy(by_code[code])
            industry_valuation.run_cases(stock, profiles[stock['sector']],
                                         data['sectors'][stock['sector']], data['asof'], True)
            self.assertFalse(stock.get('valuation_review_hold'), code)

    def test_cases_match_snapshot_for_representative_companies(self):
        data = load()
        by_code = {s['code']: s for s in data['stocks']}
        profiles = json.loads(PROFILES.read_text('utf8'))
        for code in ('600036.SH', '601318.SH', '600900.SH', '600519.SH', '603288.SH',
                     '600309.SH', '002594.SZ', '300750.SZ', '600276.SH', '000538.SZ',
                     '600377.SH', '000408.SZ', '600089.SH', '002432.SZ'):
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
        check_revision.audit(data, CACHE)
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


class ReportTest(unittest.TestCase):
    def test_reports_include_industry_specific_sections(self):
        data = load()
        with tempfile.TemporaryDirectory() as tmp:
            generate_reports.generate(data, tmp)
            out = Path(tmp) / 'sub-industries'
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
            summary = (Path(tmp) / '投资优先级汇总.md').read_text('utf8')
            self.assertIn('当前快照敏感性检验', summary)
            self.assertIn('21 个行业估值与入选', summary)


if __name__ == '__main__':
    unittest.main()
