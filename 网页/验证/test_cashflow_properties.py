"""股权现金、利率及跨日行情的性质。样本与模型配置来自本地快照。"""
from copy import deepcopy
import gzip
import json
from statistics import median
from unittest import TestCase

from context import MODEL, STOCKS
from hypothesis import given, strategies as st
from common import equity_cash_flow, owner_earnings_detail
from cost_of_capital import _monthly, monthly_returns, scenario_parameters
from diagnostics import reverse_dcf
from generate_reports import scenarios
from industry_valuation import run_cases

amount = st.integers(0, 10**8)
day = '2025-01-31'


def cases(stock, **kwargs):
    key = stock['sector']
    return run_cases(stock, MODEL['industry_valuation'][key], MODEL['sectors'][key],
                     MODEL['asof'], **kwargs)


class CashFlowProperties(TestCase):
    @given(st.integers(-10**8, 10**8), amount, amount, st.integers(1, 100))
    def test_interest_only_and_signed_parent_cash(self, raw, expense, dividends, pct):
        net = equity_cash_flow(raw, expense, dividends + expense)
        self.assertEqual(net, raw - expense)
        self.assertEqual(net, equity_cash_flow(raw, expense, 0))
        row = dict(adj=100., equity_cash=dict(ttm=net, median3=net, median5=net))
        self.assertAlmostEqual(owner_earnings_detail(row, pct/100)['cash'], net*pct/100, places=5)

    def test_invalid_amount_never_becomes_zero(self):
        for invalid in (None, float('nan'), float('inf'), True, '0'):
            for i in range(3):
                args = [10, 2, 4]
                args[i] = invalid
                self.assertIsNone(equity_cash_flow(*args))
        self.assertIsNone(equity_cash_flow(25, -1, 20))
        self.assertIsNone(equity_cash_flow(25, 1, -20))

    def test_nonpositive_owner_cash_does_not_resurrect_a_profit_forecast(self):
        from forecast import owner_cycle
        from types import SimpleNamespace
        flow = dict(ttm=-100, median3=-100, median5=-100)
        env = SimpleNamespace(stock=dict(adj=10), revenue=100,
                              equity_cash=lambda: flow, cash_share=lambda: 1)
        self.assertEqual(owner_cycle(env)['method'], 'unavailable')

    def test_medians_include_losses_and_respect_coverage(self):
        for row in STOCKS.values():
            if not (cash := row.get('equity_cash')):
                continue
            for n, threshold in ((3, 2), (5, 3)):
                values = [v for v in cash['annual'][:n] if v is not None]
                self.assertEqual(cash[f'median{n}'], median(values) if len(values)>=threshold else None)

    @given(st.integers(0, 1000))
    def test_zero_boundary_preserves_center(self, bp):
        center = bp/10000
        row = {'cost_of_capital': {'cost_of_equity': .09}}
        a, b = scenario_parameters(row, [None, .1, .2, center, center])[3:]
        self.assertGreaterEqual(a, 0)
        self.assertAlmostEqual((a+b)/2, center)
        if not bp:
            self.assertEqual((a, b), (0, 0))

    @given(st.integers(0, 10000))
    def test_cash_bridge_is_not_scaled_in_reverse(self, cents):
        stock = deepcopy(next(s for s in STOCKS.values()
                              if (s.get('forecast_inputs') or {}).get('method') == 'revenue'))
        key = stock['sector']
        def solve():
            return reverse_dcf(stock, MODEL['industry_valuation'][key], MODEL['sectors'][key], .22)
        base = solve()
        stock['excess_cash_ps'] += cents/100
        stock['price'] += cents/100
        revised = solve()
        self.assertAlmostEqual(base['margin_scale_both']['required_k'],
                               revised['margin_scale_both']['required_k'])
        self.assertAlmostEqual(cases(stock)[1], base['central'] + cents/100)
        self.assertAlmostEqual(revised['central'], cases(stock)[1])

    def test_identity_and_bridge_reconciliation(self):
        for original in STOCKS.values():
            with self.subTest(sector=original['sector'], code=original['code']):
                row = deepcopy(original)
                baseline = cases(row)
                # 证券代码同时是经营权底稿外键。迁移身份时须同步迁移权属证据。
                key = row['sector']
                profile = deepcopy(MODEL['industry_valuation'][key])
                if 'concessions' in profile:
                    rights = profile['concessions']
                    rights['999999.SH'] = rights.pop(row['code'])
                row.update(code='999999.SH', name='匿名')
                self.assertEqual(baseline, run_cases(row, profile, MODEL['sectors'][key], MODEL['asof']))
                if parts := row.get('central_dcf'):
                    self.assertAlmostEqual(baseline[1], sum(parts[k] for k in ('explicit','terminal','bridge')))
                    parent = 1.0
                    minority = (row.get('forecast_inputs') or {}).get('economic_minority')
                    if minority:
                        parent = 1 - minority['share']
                    self.assertAlmostEqual(row['terminal_share_equity_lo'],
                                           parts['terminal'] * parent / baseline[1])
                    self.assertGreaterEqual(parts['rate']-parts['growth'], .02-1e-12)

    def test_bank_diagnostics_follow_annual_evidence_without_membership_list(self):
        import diagnostics
        inputs = diagnostics.load_inputs()
        inputs['banks'] = {}
        sample = deepcopy(MODEL)
        diagnostics.attach_inputs(sample, inputs)
        result = diagnostics.build(sample, sample['industry_valuation'], inputs)
        self.assertEqual(result['bank_ddm'], MODEL['diagnostics']['bank_ddm'])
        self.assertEqual({r['code'] for r in result['bank_ddm']},
                         {s['code'] for s in sample['stocks'] if s['sector'] == '银行'
                          and not s.get('publication_hold') and s.get('val_central_final') is not None})

    def test_scenario_isolation_and_real_rate_shift(self):
        sample = deepcopy(MODEL)
        runs = dict(scenarios(sample))
        self.assertEqual(sample, MODEL)
        hits = 0
        for row in runs['行业要求回报 +1 个百分点']:
            source = STOCKS[row['code']]
            if source.get('central_dcf'):
                self.assertAlmostEqual(row['val_central_final'], cases(deepcopy(source), rate_shift=.01)[1])
                self.assertLess(row['val_central_final'], source['val_central_final'])
                hits += 1
        self.assertGreater(hits, 0)

    @given(st.integers(1, 99999))
    def test_quote_date_and_content_guard(self, price):
        def raw(bars):
            return gzip.compress(json.dumps(dict(code='A', bars=bars)).encode(), mtime=0)
        bar = [day, 0, 0, 0, price]
        future = ['2025-02-03', 0, 0, 0, price+2]
        self.assertEqual(_monthly(raw([bar, future]), 'A', day, price), ((day, price),))
        for bars, code, close in (([bar, bar], 'A', price), ([bar], 'B', price),
                                  ([bar], 'A', price+1), ([future], 'A', price)):
            with self.assertRaises(ValueError):
                _monthly(raw(bars), code, day, close)
        months = {'2024-12': price, '2025-01': price*2, '2025-03': price*3}
        self.assertEqual(monthly_returns(months, list(months)), {'2025-01': 1.})
