"""模型、跨市场定价、刷新与工作簿的一致性和回归测试。"""
import copy
import csv
import json
import math
import re
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import unquote
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

REPO = Path(__file__).resolve().parents[2]
PACKAGE = REPO / '模型'
SHARE = PACKAGE
MODEL = PACKAGE / '数据/model.json'
PROFILES = PACKAGE / '数据/行业估值方法.json'
CACHE = REPO / '采集/数据/采集缓存/finance/ths'
SOURCE = PACKAGE / '数据/行情股本与分红.json'
WORKBOOK = REPO / '投资优先级与估值模型.xlsx'

sys.path.insert(0, str(PACKAGE / '代码'))
sys.path.insert(0, str(PACKAGE / '代码' / 'shared'))
sys.path.insert(0, str(REPO / '采集/代码'))
import audit
import assemble_model
import diagnostics
import dividend_quality
import generate_reports
import industry_valuation
import valuation_percentiles
import valuation_engines
import cost_of_capital
from cross_listing import (DEFAULT_AH_POLICY, PAIRS, bonus, snapshot, tier)
import base, common, forecast, registry
from refresh_prices import capital_adjustments
from valuation_engines import cases_for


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



    def test_compact_visible_workbook_shape(self):
        expected = ('投资优先级', '行业估值', '企业估值', '红利质量', '两地定价', '权重', '说明')
        self.assertEqual(tuple(self.book.sheetnames), expected)
        self.assertTrue(all(ws.sheet_state == 'visible' for ws in self.book.worksheets))
        for ws in self.book.worksheets:
            self.assertFalse(ws.sheet_view.showGridLines, ws.title)
            self.assertFalse(any(dim.hidden for dim in ws.column_dimensions.values()), ws.title)
            self.assertFalse(any(dim.hidden for dim in ws.row_dimensions.values()), ws.title)
        # 交付工作簿只保留静态结果与说明，不依赖公式或数据验证；结果表带筛选器但不隐藏行列。
        raw = load_workbook(WORKBOOK, data_only=False, read_only=True)
        try:
            for ws in raw.worksheets:
                for i, row in enumerate(ws.iter_rows(), 1):
                    for j, cell in enumerate(row, 1):
                        self.assertFalse(isinstance(cell.value, str) and cell.value.startswith('='),
                                         (ws.title, i, j))
        finally:
            raw.close()
        expected_freeze = {
            '投资优先级': 'C6', '行业估值': 'B6', '企业估值': 'C6', '红利质量': 'C6',
            '两地定价': 'C6', '权重': 'B6', '说明': None,
        }
        for ws in self.book.worksheets:
            self.assertEqual(len(ws.data_validations.dataValidation), 0, ws.title)
            self.assertEqual(ws.freeze_panes, expected_freeze[ws.title], ws.title)
            if ws.title == '说明':
                self.assertIsNone(ws.auto_filter.ref, ws.title)
            else:
                self.assertEqual(
                    ws.auto_filter.ref,
                    f'A5:{get_column_letter(ws.max_column)}{ws.max_row}', ws.title,
                )
        for name in ('投资优先级', '行业估值', '企业估值', '红利质量', '两地定价', '权重'):
            ws = self.book[name]
            for row in ws.iter_rows(min_row=5, values_only=True):
                self.assertNotIn(None, row, (name, row))
                self.assertNotIn('', row, (name, row))
        for name in ('投资优先级', '行业估值', '企业估值', '红利质量', '两地定价'):
            self.assertEqual([c.value for c in self.book[name][5]].count(None), 0, name)
        # 颜色不再承载状态：没有条件格式，所有数据行使用同一深色字体。
        for ws in self.book.worksheets:
            self.assertEqual(len(list(ws.conditional_formatting)), 0, ws.title)
        for name in ('投资优先级', '行业估值', '企业估值', '红利质量', '两地定价', '权重'):
            colors = {
                cell.font.color.rgb if cell.font.color and cell.font.color.rgb else None
                for row in self.book[name].iter_rows(min_row=6, values_only=False)
                for cell in row if cell.value is not None
            }
            self.assertEqual(colors, {'00222222'}, (name, colors))

    def test_key_result_sheets_and_notes(self):
        data = json.loads(MODEL.read_text('utf-8'))
        selected = sorted((s for s in data['stocks'] if s.get('selected')),
                          key=lambda s: s['full_rank'])
        priority = self.book['投资优先级']
        self.assertEqual(priority.max_row - 5, len(selected))
        self.assertEqual(priority.cell(6, 2).value, selected[0]['name'])
        self.assertEqual([c.value for c in priority[5]][:5], ['排名', '公司', '证券代码', '行业', '综合得分'])
        valuation = self.book['企业估值']
        self.assertEqual(valuation.max_row - 5, len(data['stocks']))
        self.assertEqual([c.value for c in valuation[5]][-1], '估值方法与说明')
        self.assertEqual(self.book['行业估值'].max_row - 5, len(data['sectors']))
        self.assertEqual(self.book['两地定价'].max_row - 5, len(__import__('cross_listing').PAIRS))
        self.assertEqual(self.book['红利质量'].max_row - 5, len(data['stocks']))
        self.assertIn('只列核心结果', self.book['说明']['A4'].value)
        all_text = '\n'.join(str(c.value) for ws in self.book.worksheets for row in ws.iter_rows()
                             for c in row if c.value)
        for phrase in ('模型说明', '模型/研究', '不另设工作表', '同花顺'):
            self.assertIn(phrase, all_text)

    def test_priority_columns_and_readme_conclusion(self):
        data = json.loads(MODEL.read_text('utf-8'))
        stocks = {s['code']: s for s in data['stocks']}
        priority = self.book['投资优先级']
        p_header = [c.value for c in priority[5]]
        self.assertEqual(p_header, [
            '排名', '公司', '证券代码', '行业', '综合得分', '总市值 亿元', '收盘价', '中性价',
            '中性价空间', 'PE TTM', 'PB MRQ', 'PEG', 'ROE TTM', '销售毛利率 TTM', '自由现金流 TTM 亿元',
        ])
        valuation = self.book['企业估值']
        v_header = [c.value for c in valuation[5]]
        self.assertIn('中性价空间', v_header)
        self.assertIn('PB MRQ', v_header)
        self.assertIn('PB MRQ 十年分位', v_header)
        self.assertNotIn('PB', v_header)
        self.assertNotIn('PB 十年分位', v_header)
        self.assertNotIn('真龙头加分（计分）', v_header)
        by_code = {row[v_header.index('证券代码')]: row for row in valuation.iter_rows(min_row=6, values_only=True)}
        selected = sorted((s for s in data['stocks'] if s.get('selected')),
                          key=lambda s: s['full_rank'])
        statuses = {name: sum(1 for s in selected if s['price_status'] == name)
                    for name in ('低于区间', '区间内', '高于区间')}
        below = sum(1 for s in data['stocks'] if s['price'] and s['val_central_final'] is not None and s['val_central_final'] > s['price'])
        picked_below = sum(1 for s in selected if s['val_central_final'] / s['price'] - 1 > 0)
        summary = self.book['说明']['A5'].value
        self.assertIn(f'{len(data["stocks"])} 家样本中 {len(selected)} 家入选研究池', summary)
        self.assertIn(f'{statuses["低于区间"]} 家低于压力价、{statuses["区间内"]} 家位于区间内、'
                      f'{statuses["高于区间"]} 家高于修复价', summary)
        self.assertIn(f'全样本 {below} 家现价低于中性价', summary)
        self.assertIn(f'入选公司中 {picked_below} 家现价低于中性价', summary)
        body = list(priority.iter_rows(min_row=6, values_only=True))
        self.assertEqual([row[p_header.index('证券代码')] for row in body], [s['code'] for s in selected])
        self.assertEqual([r[0] for r in body], list(range(1, len(selected)+1)))
        for row, stock in zip(body, selected):
            self.assertEqual(row[p_header.index('排名')], stock['global_rank'])
            self.assertEqual(by_code[stock['code']][v_header.index('全样本名次')], stock['full_rank'])
            for label, key in (
                ('综合得分','score'), ('总市值 亿元','market'), ('收盘价','price'),
                ('中性价','val_central_final'), ('中性价空间','central_gap'), ('PE TTM','pe'),
                ('PB MRQ','pb'), ('PEG','peg'), ('ROE TTM','roe'), ('销售毛利率 TTM','gross'),
                ('自由现金流 TTM 亿元','fcf'),
            ):
                expected = stock.get(key)
                actual = row[p_header.index(label)]
                if expected is None:
                    self.assertEqual(actual, '—', (stock['code'], label))
                else:
                    self.assertAlmostEqual(actual, expected, places=9, msg=(stock['code'], label))
            valuation_row = by_code[stock['code']]
            self.assertAlmostEqual(row[p_header.index('收盘价')], valuation_row[v_header.index('收盘价 元')], places=9)
            self.assertEqual(row[p_header.index('PB MRQ')], valuation_row[v_header.index('PB MRQ')])
        # A股相对H股折溢价 = A股收盘 ÷（港股收盘 × 港元兑人民币）− 1。
        cross = self.book['两地定价']
        c_header = [c.value for c in cross[5]]
        for row in cross.iter_rows(min_row=6, values_only=True):
            a_close = row[c_header.index('A股收盘 元')]
            hk_close = row[c_header.index('港股收盘 港元')]
            rate = row[c_header.index('港元兑人民币')]
            premium = row[c_header.index('A股相对H股折溢价')]
            self.assertAlmostEqual(premium, a_close / (hk_close * rate) - 1, places=9)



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

    def test_model_code_has_no_company_name_or_code_dispatch(self):
        source = '\n'.join(path.read_text(encoding='utf-8')
                           for path in (PACKAGE / '代码').rglob('*.py'))
        for stock in load()['stocks']:
            self.assertNotIn(stock['code'], source)
            if len(stock['name']) >= 3:
                self.assertNotIn(stock['name'], source)


