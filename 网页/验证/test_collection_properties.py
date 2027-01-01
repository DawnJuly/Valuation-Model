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
import collect_kline as kl
import ex_rights
import turnover
import pdf_validation as pdf
import ths_valuation_percentiles as ths
import update_daily_market as daily
import cross_listing as ah
import collect_market_checks as checks
import validate_valuation_percentiles_em as em
from market_batch import fetch_ordered
from screen_latest import verify_quotes, latest_disclosed

positive=st.integers(1,9999)
year=st.integers(2016,2025)
company=reports.Company('600001.SH','样本甲','有色金属')
day='2026-12-24'


class CollectionProperties(unittest.TestCase):
    @given(st.integers(0,3), st.sampled_from([502,503,504,429,400,None]))
    def test_market_retry_is_bounded_and_never_bypasses_an_invalid_response(self, failures, status):
        session, reply = Mock(), Mock()
        reply.json.return_value = dict(success=True, result=dict(pages=1, count=1, data=[{}]))
        error = requests.Timeout() if status is None else requests.HTTPError(response=Mock(status_code=status))
        session.get.side_effect = [error]*failures + [reply]
        attempts = 3 if status in (None,502,503,504) else 1
        with patch.object(checks.time,'sleep') as delay:
            if failures < attempts:
                self.assertEqual(checks.request_rows(session),[{}])
            else:
                with self.assertRaises(type(error)):
                    checks.request_rows(session)
            self.assertEqual(session.get.call_count,min(failures+1,attempts))
            self.assertEqual(delay.call_count,session.get.call_count-1)

    @given(positive)
    def test_ambiguous_share_counts_do_not_contaminate_other_issuers(self, n):
        bad, good = '600000.SH','600001.SH'
        def page(*values):
            body = '总股本'+''.join(f'<tr><td>{day}</td><td>变动</td><td>{v}万</td></tr>' for v in values)
            return Mock(content=body.encode('gb18030'))
        session = Mock()
        session.get.side_effect = [page(n,n+1),page(n)]
        source = dict(asof=day, shares={bad:{},good:{}})
        result = checks.refresh_shares(session,source,workers=1,delay=0)
        self.assertEqual(set(result['share_errors']),{bad})
        self.assertIsNone(result['ths_shares'][bad])
        self.assertEqual(source['shares'],{bad:{},good:{day:n*10000}})

    @given(positive, st.permutations([0,1,2,3]), st.booleans())
    def test_disclosures_ignore_order_and_future_corrections(self, amount, order, conflict):
        code = '600000.SH'
        def entry(stamp, value):
            return dict(SECURITY_CODE=code[:6], REPORTDATE='2026-09-30', NOTICE_DATE=stamp, PARENT_NETPROFIT=value)
        rows = [entry('2026-10-01',amount), entry(day,amount+1), entry('2026-12-25',amount+2),
                entry(day,amount+1+conflict)]
        result = checks.disclosures([rows[i] for i in order], [code], day)
        self.assertEqual(result[code[:6]], None if conflict else rows[1])
        with self.assertRaises(ValueError):
            checks.disclosures(rows, ['600001.SH'], day)

    @given(st.integers(1,100), st.sampled_from(['count','pages','success']))
    def test_incomplete_market_batches_are_rejected(self, count, key):
        reply = Mock()
        body = dict(success=True, result=dict(pages=1, count=count, data=[{}]*count))
        reply.json.return_value = body
        self.assertEqual(len(checks.checked_rows(reply)), count)
        if key == 'success':
            body[key] = False
        else:
            body['result'][key] += 1
        with self.assertRaises(ValueError):
            checks.checked_rows(reply)

    @given(positive, st.booleans(), st.sampled_from([('亿',100000000), ('万',10000), ('',1)]))
    def test_equity_date_and_units_ignore_invalid_rows(self, shares, reverse, unit):
        rows = [('2024-02-01',str(shares)+unit[0]), ('2024-03-01','2亿'), ('2024-01-11','100'),
                ('2024-02-31','1万'), ('2024-02-04','1..2万'), ('2024-02-05','0')]
        def parse(items):
            return checks.shares_on_day('总股本'+''.join(
                f'<tr><td>{d}</td><td>变动</td><td>{n}</td></tr>' for d,n in items), '2024-02-29')
        self.assertEqual(parse(rows[::-1] if reverse else rows), ('2024-02-01', shares*unit[1]))
        with self.assertRaises(ValueError):
            parse(rows + [('2024-02-01',str(shares+1)+unit[0])])

    @given(positive, st.sampled_from(['code','market','duplicate','date','invalid']))
    def test_wrong_security_or_ambiguous_quotes_never_confirm_a_close(self, price, fault):
        line = f'{day},0,{price}'
        data = dict(code='600000',market=1,klines=[line])
        if fault in ('code','market'):
            data[fault] = '000001'
        else:
            data['klines'] = {'duplicate':[line,line], 'date':['1999-12-31,0,1'], 'invalid':[None]}[fault]
        reply, session = Mock(), Mock()
        reply.json.return_value = dict(data=data)
        fields = ['']*33
        fields[3],fields[30] = str(price),day
        wrong = Mock(text='var hq_str_sz600000="' + ','.join(fields) + '";')
        session.get.side_effect = [requests.ConnectionError(),reply,wrong]
        row = verify_quotes(session, ['600000.SH'], day, {'600000':dict(price=price)}, delay=0)['600000']
        self.assertFalse(row['quote_verified'])
        self.assertIsNone(row['eastmoney_close'])
        self.assertNotIn('sina_close',row)

    @given(st.integers(60,130), st.integers(-400,400))
    @example(100, -300)
    @example(100, 300)
    @example(100, 299)
    @example(100, -299)
    def test_fx_tolerance_is_strict_and_symmetric(self, cents, bp):
        reference = Decimal(cents)/100
        actual = reference * (1 + Decimal(bp)/10000)
        if abs(bp) < 300:
            self.assertEqual(ah.check_fx(actual, reference), float(actual))
        else:
            with self.assertRaises(ValueError):
                ah.check_fx(actual, reference)

    @given(st.sampled_from([requests.ReadTimeout, requests.ConnectTimeout, TimeoutError,
                           requests.HTTPError, ValueError, RuntimeError]), st.sampled_from(['pe','pb']))
    def test_official_failure_is_not_an_empty_trend(self, kind, metric):
        code = '600000.SH'
        stock = dict(code=code, name='样本', sector='测试')
        payload = dict(status_code=0, data=dict(latest=dict(value=2,quantile=100,thirty=1,seventy=2),
            trend_list=[dict(date='20261223', value=1), dict(date='20261224', value=2, industry=2)]))
        def fetch(client, symbol, key):
            if key == metric:
                raise kind('测试故障')
            return json.dumps(payload).encode(),payload
        with patch.object(ths, 'request_payload', side_effect=fetch):
            result, pending, _ = daily.update_official_snapshot(dict(stocks=[stock]), dict(source={},definition={}),
                dict(prices={code:{}}),day,None,Path('.'),delay=0)
        row = result['stocks'][code][metric]
        missing = metric == 'pe' and issubclass(kind,(requests.Timeout, TimeoutError))
        self.assertEqual(row['missing'],missing)
        self.assertEqual(result['coverage']['missing_metric_count'],int(missing))
        self.assertEqual(row['error'] is None, missing)
        cached = json.loads(gzip.decompress(dict(pending)[Path(f'{code}-{metric}.json.gz')]))
        self.assertIn('测试故障',cached['error'])
        if missing:
            self.assertIn('超时',row['missing_reason'])
            self.assertTrue(ths.normalize_metric(cached,code,metric,day,None)['missing'])
            self.assertEqual(result['stocks'][code]['pb']['value'],2)

    def test_mixed_retry_errors_do_not_hide_a_malformed_reply(self):
        client = Mock()
        client.get.side_effect = [requests.ConnectTimeout(), ValueError('无效响应'), requests.ReadTimeout()]
        with patch.object(ths.time,'sleep'), self.assertRaisesRegex(RuntimeError,'连接超时.*无效响应.*读取超时'):
            ths.request_payload(client,'600000.SH','pe')
        client.get.side_effect = requests.ReadTimeout()
        with patch.object(ths.time,'sleep'), self.assertRaisesRegex(requests.Timeout,'3/3 读取超时'):
            ths.request_payload(client,'600000.SH','pe')

    def test_incomplete_or_contradictory_pe_is_not_a_timeout(self):
        code = '600000.SH'
        stock = dict(code=code, name='样本', sector='测试')
        empty = dict(value=None, date='20261224')
        for data, expected in [
            ({}, False),
            (dict(trend_list=[]), True),
            (dict(trend_list=[],latest=dict(value=10)), False),
            (dict(trend_list=[empty],latest=dict(value=None)), True),
            (dict(trend_list=[empty],latest=dict(value=10)), False),
            (dict(trend_list=[dict(value=True,date='20261223'),empty],latest=dict(value=None)), False),
            (dict(trend_list=[dict(value=5,date='20261301'),empty],latest=dict(value=None)), False),
        ]:
            payload = dict(status_code=0, data=data)
            with self.subTest(data=data), patch.object(ths, 'request_payload',return_value=(b'{}',payload)):
                result, _, _ = daily.update_official_snapshot(dict(stocks=[stock]),dict(source={},definition={}),
                    dict(prices={code:{}}),day,None,Path('.'),delay=0)
                row = result['stocks'][code]['pe']
                self.assertEqual(row['missing'],expected)
                self.assertEqual(row['error'] is None,expected)

    @given(st.integers(1, 200), st.integers(1, 50), positive, positive, st.booleans())
    def test_pb_extension_applies_share_change_once(self, count, issue, first, last, repeated):
        period, anchor, end = '2025-12-31','2026-03-25','2026-03-26'
        stock = dict(code='600001.SH',name='样本',sector='银行',period=period,notice='2026-03-20',
                     bps=10,shares=count)
        # 生成已登记但估值走势尚未切换股本的情形。股本的存档顺序不影响采用日。
        code = stock['code']
        source = dict(asof=end,shares={code:{'2026-03-27':1e12,period:count*1e8}},
                      prices={code:{'20260325':first,'20260326':last}})
        event = dict(effective='2026-03-24',shares=(count+issue)*1e8)
        with patch.object(checks,'fetch_shares',return_value=(code,event)):
            self.assertEqual(checks.refresh_shares(None,source,workers=1,delay=0)['ths_shares'][code],event)
        base = first / 10
        target = last * (count+issue) / (10*count)
        series = [('2026-03-23',base/2),(anchor,base)]
        if repeated:
            series.append((end,base))
        record = dict(value=base,quantile_points=100,observations=len(series),sample_end=series[-1][0])
        prices, stamps = source['prices'][code], source['shares'][code]
        change = daily.pb_share_change(stock,stamps,anchor,base,first,end)
        self.assertIsNotNone(change)
        payload = dict(data=dict(trend_list=[{} for _ in series]))
        out = daily.extend_official_record(record,payload,prices,end,history=series,change=change)
        out = daily.align_terminal(out,payload,series,prices,end,change=change)
        self.assertAlmostEqual(out['value'],target,places=8)
        self.assertEqual(out['observations'],3)
        self.assertAlmostEqual(out['quantile_points'],float(daily.server_quantile([base/2,base,target],target)))
        self.assertIsNone(daily.pb_share_change(stock,stamps,anchor,base*(count+issue)/count,first,end))
        self.assertIsNone(daily.pb_share_change(stock,stamps,anchor,base*.8,first,end))
        self.assertIsNone(daily.pb_share_change(dict(stock,notice=end),stamps,anchor,base,first,end))
        self.assertIsNone(daily.pb_share_change(stock,dict(stamps,**{'2026-03-22':count*1.001e8}),anchor,base,first,end))

    @given(st.integers(1,250),st.booleans())
    @settings(max_examples=10)
    def test_full_close_refreshes_fx_without_rewriting_history(self, bp, partial):
        rate = 1+bp/10000
        codes = ['600001.SH','600002.SH']
        earlier = '2026-11-30'
        model = dict(asof=day,stocks=[dict(code=c,name=c) for c in codes],
                     history=[(c,None,t,10) for c in codes for t in (earlier,day)])
        def quotes(url,params):
            symbol,kind,_,stop,*_ = params['param'].split(',')
            return {'data':{symbol:{kind:[[stop,0,12,0,0,1]],'qt':{symbol:[None,'港股']}}}}
        with TemporaryDirectory() as folder, patch.object(ah,'FILE',Path(folder)/'pairs.csv'), patch.object(
                ah,'PAIRS',{'600001':'00001','600002':'00002'}),patch.object(ah,'fx_reference',return_value=1),patch.object(
                ah,'fx_rates',return_value={day:{'CNY':rate},earlier:{'CNY':1.01}}),patch.object(ah,'request',side_effect=quotes):
            ah.FILE.write_text('A代码,港股代码,A简称,港股简称,日期,A股元,港股港元,元每港元\n'+''.join(
                f'{c},0000{i},样本,样本,{t},10,12,{v}\n' for i,c in enumerate(codes,1)
                for t,v in [(earlier,.94),(day,1)]),encoding='utf8')
            ah.collect(model,['600001'] if partial else None)
            rows = list(ah.observations())
            self.assertEqual(len(rows),4)
            for row,_,_,used,_ in rows:
                self.assertEqual(used,.94 if row['日期']==earlier else (1 if partial else rate))

    def test_same_day_fx_checked_during_scoring_and_reporting(self):
        code = '600000.SH'
        model = dict(asof=day,stocks=[dict(code=code,name='样本',price=10)])
        with TemporaryDirectory() as folder, patch.object(ah,'DATA',Path(folder)), patch.object(
                ah,'FILE',Path(folder)/'pairs.csv'):
            (ah.DATA/'行情股本与分红.json').write_text(json.dumps(dict(asof=day,
                fx_reference=dict(asof=day,cny_per_hkd=1))),encoding='utf8')
            for rate in [.97,.97001,1.02999,1.03]:
                ah.FILE.write_text('A代码,港股代码,A简称,港股简称,日期,A股元,港股港元,元每港元\n'
                    f'{code},00001,样本,样本,{day},10,11,{rate}\n',encoding='utf8')
                if rate in (.97,1.03):
                    for fn in (ah.current_spreads,ah.snapshot):
                        with self.assertRaisesRegex(ValueError,'3%'):
                            fn(model)
                else:
                    self.assertEqual(ah.snapshot(model)[0][7],rate)
                    self.assertAlmostEqual(ah.current_spreads(model)[code],10/(11*rate)-1)

    @given(positive,positive,positive)
    def test_repeated_terminal_is_replaced_once_and_respects_equal_prices(self,previous,close,base):
        end='2025-03-04'
        series=[('2025-02-28',1),('2025-03-03',base),(end,base)]
        payload={'data':{'trend_list':[{}]*3}}
        raw=dict(value=base,quantile_points=100,observations=3)
        output=daily.align_terminal(raw,payload,series,{'20250303':previous,'20250304':close},end)
        self.assertEqual(output['observations'],3)
        self.assertAlmostEqual(output['value'],base*close/previous,places=6)
        self.assertEqual(raw['value'],base)
        changed=series[:-1]+[(end,base+1)]
        self.assertIs(daily.align_terminal(raw,payload,changed,{},end),raw)

    @given(st.sampled_from(['600066.SH','000651.SZ']),st.integers(11,98))
    @settings(max_examples=10,deadline=None)
    def test_cache_validity_follows_bytes_reference_and_receipt(self, code, high):
        stock=dict(code=code,date=day,price=10,monthly={day:10})
        series=dict(code=code,bars=[[day,10,high,9,10,100]],amounts={day:[100000,'ths']})
        with TemporaryDirectory() as tmp, patch.object(kl,'CACHE',Path(tmp)):
            first={}
            kl.save(series)
            self.assertEqual(dict(kl.sync(None,[stock],first)),{code:1})
            self.assertEqual(first,{code:day})
            with patch.object(kl,'cached_series',side_effect=AssertionError):
                self.assertEqual(dict(kl.sync(None,[stock],first)),{code:1})
                self.assertEqual(first,{code:day})
            series['bars'][0][2]+=1
            kl.save(series)
            with patch.object(kl,'cached_series',wraps=kl.cached_series) as parse:
                self.assertEqual(dict(kl.sync(None,[stock])),{code:1})
                (kl.CACHE/kl.INDEX).write_bytes(b'broken')
                self.assertEqual(dict(kl.sync(None,[stock])),{code:1})
                with requests.Session() as client, patch.object(kl,'collect',return_value=(code,'月价冲突')) as fetch:
                    self.assertEqual(dict(kl.sync(client,[dict(stock,monthly={day:9})])),{code:'月价冲突'})
                    fetch.assert_called_once()
                self.assertEqual(parse.call_count,3)
                self.assertNotIn(code,kl.read_index())

    @given(positive,positive)
    def test_ex_rights_cross_check_and_cutoff(self, first, factor):
        day='2021-06-30'
        event='2021-06-25'
        def source(pairs):
            return {k:'var sz000001'+k+'='+json.dumps(dict(total=len(pairs),data=[
                dict(d=stamp,f=n if k=='hfq' else 1/n) for stamp,n in pairs])) for k in ('qfq','hfq')}
        samples=[('2022-01-01',2*factor),(event,factor),('2000-01-01',first)]
        args=('sz000001',day,'2020-01-01',[event])
        raw=source(samples)
        self.assertEqual(ex_rights.factors(*args,raw),[['2000-01-01',first],[event,factor]])
        for faulty in (source(samples[::2]),source(samples[::-1]),
                       dict(raw,qfq=raw['qfq'].replace('sz000001','sz000002')),
                       dict(raw,hfq=source([samples[0],(event,2*factor),samples[-1]])['hfq'])):
            with self.assertRaises(ValueError):
                ex_rights.factors(*args,faulty)

    def test_ex_rights_cache_faults_are_local(self):
        codes=['000001.SZ','000002.SZ']
        fixture=dict(asof=day,stocks=[dict(code=code,price=10,date=day) for code in codes])
        first_days=dict.fromkeys(codes,'2026-01-02')
        dividends={code:[dict(date=day)] for code in codes}
        good=dict(price=10,events=[day],factors=[['2025-01-01',1],[day,2]])
        with TemporaryDirectory() as tmp, requests.Session() as client:
            path=Path(tmp)/ex_rights.NAME
            for bad in (None,dict(good,price=11),dict(good,factors=[['2025-01-01',1]]),
                        dict(good,factors=[['2025-01-01',1],[day,0]]),
                        dict(good,factors=[*good['factors'],['2031-01-01',3]])):
                path.write_bytes(gzip.compress(json.dumps(dict(asof=day,rows=dict(zip(codes,[good,bad])))).encode()))
                with patch.object(ex_rights,'load_factors',return_value=(codes[1],None,'unavailable')) as load, patch('builtins.print'):
                    self.assertEqual(ex_rights.publish(client,Path(tmp),fixture,first_days,dividends),1)
                    load.assert_called_once()
                    self.assertEqual(load.call_args.args[1][0],codes[1])
                rows=json.loads(gzip.decompress(path.read_bytes()))['rows']
                self.assertEqual(rows[codes[0]],good)
                self.assertNotIn('factors',rows[codes[1]])
            for damaged in (gzip.compress(b'[]'),b'not gzip',gzip.compress(b'{"rows":4}')):
                path.write_bytes(damaged)
                self.assertEqual(ex_rights.cached_rows(path,day),{})

    def test_ex_rights_reproduces_snapshot_without_network(self):
        model=json.loads((ROOT/'模型/数据/model.json').read_bytes())
        dividends=json.loads((ROOT/'模型/数据/行情股本与分红.json').read_bytes())['dividends']
        with TemporaryDirectory() as tmp, patch.object(ex_rights,'load_factors',side_effect=AssertionError('network')):
            path=Path(tmp)/ex_rights.NAME
            path.write_bytes((kl.CACHE/ex_rights.NAME).read_bytes())
            expected=json.loads(gzip.decompress(path.read_bytes()))
            first_days={s['code']:kl.cached_series(s['code'])['bars'][0][0] for s in model['stocks']}
            self.assertEqual(ex_rights.publish(None,Path(tmp),model,first_days,dividends),len(model['stocks']))
            self.assertEqual(json.loads(gzip.decompress(path.read_bytes())),expected)

    @given(positive,positive,st.integers(0,10**10))
    def test_daily_bars_require_real_bounds_and_matching_close(self,x,y,volume):
        row = dict(day=day,open=x,close=y,high=max(x,y),low=min(x,y),volume=volume)
        future = dict(row,day='2026-12-25')
        self.assertEqual(kl.normalize([row,future],day,y),[[day,x,max(x,y),min(x,y),y,volume]])
        for rows in ([future],[row,row],[dict(row,high=max(x,y)-1)],[dict(row,low=min(x,y)+1)],
                     [dict(row,volume=-1)],[dict(row,volume=1.2)],[dict(row,open=math.nan)],[dict(row,high=math.inf)]):
            with self.assertRaises(ValueError):
                kl.normalize(rows,day,y)
        with self.assertRaises(ValueError):
            kl.normalize([row],day,y+1)

    @given(positive, st.integers(1,9), st.booleans())
    def test_historical_close_requires_independent_confirmation(self, close, delta, confirmed):
        stamp = '2017-02-28'
        row = [stamp, close, close+10, close, close+delta, 123]
        entry = dict(bars=[row])
        quote = [stamp, str(close), str(close if confirmed else close+1), str(close+10), str(close), '1']
        with patch.object(kl,'kline_days',return_value=[quote]):
            if confirmed:
                kl.reconcile(None,'sh600066',entry,{stamp:close})
                self.assertEqual(row[4],close)
                self.assertEqual(entry['checks'][stamp]['sina_close'],close+delta)
                self.assertEqual(entry['checks'][stamp]['tencent_day'],quote)
            else:
                with self.assertRaises(ValueError):
                    kl.reconcile(None,'sh600066',entry,{stamp:close})
                self.assertEqual(row[4],close+delta)

    @settings(max_examples=8)
    @given(positive,st.integers(1,5))
    def test_truncated_daily_feed_keeps_previous_history(self, price, volume):
        client = Mock()
        stock = dict(code='600018.SH',date=day,price=price)
        today = dict(day=day,open=price,high=price,low=price,close=price,volume=volume)
        prior = dict(today,day='2026-12-23')
        with TemporaryDirectory() as tmp, patch.object(kl,'CACHE',Path(tmp)):
            client.get.return_value.json.return_value = [prior]
            self.assertEqual(kl.collect(client,dict(stock,date=prior['day'],
                             chart_quote=[prior['day'],volume,price*volume]))[1], 1)
            path = Path(tmp)/'600018.SH.json.gz'
            before = path.read_bytes()
            client.get.return_value.json.return_value = [today]
            self.assertIsInstance(kl.collect(client,stock)[1],str)
            self.assertEqual(path.read_bytes(),before)

    def test_broken_chart_cache_is_refetched_even_when_last_day_matches(self):
        code = '600018.SH'
        stock = dict(code=code,date=day,price=10,monthly={day:10},chart_quote=[day,100,'999.50'])
        client = Mock()
        with TemporaryDirectory() as tmp, patch.object(kl,'CACHE',Path(tmp)):
            path = Path(tmp)/(code+'.json.gz')
            bad = [[day,10,9,8,10,100]]
            path.write_bytes(gzip.compress(json.dumps(dict(code=code,bars=bad)).encode()))
            client.get.return_value.json.return_value = [dict(day=day,open=10,high=11,low=8,close=10,volume=100)]
            self.assertEqual(kl.collect(client,stock),(code,1))
            self.assertEqual(client.get.call_count,1)
            self.assertEqual(kl.cached_series(code)['bars'][0][2],11)
            self.assertEqual(kl.cached_series(code)['amounts'][day], [99950,'ths'])

    @given(positive,st.integers(1,10**9))
    def test_amount_units_and_rejection_of_bad_source_data(self, price, shares):
        series = dict(bars=[[day,price,price,price,price,shares]])
        for row in [['2001-12-03',shares,price*shares],[day,shares,-1],[day,shares,0],
                    [day,shares,'NaN'],[day,shares,'Infinity'],[day,shares+101,price*shares],
                    [day,shares,price*shares+price*100+200]]:
            turnover.merge(series,'ths',[row])
            self.assertIn(day,turnover.pending(series))
        turnover.merge(series,'ths',[[day,shares,price*shares]])
        self.assertEqual(series['amounts'][day], [price*shares*100, 'ths'])
        self.assertFalse(turnover.pending(series))

    def test_sohu_wan_yuan_and_lots_are_converted_once(self):
        packet = dict(status=0,code='cn_600018',hq=[[day,11,11,0,0,10,12,'104213','11524.77']])
        content = ('historySearchHandler('+json.dumps([packet])+')').encode()
        series = dict(bars=[[day,11,12,10,11,10421300]])
        turnover.merge(series,'sohu',turnover.sohu_rows(content,'600018.SH'))
        self.assertEqual(series['amounts'][day], [11524770000,'sohu'])
        with self.assertRaises(ValueError):
            list(turnover.sohu_rows(content,'600900.SH'))
        with self.assertRaises(ValueError):
            list(turnover.bao_rows([[day,'sh.600018','1','10']],'600900.SH'))

    @given(st.booleans(),st.booleans(),st.booleans())
    def test_volume_outlier_requires_amount_and_independent_quote(self, same_amount, same_ohlc, same_lots):
        d = '2000-02-14'
        series = dict(bars=[[d,21,21.96,20.58,21.96,99954000]])
        row = [d,21,21.96,21.96 if same_ohlc else 22,20.58,'99954.24' if same_lots else '99954']
        turnover.verify_volume(series,[(d,'9995424','216188765')],
              {d:(99954000,216188765 if same_amount else 216188764)},lambda _: [row])
        if same_amount and same_ohlc and same_lots:
            self.assertEqual(series['bars'][0][5],9995424)
            self.assertEqual(series['amounts'][d],[21618876500,'bao'])
            self.assertEqual(series['volume_checks'][d]['sina_volume'],99954000)
        else:
            self.assertEqual(series['bars'][0][5],99954000)
            self.assertNotIn('amounts',series)

    def test_missing_turnover_does_not_replace_the_candle_or_fake_turnover(self):
        client = Mock()
        client.get.side_effect = requests.ConnectionError('offline')
        series = dict(code='600018.SH',bars=[[day,10,11,9,10,200]])
        turnover.supplement(client,series,None)
        self.assertEqual(list(turnover.pending(series)),[day])
        self.assertEqual(series['bars'][0][4],10)

    def test_chart_cache_overlap_and_failure_isolation(self):
        client = Mock()
        stock = dict(code='600018.SH',date=day,price=10,chart_quote=[day,100,'999.50'])
        prior = dict(day='2026-12-23',open=9,high=11,low=8,close=9,volume=100)
        today = dict(prior,day=day,close=10)
        with TemporaryDirectory() as tmp, patch.object(kl,'CACHE',Path(tmp)):
            path = Path(tmp)/'600018.SH.json.gz'
            client.get.return_value.json.return_value = [prior]
            self.assertEqual(kl.collect(client,dict(stock,date=prior['day'],price=9,chart_quote=[prior['day'],100,900]))[1],1)
            saved = path.read_bytes()
            self.assertIsInstance(kl.collect(client,stock)[1],str)
            self.assertEqual(path.read_bytes(),saved)
            client.get.return_value.json.return_value = [prior,today]
            self.assertEqual(kl.collect(client,stock)[1],2)
            self.assertEqual(client.get.call_args.kwargs['params']['datalen'],100)
            client.get.reset_mock()
            self.assertEqual(kl.collect(client,stock)[1],2)
            client.get.assert_not_called()

    @given(st.integers(2016,2032), st.integers(0,2), st.integers(-1,1))
    def test_statement_requires_disclosure_by_cutoff(self, year, index, offset):
        prior, current = f'{year}-06-30', f'{year}-09-30'
        end = date(year,10,30)
        stamp = (end+timedelta(days=offset)).isoformat()
        dates = {prior:f'{year}-08-20'}
        tables = [{prior:{},current:{}} for _ in range(3)]
        self.assertEqual(latest_disclosed(tables, dates, end.isoformat()), prior)
        dates[current] = stamp
        self.assertEqual(latest_disclosed(tables, dates, end.isoformat()), current if offset<=0 else prior)
        tables[index][current]['NOTICE_DATE'] = f'{year}-10-31'
        self.assertEqual(latest_disclosed(tables, dates, end.isoformat()), prior)
        self.assertIsNone(latest_disclosed(tables, {}, end.isoformat()))

    @given(positive, st.booleans(), st.booleans())
    def test_daily_proof_keeps_only_observed_closes(self, price, ths, sina):
        code = '600000.SH'
        session = Mock()
        quoted = price + .003 if ths else price
        primary = Mock(text='response(' + json.dumps({'hs_600000': {'1':'20261224', '11':quoted, '13':500, '19':'5010.00'}}) + ')')
        em_quote = Mock()
        em_quote.json.return_value = {'data':{'code':'600000','market':1,'klines':[f'{day},0,{price}']}}
        fields = [''] * 33
        fields[3], fields[30] = str(price), day
        reply = Mock(text='var hq_str_sh600000="' + ','.join(fields) + '";')
        session.get.side_effect = [primary if ths else requests.ConnectionError(), em_quote,
                                   reply if sina else requests.ConnectionError()]
        source = dict(asof=day, prices={code:{'20261224':quoted}}, shares={code:{day:1}},
                      dividends={code:[]}, sina_confirmed={code:0})
        with (patch.object(daily, 'quotes', return_value={'600000':dict(price=price)}),
              patch.object(daily, 'pboc_rate', return_value=.9)):
            result, info = daily.update_market_snapshot(dict(stocks=[dict(code=code,name='测试')]),
                                                     source, day, session, delay=0)
        self.assertEqual(info['quotes']['600000'].get('ths_trading'), [day,500,'5010.00'] if ths else None)
        self.assertEqual(result['sina_confirmed'], {code:price} if sina else {})
        self.assertEqual(result['tencent_confirmed'], {code:price})
        self.assertEqual(result['eastmoney_confirmed'], {code:price})
        self.assertEqual(source['sina_confirmed'], {code:0})

    @given(positive, st.booleans())
    def test_corrupt_primary_or_verification_prices_cannot_decide_the_close(self, price, malformed):
        session = Mock()
        primary = Mock(text='response(' + json.dumps({'hs_600000': {'1':'20261224', '11':True}}) + ')')
        em_quote = Mock()
        em_quote.json.return_value = {'data':{'code':'600000','market':1,'klines':[day+',0' if malformed else f'{day},0,{price+1}']}}
        session.get.side_effect = [primary, em_quote, requests.ConnectionError()]
        result = verify_quotes(session, ['600000.SH'], day, {'600000':dict(price=price)}, delay=0)
        self.assertIsNone(result['600000']['ths_close'])
        self.assertFalse(result['600000']['quote_verified'])

    @given(st.integers(2019,2025), st.integers(2,7), positive)
    def test_duplicate_distribution_rows_count_once(self, y, copies, cash):
        event = dict(ASSIGN_PROGRESS='实施分配', SECURITY_CODE='600000', PRETAX_BONUS_RMB=cash,
                     TOTAL_SHARES=1e8, EX_DIVIDEND_DATE=f'{y}-07-01', REPORT_DATE=f'{y}-06-30')
        second = dict(event, EX_DIVIDEND_DATE=f'{y}-12-01')
        years = list(range(y-4, y+1))
        profits = {f'{d}-12-31':100 for d in years}
        out = dividend.compute_company([event]*copies + [second], profits, day, years)
        self.assertAlmostEqual(out['dividend_5y'], 2*cash/10)

    @given(positive, positive, st.sampled_from(['TOTAL_SHARES', 'PRETAX_BONUS_RMB']))
    def test_conflicting_distribution_cannot_be_published(self, cash, shares, field):
        record = dict(ASSIGN_PROGRESS='实施分配', SECURITY_CODE='600000', PRETAX_BONUS_RMB=cash,
                      TOTAL_SHARES=shares, EX_DIVIDEND_DATE='2026-07-01', REPORT_DATE='2025-12-31')
        correction = {**record, field:record[field]+1}
        with self.assertRaisesRegex(ValueError, '冲突'):
            dividend.compute_company([record, correction], {}, day, list(range(2021,2026)))

    @settings(max_examples=8)
    @given(st.integers(1,999999))
    def test_dividend_cache_requires_requested_universe(self, n):
        missing = f'{n:06}.SH'
        with TemporaryDirectory() as temp:
            path = Path(temp)/'raw.gz'
            payload = dict(schema='eastmoney-sharebonus-raw/1', asof=day, rows=[],
                           query=dict(codes=['000000.SH'], start='2015-01-01', end=day))
            path.write_bytes(gzip.compress(json.dumps(payload).encode()))
            with self.assertRaises(ValueError):
                dividend._load_raw(path, [missing], day, False)

    @settings(max_examples=8)
    @given(st.integers(1,999999), st.booleans())
    def test_dividend_dry_run_leaves_cache_untouched(self, n, existing):
        with TemporaryDirectory() as temp:
            path = Path(temp)/'raw.gz'
            if existing:
                path.write_bytes(b'prior snapshot')
            code = f'{n:06}.SH'
            with (patch.object(dividend, 'fetch_rows', return_value=[]),
                  patch.object(dividend, '_benefit_profit', return_value={})):
                dividend.collect({'stocks':[dict(code=code)]}, dict(asof=day), temp, path, day,
                                 refresh=True, dry_run=True)
            self.assertEqual(path.read_bytes() if path.exists() else None, b'prior snapshot' if existing else None)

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
            return gzip.compress(json.dumps(dict(success=True,result=dict(data=[row],pages=1,count=1))).encode())
        def ref(v):
            return json.dumps(dict(name='企业',pe=dict(value=v,quantile_points=20),pb=dict(value=y,quantile_points=90)))
        self.assertEqual(json.loads(em.replay_entry(symbol,day,ref(x),pack(x)))['pe']['value'],x)
        for args in [(day,ref(x*2),pack(x)),(day,ref(x),pack(2*x))]:
            self.assertGreater(json.loads(em.replay_entry(symbol,*args))['pe']['relative_value_gap_vs_ths'],.0005)
        with self.assertRaises(ValueError): em.replay_entry(symbol,'2026-12-25',ref(x),pack(x))

    @given(st.integers(2,8))
    def test_slow_first_reply_does_not_idle_the_remaining_workers(self, n):
        from threading import Event
        advanced = Event()
        def fetch(client, i):
            if i == 0:
                self.assertTrue(advanced.wait(3))
            elif i == n:
                advanced.set()
            return i
        with requests.Session() as session:
            jobs = range(n*3)
            self.assertEqual(list(fetch_ordered(session,jobs,fetch,n)),list(jobs))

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
        item=dict(announcementTitle=f'样本甲：{y}年年度报告（{suffix}）',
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

class QuoteIntegrity(unittest.TestCase):
    @given(st.integers(1, 25), st.sampled_from(['2025-02-29', '2025-02-30', '2025-02-31']))
    def test_bad_batch_is_atomic(self, n, invalid):
        valid = [[f'2025-02-{i:02d}', 1, i] for i in range(1, n+1)]
        for bad in ([invalid,1,1], ['2025-02-28',1,False], ['2025-02-28',1,True],
                    ['2025-02-28',1,'nan'], ['2025-02-28',1,9], ['2025-02-28']):
            prices = {'A': {'20250228': 1.0}}
            with self.assertRaises(ValueError):
                daily.merge_kline_prices(prices, 'A', valid+[bad], '2025-02-01', '2025-03-01')
            self.assertEqual(prices, {'A': {'20250228': 1.0}})

    @given(st.integers(1,27))
    def test_partial_merge_is_never_visible_and_retry_is_idempotent(self, n):
        rows = [[f'2025-02-{i:02d}', 1, i] for i in range(1,n+1)]
        prices = {}
        args = ('2025-02-01', '2025-02-28')
        with self.assertRaises(ValueError):
            daily.merge_kline_prices(prices,'A',rows+[[rows[-1][0],1,n+1]],*args)
        self.assertEqual(prices,{})
        self.assertEqual(daily.merge_kline_prices(prices,'A',rows,*args),[x[0] for x in rows])
        self.assertEqual(daily.merge_kline_prices(prices,'A',rows,*args),[])

    @given(st.sampled_from(['open','close','high','low']), st.integers(1,100000))
    def test_kline_cannot_coerce_boolean_or_unsafe_volume(self, key, excess):
        row = dict(day='2025-01-01',open=1,close=1,high=1,low=1,volume=1)
        for changes in ({key:True}, {'volume':2**53-1+excess}):
            with self.assertRaises(ValueError):
                kl.normalize([dict(row,**changes)],row['day'],1)

    @given(positive,positive)
    def test_em_evidence_requires_complete_identified_calendar(self,x,y):
        symbol='600000.SH'
        row=dict(SECUCODE=symbol,TRADE_DATE='2025-03-01',PE_TTM=x,PB_MRQ=y)
        history=[dict(row, TRADE_DATE='2025-02-28'),row]
        def load(rows,success=True,pages=1,count=2):
            raw=json.dumps(dict(success=success,result=dict(data=rows,pages=pages,count=count))).encode()
            return em.replay_entry(symbol,'2025-03-01','{"name":"A"}',gzip.compress(raw))
        for data in [dict(success=False),dict(count=3),dict(pages=2)]:
            with self.assertRaises(ValueError):
                load(history,**data)
        for first in (dict(history[0],TRADE_DATE='2025-02-29'),{k:v for k,v in history[0].items() if k!='SECUCODE'}):
            with self.assertRaises(ValueError):
                load([first,row])

    @given(st.lists(positive,min_size=1,max_size=50))
    def test_em_definition_matches_empirical_cdf(self,values):
        from context import read
        definition=read('东方财富辅助估值分位.json')['definition']['percentile_fraction']
        self.assertIn('历史观测值不高于当前值',definition)
        self.assertEqual(em.percentile(values,values[-1]),(sum(v<=values[-1] for v in values)/len(values),len(values)))

    @given(st.lists(st.tuples(st.sampled_from(['银行','电力']),st.integers(1,50),st.integers(2016,2035)),
                    min_size=1,max_size=75))
    def test_archive_index_independent_of_order_and_duplicate_filings(self, items):
        from archive_readmes import index_lines
        rows=[{'行业':sector,'公司':f'公司{n}','证券代码':f'{n:06d}.SH','报告期':f'{year}-03-31'}
              for sector,n,year in items]
        lines=index_lines(rows)
        self.assertEqual(lines,index_lines(rows[::-1]+rows))
        for sector,n,year in items:
            line=next(s for s in lines if s.startswith('| '+sector+' |'))
            self.assertEqual(line.count(f'（{n:06d}.SH）'),1)

    @given(positive,positive,st.integers(1,25))
    def test_future_em_rows_cannot_change_an_exact_close(self,close,other,count):
        symbol='000001.SZ'
        day='2025-01-02'
        def row(d,value):
            return dict(SECUCODE=symbol,TRADE_DATE=f'2025-01-{d:02d}',PE_TTM=value,PB_MRQ=value)
        base=[row(1,other),row(2,close)]
        future=[row(i+3,other) for i in range(count)]
        def check(rows):
            return em.validated_entry(symbol,day,{'name':'甲'},rows)
        expected=check(base)
        self.assertEqual(check(base+future),expected)
        self.assertEqual(expected['pe']['observations'],2)
        self.assertEqual(expected['pe']['percentile_fraction'],(1+int(other<=close))/2)
        for wrong in (base[:1]+future,base+base[1:]+future,future+base):
            with self.assertRaises(ValueError):
                check(wrong)
