"""年度现金分红、总市值和行业名额的边界性质。"""
from collections import Counter
import math
import unittest

from hypothesis import example, given, strategies as st

import context
import collect_dividend_history as dividends
from controls import screen
from dividend_quality import annual_metrics, yield_score


class FiscalDividends(unittest.TestCase):
    @given(st.integers(1, 1000), st.integers(1, 1000), st.integers(1, 100), st.booleans())
    def test_both_instalments_survive_the_year_boundary(self, first, last, bonus, reverse):
        def event(period, ex, cash):
            return dict(ASSIGN_PROGRESS='实施分配', SECURITY_CODE='000000', REPORT_DATE=period,
                        EX_DIVIDEND_DATE=ex, PRETAX_BONUS_RMB=cash / 10, TOTAL_SHARES=10**8,
                        BONUS_IT_RATIO=bonus)
        mid = event('2025-06-30', '2025-08-22', first)
        end = event('2025-12-31', '2026-04-29', last)
        rows = [mid, end, mid, event('2026-06-30', '2026-08-10', first),
                event('2025-09-30', '2027-01-01', last), event('2025-03-31','2025-05-01',0)]
        years = list(range(2021, 2026))
        result = dividends.compute_company(rows[::-1] if reverse else rows, {}, '2026-12-31', years)
        val = annual_metrics(dict(result, window=years), 100, '2026-12-31')
        self.assertAlmostEqual(val['div_yield'], (first + last) / 10000)
        self.assertEqual(val['div_count'], 2)
        self.assertAlmostEqual(val['div_yield_3y'], val['div_yield'] / 3)
        self.assertIsNone(annual_metrics(dict(result, window=years), 100, '2025-12-31')['div_yield'])

    @given(st.floats(min_value=0, max_value=.5))
    @example(.03)
    @example(.08)
    @example(math.nextafter(.03, 0))
    @example(math.nextafter(.08, 1))
    def test_unrounded_linear_score_and_admission(self, y):
        self.assertAlmostEqual(yield_score(y), min(100, max(0, 2000 * y - 60)))
        bad, missing = screen(dict(sector='电力', market=500, div_yield=y, gross=.25, ocf_per_share=0))
        self.assertEqual(bool(bad), y < .03)
        self.assertFalse(missing)

    @given(st.sampled_from([('银行', 2000), ('证券', 1000), ('保险', 1000), ('高速公路', 500)]),
           st.sampled_from([0, -1, 1]))
    def test_market_boundary(self, sector_limit, direction):
        sector, limit = sector_limit
        cap = math.nextafter(limit, limit + direction)
        failed, missing = screen(dict(sector=sector, market=cap, div_yield=.03, gross=.25, ocf_per_share=0))
        self.assertEqual(bool(failed), direction < 0 or (direction == 0 and limit > 500))
        self.assertFalse(missing)

    @given(st.sampled_from([None, math.nan, math.inf, -1, True]))
    def test_missing_is_distinct_from_no_dividend(self, value):
        record = dict(window=list(range(2021, 2026)), cash_dividend={'2025': value})
        self.assertIsNone(annual_metrics(record, 500, '2026-12-31')['div_yield'])
        record['cash_dividend']['2025'] = 0
        self.assertEqual(annual_metrics(record, 500, '2026-12-31')['div_yield'], 0)
        self.assertIsNone(annual_metrics(record, 500, '2026-12-31')['div_yield_3y'])

    @given(st.integers(1, 100), st.integers(1, 100))
    def test_same_day_totals_cannot_mask_swapped_periods(self, cash, delta):
        from dividend_events import verify
        day = '2026-05-10'
        events = [dict(date=day, period=p, cash_per_ten=v, shares_per_ten=0)
                  for p, v in [('2025年报', cash), ('2026一季报', cash+delta)]]
        rows = [dict(ASSIGN_PROGRESS='实施分配', REPORT_DATE=p, EX_DIVIDEND_DATE=day,
                     PRETAX_BONUS_RMB=v, TOTAL_SHARES=100)
                for p, v in [('2025-12-31', cash), ('2026-03-31', cash+delta)]]
        self.assertEqual(len(verify('X', events, rows*2)), 2)
        rows[0]['PRETAX_BONUS_RMB'], rows[1]['PRETAX_BONUS_RMB'] = cash+delta, cash
        with self.assertRaises(ValueError):
            verify('X', events, rows)

    @given(st.integers(1, 1000), st.sampled_from([None, -1, 0, math.nan]))
    def test_invalid_participating_shares_block_publish(self, cash, shares):
        row = dict(ASSIGN_PROGRESS='实施分配', REPORT_DATE='2025-12-31',
                   EX_DIVIDEND_DATE='2026-04-01', PRETAX_BONUS_RMB=cash, TOTAL_SHARES=shares)
        with self.assertRaises(ValueError):
            dividends.compute_company([row], {}, '2026-12-31', [2025])
        with self.assertRaises(ValueError):
            dividends.compute_company([dict(row, TOTAL_SHARES=100, PRETAX_BONUS_RMB=-cash)],
                                      {}, '2026-12-31', [2025])

    @given(st.integers(2019, 2099), st.integers(1, 27))
    def test_closing_year_requires_visible_disclosure_and_settled_cash(self, year, day):
        period = f'{year}-12-31'
        stamp = f'{year+1}-04-{day:02d}'
        paid = f'{year+1}-05-{day:02d}'
        rows = [dict(ASSIGN_PROGRESS='实施分配', REPORT_DATE=period, EX_DIVIDEND_DATE=paid)]
        profits = {period: 100}
        self.assertFalse(dividends.annual_window(profits, rows, stamp, {period:stamp}))
        self.assertFalse(dividends.annual_window(profits, rows, paid, {period:f'{year+1}-06-01'}))
        self.assertEqual(dividends.annual_window(profits, rows, paid, {period:stamp})[-1], year)

    @given(st.sampled_from(['保险', '证券', '银行', '电力', '高速公路']),
           st.integers(450, 2500), st.floats(min_value=0, max_value=.1))
    def test_candidate_filter_agrees_with_screen(self, sector, cap, income):
        from discover_candidates import threshold
        failures, pending = screen(dict(sector=sector, market=cap, div_yield=income,
                                       ocf_per_share=1, gross=.26))
        self.assertEqual(threshold(sector,cap,income)=='待补完整证据', not (failures or pending))
        self.assertEqual(threshold(sector,cap,None), '待核')

    @given(st.integers(0, 4), st.permutations(range(5)))
    def test_exit_reentry_and_quota_are_order_independent(self, index, order):
        from refresh_prices import model_ranks
        stocks = [dict(code=str(i), sector='电力', price=10, fair_plo=8, fair_phi=12,
                       val_central_final=10, market=500, gross=.25, ocf_per_share=1, div_yield=.03,
                       score=80-i, factor13=35, dividend_quality_label='达标') for i in range(5)]
        stocks[index]['score']=99
        data = dict(stocks=[stocks[i] for i in order], selection=context.MODEL['selection'])
        before = [s['code'] for s in model_ranks(data)]
        self.assertEqual(before[0], str(index))
        stocks[index]['div_yield'] = math.nextafter(.03, 0)
        self.assertEqual(len(model_ranks(data)),3)
        self.assertFalse(stocks[index]['eligible'] or stocks[index]['selected'])
        self.assertNotIn('global_rank', stocks[index])
        stocks[index]['div_yield'] = .03
        data['stocks'].reverse()
        self.assertEqual(before,[s['code'] for s in model_ranks(data)])

    @given(st.integers(1,45), st.integers(0,360), st.integers(1,8))
    def test_finite_concession_discount_and_expiry(self, cash, months, step):
        from infrastructure import Expressways
        pv = Expressways.present_value
        self.assertEqual(pv(cash,.10,0,0),0)
        self.assertAlmostEqual(pv(cash,0,0,months),cash*months/12)
        self.assertGreater(pv(cash,.10,0,months+step),pv(cash,.10,0,months))
        self.assertLessEqual(pv(cash,.12,0,months),pv(cash,.10,0,months))

    @given(st.dictionaries(st.integers(1,31),st.integers(1,10**9),max_size=20), st.integers(1,31))
    def test_share_index_matches_unordered_effective_dates(self, changes, stamp):
        from history import share_lookup, share_count
        self.assertEqual(share_lookup(changes)(stamp), share_count(changes.items(),stamp))

    @given(st.integers(2017,2099), st.integers(1,28), st.booleans())
    def test_exemptions_and_hk_matrix_stay_in_scope(self, year, n, annual):
        from ashare_finance import scoped_exemptions, report_dates
        from hk_reports.hk_select import report_years
        from datetime import date
        today = date(year+1,6,n)
        rows = {(code,period.isoformat()):{} for code in ['X','Y'] for period in report_dates(year,False)}
        result = scoped_exemptions(rows,['X'],report_dates(year,annual),today)
        self.assertEqual(set(result), {('X',d.isoformat()) for d in report_dates(year,annual)})
        self.assertEqual(max(report_years(f'{year}-12-31')),year)
        self.assertEqual(max(report_years(f'{year+1}-01-01')),year+1)

    @given(st.booleans(), st.booleans())
    def test_observations_tolerate_universe_changes(self, selected, reversed_order):
        import dashboard_update as jobs
        import tempfile, json
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            stage=Path(tmp)
            (stage/jobs.OBSERVATIONS).parent.mkdir(parents=True)
            old = dict(code='A',sector='电力',selected=False)
            new = dict(code='B',sector='电力',selected=selected)
            stocks = [new, old] if reversed_order else [old,new]
            jobs.record_observation(stage,dict(stocks=[old],asof='2026-01-01'),
                                    dict(stocks=stocks,asof='2026-01-02'))
            result = json.loads((stage/jobs.OBSERVATIONS).read_text('utf8').splitlines()[-1])
            self.assertEqual(set(result['stocks']), {'A','B'})
            self.assertEqual(len(result['transitions']),int(selected))

    @given(st.integers(1, 1000), st.integers(1,27))
    def test_incremental_cash_identity_includes_reporting_period(self, amount, day):
        from update_daily_market import merge_distribution, _period_label
        period=f'2026-04-{day:02d}'
        self.assertEqual(_period_label(period),period)
        events=[]
        row = dict(date='2026-06-07',period='2025年报',cash_per_ten=amount,shares_per_ten=0)
        self.assertTrue(merge_distribution(events,row))
        self.assertFalse(merge_distribution(events,dict(row,period='2025-12-31')))
        self.assertTrue(merge_distribution(events,dict(row,period=period)))
        with self.assertRaises(ValueError):
            merge_distribution(events,dict(row,shares_per_ten=1))
        self.assertEqual(len(events),2)

    @given(st.integers(2017,2099))
    def test_a_and_h_selection_do_not_depend_on_new_year_clock(self,year):
        from datetime import date
        import batch_finance
        from hk_reports.hk_select import report_years
        cutoff=f'{year}-12-31'
        _,stamp,years=batch_finance.parse_args(['--asof',cutoff],date(year+1,1,1))
        self.assertEqual(stamp.isoformat(),cutoff)
        self.assertEqual(years,list(report_years(cutoff)))

    @given(st.permutations(range(3)),st.integers(0,2))
    def test_issuer_pairs_are_a_bijection(self, order, i):
        from cross_listing import ordinary_pairs
        rows=[dict(a_code=f'60000{j}.SH', h_code=f'0000{j}') for j in order]
        self.assertEqual(ordinary_pairs(rows),ordinary_pairs(reversed(rows)))
        for extra in [rows[i],dict(rows[i],h_code='12345'),dict(rows[i],a_code='600888.SH')]:
            with self.assertRaises(ValueError):
                ordinary_pairs(rows+[extra])

    @given(st.integers(2020,2099), st.integers(1,28))
    def test_missing_final_is_not_zero_and_a_resolution_is_asof_bound(self, year, d):
        fy=f'{year}-12-31'
        asof=f'{year+1}-07-{d:02d}'
        profits={fy:100}
        prior=dict(ASSIGN_PROGRESS='实施分配',REPORT_DATE=f'{year}-06-30',
                   EX_DIVIDEND_DATE=f'{year}-08-22',TOTAL_SHARES=10**8,PRETAX_BONUS_RMB=10)
        self.assertEqual(dividends.annual_window(profits,[prior],asof),[])
        future={fy:dict(url='source',notice=f'{year+1}-08-01')}
        self.assertEqual(dividends.annual_window(profits,[prior],asof,{},future),[])
        decision={fy:dict(url='source',notice=asof)}
        window=dividends.annual_window(profits,[prior],asof,{},decision)
        self.assertEqual(window[-1],year)
        for rows,amount in [([],0),([prior],1)]:
            self.assertEqual(dividends.compute_company(rows,profits,asof,window)['cash_dividend'][str(year)],amount)
        with self.assertRaises(ValueError):
            dividends.annual_window(profits,[dict(prior,REPORT_DATE=fy,EX_DIVIDEND_DATE=asof)],asof,{},decision)

    @given(st.integers(2020,2099),st.booleans())
    def test_screening_detail_uses_the_same_fiscal_year(self, year, reverse):
        from screen_latest import annual_events
        source=dict(dividend_history=dict(companies={'X':dict(window=[year])}))
        rows=[dict(period=f'{year}中报',date=f'{year}-08-11',cash_per_ten=1),
              dict(period=f'{year}年报',date=f'{year+1}-04-30',cash_per_ten=2)]
        all_rows=rows+[dict(rows[0],cash_per_ten=0),dict(rows[0],period=f'{year-1}年报'),
                       dict(rows[1],date=f'{year+2}-01-01')]
        source['dividends']={'X':all_rows[::-1] if reverse else all_rows}
        self.assertCountEqual(annual_events(source,'X',f'{year+1}-12-31'),rows)

    @given(st.integers(2016,2099),st.sampled_from(['03-31','06-30','09-30','12-31']))
    def test_period_closing_day_is_not_a_missing_report(self, year, suffix):
        import ashare_finance as finance
        from datetime import date, timedelta
        period=f'{year}-{suffix}'
        def status(asof):
            return finance.analysis_row('X', period,{k:{} for k in finance.TABLES},
                                        {},{},asof)['报表状态']
        cutoff=date.fromisoformat(period)
        summary = next(finance.summary_rows({k:{} for k in finance.TABLES}, [cutoff], ['X'], cutoff,
                                           0, {}, Counter()))
        self.assertEqual(summary['采集状态'],status(cutoff))
        self.assertIsNone(summary['未查到证券数'])
        self.assertEqual(status(cutoff),'报告期未结束')
        self.assertEqual(status(cutoff+timedelta(days=1)),'未查到报表')

    def test_every_local_peer_workbook_reconciles_with_filings(self):
        import csv
        from collections import Counter
        from openpyxl import load_workbook
        files=list((context.ROOT/'财报').glob('*/行业财务对比.xlsx'))
        if not files:
            self.skipTest('本机未下载行业比较工作簿')
        with (context.ROOT/'采集/数据/采集清单.csv').open(encoding='utf-8-sig',newline='') as handle:
            rows=list(csv.DictReader(handle))
        counts=Counter((r['证券代码'],int(r['报告期'][:4])) for r in rows if r['PDF状态']=='已下载')
        statuses={(r['证券代码'],r['报告期']):r['同花顺状态'] for r in rows}
        for path in files:
            book=load_workbook(path,read_only=True)
            try:
                seen=set()
                for row in book['数据覆盖'].iter_rows(min_row=8,values_only=True):
                    if not row[1]:
                        continue
                    _,code,year,*states,num=row[1:9]
                    self.assertNotIn((code,year),seen)
                    seen.add((code,year))
                    self.assertEqual(num,counts[code,year],(code,year))
                    self.assertEqual(states,[statuses[code,f'{year}-{suffix}']
                                             for suffix in ('03-31','06-30','09-30','12-31')])
                expected={(r['证券代码'],int(r['报告期'][:4])) for r in rows if r['行业']==path.parent.name}
                self.assertEqual(seen,expected)
            finally:
                book.close()

    @given(st.integers(-50,50),st.sampled_from([('保险',1000),('银行',2000),('电力',500)]))
    def test_screen_does_not_round_capitalization(self, delta, case):
        from screen_latest import exact_market
        from discover_candidates import threshold
        sector, limit = case
        shares = 10**7*limit+delta
        market = dict(SECUCODE='000001.SZ',TRADE_DATE='2026-12-31',TOTAL_SHARES=shares,
                      TOTAL_MARKET_CAP=shares*10,CLOSE_PRICE=10)
        value = exact_market(dict(price=10,market=limit),market,'2026-12-31','000001.SZ')
        self.assertEqual(threshold(sector,value,.03)=='待补完整证据',
                         delta>0 or (delta==0 and limit==500))
        with self.assertRaises(ValueError):
            exact_market(dict(price=10),market,'2026-12-30','000001.SZ')