class ForecastTest(unittest.TestCase):

    def test_normalized_margin_is_continuous_at_thresholds(self):
        five, long = .2118855, .1543655
        low, high = .6 * five, 1.6 * five
        for edge in (low, high):
            left = forecast._normalized_margin(five, long, edge - 1e-10, edge - 1e-10)
            right = forecast._normalized_margin(five, long, edge + 1e-10, edge + 1e-10)
            self.assertAlmostEqual(left, right, places=9)
        # 单期高点且年报未同步：当前利润率封顶在 1.6×五年中位。
        peak = 2.0 * five
        self.assertAlmostEqual(
            forecast._normalized_margin(five, long, peak, 1.05 * five),
            .70 * five + .15 * long + .15 * high)
        # TTM 与年报均高：当前利润率权重平滑升至最高 25%，超过 2 倍的部分不再加码。
        self.assertAlmostEqual(
            forecast._normalized_margin(five, long, 2.0 * five, 2.1 * five),
            .55 * five + .20 * long + .25 * (2.0 * five))








    def test_ri_book_grows_with_retained_earnings(self):
        data = load()
        profiles = json.loads(PROFILES.read_text('utf8'))
        stock = next(s for s in data['stocks'] if s['code'] == '600036.SH')
        sector = stock['sector']
        # 留存是否增值取决于目标 ROE 与折现率的相对大小，不预设公司方向。
        low_payout = copy.deepcopy(stock)
        low_payout['payout_fy'] = 0.0
        high_payout = copy.deepcopy(stock)
        high_payout['payout_fy'] = 0.9
        base = copy.deepcopy(stock)
        base_cases = industry_valuation.run_cases(base, profiles[sector], data['sectors'][sector],
                                                  data['asof'], True)
        rich = industry_valuation.run_cases(low_payout, profiles[sector], data['sectors'][sector],
                                            data['asof'], True)
        thin = industry_valuation.run_cases(high_payout, profiles[sector], data['sectors'][sector],
                                            data['asof'], True)
        _, low, high, *_ = cost_of_capital.scenario_parameters(base, data['sectors'][sector])
        center = (low + high) / 2
        if base['val_normal'] > center:
            self.assertGreater(rich[1], base_cases[1])
            self.assertGreater(base_cases[1], thin[1])
        else:
            self.assertLess(rich[1], base_cases[1])
            self.assertLess(base_cases[1], thin[1])
        full = dict(stock, payout_fy=1.0)
        actual = industry_valuation.run_cases(full, profiles[sector], data['sectors'][sector], data['asof'], True)[1]
        # 折现率来自与主模型相同的资本成本情景；剩余收益在前五年显式后按十年线性衰减至股权成本。
        _, low, high, *_ = cost_of_capital.scenario_parameters(full, data['sectors'][sector])
        r = (low + high) / 2
        start, target = full['val_start'], full['val_normal']
        explicit = 0.0
        book = full['bps']
        for t in range(1, industry_valuation.YEARS + 1):
            roe = start + (target - start) * t / industry_valuation.YEARS
            explicit += (roe - r) * book / (1 + r)**t
            book *= 1 + roe * 0
        for step in range(1, industry_valuation.RI_FADE_YEARS + 1):
            roe = target + (r - target) * step / industry_valuation.RI_FADE_YEARS
            explicit += (roe - r) * book / (1 + r)**(industry_valuation.YEARS + step)
        expected = full['bps'] + explicit
        self.assertAlmostEqual(actual, expected)
        # 留存是否增值只取决于目标 ROE 与折现率的相对大小，不取决于公司身份。
        for code in ('600036.SH', '601166.SH'):
            bank = next(s for s in data['stocks'] if s['code'] == code)
            keep = copy.deepcopy(bank)
            keep['payout_fy'] = 0.0
            pay = copy.deepcopy(bank)
            pay['payout_fy'] = 0.9
            keep_cases = industry_valuation.run_cases(keep, profiles[bank['sector']],
                                                      data['sectors'][bank['sector']], data['asof'], True)
            pay_cases = industry_valuation.run_cases(pay, profiles[bank['sector']],
                                                     data['sectors'][bank['sector']], data['asof'], True)
            _, low, high, *_ = cost_of_capital.scenario_parameters(keep, data['sectors'][bank['sector']])
            rate = (low + high) / 2
            if keep['val_normal'] > rate:
                self.assertGreater(keep_cases[1], pay_cases[1], code)
            else:
                self.assertLess(keep_cases[1], pay_cases[1], code)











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
        self.assertEqual(bonus(-0.060, False), 0.0)   # 折价但已达中性价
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

    def test_total_return_beta_sector_risk_premium_and_sector_floors(self):
        sectors = ('银行', '证券', '家电', '电力', '高速公路')
        stocks = [dict(code=f'X{i}', sector=sector, market=100.0, period='2026-09-30')
                  for i, sector in enumerate(sectors)]
        for raw in (-3.0, 0.0, 0.1, 0.5, 0.8, 1.5, 2.5, 5.0):
            raw_map = {stock['code']: raw for stock in stocks}
            observed = {stock['code']: 60 for stock in stocks}
            sector_median = {sector: 1.0 for sector in sectors}
            with patch.object(cost_of_capital, 'estimate_betas',
                              return_value=(raw_map, observed, sector_median, 1.0, ['2025-01'], {'2025-01': 0.0})):
                result = cost_of_capital.attach(dict(stocks=stocks, asof='2026-12-31'))
            self.assertEqual(result['beta_floor'], cost_of_capital.BETA_FLOOR)
            self.assertEqual(result['sector_cost_of_equity_floor'],
                             cost_of_capital.SECTOR_COST_OF_EQUITY_FLOOR)
            self.assertEqual(result['risk_free_spot'], cost_of_capital.RISK_FREE_SPOT)
            self.assertIn('1.56%', result['risk_free_basis'])
            self.assertIn('护栏', result['beta_floor_basis'])
            self.assertIn('证券业', result['sector_floor_basis'])
            self.assertEqual(result['sector_cost_of_equity_floor'], {'证券': 0.080})
            self.assertEqual(result['sector_risk_premium'], cost_of_capital.SECTOR_RISK_PREMIUM)
            self.assertIn('4.0', result['sector_risk_premium_basis'])
            self.assertIn('总回报', result['beta_return_basis'])
            self.assertEqual(result['beta_outlier_low'], cost_of_capital.BETA_OUTLIER_LOW)
            self.assertEqual(result['beta_outlier_high'], cost_of_capital.BETA_OUTLIER_HIGH)
            outlier = raw < cost_of_capital.BETA_OUTLIER_LOW or raw > cost_of_capital.BETA_OUTLIER_HIGH
            effective_raw = 1.0 if outlier else raw
            raw_adjusted = cost_of_capital.BETA_RAW_WEIGHT * effective_raw + 1 - cost_of_capital.BETA_RAW_WEIGHT
            expected_beta = max(cost_of_capital.BETA_FLOOR,
                                min(cost_of_capital.BETA_CAP, raw_adjusted))
            for stock in stocks:
                coc = stock['cost_of_capital']
                self.assertAlmostEqual(coc['beta_raw_estimate'], raw, places=12)
                self.assertEqual(coc['beta_outlier_replaced'], outlier)
                self.assertAlmostEqual(coc['beta_raw'], effective_raw, places=12)
                self.assertAlmostEqual(coc['beta_adjusted'], expected_beta, places=12)
                self.assertAlmostEqual(coc['beta_raw_adjusted'], raw_adjusted, places=12)
                self.assertGreaterEqual(coc['beta_adjusted'], cost_of_capital.BETA_FLOOR)
                self.assertLessEqual(coc['beta_adjusted'], cost_of_capital.BETA_CAP)
                capm = cost_of_capital.RISK_FREE + expected_beta * cost_of_capital.EQUITY_PREMIUM
                self.assertAlmostEqual(coc['capm_cost_of_equity'], capm, places=12)
                floor = cost_of_capital.SECTOR_COST_OF_EQUITY_FLOOR.get(stock['sector'])
                premium = cost_of_capital.SECTOR_RISK_PREMIUM.get(stock['sector'], 0.0)
                self.assertAlmostEqual(coc['sector_risk_premium'], premium, places=12)
                expected_ke = max(capm + premium, floor) if floor is not None else capm + premium
                self.assertAlmostEqual(coc['cost_of_equity'], expected_ke, places=12)
                self.assertEqual(coc['beta_floor_binding'], raw_adjusted < cost_of_capital.BETA_FLOOR)
                self.assertEqual(coc['beta_cap_binding'], raw_adjusted > cost_of_capital.BETA_CAP)
                self.assertEqual(coc['sector_cost_of_equity_floor'], floor)
                self.assertEqual(coc['sector_floor_binding'], floor is not None and floor > capm)

    def test_beta_regression_uses_total_return_factor_series(self):
        import gzip
        months = [f'{2017 + j // 12}-{j % 12 + 1:02d}' for j in range(37)]
        asof = f'{months[-1]}-28'
        event_month = 18
        event_day = f'{months[event_month]}-01'
        stocks = [dict(code=f'T{i:02d}.SZ', sector='样本') for i in range(12)]
        factor_rows = {stock['code']: dict(factors=[['1900-01-01', 1.0]]) for stock in stocks}
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for stock in stocks:
                bars = []
                for j, month in enumerate(months):
                    close = 10.0 * (1 + 0.01 * j)
                    if stock['code'] == 'T00.SZ' and j >= event_month:
                        close *= 0.5
                    bars.append([f'{month}-28', close, close, close, close, 1000, 10000])
                with gzip.open(root / f"{stock['code']}.json.gz", 'wt', encoding='utf-8') as handle:
                    json.dump(dict(bars=bars), handle)
            factor_rows['T00.SZ'] = dict(factors=[['1900-01-01', 1.0], [event_day, 2.0]])
            with gzip.open(root / cost_of_capital.EX_RIGHTS_NAME, 'wt', encoding='utf-8') as handle:
                json.dump(dict(asof=asof, rows=factor_rows), handle)

            factors = cost_of_capital.load_factors(root, asof)
            total = {s['code']: cost_of_capital.monthly_total_return_closes(
                root / f"{s['code']}.json.gz", factors.get(s['code'])) for s in stocks}
            raw = {s['code']: cost_of_capital.monthly_closes(root / f"{s['code']}.json.gz") for s in stocks}
            self.assertAlmostEqual(total['T00.SZ'][months[event_month - 1]],
                                   raw['T00.SZ'][months[event_month - 1]])
            self.assertAlmostEqual(total['T00.SZ'][months[event_month]],
                                   raw['T00.SZ'][months[event_month]] * 2.0)

            def expected_beta(series):
                returns = {s['code']: cost_of_capital.monthly_returns(series[s['code']], months) for s in stocks}
                market = {m: sum(r[m] for r in returns.values()) / len(returns) for m in months[1:]}
                pairs = [(returns['T00.SZ'][m], market[m]) for m in market]
                xs = [p[0] for p in pairs]
                ys = [p[1] for p in pairs]
                return cost_of_capital._covariance(xs, ys) / cost_of_capital._covariance(ys, ys)

            raw_beta, observations, _, _, window, _ = cost_of_capital.estimate_betas(stocks, root, asof)
            self.assertEqual(window, months)
            self.assertEqual(observations['T00.SZ'], len(months) - 1)
            self.assertAlmostEqual(raw_beta['T00.SZ'], expected_beta(total), places=12)
            self.assertAlmostEqual(raw_beta['T00.SZ'], 1.0, places=12)
            self.assertNotAlmostEqual(expected_beta(raw), raw_beta['T00.SZ'], places=3)

            factor_rows.pop('T01.SZ')
            with gzip.open(root / cost_of_capital.EX_RIGHTS_NAME, 'wt', encoding='utf-8') as handle:
                json.dump(dict(asof=asof, rows=factor_rows), handle)
            with self.assertRaises(ValueError):
                cost_of_capital.estimate_betas(stocks, root, asof)

    def test_cross_listing_rejects_missing_or_stale_fx_reference(self):
        import cross_listing as ah
        day = '2026-12-31'
        model = dict(asof=day, stocks=[dict(code='600000.SH', name='样本', price=10.0)])
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / '行情股本与分红.json').write_text(json.dumps(dict(asof=day)), encoding='utf8')
            (root / 'pairs.csv').write_text(
                'A代码,港股代码,A简称,港股简称,日期,A股元,港股港元,元每港元\n'
                f'600000.SH,00001,样本,样本,{day},10,11,1.0\n', encoding='utf8')
            with patch.object(ah, 'DATA', root), patch.object(ah, 'FILE', root / 'pairs.csv'):
                for payload in (None, dict(asof='2026-12-30'),
                                dict(asof=day), dict(asof=day, fx_reference=dict(asof='2026-12-30', cny_per_hkd=1.0)),
                                dict(asof=day, fx_reference=dict(asof=day))):
                    if payload is None:
                        (root / '行情股本与分红.json').unlink()
                    else:
                        (root / '行情股本与分红.json').write_text(json.dumps(payload), encoding='utf8')
                    for fn in (ah.current_spreads, ah.snapshot):
                        with self.assertRaises(ValueError):
                            fn(model)
                (root / '行情股本与分红.json').write_text(
                    json.dumps(dict(asof=day, fx_reference=dict(asof=day, cny_per_hkd=1.0))), encoding='utf8')
                self.assertAlmostEqual(ah.current_spreads(model)['600000.SH'], 10 / 11 - 1)

    def test_cross_listing_rejects_non_positive_prices_or_rate(self):
        import cross_listing as ah
        day = '2026-12-31'
        model = dict(asof=day, stocks=[dict(code='600000.SH', name='样本', price=10.0)])
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / '行情股本与分红.json').write_text(
                json.dumps(dict(asof=day, fx_reference=dict(asof=day, cny_per_hkd=1.0))), encoding='utf8')
            for a, h, fx in ((0.0, 11.0, 1.0), (10.0, 0.0, 1.0), (10.0, 11.0, 0.0),
                             (-1.0, 11.0, 1.0), (10.0, -2.0, 1.0), (10.0, 11.0, -0.5)):
                (root / 'pairs.csv').write_text(
                    'A代码,港股代码,A简称,港股简称,日期,A股元,港股港元,元每港元\n'
                    f'600000.SH,00001,样本,样本,{day},{a},{h},{fx}\n', encoding='utf8')
                with patch.object(ah, 'DATA', root), patch.object(ah, 'FILE', root / 'pairs.csv'):
                    for fn in (ah.current_spreads, ah.snapshot):
                        with self.assertRaises(ValueError):
                            fn(model)

    def test_report_digest_invalidates_on_model_changes_only(self):
        import dashboard_update as jobs
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for folder_name in ('财报', '采集/代码', '采集/数据', '模型/代码/shared',
                                '模型/数据/_chem_work', '模型/数据/__pycache__',
                                '模型/代码/shared/__pycache__'):
                (root / folder_name).mkdir(parents=True)
            (root / '财报/a.pdf').write_bytes(b'pdf')
            (root / '采集/数据/table.csv').write_text('a,b\n', encoding='utf8')
            (root / '模型/代码/shared/cost_of_capital.py').write_text('BETA_FLOOR = 0.80\n', encoding='utf8')
            (root / '模型/数据/model.json').write_text('{"asof":"2026-12-31"}', encoding='utf8')
            for junk in ('模型/数据/_tmp.json', '模型/数据/model.tmp.json',
                         '模型/数据/_chem_work/x.json', '模型/数据/__pycache__/x.pyc',
                         '模型/数据/_notes.md', '模型/代码/shared/__pycache__/x.pyc'):
                (root / junk).write_text('ignored', encoding='utf8')
            baseline = jobs.archive_digest(root)
            (root / '模型/数据/_tmp.json').write_text('still ignored', encoding='utf8')
            (root / '模型/数据/extra.log').write_text('log', encoding='utf8')
            self.assertEqual(jobs.archive_digest(root), baseline)
            code_file = root / '模型/代码/shared/cost_of_capital.py'
            code_file.write_text('BETA_FLOOR = 0.85\n', encoding='utf8')
            self.assertNotEqual(jobs.archive_digest(root), baseline)
            code_file.write_text('BETA_FLOOR = 0.80\n', encoding='utf8')
            self.assertEqual(jobs.archive_digest(root), baseline)
            model_file = root / '模型/数据/model.json'
            model_file.write_text('{"asof":"2027-01-04"}', encoding='utf8')
            self.assertNotEqual(jobs.archive_digest(root), baseline)
            model_file.write_text('{"asof":"2026-12-31"}', encoding='utf8')
            self.assertEqual(jobs.archive_digest(root), baseline)






