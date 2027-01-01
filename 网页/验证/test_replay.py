"""Properties spanning the collector/model boundary plus full local response replay."""
import gzip
import json
import unittest
from copy import deepcopy
from datetime import date,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import requests
from context import ROOT,MODEL,STOCKS,read
from hypothesis import given,settings,strategies as st
import ashare_finance as af
import batch_finance
import batch_reports as br
import diagnostics
import audit
import controls
import collect_dividend_history as dividends
import screen_latest
import history
import ths_valuation_percentiles as ths
import update_daily_market as daily
import valuation_percentiles as vp

codes=st.sampled_from(sorted(STOCKS))
src=read('行情股本与分红.json')
cache=ROOT/'采集/数据/采集缓存/finance/ths'
day=MODEL['asof']
notices=screen_latest.disclosure_index()


class Replay(unittest.TestCase):
    @given(st.integers(2020,2050), st.integers(1,19))
    def test_gap_uses_last_actual_close_each_month(self,year,n):
        prices = {f'{year}1222': 1., f'{year}1230': 2., f'{year+1}0120': 3.,
                  f'{year+1}01{n:02d}': 4., f'{year+1}0310': 5., f'{year+1}0311': 6.}
        self.assertEqual(history.monthly_closes(prices, date(year,12,22), date(year+1,3,10)),
                         [f'{year}-12-30', f'{year+1}-01-20', f'{year+1}-03-10'])
        with self.assertRaises(ValueError):
            history.monthly_closes(prices, date(year+1,3,10), date(year,12,22))

    @given(st.integers(1,1000000),st.booleans())
    def test_auxiliary_only_supplies_metadata(self,value,has_ths):
        key=('600000.SH',day)
        primary={'利润表':{key:{'PARENT_NETPROFIT':value} if has_ths else {}}}
        other={'利润表':{key:{'PARENT_NETPROFIT':value+20,'NOTICE_DATE':day}}}
        af.add_verification_metadata(primary,other)
        self.assertEqual(primary['利润表'][key].get('PARENT_NETPROFIT'),value if has_ths else None)

    @given(st.integers(2018,2026),st.integers(1,1000),st.integers(-1000,1000),st.integers(-1000,1000))
    def test_ttm_uses_only_three_matching_reports(self,y,annual,current,old):
        rows={f'{y-1}-12-31':{'THS_x':annual},f'{y}-09-30':{'THS_x':current},f'{y-1}-09-30':{'THS_x':old}}
        self.assertEqual(history.ttm(rows,f'{y}-09-30','x'),annual+current-old)
        rows.pop(f'{y-1}-09-30')
        self.assertIsNone(history.ttm(rows,f'{y}-09-30','x'))

    @settings(max_examples=12)
    @given(codes,st.integers(1,7))
    def test_new_close_clears_old_auxiliary_and_preserves_months(self,code,days):
        new=(date.fromisoformat(day)+timedelta(days=days)).isoformat()
        s=deepcopy(STOCKS[code])
        s.update(em_close=123,em_shares=123,em_div_yield=.15)
        data={'asof':day,'stocks':[s],'history':[h[:] for h in MODEL['history'] if h[0]==code],
              'dividends':[],'eastmoney_verification':{'asof':day}}
        prior=[h[:] for h in data['history'] if h[2][:7]!=new[:7] and h[2]>'2016-12-31']
        prices=dict(src['prices'][code])
        prices[new.replace('-','')]=s['price']
        ths_src=dict(src,asof=new,prices={code:prices})
        with patch.object(history,'disclosed_periods',return_value={code:{s['period']:s['notice']}}),              patch.object(vp,'apply_percentiles'),patch.object(history,'update_prices_and_scores'):
            history.reprice(data,ths_src,cache,None,[],[],preserve_history=True)
        self.assertTrue(all(h in data['history'] for h in prior))
        self.assertNotIn('eastmoney_verification',data)
        self.assertTrue(all(s[k] is None for k in ['em_close','em_pe','em_pb','em_shares','em_div_yield']))

    @given(codes,st.sampled_from(['parent','eq','rev','cfo','roe','eps5','ocf_per_share','cfo_per_share']))
    def test_inconsistent_reviewed_basis_cannot_be_released(self,code,metric):
        stock=dict(STOCKS[code])
        tables=[history.table_cache(cache,code,k) for k in ('benefit','debt','cash')]
        audit.audit_basis(stock,*tables)
        stock[metric] += 1
        with self.assertRaisesRegex(ValueError,metric):
            audit.audit_basis(stock,*tables)

    @settings(max_examples=14)
    @given(codes,st.integers(2,9),st.integers(1,4))
    def test_share_change_refreshes_per_share_values_and_not_roe(self,code,scale,days):
        new=(date.fromisoformat(day)+timedelta(days=days)).isoformat()
        s=deepcopy(STOCKS[code])
        data={'asof':day,'stocks':[s],'history':[h[:] for h in MODEL['history'] if h[0]==code],'dividends':[]}
        prices=dict(src['prices'][code])
        prices[new.replace('-','')]=s['price']/scale
        shares=dict(src['shares'][code])
        shares[new]=s['shares']*1e8*scale
        daily_src=dict(src,asof=new,prices={code:prices},shares={code:shares})
        with patch.object(history,'disclosed_periods',return_value={code:{s['period']:s['notice']}}), \
             patch.object(vp,'apply_percentiles'),patch.object(history,'update_prices_and_scores'):
            history.reprice(data,daily_src,cache,None,[],[],preserve_history=True)
        for key,amount in [('eps5','adj5'),('cfo_per_share','cfo'),('ocf_per_share','cfo')]:
            self.assertAlmostEqual(s[key],s[amount]/s['shares'])
        for field in ('market','pe','pb','roe'):
            self.assertAlmostEqual(s[field],STOCKS[code][field+'_calc' if field in ('pe','pb') else field],places=6)

    @settings(max_examples=10)
    @given(st.integers(1,50),st.booleans())
    def test_announcement_partial_update_failure_and_idempotence(self,identifier,success):
        a=dict(code='600000',year=2025,period='年报',id=0)
        b=dict(a,code='600001')
        with TemporaryDirectory() as folder:
            path=Path(folder)/'index.json'
            br.update_announcement_index(path,[a,b])
            revised=dict(a,id=identifier,downloaded=success)
            for _ in range(2):
                br.update_announcement_index(path,[revised])
                self.assertEqual(json.loads(path.read_bytes()),[revised if success else a,b])

    @settings(max_examples=8)
    @given(st.integers(1,8))
    def test_finance_failure_never_reaches_publication(self,status):
        with TemporaryDirectory() as temp,patch.object(batch_finance,'node_runtime',return_value=(None,None)),              patch.object(batch_finance,'collect_reports',return_value=([],[])),              patch.object(af,'run',return_value=status),patch.object(batch_finance,'create_inputs') as create:
            self.assertEqual(batch_finance.main(['--output',temp,'--cache-dir',temp]),status)
            create.assert_not_called()

    @settings(max_examples=10)
    @given(st.binary(min_size=1,max_size=200))
    def test_incomplete_pdf_cannot_destroy_verified_prior(self,bad):
        with TemporaryDirectory() as temp,patch.object(br,'assess_pdf',return_value=(br.STATUS_VERIFIED,'','')),              patch.object(br.Cninfo,'session') as session:
            path=Path(temp)/'年报.pdf'
            old=dict(title='年报',code='600000',year=2025,period='年报',url='https://example.invalid',published='2026-03-10')
            path.write_bytes(b'old')
            session.return_value.get.return_value.__enter__.return_value.iter_content.return_value=[bad]
            with self.assertRaises(ValueError):
                br.Cninfo(True,0).download(dict(old,title='年报更正'),path,None,old,'企业')
            self.assertEqual(path.read_bytes(),b'old')
            self.assertEqual(list(Path(temp).iterdir()),[path])

    @given(st.integers(1,999),st.integers(1,100),st.integers(1,10))
    def test_reverse_dcf_does_not_change_when_units_scale_together(self,rev,shares,scale):
        def value(n):
            return diagnostics.dcf_detail(rev*n,shares*n,.12,.14,.03,.08,.02)['value']
        self.assertAlmostEqual(value(1),value(scale))

    @given(codes)
    def test_model_rebuild_uses_latest_snapshot_without_legacy_price(self,code):
        stock=STOCKS[code]
        self.assertEqual(stock['date'],day)
        self.assertAlmostEqual(stock['price'],src['prices'][code][day.replace('-','')])
        annual=src['dividend_history']['companies'][code]
        cash=annual['cash_dividend'][str(annual['window'][-1])]
        self.assertAlmostEqual(stock['dps'],cash/stock['shares'])
        self.assertAlmostEqual(stock['div_yield'],cash/stock['market'])
        self.assertEqual(stock['full_rank'],1+sum((-s['score'],s['code'])<(-stock['score'],code) for s in STOCKS.values()))

    def test_annual_dividend_replay_all_companies(self):
        # 仅更新收盘时，年度底稿仍按生成当日的除息范围重放。
        published = src['dividend_history']
        cutoff = published['asof']
        self.assertLessEqual(cutoff, day)
        result = dividends.collect(MODEL, dict(asof=cutoff), cache, dividends.DEFAULT_RAW, cutoff, dry_run=True)
        self.assertEqual(result, published)

    @given(codes)
    def test_published_period_matches_last_disclosed_statements(self, code):
        dates = notices.get(code, {})
        tables = [history.table_cache(cache, code, name) for name in ('benefit','cash','debt')]
        period = screen_latest.latest_disclosed(tables, dates, day)
        self.assertEqual(period, STOCKS[code]['period'])
        self.assertLessEqual(dates[period], day)

    @given(st.sampled_from([(7.65, 7.64, 44223990583, 46218671434, 335973000000),
                            (7.89, 7.72, 349983033873, 370058316179, 2896643000000),
                            (9.04, 8.90, 356406257089, 366954780293, 4005808000000)]),
           st.booleans(), st.integers(101, 400))
    @settings(max_examples=15)
    def test_lagged_pb_and_independent_release_checks(self, case, repeated, impact):
        # 旧股本、已生效股本、报告期普通股权益均为原始股或元。模拟走势滞后和末点重复。
        previous, close, old, new, equity = case
        period, anchor, end = '2026-09-30', '2026-12-30', '2026-12-31'
        code = '600001.SH'
        old_n, new_n = round(old,-6), round(new,-6)
        source = dict(prices={code:{'20261230':previous,'20261231':close}},
                      shares={code:{period:old_n,'2026-12-29':new_n}})
        base, peer = previous*old/equity, close*new/equity
        stock = dict(code=code,name='样本',sector='银行',period=period,notice='2026-10-31',
                     bps=equity/new_n,shares=new_n/1e8,price=close,market=close*new_n/1e8,
                     parent=close*new/1e9,pe=10,em_pe=10,em_pb=peer)
        def fetch(session, symbol, metric):
            value = base if metric=='pb' else 9
            points = [('20261228',value/2),('20261230',value)]
            if repeated or metric=='pe':
                points.append(('20261231',value if metric=='pb' else 10))
            data = dict(latest=dict(value=points[-1][1],quantile=100,thirty=1,seventy=2),
                        trend_list=[dict(date=t,value=v,industry=1) for t,v in points])
            payload = dict(status_code=0,data=data)
            return json.dumps(payload).encode(),payload
        with patch.object(ths,'request_payload',side_effect=fetch):
            official,_,_=daily.update_official_snapshot(dict(stocks=[stock]),dict(source={},definition={}),
                                                         source,end,None,Path('.'),delay=0)
        entry = official['stocks'][code]
        self.assertEqual(entry['pe']['value'],10)
        stock['pb'] = entry['pb']['value']
        self.assertLess(abs(stock['pb']/peer-1),.00001)
        self.assertGreater(abs(base*close/previous/peer-1),.01)
        self.assertEqual(entry['pb']['observations'],3)
        row = dict(SECUCODE=code,CLOSE_PRICE=close,TRADE_DATE=end,TOTAL_SHARES=new,
                   TOTAL_MARKET_CAP=close*new,PE_TTM=10,PB_MRQ=peer,
                   disclosure=dict(SECURITY_CODE=code[:6],REPORTDATE=period,NOTICE_DATE=stock['notice']))
        external = dict(asof=end,rows={code:row},ths_shares={code:dict(effective='2026-12-29',shares=new_n)})
        notes, reason = controls.reconcile(stock,external,official,end)
        self.assertEqual(reason,'')
        self.assertEqual(notes['PB MRQ股本续算']['after'],new_n)
        self.assertEqual(notes['PB MRQ同花顺/东财']['tolerance'],.01)
        self.assertTrue(controls.reconcile(stock,dict(external,ths_shares={}),official,end)[1])
        row['PB_MRQ'] = stock['em_pb'] = peer*(1-impact/10000)
        self.assertIn('PB MRQ同花顺/东财',controls.reconcile(stock,external,official,end)[1])

    def test_daily_official_replay_all_cached_symbols(self):
        ref=read('同花顺估值分位.json')
        def local(session,code,metric):
            raw=gzip.decompress((daily.DEFAULT_CACHE/f'{code}-{metric}.json.gz').read_bytes())
            return raw,json.loads(raw)
        with requests.Session() as session,patch.object(ths,'request_payload',side_effect=local):
            output,pending,info=daily.update_official_snapshot(MODEL,ref,src,day,session,daily.DEFAULT_CACHE,workers=4,delay=0)
        self.assertEqual(len(pending),len(STOCKS)*2)
        self.assertEqual(output['stocks'],ref['stocks'])
        self.assertEqual(len(info['extended']),ref['source'].get('extended_metric_count',0))
