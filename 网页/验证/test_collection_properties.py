import gzip
import json
import math
import unittest
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from context import ROOT
from hypothesis import given, settings, example, strategies as st
import requests
import ashare_finance as finance
import batch_reports as reports
import collect_dividend_history as dividend
import pdf_validation as pdf
import ths_valuation_percentiles as ths
import update_daily_market as daily
import validate_valuation_percentiles_em as em
from market_batch import fetch_ordered
from screen_latest import verify_quotes

positive=st.integers(1,9999)
year=st.integers(2016,2025)
company=reports.Company('603993.SH','洛阳钼业','有色金属')
day='2026-12-24'


class CollectionProperties(unittest.TestCase):
    @given(st.lists(positive,min_size=2,max_size=80),positive)
    def test_extension_equals_rechecking_series_with_ties(self,values,current):
        expected=Decimal(100*sum(v<=current for v in values))/len(values)
        self.assertEqual(daily.continuation_quantile(values,current),expected)
        self.assertEqual(daily.server_quantile(values+[current],current),expected)

    @given(st.lists(st.integers(1,15),min_size=1,max_size=130))
    def test_multiday_extension_matches_incremental(self,prices):
        start=date(2025,1,2)
        days={'20250102':10}
        for i,v in enumerate(prices,1):
            end=start+timedelta(days=i)
            days[end.strftime('%Y%m%d')]=v
        record=dict(sample_end=start.isoformat(),value=10,quantile_points=100)
        payload={'data':{'trend_list':[dict(date='20250101',value=5),dict(date='20250102',value=10)]}}
        out=daily.extend_official_record(record,payload,days,end.isoformat())
        self.assertEqual(out['observations'],2+len(prices))
        self.assertAlmostEqual(out['quantile_fraction'],sum(x<=prices[-1] for x in [5,10]+prices[:-1])/(len(prices)+1))
        self.assertEqual(record['value'],10)

    @given(st.integers(0,100000),st.sampled_from(['pe','pb']))
    @example(0,'pe')
    @example(100000,'pb')
    def test_quantile_points_preserve_endpoints(self,q,key):
        payload=dict(status_code=0,data=dict(latest=dict(value=1,quantile=q/1000,thirty=1,seventy=2),
                     trend_list=[dict(date='20261224',value=1,industry=2)]))
        metric=ths.parse_metric(payload,'600000.SH',key,day)
        self.assertAlmostEqual(metric['quantile_fraction'],q/100000)

    @given(st.sampled_from([0,-10,None,float('inf'),float('nan')]),positive)
    def test_invalid_latest_never_falls_back(self,missing,v):
        with self.assertRaises(ValueError):
            em.summarize([{'p':v},{'p':missing}],['2026-12-23',day],'p',v,25)

    @given(positive,st.sampled_from([0,-1,float('nan'),float('inf')]))
    def test_nonfinite_or_conflicting_quote_never_accepted(self,price,bad):
        prices={'x':{'20261224':price}}
        for value in (price+.01,bad):
            with self.assertRaises(ValueError):
                daily.merge_kline_prices(prices,'x',[[day,1,value]],day,day)
        self.assertEqual(prices['x']['20261224'],price)

    @given(positive,st.sampled_from([0,.02,-.02]))
    def test_tencent_fallback_requires_independent_sina_close(self,price,delta):
        fields=['']*33
        fields[3],fields[30]=str(price+delta),day
        session=Mock()
        reply=Mock(text='var hq_str_sh600000="'+','.join(fields)+'";')
        session.get.side_effect=[requests.ConnectionError(),requests.ConnectionError(),reply]
        data={'600000':dict(price=price,sina_close=price)}
        verify_quotes(session,['600000.SH'],day,data,delay=0)
        self.assertEqual(data['600000']['quote_verified'],delta==0)

    @given(positive)
    def test_failed_sources_cannot_reuse_old_sina_verification(self,price):
        session=Mock()
        session.get.side_effect=requests.ConnectionError()
        data={'600000':dict(price=price,sina_close=price,quote_verified=True)}
        verify_quotes(session,['600000.SH'],day,data,delay=0)
        self.assertFalse(data['600000']['quote_verified'])

    @given(positive,positive)
    def test_replay_depends_on_both_sources_and_dates(self,x,y):
        symbol='600000.SH'
        def pack(v):
            row=dict(TRADE_DATE=day,PE_TTM=v,PB_MRQ=y,SECUCODE=symbol)
            return gzip.compress(json.dumps(dict(result=dict(data=[row]))).encode())
        def ref(v):
            return json.dumps(dict(name='企业',pe=dict(value=v,quantile_points=20),pb=dict(value=y,quantile_points=90)))
        self.assertEqual(json.loads(em.replay_entry(symbol,day,ref(x),pack(x)))['pe']['value'],x)
        for args in [(day,ref(x*2),pack(x)),(day,ref(x),pack(2*x)),('2026-12-25',ref(x),pack(x))]:
            with self.assertRaises(ValueError): em.replay_entry(symbol,*args)

    @settings(max_examples=15)
    @given(st.integers(1,8),st.lists(positive,max_size=30))
    def test_parallel_requests_preserve_order_and_errors(self,n,values):
        with requests.Session() as session:
            results=list(fetch_ordered(session,values,lambda client,v:v**2,n))
            self.assertEqual(results,[v*v for v in values])
            with self.assertRaises(ZeroDivisionError):
                list(fetch_ordered(session,[*values,0],lambda client,v:1/v,n))

    @settings(max_examples=15)
    @given(st.integers(0,3),st.binary(min_size=1,max_size=100),st.booleans())
    def test_cache_and_snapshot_rollback_at_each_position(self,position,old,existing):
        with TemporaryDirectory() as temp:
            paths=[Path(temp)/str(i) for i in range(4)]
            if existing:
                for p in paths: p.write_bytes(old)
            real=ths._atomic_write
            def fail(path,buf):
                if path==paths[position]: raise OSError('injected')
                real(path,buf)
            with patch.object(ths,'_atomic_write',side_effect=fail),self.assertRaises(OSError):
                ths._commit_cache_group([(p,b'new') for p in paths])
            for p in paths:
                self.assertEqual(p.exists(),existing)
                if existing:self.assertEqual(p.read_bytes(),old)
            self.assertFalse(list(Path(temp).glob('*.tmp')))

    @settings(max_examples=12)
    @given(positive,st.sampled_from(tuple(finance.TABLES)))
    def test_read_force_read_does_not_resurrect_stale_cache(self,n,table):
        with TemporaryDirectory() as temp:
            code='600000.SH'
            path=Path(temp)/'ths'/f'{code}-{finance.THS_TABLES[table]}.json.gz'
            finance.cache_records(path,[{'v':n}])
            client=finance.Ths(None,Path(temp),False,0)
            client.download=Mock(return_value=[{'v':n+1}])
            self.assertEqual(client.fetch(code,table)[0]['v'],n)
            self.assertEqual(client.fetch(code,table,force=True)[0]['v'],n+1)
            self.assertEqual(client.fetch(code,table)[0]['v'],n+1)
            client.download.assert_called_once()

    @given(year,st.sampled_from(tuple(finance.PERIODS)))
    def test_disclosure_grace_window_inclusive(self,y,md):
        period=date(y,*md)
        deadline=finance.disclosure_deadline(period)+timedelta(days=finance.DISCLOSURE_GRACE_DAYS)
        self.assertTrue(finance.period_needs_refresh(period,deadline))
        self.assertFalse(finance.period_needs_refresh(period,deadline+timedelta(days=1)))

    @given(st.sets(st.sampled_from(tuple(finance.TABLES)),min_size=1),st.sets(st.sampled_from(tuple(finance.TABLES))))
    def test_exemption_must_cover_all_missing_tables(self,missing,allowed):
        gap={'证券代码':'A','报告期':day,'缺少报表':missing}
        yes,no,_=finance.audit_missing_reports([gap],{('A',day):{'缺少报表':allowed}})
        self.assertEqual(bool(yes),missing<=allowed)
        self.assertEqual(bool(no),not missing<=allowed)

    @given(year,st.sampled_from(['挂网版','挂网稿','上网版','修订版','更正后','全文','A股']))
    def test_annual_report_suffix_and_no_future_documents(self,y,suffix):
        today=date(y+1,3,10)
        item=dict(announcementTitle=f'洛阳钼业：{y}年年度报告（{suffix}）',
                  adjunctUrl='a.pdf',announcementTime=datetime(y+1,3,10,12,tzinfo=reports.CLOCK).timestamp()*1000)
        matches=reports.select_reports(company,[item],y,y,today)
        self.assertIn((y,'年报'),matches)
        self.assertFalse(reports.select_reports(company,[item],y,y,today-timedelta(days=1)))

    @given(year,st.integers(-20,20),st.booleans())
    def test_same_url_new_disclosure_or_correction_wins(self,y,delta,revised):
        d=date(y,5,1)
        old=dict(year=y,period='年报',published=d.isoformat(),url='a',id='1',title='年报')
        new=dict(old,published=(d+timedelta(days=delta)).isoformat(),title='年报更正' if revised else '年报')
        key=(y,'年报')
        expected=new if delta>0 or (delta==0 and revised) else old
        self.assertEqual(reports.merge_prior({key:new},[old])[key],expected)
        self.assertEqual(reports.merge_prior({},[old])[key],old)

    @given(st.sets(st.tuples(year,st.sampled_from(tuple(reports.PERIODS))),max_size=18))
    def test_sse_fills_all_ended_missing_periods_only(self,seen):
        client=Mock()
        client.sse_reports.return_value={}
        matches=dict.fromkeys(seen,True)
        reports.supplement_sse(client,company,matches,2016,2026,date(2026,5,1),[])
        wanted={(y,k) for y in range(2016,2026) for k in reports.PERIODS}|{(2026,'一季报')}
        self.assertEqual(client.sse_reports.call_args.args[1],wanted-seen)
        self.assertEqual(set(matches),seen)

    @settings(max_examples=12)
    @given(st.binary(min_size=1,max_size=200))
    def test_archive_reuses_identical_bytes_and_never_overwrites(self,old):
        with TemporaryDirectory() as temp:
            path=Path(temp)/'年报.pdf'
            path.write_bytes(old)
            a=reports.archive_previous(path)
            self.assertEqual(reports.archive_previous(path),a)
            path.write_bytes(old+b'1')
            self.assertNotEqual(reports.archive_previous(path),a)
            self.assertEqual(a.read_bytes(),old)

    @given(year,st.sampled_from(['',' ','\n','　']))
    def test_pdf_identity_period_and_noise(self,y,space):
        args=dict(company='中国海油',year=y,kind='年报',code='600938')
        title=space.join(f'中国海油{y}年年度报告')
        self.assertEqual(pdf.analyze_text(title,**args).status,pdf.STATUS_VERIFIED)
        self.assertEqual(pdf.analyze_text(f'中国海油{y+1}年年度报告',**args).status,pdf.STATUS_MISMATCH)
        self.assertEqual(pdf.analyze_text(f'证券代码：600000 {y}年年度报告',**args).status,pdf.STATUS_MISMATCH)

    @given(st.integers(2000,2018))
    def test_incomplete_window_reports_coverage_failure(self,y):
        with self.assertRaisesRegex(ValueError,'无法覆盖'):
            dividend.compute_company([],{},day,list(range(y-4,y+1)))

    @given(st.integers(2019,2025),positive,st.sampled_from(['实施分配','股东大会通过']),st.integers(-1,1))
    def test_dividend_only_implemented_and_ex_dividend_by_asof(self,y,cash,stage,offset):
        years=list(range(y-4,y+1))
        ex=date(y+1,6,1)
        event=dict(ASSIGN_PROGRESS=stage,PRETAX_BONUS_RMB=cash,TOTAL_SHARES=1e8,
                   EX_DIVIDEND_DATE=(ex+timedelta(days=offset)).isoformat(),REPORT_DATE=f'{y}-12-31')
        result=dividend.compute_company([event],{f'{d}-12-31':100 for d in years},ex.isoformat(),years)
        self.assertAlmostEqual(result['dividend_5y'],cash/10 if stage=='实施分配' and offset<=0 else 0)