# ===== merged from refresh workflows =====
class ActiveUniverseTest(unittest.TestCase):
    def test_screening_and_coverage(self):
        data=load()
        codes={s['code'] for s in data['stocks']}
        rows=json.loads((PACKAGE/'数据/筛选指标.json').read_text(encoding='utf8'))['rows']
        self.assertEqual(codes,{r['code'] for r in rows})
        self.assertEqual(len(codes), len(data['stocks']))
        self.assertEqual(set(data['sectors']),set(registry.SECTORS))
        from controls import screen
        by_code = {stock['code']: stock for stock in data['stocks']}
        for r in rows:
            stock = by_code[r['code']]
            failed, missing = screen(r)
            self.assertEqual(r['reasons'], failed)
            self.assertTrue(set(missing) <= set(r['pending']))
            if r['reasons'] or r['pending']:
                self.assertFalse(stock['eligible'])
                self.assertFalse(stock['selected'])
                self.assertIsNone(stock['rank'])
                self.assertTrue(set(failed) <= set(stock['eligibility_reasons']))

    def test_screening_pb_uses_common_equity(self):
        data = load()
        by_code = {s['code']: s for s in data['stocks']}
        rows = json.loads((PACKAGE/'数据/筛选指标.json').read_text(encoding='utf8'))['rows']
        self.assertEqual(len(rows), len(by_code))
        for r in rows:
            self.assertEqual(r['pb_basis'], '普通股权益（归母权益扣除其他权益工具）')
            stock = by_code[r['code']]
            self.assertAlmostEqual(r['pb'],r['market']/r['common_equity'],places=8)
            self.assertLess(abs(r['pb'] / stock['pb_calc'] - 1), .001)
            if abs(stock['pb']/stock['pb_calc'] - 1) > .01:
                self.assertIn('PB',stock['publication_hold'])
                self.assertFalse(stock['eligible'])
    def test_all_valuations_and_workbook(self):
        from rebuild import verify_snapshot, cross_listing_snapshot
        data=load()
        for s in data['stocks']:
            if s['publication_hold']:
                self.assertEqual(s['price_status'],'暂停估值')
                self.assertFalse(s['selected'])
                for k in ('val_stress','val_central_final','val_recovery','central_gap'):
                    self.assertIsNone(s[k])
            else:
                self.assertIsNotNone(s['val_central_final'])
        data['cross_listing']=cross_listing_snapshot(data)
        registry.apply_score_rules(data)
        book=load_workbook(WORKBOOK,data_only=True)
        try:
            self.assertEqual(verify_snapshot(book,data),sum(s['selected'] for s in data['stocks']))
        finally:
            book.close()

class DividendYieldMappingTest(unittest.TestCase):
    def test_factor4_linear_mapping_and_bounds(self):
        # 快照中的分红收益率按完整财年计算，按 3%–8% 线性映射到 0–100。
        data=load()
        for s in data['stocks']:
            expected=clip((s['div_yield']-.03)/(.08-.03)*100)
            self.assertAlmostEqual(s['factor4'],expected,places=10,msg=s['name'])
        def mapped(y):
            return clip((y-.025)/(.08-.025)*100)
        self.assertEqual(mapped(.025),0.0)
        self.assertEqual(mapped(.08),100.0)
        self.assertAlmostEqual(mapped(.0525),50.0)
        self.assertEqual(mapped(.015),0.0)
        self.assertEqual(mapped(.10),100.0)


class DeliverableScopeTest(unittest.TestCase):
    def test_forecast_feature_removed_from_published_deliverables(self):
        data=load()
        self.assertNotIn('three_year_prices',data)
        self.assertFalse((PACKAGE/'代码'/'three_year_prices.py').exists())
        self.assertFalse((PACKAGE/'数据'/'三年价格预测.csv').exists())
        self.assertFalse((PACKAGE/'数据'/'腾讯后复权月收盘.csv').exists())
        self.assertFalse((PACKAGE/'说明'/'三年预测检验.md').exists())
        self.assertTrue((PACKAGE/'数据'/'三年价格回测.csv').exists())
        self.assertTrue((PACKAGE/'数据'/'赛道经营与估值口径.json').exists())
        self.assertFalse((REPO/'财报'/'三年价格预测.md').exists())
        book=load_workbook(WORKBOOK,data_only=False,read_only=True)
        try:
            self.assertNotIn('三年价格预测',book.sheetnames)
            self.assertIn('两地定价',book.sheetnames)
        finally:
            book.close()


class LeaderVerificationTest(unittest.TestCase):
    def test_only_one_optional_extension_factor(self):
        book = load_workbook(WORKBOOK, data_only=True, read_only=True)
        try:
            weights = book['权重']
            rows = [(r[1], r[2]) for r in weights.iter_rows(min_row=6, max_row=20, max_col=3, values_only=True) if r[1]]
            optional = [r for r in rows if r[0] == '扩展因子']
            self.assertEqual(len(optional), 1)
            self.assertEqual(optional[0][1], 0)
            self.assertEqual(len(rows), 15, rows)
            self.assertEqual(sum(r[1] for r in rows), 100)
            self.assertEqual(sum(r[1] for r in rows if r[1] > 0), 100)
            self.assertEqual(weights['C21'].value, 100)
            valuation = book['企业估值']
            header = [c.value for c in valuation[5]]
            self.assertNotIn('扩展因子', header)
            self.assertEqual(header[-1], '估值方法与说明')
        finally:
            book.close()

    def test_leader_multiple_boundary_and_only_first_receives_bonus(self):
        self.assertEqual(audit.leader_multiple(300, 100), 3)
        self.assertEqual(audit.leader_award(3), 1.0)
        self.assertEqual(audit.leader_award(3.0001), 1.0)
        self.assertEqual(audit.leader_award(2.9999), 0.0)
        self.assertEqual(audit.leader_award(None), 0.0)
        self.assertIsNone(audit.leader_multiple(30, 0))
        self.assertIsNone(audit.leader_multiple(-30, 10))
        self.assertIsNone(audit.leader_multiple(True, 1))
        records = {'测试方向': {'first_code': '000001.SZ', 'first_amount': 30.0, 'second_amount': 10.0,
                                  'ranks': {'000001.SZ': 1, '000002.SZ': 2}}}
        synthetic = {'leaders': records, 'leader_policy': {'multiple': 3.0, 'bonus': 3.0},
                     'stocks': [{'code': '000001.SZ', 'name': '第一', 'leader_group': '测试方向'},
                                {'code': '000002.SZ', 'name': '第二', 'leader_group': '测试方向'},
                                {'code': '000003.SZ', 'name': '第五但误写名次一', 'leader_group': '测试方向', 'leader_rank': 1}]}
        records['测试方向'].update(period='2024-12-31',declared_count=2,
            members=[dict(code='000001',amount_yi=30),dict(code='000002',amount_yi=10)])
        for s in synthetic['stocks']:
            s['period']='2024-12-31'
        audit.refresh_leaders(synthetic)
        self.assertEqual([s['leader_bonus'] for s in synthetic['stocks']], [1.0, 0.0, 0.0])
        self.assertEqual([s['is_true_leader'] for s in synthetic['stocks']], [True, False, False])
        self.assertTrue(all(s['premium'] == 0 for s in synthetic['stocks']))
        records['测试方向']['second_amount'] = 10.01
        audit.refresh_leaders(synthetic)
        self.assertEqual([s['leader_bonus'] for s in synthetic['stocks']], [0.0, 0.0, 0.0])

    def test_published_leaders_are_reproducible_and_not_in_valuation(self):
        data = load()
        leaders = data['leaders']
        self.assertEqual(set(leaders), {s['leader_group'] for s in data['stocks']})
        for group, item in leaders.items():
            self.assertLessEqual(item['period'],data['periods']['ttm'])
            self.assertEqual(item['metric'], '扣非净利润')
            self.assertEqual(item['first_code'], min(item['ranks'], key=lambda k: item['ranks'][k]))
            self.assertEqual(item['ranks'][item['first_code']], 1)
            self.assertNotEqual(item['first_code'], item['second_code'])
            if item['second_amount'] is None or item['second_amount'] <= 0:
                self.assertFalse(item['is_true_leader'])
            else:
                self.assertAlmostEqual(item['ratio'], item['first_amount'] / item['second_amount'], places=10)
                self.assertEqual(item['is_true_leader'], item['coverage_complete'] and item['ratio'] >= 3.0)
                self.assertEqual(item['leader_bonus'], audit.leader_award(item['ratio']) if item['is_true_leader'] else 0.0)
        awarded = [s for s in data['stocks'] if s['is_true_leader']]
        self.assertTrue(all(leaders[s['leader_group']]['coverage_complete'] for s in awarded))
        for s in data['stocks']:
            item = leaders[s['leader_group']]
            self.assertEqual(s['leader_rank'], item['ranks'][s['code']])
            self.assertEqual(bool(s['is_true_leader']), s['code'] == item['first_code'] and bool(item['is_true_leader']))
            self.assertEqual(s['leader_bonus'], item['leader_bonus'] if s['is_true_leader'] else 0.0)
            self.assertEqual(s['premium'], 0.0)
            expected = clip(s['score_base'] + s['bonus'] + s['ah_bonus'] + s['buyback_bonus'] + s['leader_bonus'] - s['penalty'])
            self.assertAlmostEqual(s['score'], expected, places=10, msg=s['name'])
        self.assertEqual(sum(s['leader_bonus'] for s in data['stocks']), sum(g['leader_bonus'] for g in data['leaders'].values() if g['first_code'] in {s['code'] for s in data['stocks']}))

    def test_leader_bonus_is_in_total_score_without_separate_sheet(self):
        data = load()
        book = load_workbook(WORKBOOK, data_only=True, read_only=True)
        try:
            self.assertNotIn('龙头核验', book.sheetnames)
            valuation = book['企业估值']
            header = [c.value for c in valuation[5]]
            self.assertNotIn('真龙头加分（计分）', header)
            self.assertEqual(header[-1], '估值方法与说明')
            self.assertEqual(set(data['leaders']), {s['leader_group'] for s in data['stocks']})
            self.assertTrue(all(s['is_true_leader']==(s['leader_bonus']>0) for s in data['stocks']))
            self.assertEqual(sum(s['leader_bonus'] for s in data['stocks']), sum(g['leader_bonus'] for g in data['leaders'].values() if g['first_code'] in {s['code'] for s in data['stocks']}))
            # 龙头加分进入最终得分，但企业估值页只保留估值相关字段，不再单列核验过程。
            by_code = {s['code']: s for s in data['stocks']}
            for row in valuation.iter_rows(min_row=6, values_only=True):
                cells = dict(zip(header, row))
                stock = by_code[cells['证券代码']]
                gap = cells['中性价空间']
                if stock.get('publication_hold') or stock.get('val_partial'):
                    self.assertEqual(gap, '—')
                else:
                    self.assertAlmostEqual(gap, cells['中性价 元'] / cells['收盘价 元'] - 1, places=10)
        finally:
            book.close()


