"""独立的年报证据、跨期修订、名单追溯和同股本现金流性质。"""
import csv
import gzip
import os
import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from hypothesis import given, settings, strategies as st

from context import ROOT, MODEL, STOCKS, read
import history
import dashboard_update as jobs
import valuation_percentiles
import screen_latest
from collect_facts import parse_finance

CACHE = ROOT/'采集/数据/采集缓存/finance/ths'
SRC = read('行情股本与分红.json')
BASIS = read('季度披露口径.json')
CODES = st.sampled_from(sorted(STOCKS))


class FactChecks(TestCase):
    @given(CODES, st.sampled_from(['代码','公司','行业']))
    def test_company_mapping_is_a_bijection(self, code, field):
        from assemble_model import company_codes
        rows = [{'代码':s['code'],'公司':s['name'],'行业':s['sector']} for s in STOCKS.values()]
        self.assertEqual(company_codes(reversed(rows), STOCKS.values()), set(STOCKS))
        item = next(r for r in rows if r['代码']==code)
        with self.assertRaises(ValueError):
            company_codes(rows+[item], STOCKS.values())
        item[field] += '错误'
        with self.assertRaises(ValueError):
            company_codes(rows, STOCKS.values())

    @settings(max_examples=12)
    @given(CODES, st.integers(1, 7))
    def test_financial_evidence_is_bound_to_content_and_company(self, code, amount):
        with TemporaryDirectory() as folder, patch.object(history, 'DATA', Path(folder)):
            table = Path(folder) / f'{code}-cash.json.gz'
            basis = Path(folder) / 'basis.json'
            row = dict(SECUCODE=code, REPORT_DATE='2025-12-31', amount=amount)
            def save(*rows):
                table.write_bytes(gzip.compress(json.dumps(rows).encode(), compresslevel=0, mtime=0))
            save(row)
            basis.write_text(str(amount))
            with self.assertRaisesRegex(ValueError, '发生变化'):
                with history.evidence_batch():
                    first = history.table_cache(Path(folder), code, 'cash')
                    self.assertEqual(history.evidence(basis.name), amount)
                    stamps = [p.stat().st_mtime_ns for p in (table, basis)]
                    save(dict(row, amount=amount+1))
                    basis.write_text(str(amount+1))
                    for path, stamp in zip((table,basis),stamps):
                        os.utime(path, ns=(stamp,stamp))
                    self.assertEqual(history.evidence(basis.name), amount)
                    self.assertIs(history.table_cache(Path(folder), code, 'cash'), first)
            self.assertEqual(history.table_cache(Path(folder), code, 'cash')[row['REPORT_DATE']]['amount'], amount+1)
            self.assertEqual(history.evidence(basis.name), amount+1)
            for invalid in [(row,row), (dict(row, SECUCODE='999999.SH'),), (dict(row, REPORT_DATE='2026-02-30'),)]:
                save(*invalid)
                with self.assertRaises(ValueError):
                    history.table_cache(Path(folder), code, 'cash')

    def test_fiscal_quarter_against_filing(self):
        with Path(__file__).with_name('年报分季证据.csv').open(encoding='utf-8-sig') as file:
            rows=list(csv.DictReader(file))
        self.assertEqual(len(rows),49)
        self.assertEqual(len(set(r['证券代码'] for r in rows)),49)
        for r in rows:
            code=r['证券代码']
            income='operating_income_total' if STOCKS[code]['sector'] in history.FINANCIAL else 'operating_income'
            pnl=history.table_cache(CACHE,code,'benefit')
            unit=int(r['单位元'])
            for label,key in [('第四季度收入',income),('第四季度归母','parent_holder_net_profit')]:
                raw=history.field(pnl,'2025-12-31',key)-history.field(pnl,'2025-09-30',key)
                expected=float(r[label])*unit
                if code=='601998.SH' and key==income:
                    # 中信银行三季报第 4 页。经营租赁成本改列，归母不变。
                    self.assertAlmostEqual(raw-expected,-805000000,delta=1)
                    continue
                if code in BASIS:
                    original=BASIS[code]['2025-12-31']
                    self.assertAlmostEqual(original['q4'][key]*original['unit'],expected,delta=.01)
                    if '2026-09-30' in pnl:
                        ttm=history.ttm(pnl,'2026-09-30',key)
                        self.assertAlmostEqual(ttm-history.field(pnl,'2026-09-30',key),expected,delta=.01)
                else:
                    self.assertAlmostEqual(raw,expected,delta=max(.01,unit*.01),msg=code)

    def test_archived_filing_pages(self):
        import pymupdf
        with Path(__file__).with_name('年报分季证据.csv').open(encoding='utf-8-sig') as file:
            rows=list(csv.DictReader(file))
        for r in rows:
            code=r['证券代码'][:6]
            p=next((ROOT/'财报').glob('*/'+code+'*/2025/年报.pdf'),None)
            if not p:
                self.skipTest('本地无完整 PDF 归档')
            def check(path, pages, values):
                with pymupdf.open(path) as doc:
                    text=''.join(''.join(doc[int(n)-1].get_text().split()) for n in pages.split('-')).replace(',','')
                    for value in values:
                        self.assertIn(value,text,code)
            if code=='601628':
                check(p,'8',['615678','154078'])
                check(p.with_name('三季报.pdf'),'1-2',['537895','167804'])
            elif code!='601319':  # 人保金额位于图形层，采用核实过的人工读数。
                check(p,r['年报页序'],[r['第四季度收入'],r['第四季度归母']])

    @given(st.sampled_from(sorted(BASIS)),st.integers(1,3),st.integers(-10**10,10**10))
    def test_restatement_cannot_rewrite_reported_quarters(self,code,q,change):
        key='parent_holder_net_profit'
        day=['03-31','06-30','09-30'][q-1]
        rows={'2026-'+day:{'SECUCODE':code,'THS_'+key:900},
              '2025-'+day:{'THS_'+key:change},'2025-12-31':{'THS_'+key:100}}
        b=BASIS[code]['2025-12-31']
        value=history.ttm(rows,'2026-'+day,key)
        self.assertAlmostEqual(value,900+b['unit']*sum(b[f'q{i}'][key] for i in range(q+1,5)))
        self.assertEqual(history.ttm(rows,'2026-'+day,key,vendor=True),1000-change)

    @settings(max_examples=14)
    @given(CODES,st.integers(1,1000))
    def test_same_shares_refresh_cash(self,code,change):
        s=deepcopy(STOCKS[code])
        s['cfo']+=change
        m=dict(asof=MODEL['asof'],stocks=[s],history=[r[:] for r in MODEL['history'] if r[0]==code],
               dividends=[])
        with patch.object(history,'disclosed_periods',return_value={code:{s['period']:s['notice']}}), \
             patch.object(valuation_percentiles,'apply_percentiles'),patch.object(history,'update_prices_and_scores'):
            history.reprice(m,SRC,CACHE,None,[],[],preserve_history=True)
        for k in ('ocf_per_share','cfo_per_share'):
            self.assertAlmostEqual(s[k]*s['shares'],s['cfo'])

    def test_broker_current_and_annual_flows(self):
        for code,s in STOCKS.items():
            if s['sector']!='证券':
                continue
            cash=history.table_cache(CACHE,code,'cash')
            self.assertAlmostEqual(s['fcf'],s['cfo']-s['capex'])
            for row in s['annual_finance']:
                day=str(row['year'])+'-12-31'
                val=history.field(cash,day,'act_cash_flow_net')-history.field(cash,day,'pay_fixed_assets_etc_cash')
                self.assertAlmostEqual(row['fcf'],val/1e8)

    @given(st.integers(1,10**8),st.sampled_from([.249999,.25,.250001]))
    def test_sales_threshold(self,revenue,margin):
        period='2025-12-31'
        rows={period:{'THS_operating_income_total':revenue*2,'THS_operating_income':revenue,
                      'THS_operating_costs':revenue*(1-margin)}}
        self.assertAlmostEqual(history.gross_margin(rows,period),margin)

    @given(CODES,st.integers(1,1000))
    def test_fixed_observation_and_revised_research(self,code,change):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)
            (path/jobs.OBSERVATIONS).parent.mkdir(parents=True)
            a={'asof':'2026-01-05','stocks':[STOCKS[code]]}
            b=deepcopy(a)
            b['stocks'][0]['cfo']+=change
            b['stocks'][0]['selected']=not a['stocks'][0]['selected']
            jobs.record_observation(path,a,b)
            p=path/jobs.OBSERVATIONS
            self.assertEqual(jobs.observed_on(p,a['asof'])[code]['cfo'],STOCKS[code]['cfo'])
            line=json.loads(p.read_text('utf8').splitlines()[-1])
            self.assertEqual(line['transitions'][0]['changes'][code]['cfo'][1],b['stocks'][0]['cfo'])
            with self.assertRaises(LookupError):
                jobs.observed_on(p,'2025-12-01')

    def test_source_coverage_and_no_stale_screen(self):
        self.assertEqual(read('治理公告跟踪.json')['coverage'],sorted(STOCKS))
        self.assertEqual(read('同花顺财务指标.json')['asof'],MODEL['asof'])
        self.assertEqual(screen_latest.from_close(MODEL,SRC),read('筛选指标.json'))
        with self.assertRaises(ValueError):
            screen_latest.from_close(MODEL,dict(SRC,asof='2001-01-01'))

    @given(st.sampled_from(['','{}','<p id="main">{bad}</p>','<html>限流</html>']))
    def test_malformed_finance_page(self,text):
        with self.assertRaises(ValueError):
            parse_finance(text)


    @given(st.integers(0,100),st.integers(0,100),st.integers(0,100))
    def test_same_day_splits_add_before_compounding(self,a,b,c):
        events=[dict(date='2026-01-01',cash_per_ten=10,shares_per_ten=a),
                dict(date='2026-01-01',cash_per_ten=0,shares_per_ten=b),
                dict(date='2026-03-01',cash_per_ten=0,shares_per_ten=c)]
        self.assertAlmostEqual(history.cash_per_share(events[::-1]),100/((10+a+b)*(10+c)))

    def test_archive_distribution_scope(self):
        from archive_dividends import TARGET, SPECIAL
        with TARGET.open(encoding='utf-8-sig') as f:
            rows=list(csv.DictReader(f))
        keys={(r['代码'],r['实施日']) for r in rows}
        self.assertEqual(len(keys),len(rows))
        self.assertEqual(len(keys),392)
        self.assertTrue(SPECIAL.keys()<=keys)
        for r in rows:
            key=r['代码'],r['实施日']
            self.assertIn(key[0],STOCKS)
            self.assertLess(key[1],'2015-01-01')
            self.assertTrue(r['东方财富方案'] or r['专项依据'])
            if key==('600030.SH','2003-08-28'):
                self.assertEqual(float(r['每十股派现']),.037)
            if key==('600886.SH','1996-11-25'):
                self.assertEqual(float(r['每十股送转']),4)

    def test_every_distribution_removal_blocks_audit(self):
        from collect_dividend_history import DEFAULT_RAW, verified_events
        from dividend_events import verify
        import gzip
        raw=json.loads(gzip.decompress(DEFAULT_RAW.read_bytes()))['rows']
        notices=read('分派实施公告.json')
        for code,events in SRC['dividends'].items():
            rows=verified_events([r for r in raw if r['SECURITY_CODE']==code[:6]],notices,code,MODEL['asof'])
            verify(code,events,rows)
            for i in range(len(events)):
                with self.assertRaises(ValueError,msg=f'{code} {i}'):
                    verify(code,events[:i]+events[i+1:],rows)

    def test_same_date_volume_and_amount_have_matching_source(self):
        import turnover
        day='2026-01-09'
        row={'code':'600030.SH','bars':[[day,10,11,9,10,1000]]}
        turnover.supplement(None,row,{'ths':[day,500,10000],'sina':[day,1000,10100]})
        self.assertEqual(row['amounts'][day],[1010000,'sina'])

    def test_restated_lease_cost_is_comparable(self):
        pnl=history.table_cache(CACHE,'601998.SH','benefit')
        self.assertEqual(history.field(pnl,'2025-09-30','operating_income_total'),157403e6)
        self.assertEqual(history.ttm(pnl,'2026-09-30','operating_income_total'),217713e6)