class ArchiveCoverageTest(unittest.TestCase):
    def test_report_paths_follow_the_publication_layout(self):
        for file in (REPO/'README.md', REPO/'财报/护城河与估值分析.md',REPO/'财报/README.md'):
            for target in re.findall(r'\]\(([^)]+)\)',file.read_text(encoding='utf8')):
                if '://' not in target:
                    self.assertTrue((file.parent/unquote(target.split('#')[0])).is_file(),target)
        self.assertFalse((REPO/'行业报告').exists())

    def test_archive_has_annual_interim_and_peer_workbooks(self):
        archive = REPO / '财报'
        self.assertTrue((archive/'采集清单.csv').exists(), '需本机归档工作簿和归档清单')
        with (archive / '采集清单.csv').open(encoding='utf-8-sig', newline='') as f:
            rows = list(csv.DictReader(f))
        expected_industries = {r['行业'] for r in rows}
        expected_companies = {(r['行业'], r['证券代码'][:6] + r['公司']) for r in rows}
        expected_annual = {(r['行业'], r['证券代码'][:6] + r['公司'], r['报告期'][:4]) for r in rows}

        industry_dirs = {p.name for p in archive.iterdir() if p.is_dir() and p.name != '数据核验'}
        self.assertEqual(industry_dirs, expected_industries)
        company_dirs = {(p.parent.name, p.name) for p in archive.glob('*/*') if p.is_dir() and p.parent.name != '数据核验'}
        self.assertEqual(company_dirs, expected_companies)
        annual_dirs = {(p.parent.parent.name, p.parent.name, p.name) for p in archive.glob('*/*/*') if p.is_dir()}
        self.assertEqual(annual_dirs, expected_annual)

        yearly = list(archive.glob('*/*/逐年财务同比.xlsx'))
        interim = list(archive.glob('*/*/*/年内财务环比.xlsx'))
        peers = list(archive.glob('*/行业财务对比.xlsx'))
        self.assertEqual({(p.parent.parent.parent.name, p.parent.parent.name, p.parent.name) for p in interim}, annual_dirs)
        self.assertEqual({(p.parent.parent.name, p.parent.name) for p in yearly}, expected_companies)

        sectors = {}
        for r in rows:
            sectors.setdefault(r['行业'], set()).add(r['证券代码'][:6] + r['公司'])
        peer_sectors = {name for name, members in sectors.items() if len(members) >= 2}
        self.assertEqual({p.parent.name for p in peers}, peer_sectors)
        covered = sum(len(members) for name, members in sectors.items() if name in peer_sectors)
        self.assertEqual(covered + len(set(sectors) - peer_sectors), len(expected_companies))
        self.assertEqual(len(list(archive.rglob('*.xlsx'))), len(yearly) + len(interim) + len(peers))
        # The per-company interim workbooks retain source field labels alongside the annual comparison sheets.
        for path in sorted(interim)[:3]:
            book = load_workbook(path, data_only=True, read_only=True)
            try:
                self.assertEqual(book.sheetnames, ['年内环比', '报告原值', '资产负债表', '利润表', '现金流量表', '数据核验'])
                for name in ('资产负债表', '利润表', '现金流量表'):
                    rows = [r for r in book[name].iter_rows(min_row=8, max_col=3, values_only=True) if any(v is not None for v in r)]
                    self.assertGreater(len(rows), 5)
                    self.assertTrue(all(r[1] and r[2] for r in rows), (path, name, rows[:2]))
            finally:
                book.close()

class ValuationGuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load()
        cls.bank = next(s for s in cls.data['stocks'] if s['code'] == '600036.SH')
        cls.bank_profile = cls.data['industry_valuation']['银行']
        cls.bank_parameters = list(cls.data['sectors']['银行'])

    def test_ri_fade_ignores_terminal_growth_and_keeps_old_branch_available(self):
        # 剩余收益在前五年显式后十年线性衰减至股权成本，因此 RI 数值不依赖终值增长带；
        # g 带仍保留给非 RI 模型，并保留 RI_FADE_YEARS=0 的旧终值分支作审计对照。
        from financials import Banks
        original=copy.deepcopy(self.bank)
        renamed=dict(original,code='TEST.SH')
        self.assertEqual(Banks().inputs(original,self.bank_profile,self.data['asof']),
                         Banks().inputs(renamed,self.bank_profile,self.data['asof']))
        results = []
        for g in (.045, .04, .03, 0.0):
            parameters = list(self.bank_parameters)
            parameters[1] = parameters[2] = .05
            parameters[3] = parameters[4] = g
            stock = copy.deepcopy(self.bank)
            cases = industry_valuation.run_cases(stock, self.bank_profile, parameters, self.data['asof'],
                                                 conflict_review=False, market_rates=False)
            self.assertTrue(all(v is not None and v > 0 for v in cases), g)
            results.append(cases)
        self.assertTrue(all(cases == results[0] for cases in results[1:]))
        bad = list(self.bank_parameters)
        bad[3] = bad[4] = -.01
        self.assertEqual(industry_valuation.run_cases(copy.deepcopy(self.bank), self.bank_profile, bad,
                                                      self.data['asof'], conflict_review=False, market_rates=False),
                         [None, None, None])
        with patch.object(industry_valuation, 'RI_FADE_YEARS', 0):
            for g in (.045, .04):
                parameters = list(self.bank_parameters)
                parameters[1] = parameters[2] = .05
                parameters[3] = parameters[4] = g
                cases = industry_valuation.run_cases(copy.deepcopy(self.bank), self.bank_profile, parameters,
                                                     self.data['asof'], conflict_review=False, market_rates=False)
                capped = list(parameters)
                capped[3] = capped[4] = .05 - .02
                other = industry_valuation.run_cases(copy.deepcopy(self.bank), self.bank_profile, capped,
                                                     self.data['asof'], conflict_review=False, market_rates=False)
                self.assertTrue(all(v is not None and v > 0 for v in cases), g)
                self.assertEqual(cases, other)
        stock = copy.deepcopy(self.bank)
        normal = .85 * stock['roe'] + .15 * stock['annual_finance'][0]['roe']
        cases = industry_valuation.run_cases(stock, self.bank_profile, self.bank_parameters, self.data['asof'],
                                             conflict_review=False, market_rates=False)
        self.assertTrue(all(v is not None and v > 0 for v in cases))
        self.assertAlmostEqual(stock['val_normal'], normal, places=12)
        # market_rates=True 等价于显式传入同一 CAPM 情景参数。
        stock = copy.deepcopy(self.bank)
        effective = cost_of_capital.scenario_parameters(stock, self.bank_parameters)
        explicit = industry_valuation.run_cases(stock, self.bank_profile, effective, self.data['asof'],
                                                conflict_review=False, market_rates=False)
        automatic = industry_valuation.run_cases(copy.deepcopy(self.bank), self.bank_profile, self.bank_parameters,
                                                 self.data['asof'], conflict_review=False, market_rates=True)
        self.assertEqual(explicit, automatic)

    def test_explicit_growth_h_and_terminal_growth_g_are_independent_controls(self):
        # 行业估值方法.json 的 growth 是显式期增长 h；sectors 的 g 带是永续增长 g。
        # 两者分别控制不同阶段，不要求数值相等（B11 的反例是语义设计而非缺陷）。
        rate, terminal_growth = 0.08, 0.03
        candidates = [
            s for s in self.data['stocks']
            if not s.get('forecast_inputs')
            and s['sector'] not in ('银行', '证券', '保险', '高速公路')
            and not s.get('growth_guard')
            and s.get('val_start') == s.get('val_normal')
            and common.positive(s.get('val_normal')) and common.positive(s.get('shares'))
        ]
        self.assertTrue(candidates)
        for stock in candidates:
            profile = copy.deepcopy(self.data['industry_valuation'][stock['sector']])
            self.assertFalse(profile.get('zero_growth', False), stock['code'])
            parameters = list(self.data['sectors'][stock['sector']])
            parameters[1] = parameters[2] = rate
            parameters[3] = parameters[4] = terminal_growth
            values = []
            for explicit_growth in (0.0, 0.05):
                trial = copy.deepcopy(stock)
                cases = industry_valuation.run_cases(
                    trial, dict(profile, growth=explicit_growth), parameters,
                    self.data['asof'], conflict_review=False, market_rates=False)
                normal = trial['val_normal']
                target = normal * (1 + explicit_growth) ** 5
                explicit = sum(
                    (normal + (target - normal) * year / 5) / (1 + rate) ** year
                    for year in range(1, 6))
                terminal = target * (1 + terminal_growth) / (rate - terminal_growth) / (1 + rate) ** 5
                expected = ((explicit + terminal) / trial['shares'] + (trial.get('excess_cash_ps') or 0.0)
                            + (trial.get('post_period_capital_ps') or 0.0))
                self.assertAlmostEqual(cases[1], expected, places=8, msg=stock['code'])
                values.append(cases[1])
            # 固定终值 g 时改变显式 h：结果按显式期路径变化，终值 g 未被替换。
            self.assertNotAlmostEqual(values[0], values[1], places=6, msg=stock['code'])
            center = (parameters[3] + parameters[4]) / 2
            effective = cost_of_capital.scenario_parameters(copy.deepcopy(stock), parameters)
            self.assertAlmostEqual((effective[3] + effective[4]) / 2, center, places=12)
        # 至少一个行业的显式 h 与终值 g 中心不同，证明两者不能合并成一个参数。
        self.assertTrue(any(
            profile['growth'] != (self.data['sectors'][sector][3] + self.data['sectors'][sector][4]) / 2
            for sector, profile in self.data['industry_valuation'].items()
            if sector != '高速公路'))

    def test_structural_decline_guard_zeroes_both_growth_controls(self):
        # 近五年收入复合增速与滚动扣非利润同比同时为负时，显式期增长 h 与永续增长 g
        # 同时按 0 处理，且不受行业增长参数影响；结构化负增长只由这两项财务条件触发。
        candidates = [
            s for s in self.data['stocks']
            if not s.get('forecast_inputs')
            and s['sector'] not in ('银行', '证券', '保险', '高速公路')
            and s.get('val_start') == s.get('val_normal')
            and common.positive(s.get('val_normal')) and common.positive(s.get('shares'))
        ]
        self.assertTrue(candidates)
        self.assertTrue(any(s.get('growth_guard') for s in candidates))
        for stock in candidates:
            expected_guard = bool(stock.get('rev5_cagr') is not None and stock['rev5_cagr'] < 0
                                  and stock.get('adj_yoy') is not None and stock['adj_yoy'] < 0)
            self.assertEqual(bool(stock.get('growth_guard')), expected_guard, stock['code'])
        for stock in candidates:
            if not stock.get('growth_guard'):
                continue
            flows = stock.get('equity_cash') or {}
            ttm_cash = flows.get('deposit_neutral', flows).get('ttm')
            share = stock.get('cash_parent_share')
            share = 1.0 if share is None else share
            credit = stock.get('interest_cash_credit') or {}
            earnings = stock['adj'] - credit.get('earnings_deduction_yi', 0.0)
            cash = ttm_cash * share - credit.get('cash_deduction_yi', 0.0)
            ttm_owner = 0.60 * earnings + 0.40 * cash
            self.assertAlmostEqual(stock['val_normal'], ttm_owner, places=8, msg=stock['code'])
            self.assertIn('TTM口径', stock.get('val_note', ''))
            detail = common.owner_earnings_detail(stock, current_only=True)
            self.assertEqual(detail['basis'], 'ttm')
            self.assertAlmostEqual(detail['owner'], ttm_owner, places=8)
            self.assertAlmostEqual(detail['earnings'], earnings, places=8)
            self.assertAlmostEqual(detail['cash'], cash, places=8)
            profile = copy.deepcopy(self.data['industry_valuation'][stock['sector']])
            parameters = list(self.data['sectors'][stock['sector']])
            base = industry_valuation.run_cases(copy.deepcopy(stock), profile, parameters,
                                                self.data['asof'], conflict_review=False, market_rates=False)
            altered_profile = dict(profile, growth=0.12)
            altered_parameters = list(parameters)
            altered_parameters[3] = altered_parameters[4] = 0.04
            altered = industry_valuation.run_cases(copy.deepcopy(stock), altered_profile, altered_parameters,
                                                   self.data['asof'], conflict_review=False, market_rates=False)
            self.assertEqual(base, altered, stock['code'])
            rate = sum(parameters[1:3]) / 2
            normal = stock['val_normal']
            explicit = sum(normal / (1 + rate) ** year for year in range(1, 6))
            terminal = normal / rate / (1 + rate) ** 5
            expected = ((explicit + terminal) / stock['shares'] + (stock.get('excess_cash_ps') or 0.0)
                        + (stock.get('post_period_capital_ps') or 0.0))
            self.assertAlmostEqual(base[1], expected, places=8, msg=stock['code'])
            self.assertEqual(stock['central_dcf']['growth'], 0.0)

    def test_valuation_disagreement_flag_is_symmetric_around_price(self):
        # 现价与原始中性价任一方向偏离 1.5 倍都提示分歧；中性价不视为目标价。
        for price, central, expected in (
                (100.0, 100.0, False),
                (100.0, 67.0, False),
                (100.0, 66.0, True),
                (100.0, 139.0, False),
                (100.0, 150.0, True),
                (100.0, 149.0, False),
                (0.0, 10.0, False),
        ):
            stock = {'price': price, 'val_note': '基础说明'}
            cases = [central * 0.8, central, central * 1.2] if central > 0 else [0.0, 0.0, 0.0]
            self.assertEqual(industry_valuation.review_flags(stock, cases), cases)
            self.assertEqual(bool(stock['valuation_disagreement']), expected, (price, central))
            if expected:
                self.assertIn('目标价', stock['val_note'])
            else:
                self.assertEqual(stock['val_note'], '基础说明')
        # 零/负中性价仍按最低情景 0 保留并提示风险。
        zero = {'price': 10.0, 'val_note': ''}
        self.assertEqual(industry_valuation.review_flags(zero, [0.0, 0.0, 0.0]), [0.0, 0.0, 0.0])
        self.assertTrue(zero['valuation_disagreement'])
        self.assertIn('0元', zero['val_note'])

    def test_terminal_share_fields_use_equity_numerator(self):
        rows = [s for s in self.data['stocks'] if s.get('terminal_share_equity_lo') is not None]
        self.assertTrue(rows)
        self.assertEqual({s['code'] for s in rows}, {s['code'] for s in self.data['stocks'] if s.get('terminal_share_lo') is not None})
        for s in rows:
            for key in ('terminal_share_equity_lo', 'terminal_share_equity_hi'):
                self.assertGreater(s[key], 0, s['name'])
                self.assertLessEqual(s[key], 1, s['name'])
            if s.get('central_dcf') and s.get('val_central', 0) > 0:
                parent = 1.0
                minority = (s.get('forecast_inputs') or {}).get('economic_minority')
                if minority:
                    parent = 1 - minority['share']
                expected = s['central_dcf']['terminal'] * parent / s['val_central']
                self.assertAlmostEqual(s['terminal_share_equity_lo'], expected, places=8, msg=s['code'])
        shenhua = next(s for s in rows if s['code'] == '601088.SH')
        self.assertTrue(0 < shenhua['terminal_share_equity_lo'] <= 1)
        self.assertLess(shenhua['forecast_inputs']['economic_minority']['share'], 1)
        self.assertLess(shenhua['terminal_share_lo'], shenhua['terminal_share_equity_lo'])
        self.assertTrue(all(s['eligible'] for s in self.data['stocks'] if s['selected']))

    def test_equity_actions_dedup_lots_and_pending_dilution_is_watch_only(self):
        gov = json.loads((PACKAGE / '数据/公司治理风险核查.json').read_text(encoding='utf8'))
        self.assertIn('不计入已实现扣分', gov['rules']['pending_dilution'])
        self.assertIn('同一 lot_id 只扣一次', gov['rules']['equity'])
        self.assertIn('银行、保险、证券', gov['rules']['bond'])
        shenhua = gov['companies']['601088.SH']
        events = shenhua['capital_events']
        self.assertEqual(len(events), 3)
        paired = [e for e in events if e.get('lot_id')]
        self.assertEqual(len(paired), 2)
        self.assertEqual(paired[1]['lot_id'], paired[0]['lot_id'])
        self.assertEqual(paired[0]['shares_affected'], 457665903)
        shenhua_stock = next(s for s in self.data['stocks'] if s['code'] == '601088.SH')
        self.assertEqual(shenhua_stock['risk_note'].count('发行或转股'), 1)
        for code in ('600036.SH', '601166.SH'):
            s = next(s for s in self.data['stocks'] if s['code'] == code)
            self.assertEqual(s['bond_penalty'], 0)
            self.assertEqual(s['bond_factor'], 0)
            self.assertIn('发债豁免', s['risk_note'])
        pending_codes = {k for k, v in gov['companies'].items() if v.get('pending_dilution')}
        self.assertTrue(pending_codes)
        meidi = next(s for s in self.data['stocks'] if s['code'] == '000333.SZ')
        # 2026-12-10 注销 1.49 亿股（占注销前总股本 1.9461%），按规模档位计 +2。
        self.assertAlmostEqual(meidi['buyback_bonus'], 2.0, places=10)
        self.assertIn('大规模回购注销 +2', meidi['risk_note'])
        for code in pending_codes:
            self.assertTrue(any('仅观察' in str(p.get('note', '')) for p in gov['companies'][code]['pending_dilution']), code)

    def test_ineligible_issuance_does_not_suppress_later_unlock(self):
        def event(kind, when, **extra):
            return {'kind': kind, 'date': when, 'published': when,
                    'url': 'https://example.test/announcement', 'confirmed': True, **extra}

        paired = [event('发行或转股', '2026-03-01', lot_id='L1', ratio_pct=1.0),
                  event('流通增加', '2026-09-01', lot_id='L1', ratio_pct=1.0)]
        self.assertEqual(capital_adjustments(paired, '2026-12-24')[0], {'发行或转股': 1})

        expired = [event('发行或转股', '2025-06-01', lot_id='L2', ratio_pct=1.0),
                   event('流通增加', '2026-09-01', lot_id='L2', ratio_pct=1.0)]
        self.assertEqual(capital_adjustments(expired, '2026-12-24')[0], {'流通增加': .5})

        unconfirmed = [event('发行或转股', '2026-03-01', lot_id='L3', ratio_pct=1.0, confirmed=False),
                       event('流通增加', '2026-09-01', lot_id='L3', ratio_pct=1.0)]
        self.assertEqual(capital_adjustments(unconfirmed, '2026-12-24')[0], {'流通增加': .5})

class DiagnosticModelsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load()
        cls.diag = cls.data['diagnostics']
        cls.stocks = {s['code']: s for s in cls.data['stocks']}

    def test_diagnostic_scope_and_policy(self):
        self.assertEqual(set(self.diag), {'policy', 'issues', 'reverse_dcf', 'bank_ddm', 'insurance_nbv', 'dividend_anchor'})
        self.assertEqual(self.diag['dividend_anchor'],
                         diagnostics.dividend_anchors(self.data, self.diag['bank_ddm'], self.diag['reverse_dcf']))
        expected={s['code'] for s in self.stocks.values() if s.get('forecast_inputs',{}).get('method')=='revenue' and not s.get('publication_hold')}
        actual={x['code'] for x in self.diag['reverse_dcf']}
        issues={x['code'] for x in self.diag['issues'] if '反向DCF' in x['reason']}
        self.assertFalse(actual & issues)
        self.assertEqual(actual | issues,expected)
        for sector, key in [('银行','bank_ddm'),('保险','insurance_nbv')]:
            expected = {code for code,s in self.stocks.items() if s['sector']==sector and not s['publication_hold']}
            self.assertCountEqual([x['code'] for x in self.diag[key]],expected)
        eligible = {x['code'] for x in self.diag['insurance_nbv'] if x['eligible_for_group_target']}
        self.assertEqual(eligible, {c for c,s in self.stocks.items() if s.get('ev_per_share') and not s.get('publication_hold')})
        self.assertIn('主排名保持各行业主法', self.diag['policy'])
        self.assertTrue(all(s['eligible'] for s in self.stocks.values() if s['selected']))
        self.assertIn('P/EV', self.stocks['601318.SH']['val_note'])

    def test_reverse_dcf_single_levers_and_joint_boundary(self):
        for x in self.diag['reverse_dcf']:
            s = self.stocks[x['code']]
            p = x['inputs']
            def value(**kwargs):
                fields = {k:p[k] for k in ('revenue','start','h','r','g')}
                fields.update(shares=s['shares'],end=p['anchor'])
                fields.update(kwargs)
                return diagnostics.dcf_detail(**fields)['value'] + (s.get('excess_cash_ps') or 0)
            for key, variable in [('r_only','r'),('g_only','g'),('h_only','h'),('end_only','end'),('start_only','start')]:
                self.assertAlmostEqual(value(**{variable:x[key]['required']}),s['price'],places=6)
            joint = value(r=p['rlo'],end=max(sample['margin'] for sample in x['history']))
            self.assertAlmostEqual(joint,x['value_rlo_with_history_max_margin'],places=7)
            self.assertEqual(joint>=s['price'],x['history_margin_reaches_price_at_rlo'])
            self.assertAlmostEqual(value(),s['val_central_final'],places=7)

    def test_associate_sensitivity_label_comes_from_asset_name(self):
        """联营敏感性诊断的标签必须取自资产数据，不绑定具体联营项目。"""
        stock = copy.deepcopy(self.stocks['000408.SZ'])
        associate = stock['forecast_inputs']['associate']
        profile = self.data['industry_valuation']['化工']
        parameters = self.data['sectors']['化工']
        label, unit, current, target = diagnostics.implied_driver(stock, profile, parameters)
        self.assertEqual(label, f"{associate['asset_name']}吨铜净利")
        self.assertEqual(unit, '万元/吨')
        self.assertAlmostEqual(current, associate['net_profit_per_ton'][1], places=12)
        self.assertGreater(target, current)
        renamed = copy.deepcopy(stock)
        renamed['forecast_inputs']['associate']['asset_name'] = '示例铜矿'
        self.assertEqual(diagnostics.implied_driver(renamed, profile, parameters)[0], '示例铜矿吨铜净利')

    def test_layered_insurance_targets_enter_main_value_for_consolidated_ev(self):
        rows = {x['code']: x for x in self.diag['insurance_nbv']}
        self.assertEqual(rows['601318.SH']['target_pev_mid'], .85)
        self.assertEqual(rows['601336.SH']['target_pev_mid'], .65)
        self.assertEqual(rows['601601.SH']['target_pev_mid'], .65)
        for code in rows:
            row, stock = rows[code], self.stocks[code]
            self.assertEqual(stock['nbv_layer']['target_pev_mid'], row['target_pev_mid'])
            self.assertAlmostEqual(stock['val_stress'], stock['ev_per_share'] * row['target_pev_low'], places=8)
            self.assertAlmostEqual(stock['val_central_final'], stock['ev_per_share'] * row['target_pev_mid'], places=8)
            self.assertAlmostEqual(stock['val_recovery'], stock['ev_per_share'] * row['target_pev_high'], places=8)
    def test_bank_ddm_uses_annual_payout_and_agrees_with_published_values(self):
        rows = {x['code']: x for x in self.diag['bank_ddm']}
        self.assertEqual(set(rows),{code for code,s in self.stocks.items() if s['sector']=='银行' and not s['publication_hold']})
        self.assertEqual(
            {x['name'] for x in rows.values() if x['price_zone'] == '低于压力值'},
            {x['name'] for x in rows.values() if x['price'] < x['ddm_low']},
        )
        self.assertTrue(all(x['price_zone'] == '低于压力值' for x in rows.values() if x['price'] < x['ddm_low']))
        self.assertTrue(all(x['price_zone'] != '低于压力值' for x in rows.values() if x['price'] >= x['ddm_low']))
        for code, row in rows.items():
            self.assertTrue(row['consistent_with_ri'], code)
            self.assertLessEqual(abs(row['ddm_vs_ri_pct']), 10, code)
            self.assertGreater(row['ddm_high'], row['ddm_central'], code)
            self.assertGreater(row['ddm_central'], row['ddm_low'], code)
            self.assertAlmostEqual(row['payout_fy'], self.stocks[code]['payout_fy'], places=10)
            self.assertAlmostEqual(row['ri_primary'], self.stocks[code]['val_central_final'], places=8)
            stock = self.stocks[code]
            self.assertAlmostEqual(row['payout_fy'], stock['div_cash'] / stock['div_profit'], places=8)
            self.assertAlmostEqual(row['dps_fy'], stock['dps'], places=7)

    def test_every_published_sector_has_members(self):
        self.assertEqual({row['sector'] for row in self.stocks.values()},set(json.loads((PACKAGE/'数据/model.json').read_bytes())['sectors']))

    def test_diagnostic_sheets_removed_and_notes_published(self):
        book = load_workbook(WORKBOOK, data_only=True, read_only=True)
        try:
            self.assertEqual(book.sheetnames, [
                '投资优先级', '行业估值', '企业估值', '红利质量', '两地定价', '权重', '说明',
            ])
            for name in ('反向DCF', '银行DDM', '保险NBV'):
                self.assertNotIn(name, book.sheetnames)
            sheet = book['企业估值']
            headers = [cell.value for cell in sheet[5]]
            notes_col = headers.index('估值方法与说明') + 1
            notes = {sheet.cell(row, 2).value: sheet.cell(row, notes_col).value or '' for row in range(6, sheet.max_row + 1)}
            self.assertEqual({k for k,v in notes.items() if '银行DDM交叉' in v}, {x['code'] for x in self.diag['bank_ddm']})
            self.assertEqual(sum('反向DCF复核' in note for note in notes.values()), len(self.diag['reverse_dcf']))
            self.assertIn('P/EV 法', notes['601318.SH'])
            self.assertIn('银行DDM交叉（仅诊断，不计分）', notes['600036.SH'])
            for code in (r['code'] for r in self.diag['reverse_dcf']):
                self.assertIn('反向DCF复核（仅诊断，不计分）', notes[code])
        finally:
            book.close()
        summary = (REPO / '投资优先级汇总.md').read_text(encoding='utf8')
        for text in ('交叉诊断的量化结果', '海康威视反向DCF', '银行DDM交叉', '保险NBV分层'):
            self.assertIn(text, summary)
        self.assertNotIn('1.5倍以上仅提示', summary)
        for name in ('反向DCF量化复核.md', '保险NBV分层与估值复核.md', '银行DDM交叉估值.md'):
            self.assertTrue((PACKAGE / '研究' / name).is_file(), name)

    def test_historical_dcf_helpers_remain_equivalent_to_primary_checks(self):
        # 反向与DDM为独立同口径实现：估值值和反向解必须有限；不靠硬编码报告值通过。
        for x in self.diag['reverse_dcf']:
            self.assertTrue(math.isfinite(x['central']) and x['central'] > 0)
            self.assertAlmostEqual(x['gap_per_share'], x['price'] - x['central'], places=10)
            self.assertAlmostEqual(x['price_to_central'], x['price'] / x['central'], places=10)
        for x in self.diag['bank_ddm']:
            self.assertTrue(all(math.isfinite(x[k]) for k in ('ddm_low','ddm_central','ddm_high','ddm_implied_coe')))


class WorkbookHeaderTest(unittest.TestCase):
    def test_plain_workbook_has_key_headers_and_notes(self):
        book = load_workbook(WORKBOOK, data_only=True, read_only=True)
        try:
            self.assertIn('低于3%不入选', book['权重']['D10'].value)
            self.assertIn('红利质量', book['权重']['B19'].value)
            headers = [c.value for c in book['企业估值'][5]]
            self.assertEqual(headers[-1], '估值方法与说明')
            self.assertIn('PE TTM', headers)
            self.assertIn('PE TTM 十年分位', headers)
            self.assertIn('PB MRQ', headers)
            self.assertIn('PB MRQ 十年分位', headers)
            self.assertIn('中性价空间', headers)
            self.assertIn('销售毛利率 TTM', headers)
            text = '\n'.join(str(c.value) for ws in book.worksheets for row in ws.iter_rows()
                             for c in row if c.value)
            for bad in ('旧方法 TTM', '旧版', '版本'):
                self.assertNotIn(bad, text)
            for good in ('同花顺', '只列核心结果', '不另设工作表', '数据日期'):
                self.assertIn(good, text)
            self.assertIn(load()['asof'], book['说明']['A2'].value)
            self.assertIn(load()['periods']['ttm'], book['说明']['A2'].value)
        finally:
            book.close()



class OfficialValuationPercentileTest(unittest.TestCase):
    """PE/PB主分位必须来自同花顺官方快照，东财与本地回算只承担辅助角色。"""

    @classmethod
    def setUpClass(cls):
        cls.model = json.loads(MODEL.read_text(encoding='utf-8'))
        cls.official = json.loads((PACKAGE / '数据/同花顺估值分位.json').read_text(encoding='utf-8'))
        cls.auxiliary = json.loads((PACKAGE / '数据/东方财富辅助估值分位.json').read_text(encoding='utf-8'))

    def test_all_main_percentiles_equal_official_quantiles(self):
        model, official, auxiliary = self.model, self.official, self.auxiliary
        self.assertEqual(official['schema'], 'ths-official-valuation-percentile/1')
        self.assertEqual(auxiliary['schema'], 'eastmoney-auxiliary-valuation-percentile/1')
        self.assertEqual({s['code'] for s in model['stocks']}, set(official['stocks']))
        self.assertEqual(model['valuation_percentiles']['primary_fields'], ['pe_pos', 'pb_pos'])
        self.assertEqual(model['valuation_percentiles']['auxiliary_fields'], ['pe_em_pct', 'pb_em_pct'])
        self.assertIn('同花顺', model['valuation_percentiles']['official']['source']['publisher'])
        coverage=official['coverage']
        self.assertEqual(coverage['instrument_count'],len(model['stocks']))
        self.assertEqual(coverage['metric_count'],2*len(model['stocks']))
        self.assertEqual(coverage['missing_metric_count'],sum(bool(row[k].get('missing'))
            for row in official['stocks'].values() for k in ('pe','pb')))
        self.assertEqual(coverage['full_window_count']+len(coverage['shorter_history']),len(model['stocks']))
        for stock in model['stocks']:
            code, asof = stock['code'], model['asof']
            for metric in ('pe', 'pb'):
                raw = official['stocks'][code][metric]
                if metric == 'pe' and raw.get('missing'):
                    self.assertFalse(raw.get('error'),code)
                    self.assertTrue(stock['pe_fallback'], code)
                    self.assertEqual(stock['pe'], stock['em_pe'], code)
                    self.assertIsNone(stock['pe_pos'], code)
                    self.assertIsNone(stock['pe_points'], code)
                    self.assertEqual(stock['pe_n'], 0, code)
                    self.assertIsNone(stock['pe_start'], code)
                    self.assertIsNone(stock['pe_end'], code)
                    self.assertEqual(stock['pe_pos_source'], '无可用同花顺分位', code)
                    continue
                self.assertEqual(stock[metric + '_points'], raw['quantile_points'], (code, metric))
                self.assertEqual(stock[metric + '_pos'], raw['quantile_fraction'], (code, metric))
                self.assertAlmostEqual(stock[metric + '_pos'], stock[metric + '_points'] / 100, places=14)
                self.assertEqual(stock[metric + '_n'], raw['observations'])
                self.assertEqual(stock[metric + '_start'], raw['sample_start'])
                self.assertEqual(stock[metric + '_end'], asof)
                self.assertGreater(stock[metric + '_n'], 0)
                self.assertTrue(stock[metric + '_pos_source'].startswith('同花顺F10'))
                # 主字段取官方原值；东财分位只保存到独立的辅助字段。
                self.assertAlmostEqual(stock[metric + '_em_pct'], auxiliary['stocks'][code][metric]['percentile_fraction'], places=14)
        self.assertEqual(official['asof'], model['asof'])
        self.assertEqual(auxiliary['asof'], model['asof'])

    def test_each_comparison_names_both_peers_and_uses_their_actual_rank(self):
        for stock in self.model['stocks']:
            group=self.model['leaders'][stock['leader_group']]
            ranked=sorted(group['members'],key=lambda row:(-row['amount_yi'],row['code']))
            self.assertGreaterEqual(len(ranked),2)
            for index,key in enumerate(('first','second')):
                self.assertEqual(ranked[index]['name'],group[key+'_name'])
                self.assertIn(ranked[index]['name'],stock['leader_status'])
            self.assertEqual(stock['leader_rank'],next(i for i,r in enumerate(ranked,1) if r['security']==stock['code']))

    def test_loader_uses_official_as_primary_and_never_writes_auxiliary_into_it(self):
        code = '600999.SH'
        official = copy.deepcopy(self.official)
        auxiliary = copy.deepcopy(self.auxiliary)
        official['stocks'] = {code: official['stocks'][code]}
        auxiliary['stocks'] = {code: auxiliary['stocks'][code]}
        for metric in ('pe', 'pb'):
            official['stocks'][code][metric]['quantile_points'] = 77.7
            official['stocks'][code][metric]['quantile_fraction'] = 0.777
            auxiliary['stocks'][code][metric]['percentile_fraction'] = 0.111
            auxiliary['stocks'][code][metric]['percentile_points'] = 11.1
        official['stocks'][code]['pe'].update(value=1.0, sample_end=self.model['asof'],
            sample_start='2016-12-28', observations=100, missing=False)
        mini = {'asof': self.model['asof'], 'stocks': [{'code': code, 'name': '招商证券', 'parent': 100.0, 'pe': 1.0, 'pb': 1.0}]}
        with TemporaryDirectory() as folder:
            op, ap = Path(folder) / 'official.json', Path(folder) / 'aux.json'
            op.write_text(json.dumps(official, ensure_ascii=False), encoding='utf-8')
            ap.write_text(json.dumps(auxiliary, ensure_ascii=False), encoding='utf-8')
            valuation_percentiles.apply_percentiles(mini, op, ap)
            stock = mini['stocks'][0]
            for metric in ('pe', 'pb'):
                self.assertEqual(stock[metric + '_pos'], 0.777)
                self.assertEqual(stock[metric + '_points'], 77.7)
                self.assertEqual(stock[metric + '_em_pct'], 0.111)
            # 得分只读同花顺官方分位；东财辅助值即使更低，也不会替代主分位。
            self.assertAlmostEqual(stock['factor5'], 100 * (1 - .777))
            self.assertEqual(stock['factor5_basis'], 'PE+PB')
            # 本地 PE 空值不应覆盖已核对的有效同花顺倍数。
            mini['stocks'][0]['pe'] = 0.0
            valuation_percentiles.apply_percentiles(mini, op, ap)
            self.assertEqual(mini['stocks'][0]['pe'],official['stocks'][code]['pe']['value'])
            self.assertEqual(mini['stocks'][0]['factor5_basis'], 'PE+PB')
            official['asof'] = '2026-12-21'
            op.write_text(json.dumps(official, ensure_ascii=False), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, '交易日或公司范围'):
                valuation_percentiles.apply_percentiles({'asof': self.model['asof'], 'stocks': [{'code': code, 'name': '招商证券'}]}, op, ap)

    def test_raw_official_and_auxiliary_responses_are_retained(self):
        official_cache = REPO / '采集/数据/采集缓存/valuation'
        auxiliary_cache = REPO / '采集/数据/采集缓存/valuation_em'
        self.assertEqual({p.name for p in official_cache.glob('*.json.gz')}, {f'{c}-{m}.json.gz' for c in self.official['stocks'] for m in ('pe', 'pb')})
        self.assertEqual({p.name for p in auxiliary_cache.glob('*.json.gz')}, {c+'.json.gz' for c in self.official['stocks']})

    def test_published_workbook_shows_ttm_metrics_without_auxiliary_columns(self):
        book = load_workbook(WORKBOOK, data_only=True)
        try:
            ws = book['企业估值']
            headers = {c.value: c.column for c in ws[5] if isinstance(c.value, str)}
            for name in ('PE TTM', 'PE TTM 十年分位', 'PB MRQ', 'PB MRQ 十年分位',
                         'ROE TTM', '销售毛利率 TTM', '年度股息率'):
                self.assertIn(name, headers)
            stock = next(s for s in self.model['stocks'] if s['code'] == '600999.SH')
            row = next(i for i in range(6, ws.max_row + 1) if ws.cell(i, 2).value == '600999.SH')
            for name, key in [('PE TTM', 'pe'), ('PB MRQ', 'pb'), ('ROE TTM', 'roe'), ('年度股息率', 'div_yield')]:
                self.assertAlmostEqual(ws.cell(row, headers[name]).value, stock[key], places=9)
            for name, key in [('PE TTM 十年分位', 'pe_pos'), ('PB MRQ 十年分位', 'pb_pos')]:
                cell = ws.cell(row, headers[name]).value
                if stock[key] is None:
                    self.assertEqual(cell, '—')
                else:
                    self.assertAlmostEqual(cell, stock[key], places=9)
            # 证券、银行、保险没有可比销售毛利率，不能留空或填 0。
            self.assertEqual(ws.cell(row, headers['销售毛利率 TTM']).value, '—')
            gross_stock = next(s for s in self.model['stocks'] if s['code'] == '600690.SH')
            gross_row = next(i for i in range(6, ws.max_row + 1) if ws.cell(i, 2).value == '600690.SH')
            self.assertAlmostEqual(ws.cell(gross_row, headers['销售毛利率 TTM']).value,
                                   gross_stock['gross'], places=9)
            self.assertNotIn('东财PE分位 仅辅助', headers)
            self.assertNotIn('东财PB分位 仅辅助', headers)
            all_text = '\n'.join(str(c.value) for row_cells in ws.iter_rows() for c in row_cells if c.value)
            self.assertNotIn('东财PE分位', all_text)
            self.assertIn('同花顺', '\n'.join(str(c.value) for row_cells in book['说明'].iter_rows() for c in row_cells if c.value))
        finally:
            book.close()

class HistoricalValuationScoreTest(unittest.TestCase):
    """同花顺官方分位确实进入综合评分，而不是只展示在报告里。"""

    @classmethod
    def setUpClass(cls):
        cls.model = load()
        cls.workbook = load_workbook(WORKBOOK, data_only=True)
        cls.formulas = load_workbook(WORKBOOK, data_only=False)

    @classmethod
    def tearDownClass(cls):
        cls.workbook.close()
        cls.formulas.close()

    def test_weights_and_factor_order(self):
        data = self.model
        self.assertEqual(data['factor_ids'], list(range(14)))
        weights = {row[0]: row[1] for row in data['factors']}
        self.assertEqual(weights['历史估值位置'], 6)
        self.assertEqual(weights['模型估值余量'], 10)
        self.assertEqual(weights['分红收益'], 6)
        self.assertEqual(weights['红利质量'], 2)
        self.assertEqual(sum(weights.values()), 100)
        self.assertEqual(len(weights), 14)

    def test_position_score_pe_pb_equal_weight_and_pb_only_fallback(self):
        score = valuation_percentiles.valuation_position
        # PE、PB 各计 100×(1−分位)，再等权平均；辅助字段即使存在也不读取。
        both = {'parent': 100.0, 'pe': 10.0, 'pe_pos': .20, 'pb': 2.0, 'pb_pos': .80,
                'pe_em_pct': .99, 'pb_em_pct': .99}
        self.assertEqual(score(both), (50.0, 'PE+PB'))
        got, basis = score(both)
        self.assertAlmostEqual(got, 50.0)
        self.assertEqual(basis, 'PE+PB')
        for bad in ({'parent': -.1}, {'parent': 0.0}, {'pe': -.1}, {'pe': 0.0}, {'pe_pos': None}, {'pe_pos': 1.01}, {'pe_pos': float('nan')}):
            case = {'parent': 100.0, 'pe': 10.0, 'pe_pos': .20, 'pb': 2.0, 'pb_pos': .80, **bad}
            got, basis = score(case)
            self.assertAlmostEqual(got, 20.0, msg=bad)
            self.assertEqual(basis, 'PB', bad)
        # PB 不适用只回退到 PE；两项都不适用必须留空，不能按 0 分压低评分。
        for bad in ({'pb': 0.0}, {'pb': -.1}, {'pb_pos': None}, {'pb_pos': -.1}, {'pb_pos': float('nan')}):
            case = {'parent': 100.0, 'pe': 10.0, 'pe_pos': .20, 'pb': 2.0, 'pb_pos': .80, **bad}
            got, basis = score(case)
            self.assertAlmostEqual(got, 80.0, msg=bad)
            self.assertEqual(basis, 'PE', bad)
        self.assertEqual(score({'parent': -.1, 'pe': 10.0, 'pe_pos': .2, 'pb': -.1, 'pb_pos': .8}), (None, None))
        self.assertEqual(score({}), (None, None))

    def test_all_scores_use_weighted_official_position(self):
        data = self.model
        ids = data['factor_ids']
        weights = [f[1] for f in data['factors']]
        for stock in data['stocks']:
            expected_factor, basis = valuation_percentiles.valuation_position(stock)
            values=[stock[k+'_pos'] for k in ('pe','pb') if stock.get(k+'_pos') is not None]
            self.assertEqual(basis,'PE+PB' if len(values)==2 else 'PB')
            self.assertAlmostEqual(stock['factor5'],100*(1-sum(values)/len(values)),places=10)
            self.assertAlmostEqual(stock['factor5'], expected_factor, places=10)
            self.assertEqual(stock['factor5_basis'], basis)
            values = [stock['factor' + str(fid)] for fid in ids]
            self.assertTrue(all(v is not None for v in values))
            present = sum(weights)
            self.assertEqual(stock['weight_present'], present)
            self.assertEqual(present, 100)
            base = sum(v * w for v, w in zip(values, weights)) / present
            expected = min(100.0, max(0.0, base + stock.get('bonus', 0) + stock.get('ah_bonus', 0) + stock.get('leader_bonus', 0) + stock.get('buyback_bonus', 0) - stock.get('penalty', 0)))
            self.assertAlmostEqual(stock['score'], expected, places=9, msg=stock['name'])
        for s in data['stocks']:
            self.assertEqual(s['factor5'],valuation_percentiles.valuation_position(s)[0])

    def test_weights_sheet_matches_model(self):
        book = load_workbook(WORKBOOK, data_only=True)
        try:
            self.assertEqual(len(book.sheetnames), 7)
            rows = [(r[1], r[2]) for r in book['权重'].iter_rows(min_row=6, max_row=20, max_col=3, values_only=True) if r[1]]
            self.assertEqual(len(rows), 15)
            self.assertIn(('长期资本回报', 12), rows)
            self.assertIn(('历史估值位置', 6), rows)
            self.assertIn(('模型估值余量', 10), rows)
            self.assertEqual(sum(w for _, w in rows), 100)
            self.assertEqual(book['权重']['C21'].value, 100)
        finally:
            book.close()


class MoatFactorReproducibilityTest(unittest.TestCase):
    """护城河原始分、分项证据与通用收缩必须能由 Python 流水线重现。"""

    def test_generic_shrink_and_supported_dimension_rules(self):
        stock = {'code': 'TEST.SH', 'period':'2024-12-31', 'moat_scores': [90.0, 80.0, 70.0, 60.0]}
        # 没有年报证据的维度向 50 分收缩；有分项证据的维度保留原始分。
        industry_valuation.apply_moat_factors(stock, {'supported': True, 'dimension': 1, 'period':'2024-12-31', 'fact':'年报披露','url':'证据'}, {}, .5)
        self.assertEqual([stock[f'factor{i}'] for i in range(9, 13)], [50.0, 80.0, 50.0, 50.0])
        stock = {'code': 'TEST.SH', 'period':'2024-12-31', 'moat_scores': [90.0, 80.0, 70.0, 60.0]}
        industry_valuation.apply_moat_factors(stock, {'supported': False, 'dimension': 1, 'period':'2024-12-31', 'fact':'年报披露','url':'证据'}, {}, .5)
        self.assertEqual([stock[f'factor{i}'] for i in range(9, 13)], [50.0, 65.0, 50.0, 50.0])
        # 公司级标记不自动覆盖任何维度。
        stock = {'code': 'TEST.SH', 'period':'2024-12-31', 'moat_scores': [90.0, 80.0, 70.0, 60.0]}
        industry_valuation.apply_moat_factors(stock, None, {'TEST.SH'}, .5)
        self.assertEqual([stock[f'factor{i}'] for i in range(9, 13)], [50.0]*4)

    def test_all_stored_moat_scores_reproduce_from_raw_scores(self):
        data = load()
        evidence = json.loads((PACKAGE / '数据/公司护城河年报证据.json').read_text(encoding='utf-8'))
        multiplier = data['review_policy']['generic_moat_multiplier']
        shrunk = 0
        for stock in data['stocks']:
            expected = [stock[f'factor{i}'] for i in range(9, 13)]
            rebuilt = {k: copy.deepcopy(stock[k]) for k in ('code', 'period', 'moat_scores')}
            industry_valuation.apply_moat_factors(rebuilt, evidence.get(stock['code']), data['company_evidence'], multiplier)
            actual = [rebuilt[f'factor{i}'] for i in range(9, 13)]
            for old, new, raw in zip(expected, actual, stock['moat_scores']):
                self.assertAlmostEqual(old, new, places=10, msg=stock['name'])
                if not math.isclose(new, raw): shrunk += 1
        self.assertGreater(shrunk, 0, '通用向50收缩应实际参与评分')


class PipelineContinuityTest(unittest.TestCase):
    """基础财务重建保留辅助字段、金融现金流口径与当前快照核心结果。"""

    @classmethod
    def setUpClass(cls):
        cls.stored = load()
        args = SimpleNamespace(
            snapshot=MODEL,
            profiles=PROFILES,
            governance=PACKAGE / '数据/公司治理风险核查.json',
            source=SOURCE,
            cache=CACHE,
            output=None,
        )
        cls.rebuilt, _ = assemble_model.build(args)

    def test_assembly_preserves_supporting_fields_and_financial_cash_flow(self):
        stored = {s['code']: s for s in self.stored['stocks']}
        for new in self.rebuilt['stocks']:
            old = stored[new['code']]
            for key in assemble_model.PRESERVE_FIELDS:
                self.assertEqual(new.get(key), old.get(key), (old['name'], key))
            for key in ('price', 'shares', 'market'):
                self.assertEqual(new[key], old[key], (old['name'], key))
            if old['sector'] in ('银行', '保险', '证券'):
                for key in assemble_model.FINANCIAL_FCF_FIELDS:
                    self.assertEqual(new.get(key), old.get(key), (old['name'], key))
                old_fcf = {row['year']: row.get('fcf') for row in old['annual_finance']}
                for row in new['annual_finance']:
                    self.assertEqual(row.get('fcf'), old_fcf[row['year']], (old['name'], row['year']))
            self.assertAlmostEqual(new['eps5'], new['adj5'] / new['shares'], places=12)

    def test_assembly_matches_published_core_and_diagnostics_stay_single(self):
        stored = {s['code']: s for s in self.stored['stocks']}
        for new in self.rebuilt['stocks']:
            old = stored[new['code']]
            self.assertAlmostEqual(new['eps5'], old['eps5'], places=10, msg=old['name'])
            self.assertAlmostEqual(new['annual_parent'], old['annual_parent'], places=9,
                                   msg=old['name'])
            text = old.get('val_note') or ''
            self.assertLessEqual(sum(text.count(prefix) for prefix in diagnostics.NOTE_PREFIXES), 1,
                                 old['name'])
        counts = {prefix: sum((s.get('val_note') or '').count(prefix) for s in self.stored['stocks'])
                  for prefix in diagnostics.NOTE_PREFIXES}
        self.assertEqual(counts, {
            '反向DCF复核（仅诊断，不计分）：': len(self.stored['diagnostics']['reverse_dcf']),
            '银行DDM交叉（仅诊断，不计分）：': len(self.stored['diagnostics']['bank_ddm']),
        })

    def test_replace_company_note_replaces_instead_of_stacking(self):
        base = 'P/EV 法：按每股内含价值乘目标倍数。'
        old = base + '反向DCF复核（仅诊断，不计分）：旧结果。'
        replaced = diagnostics.replace_company_note(old, '银行DDM交叉（仅诊断，不计分）：新结果。')
        self.assertEqual(replaced, base + '银行DDM交叉（仅诊断，不计分）：新结果。')
        self.assertEqual(diagnostics.replace_company_note(
            replaced, '银行DDM交叉（仅诊断，不计分）：新结果。'), replaced)
        self.assertEqual(diagnostics.replace_company_note('', '纯诊断。'), '纯诊断。')
        self.assertEqual(diagnostics.replace_company_note('没有句号', '新诊断。'), '没有句号。新诊断。')


class DividendQualityTest(unittest.TestCase):
    """红利质量：五年支付率、连续分红、累计现金回报、单年小幅超限容忍与最严档扣分。"""

    @classmethod
    def setUpClass(cls):
        cls.data = load()
        cls.source = json.loads(SOURCE.read_text(encoding='utf-8'))['dividend_history']
        cls.records = cls.source['companies']

    def test_source_invariants_and_five_year_metrics(self):
        self.assertEqual(self.source['asof'], self.data['asof'])
        self.assertEqual(len(self.source['window']), 5)
        self.assertEqual(self.source['schema'], 'dividend-quality-history/2')
        self.assertEqual(set(self.records), {s['code'] for s in self.data['stocks']})
        for code, record in self.records.items():
            annual = record['cash_dividend']
            self.assertEqual(sorted(annual), list(map(str, record['window'])), code)
            self.assertTrue(all(annual[year] >= 0 for year in annual), code)
            self.assertTrue(all(record['parent_profit'][year] is not None for year in annual), code)
            total_cash = sum(annual[year] for year in annual)
            total_profit = sum(record['parent_profit'][year] for year in annual)
            self.assertAlmostEqual(record['dividend_5y'], total_cash, places=6, msg=code)
            self.assertAlmostEqual(record['payout_cum'], total_cash / total_profit, places=9, msg=code)
            self.assertAlmostEqual(record['payout_avg'],
                                   sum(annual[year] / record['parent_profit'][year]
                                       for year in annual) / 5,
                                   places=9, msg=code)
            self.assertGreaterEqual(record['streak'], 3, code)
        # 全样本只有宇通客车五年平均支付率超过 1，且平均和累计两种口径同时触发。
        over = {code for code, record in self.records.items() if record['payout_avg'] > 1}
        self.assertEqual(over, {'600066.SH'})
        yutong = self.records['600066.SH']
        self.assertGreater(yutong['payout_avg'], 1)
        self.assertGreater(yutong['payout_cum'], 1)
        annual = self.records['603288.SH']
        self.assertAlmostEqual(annual['cash_dividend']['2025'],7949988216.08/1e8,places=6)
        self.assertGreater(annual['payout']['2025'],1.03)

    def test_all_stocks_reproduce_quality_score_and_penalty(self):
        risk = self.data['risk_settings']['dividend_penalty']
        self.assertEqual(risk, max(v for v in self.data['risk_settings'].values() if isinstance(v, (int, float))))
        for stock in self.data['stocks']:
            record = self.records[stock['code']]
            expected = dividend_quality.assess(record, stock['market'])
            for key in ('factor13', 'dividend_quality_ok', 'dividend_quality_label',
                        'payout_avg', 'payout_cum', 'dividend_5y', 'dividend_streak',
                        'dividend_cash_yield_5y'):
                self.assertEqual(stock.get(key), expected[key], (stock['name'], key))
            self.assertTrue(0 <= stock['factor13'] <= 100)
            if stock['selected']:
                self.assertIsNotNone(stock['factor13'])
                self.assertNotEqual(stock['dividend_quality_label'], '待核')
            if stock['dividend_quality_label'] == '未达标':
                self.assertFalse(stock['dividend_quality_ok'])
                self.assertEqual(stock['dividend_penalty'], risk, stock['name'])
                self.assertGreaterEqual(stock['penalty'], risk, stock['name'])
            else:
                self.assertEqual(stock['dividend_penalty'], 0, stock['name'])
        yutong = next(s for s in self.data['stocks'] if s['code'] == '600066.SH')
        self.assertEqual(yutong['dividend_quality_label'], '未达标')
        self.assertTrue(yutong['income_review'])
        self.assertFalse(yutong['selected'])
        self.assertFalse(yutong['dividend_quality_ok'])
        self.assertEqual(yutong['dividend_penalty'], 8.0)
        self.assertLess(yutong['score'], yutong['score_base'] + yutong['bonus'] + yutong['ah_bonus'] + yutong['buyback_bonus'] + yutong['leader_bonus'])
        self.assertGreaterEqual(yutong['score'], self.data['selection']['min_score'])
        self.assertIn('年度派现', ' '.join(yutong['eligibility_reasons']))
        for code in ('000408.SZ', '601088.SH', '605499.SH'):
            stock = next(s for s in self.data['stocks'] if s['code'] == code)
            self.assertEqual(stock['dividend_quality_label'], '达标', stock['name'])
            self.assertTrue(stock['dividend_quality_ok'], stock['name'])
            self.assertEqual(stock['dividend_penalty'], 0, stock['name'])
            self.assertIn('免于扣分', stock['dividend_quality_note'], stock['name'])
            self.assertLessEqual(stock['factor13'],100)
        selected = {s['code'] for s in self.data['stocks'] if s['selected']}
        for s in self.data['stocks']:
            self.assertEqual(s['code'] in selected, bool(s['eligible'] and s['rank'] <= __import__('refresh_prices').industry_quota(
                sum(r['eligible'] for r in self.data['stocks'] if r['sector']==s['sector']), self.data['selection'])))
        self.assertFalse(any(s['dividend_quality_label']=='待核' for s in self.data['stocks']))
        self.assertEqual(next(s for s in self.data['stocks'] if s['code']=='603288.SH')['dividend_penalty'],risk)

    def test_boundary_conditions_missing_and_annual_breach(self):
        good = {'payout_avg': .5, 'payout_cum': .5, 'streak': 10,
                'dividend_5y': 10.0, 'invalid_reasons': [],
                'payout': {str(year): .5 for year in range(2021, 2026)}}
        result = dividend_quality.assess(good, 100.0)
        self.assertTrue(result['dividend_quality_ok'])
        self.assertEqual(result['dividend_quality_label'], '达标')
        self.assertAlmostEqual(result['factor13'], 100.)
        # 五年内仅一年超过 100% 但低于 103%：容忍一次，保留提示。
        for year in range(2021, 2026):
            mild = {**good, 'payout': {**good['payout'], str(year): 1.02}}
            tolerated = dividend_quality.assess(mild, 100)
            self.assertEqual(tolerated['dividend_quality_label'], '达标', year)
            self.assertTrue(tolerated['dividend_quality_ok'], year)
            self.assertAlmostEqual(tolerated['factor13'], 100-13*(1 if year in (2021,2025) else 2))
            self.assertIn('免于扣分', tolerated['dividend_quality_note'], year)
            self.assertIn(f'{year}年 102.0%', tolerated['dividend_quality_note'], year)
        # 单年达到 103% 是硬上限；单年 120% 同样未达标，按变动幅度核算稳定性。
        at_limit = dividend_quality.assess(
            {**good, 'payout': {**good['payout'], '2021': 1.03}}, 100)
        self.assertEqual(at_limit['dividend_quality_label'], '未达标')
        self.assertAlmostEqual(at_limit['factor13'], 100-25*.53)
        self.assertIn('达到103%', at_limit['dividend_quality_note'])
        for year in range(2021, 2026):
            breach = {**good, 'payout': {**good['payout'], str(year): 1.2}}
            bad = dividend_quality.assess(breach, 100)
            self.assertEqual(bad['dividend_quality_label'], '未达标', year)
            self.assertFalse(bad['dividend_quality_ok'])
            self.assertIn('达到103%', bad['dividend_quality_note'])
            self.assertIsNotNone(bad['factor13'])
            self.assertAlmostEqual(bad['factor13'], 100-17.5*(1 if year in (2021,2025) else 2))
            negative = {**good, 'payout': {**good['payout'], str(year): -.1}}
            self.assertEqual(dividend_quality.assess(negative, 100)['dividend_quality_label'], '未达标')
        # 五年内两次超过 100%（即便都低于 103%）不达标；未达标仍保留连续性、累计现金回报得分，但 dividend_quality_ok 为 False。
        two_mild = dividend_quality.assess(
            {**good, 'payout': {**good['payout'], '2021': 1.01, '2024': 1.02}}, 100)
        self.assertEqual(two_mild['dividend_quality_label'], '未达标')
        self.assertFalse(two_mild['dividend_quality_ok'])
        self.assertIn('五年内2个年度支付率超过100%', two_mild['dividend_quality_note'])
        self.assertLess(two_mild['factor13'],100)
        # 单年小幅超限被容忍，但平均/累计仍越界或连续分红不足时同样未达标。
        mild = {**good, 'payout': {**good['payout'], '2021': 1.02}}
        self.assertEqual(dividend_quality.assess({**mild, 'payout_avg': 1.01}, 100)['dividend_quality_label'], '未达标')
        self.assertEqual(dividend_quality.assess({**mild, 'payout_cum': 1.01}, 100)['dividend_quality_label'], '未达标')
        self.assertEqual(dividend_quality.assess({**mild, 'streak': 2}, 100)['dividend_quality_label'], '未达标')
        self.assertEqual(dividend_quality.assess({**good, 'payout_avg': 1.01}, 100)['dividend_quality_label'], '未达标')
        self.assertEqual(dividend_quality.assess({**good, 'payout_cum': 1.01}, 100)['dividend_quality_label'], '未达标')
        self.assertEqual(dividend_quality.assess({**good, 'payout_avg': -.01}, 100)['dividend_quality_label'], '未达标')
        self.assertEqual(dividend_quality.assess({**good, 'streak': 2}, 100)['dividend_quality_label'], '未达标')
        self.assertEqual(dividend_quality.assess({**good, 'streak': 3}, 100)['dividend_quality_label'], '达标')
        # 亏损年不派现：支付率记 0，不因利润为负而在支付率检查中误判；连续性按实际派现判断。
        loss = dividend_quality.assess(
            {**good, 'streak': 4, 'payout': {**good['payout'], '2021': 0.0}}, 100)
        self.assertEqual(loss['dividend_quality_label'], '达标')
        for missing_key, patch in (
            ('payout_avg', {'payout_avg': None}),
            ('payout_cum', {'payout_cum': None}),
            ('annual', {'payout': {str(year): .5 for year in range(2021, 2025)}}),
            ('invalid', {'invalid_reasons': ['2022年归母净利润缺失']}),
        ):
            missing = dividend_quality.assess({**good, **patch}, 100)
            self.assertIsNone(missing['factor13'], missing_key)
            self.assertEqual(missing['dividend_quality_label'], '待核', missing_key)
            self.assertFalse(missing['dividend_quality_ok'])
            self.assertIn('待核', missing['dividend_quality_note'], missing_key)

    def test_selection_gate_blocks_pending_not_noncompliant(self):
        from refresh_prices import model_ranks
        probe = copy.deepcopy(self.data)
        target = next(s for s in probe['stocks'] if s['selected'])
        target['factor13'] = None
        target['dividend_quality_label'] = '待核'
        model_ranks(probe)
        self.assertFalse(target['selected'])
        self.assertTrue(all(s.get('factor13') is not None for s in probe['stocks'] if s['selected']))
        self.assertTrue(all(s['dividend_quality_label'] != '待核'
                            for s in probe['stocks'] if s['selected']))
        # 收入覆盖不足进入待核后直接阻断入选；待核标记本身同样不得入选。
        probe = copy.deepcopy(self.data)
        yutong = next(s for s in probe['stocks'] if s['code'] == '600066.SH')
        self.assertTrue(yutong['income_review'])
        self.assertFalse(yutong['selected'])
        yutong['factor13'] = None
        yutong['dividend_quality_label'] = '待核'
        model_ranks(probe)
        self.assertFalse(yutong['selected'])


if __name__ == '__main__':
    unittest.main()
