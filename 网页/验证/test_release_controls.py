"""跨股票、报告期和金额单位的发布性质，所有故障注入只使用内存或临时目录。"""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
import json
import math
from hypothesis import given, strategies as st, example

from context import DATA, MODEL, STOCKS, ROOT, read
import audit
import controls
import diagnostics
import history
import rebuild
import refresh_prices
from collect_dividend_history import annual_window, verified_events, compute_company
from screen_latest import latest_disclosed

day = MODEL['asof']
external = read('独立行情核对.json')
official = read('同花顺估值分位.json')
codes = st.sampled_from(sorted(STOCKS))
cache = ROOT/'采集/数据/采集缓存/finance/ths'


class ReleaseControls(TestCase):
    @given(st.lists(st.tuples(st.booleans(),st.booleans(),st.dates()),max_size=30))
    def test_sample_coverage_tracks_pe_and_pb_independently(self, rows):
        from generate_reports import sample_window, sample_note
        stocks=[]
        for pe,pb,stamp in rows:
            a,b = stamp.isoformat() if pe else None,stamp.isoformat() if pb else None
            row = dict(pe_pos=0 if pe else None,pb_pos=0 if pb else None,pe_start=a,pb_start=b,pe_n=int(pe),pb_n=int(pb))
            self.assertNotIn('None',sample_window(row))
            if pe!=pb:
                self.assertEqual(sample_window(row).split(' / '),[a or '—',b or '—'])
            stocks.append(row)
        for i,note in enumerate(sample_note(stocks).split('。')[:2]):
            dates = [r[2].isoformat() for r in rows if r[i]]
            if dates:
                self.assertIn(f'共 {len(dates)} 条',note)
                self.assertIn(f'最晚起点 {max(dates)}',note)
                self.assertIn(f'从 {min(dates)} 起算',note)
            else:
                self.assertIn('无可用分位',note)

    @given(st.lists(st.tuples(st.booleans(),st.booleans(),st.booleans()),max_size=49))
    def test_pool_text_is_bound_to_eligibility_and_available_percentiles(self, states):
        from generate_reports import pool_leaders, coverage_note, small
        rows = [dict(s,eligible=allowed and not hold,publication_hold='核对' if hold else '',
                     pe_pos=None if fallback else 0, pb_pos=0, pe_fallback=fallback)
                for s,(allowed,hold,fallback) in zip(STOCKS.values(),states)]
        chosen = [s for s in rows if s['eligible']]
        note = pool_leaders(chosen)
        self.assertEqual('前三名' in note, len(chosen)>=3)
        self.assertEqual('没有企业入选' in note, not chosen)
        self.assertNotIn('****',note)
        for i,s in enumerate(chosen):
            self.assertEqual(small(s) in note,i<3)
        text = coverage_note(rows)
        self.assertIn(f' {len(chosen)} 家符合研究池资格', text)
        self.assertIn(f'PE 分位可用 {sum(not a[2] for a in states)} 家', text)
        self.assertIn(f'PB 分位可用 {len(states)} 家', text)
        self.assertIn(f' {sum(f and not h for _,h,f in states)} 家采用东方财富',text)

    @given(codes,st.sampled_from(['TOTAL_SHARES','TOTAL_MARKET_CAP','PE_TTM','PB_MRQ']),
           st.sampled_from([.1,.5,1.1,2,10]))
    def test_independent_evidence_can_block_one_company(self, code, field, scale):
        original = STOCKS[code]
        self.assertFalse(controls.reconcile(original,external,official,day)[1])
        row = dict(external['rows'][code])
        row[field] *= scale
        bad = dict(external,rows={code:row})
        self.assertTrue(controls.reconcile(original,bad,official,day)[1])

    @given(codes,st.sampled_from(['trade','report','future','capital']))
    def test_period_precedes_tolerance(self, code, error):
        row = deepcopy(external['rows'][code])
        s = dict(STOCKS[code])
        if error=='trade':
            row['TRADE_DATE']='2000-01-01'
        if error=='report':
            row['disclosure']['REPORTDATE']='2000-01-01'
        if error=='future':
            s['notice']='2099-09-30'
        if error=='capital':
            s.update(shares=2*s['shares'],market=2*s['market'])
        self.assertTrue(controls.reconcile(s,dict(external,rows={code:row}),official,day)[1])

    @given(st.sampled_from(['div_yield','market','gross','ocf_per_share']),
           st.sampled_from([None,math.nan,math.inf,-math.inf,-1]))
    def test_screen_fails_closed_at_boundaries(self, field, bad):
        row = dict(sector='工业',div_yield=.03,market=500,gross=.25,ocf_per_share=0)
        self.assertEqual(controls.screen(row),([],[]))
        for v in (bad,math.nextafter(row[field],-math.inf)):
            self.assertTrue(any(controls.screen(dict(row,**{field:v}))))

    @given(st.sampled_from([s['code'] for s in STOCKS.values() if s.get('gross') is not None]),
           st.floats(min_value=.0001,max_value=.35,allow_nan=False))
    @example('601600.SH',.002)
    def test_cost_correction_invalidates_snapshot(self, code, delta):
        stock = STOCKS[code]
        pnl, debt, cash = [history.table_cache(cache,code,k) for k in ('benefit','debt','cash')]
        p = stock['period']
        changed = dict(pnl)
        changed[p] = dict(pnl[p])
        key = next(k for k in ('THS_operating_costs','THS_operating_cost') if pnl[p].get(k) is not None)
        changed[p][key] = float(changed[p][key])+stock['rev']*1e8*delta
        with self.assertRaisesRegex(ValueError, 'gross'):
            audit.audit_basis(stock,changed,debt,cash)

    @given(st.sampled_from(['global_rank','full_rank','rank','eligibility_reasons','eligible','selected']),
           st.integers(min_value=0,max_value=9999))
    def test_rank_or_reason_corruption_cannot_pass_replay(self,field,i):
        stocks=MODEL['stocks']
        index=i % len(stocks)
        row=stocks[index]
        new = (not row[field] if field in ('eligible','selected') else
               ['错误说明'] if field=='eligibility_reasons' else (row.get(field) or 0)+1)
        changed=list(stocks)
        changed[index]=dict(row,**{field:new})
        with self.assertRaisesRegex(ValueError,field):
            audit.verify_replay(dict(MODEL,stocks=changed),MODEL)

    def test_annual_dividend_rollup_reconciles_to_raw_events(self):
        source = read('行情股本与分红.json')
        code = next(s['code'] for s in MODEL['stocks'] if s['selected'])
        source['dividend_history']['companies'][code]['payout_avg'] += 0.125
        with self.assertRaisesRegex(ValueError,code):
            audit.verify_dividend_history(MODEL,source,cache)

    def test_recomputed_scores_cannot_hide_changed_source_factors(self):
        for field in ('pe_pos','factor13'):
            with self.subTest(field=field):
                fake=deepcopy(MODEL)
                first=min((s for s in fake['stocks'] if s['selected']),key=lambda s:s['global_rank'])
                first[field]=0 if first[field] else 1
                refresh_prices.update_prices_and_scores(fake,history.ago(history.date.fromisoformat(day),5).isoformat())
                with self.assertRaisesRegex(ValueError,'重算|重新计算|PE来源|分位'):
                    audit.audit(fake,cache)

    def test_moat_scores_in_snapshot_do_not_authorize_themselves(self):
        fake=deepcopy(MODEL)
        stock=next(s for s in fake['stocks'] if s.get('global_rank')==1)
        stock['moat_scores']=[0,0,0,0]
        with self.assertRaisesRegex(ValueError,'moat_scores'):
            audit.audit(fake,cache)
        from industry_valuation import attach_moat_inputs
        attach_moat_inputs(fake)
        self.assertEqual(stock['moat_scores'],STOCKS[stock['code']]['moat_scores'])

    def test_mutated_shares_cannot_write_workbook(self):
        with TemporaryDirectory() as temp:
            path=Path(temp)/'model.json'
            model=deepcopy(MODEL)
            s=next(s for s in model['stocks'] if s['code']=='600887.SH')
            s['shares']*=2
            s['market']*=2
            path.write_text(json.dumps(model),encoding='utf8')
            with self.assertRaisesRegex(ValueError,'600887.SH'):
                rebuild.build(path,Path(temp))
            self.assertFalse(list(Path(temp).glob('*.xlsx')))

    def test_empty_eligible_population_still_exports_reasons(self):
        bad=deepcopy(external)
        for row in bad['rows'].values():
            row['TOTAL_SHARES']*=2
        reader=Path.read_bytes
        def changed(path):
            return json.dumps(bad).encode() if path.name=='独立行情核对.json' else reader(path)
        model=deepcopy(MODEL)
        with TemporaryDirectory() as tmp,patch.object(Path,'read_bytes',changed):
            controls.verify_market(model,attach=True)
            refresh_prices.update_prices_and_scores(model,history.ago(history.date.fromisoformat(day),5).isoformat())
            model['diagnostics']=diagnostics.build(model,model['industry_valuation'])
            for s in model['stocks']:
                self.assertTrue(s['publication_hold'])
                self.assertIsNone(s['rank'])
                self.assertIsNone(s['val_central_final'])
                self.assertFalse(s['selected'])
            path=Path(tmp)/'model.json'
            path.write_text(json.dumps(model),encoding='utf8')
            rebuild.build(path,Path(tmp))
            self.assertTrue((Path(tmp)/rebuild.WORKBOOK).exists())

    def test_no_root_is_local_even_in_reports(self):
        import generate_reports
        model=deepcopy(MODEL)
        codes={s['code'] for s in model['stocks'] if s.get('forecast_inputs',{}).get('method')=='revenue'}
        self.assertTrue(codes)
        for s in model['stocks']:
            if s['code'] in codes:
                s['price']=1e6
        before=deepcopy(model['stocks'])
        diag=diagnostics.build(model,model['industry_valuation'])
        self.assertEqual(before,model['stocks'])
        self.assertTrue(codes <= {r['code'] for r in diag['issues']})
        model['diagnostics']=diag
        with TemporaryDirectory() as tmp:
            from cross_listing import snapshot
            model['cross_listing']=snapshot(model)
            generate_reports.generate(model,Path(tmp))
            self.assertIn('无可用解',(Path(tmp)/'投资优先级汇总.md').read_text('utf8'))

    @given(st.integers(2022,2090),st.booleans(),st.booleans())
    def test_cross_year_and_mixed_disclosures(self, year, disclosed, complete):
        old,new = f'{year}-09-30',f'{year}-12-31'
        asof=f'{year+1}-04-01'
        dates={old:f'{year}-10-30',new:f'{year+1}-03-15' if disclosed else f'{year+1}-04-02'}
        tables=[{old:{},new:{}},{old:{},new:{}},{old:{}}]
        if complete:
            tables[-1][new]={}
        self.assertEqual(latest_disclosed(tables,dates,asof), new if complete and disclosed else old)
        profit={f'{y}-12-31':10 for y in range(year-5,year+1)}
        prior = dict(ASSIGN_PROGRESS='实施分配', EX_DIVIDEND_DATE=f'{year}-06-30',
                     REPORT_DATE=f'{year-1}-12-31')
        self.assertEqual(annual_window(profit,[prior],f'{year+1}-01-01')[-1],year-1)
        rows=[dict(ASSIGN_PROGRESS='实施分配',EX_DIVIDEND_DATE=asof,REPORT_DATE=new)]
        self.assertEqual(annual_window(profit,rows,asof)[-1],year)

    @given(st.integers(2021,2090))
    def test_undisclosed_profit_never_enters_dividend_window(self, year):
        import dividend_quality
        end,prev=f'{year}-12-31',f'{year-1}-12-31'
        asof=f'{year+1}-01-05'
        profit={end:123,prev:100}
        dates={end:f'{year+1}-03-30'}
        prior = dict(ASSIGN_PROGRESS='实施分配', EX_DIVIDEND_DATE=f'{year}-06-30', REPORT_DATE=prev)
        self.assertEqual(annual_window(profit,[prior],asof,dates),list(range(year-5,year)))
        self.assertEqual(annual_window(profit,[prior],asof,{}),list(range(year-5,year)))
        event = dict(ASSIGN_PROGRESS='实施分配', REPORT_DATE=end, EX_DIVIDEND_DATE=f'{year+1}-04-28')
        self.assertEqual(annual_window(profit,[prior,event],f'{year+1}-04-29',{})[-1],year-1)
        self.assertEqual(annual_window(profit,[prior,event],f'{year+1}-04-30',{})[-1],year)
        self.assertEqual(annual_window(profit,[prior,event],f'{year+1}-04-30',{end:f'{year+1}-05-02'})[-1],year-1)
        dates[prev]=f'{year}-03-30'
        self.assertEqual(annual_window(profit,[prior],asof,dates),list(range(year-5,year)))
        stock=dict(next(s for s in STOCKS.values() if s['selected']))
        dividend_quality.attach(stock,dict(window=[],invalid_reasons=['无可用年报']),asof)
        self.assertIsNone(stock['factor13'])
        self.assertNotIn('annual_payout',stock)
        self.assertNotIn('dividend_window',stock)
        self.assertIn('红利质量证据不足',controls.reasons(stock,MODEL['selection']))

    @given(st.integers(1,1000), st.integers(1,1000), st.integers(2021,2090))
    def test_distributions_match_in_both_directions_even_on_same_day(self, ordinary, special, year):
        from dividend_events import verify
        code, day = '601318.SH', f'{year}-06-07'
        row = dict(ASSIGN_PROGRESS='实施分配', SECURITY_CODE=code[:6], REPORT_DATE=f'{year-1}-12-31',
                   EX_DIVIDEND_DATE=day, TOTAL_SHARES=1e8, PRETAX_BONUS_RMB=(ordinary+special)/100)
        first = dict(date=day, period=f'{year-1}年报', cash_per_ten=ordinary/100, shares_per_ten=0)
        second = dict(first, period=f'{year}-04-27', cash_per_ten=special/100)
        with self.assertRaisesRegex(ValueError, day):
            verify(code,[first,second],[row])
        row['COMBINED_NOTICE'] = True
        verify(code,[first,second],[row])
        for events, evidence in (([first], [row]), ([first,second], []), ([first,second,second], [row]),
                                 ([first,dict(second,shares_per_ten=1)], [row])):
            with self.assertRaisesRegex(ValueError, day):
                verify(code,events,evidence)

    @given(st.integers(1,500),st.integers(1,500),st.integers(1,10**9))
    def test_special_cash_counted_once_and_no_lookahead(self, a,b,cap):
        events=[dict(code='X',report='2022-12-31',ex_date=date,cash_per_ten=x,shares=cap,url='evidence')
                for date,x in [('2023-02-01',a),('2023-05-01',b)]]
        rows=verified_events([],events,'X','2023-06-30')
        for day,total in [('2023-01-31',0),('2023-02-01',a),('2023-05-01',a+b)]:
            result=compute_company(rows*2,{'2022-12-31':1},day,list(range(2018,2023)))
            self.assertAlmostEqual(result['cash_dividend']['2022'],total*cap/1e9,delta=1e-6)

    @given(st.floats(min_value=.01,max_value=1000,allow_nan=False),st.booleans())
    @example(3,True)
    @example(5,True)
    @example(7,True)
    @example(8.01,False)
    def test_award_requires_every_comparable_member(self, ratio, complete):
        members=[dict(code='A',amount_yi=ratio),dict(code='B',amount_yi=1)]
        group=dict(members=members,declared_count=2 if complete else 3,period='p',
                   first_code='A',first_amount=ratio,second_amount=1)
        s=dict(code='A',period='p',leader_group='g')
        audit.refresh_leaders(dict(leaders={'g':group},stocks=[s]))
        self.assertEqual(s['leader_bonus'],sum(ratio>=k for k in (3,5,7)) if complete else 0)

    def test_holding_cashflows_are_not_duplicated(self):
        for s in STOCKS.values():
            f = s.get('forecast_inputs') or {}
            h = f.get('holdings')
            if not h:
                continue
            self.assertFalse(f.get('associate'))
            self.assertLessEqual(sum(h['bases'].values())+h['non_equity'],h['book']+1e-7)
            self.assertEqual(sorted(f['investment_value']),f['investment_value'])
            for i,v in enumerate(f['investment_value']):
                self.assertAlmostEqual(v,sum(value*h['factors'][k][i] for k,value in h['bases'].items()))
                self.assertTrue(0<=v<=h['book'])

    def test_incremental_bonus_never_skips_intervals(self):
        from collect_dividend_history import advance_raw
        import gzip
        raw=gzip.compress(json.dumps(dict(asof='2024-01-01',rows=[],query=dict(
            start='2015-01-01', end='2024-01-01',codes=['123456.SZ']))).encode())
        entry=dict(SECURITY_CODE='123456',EX_DIVIDEND_DATE='2024-01-04')
        def run(start,end):
            return advance_raw(raw,start,end,['123456.SZ'],[entry])
        self.assertIsNone(run('2024-01-02','2024-01-05'))
        self.assertIsNone(run('2024-01-01','2024-02-05'))
        self.assertEqual(json.loads(gzip.decompress(run('2024-01-01','2024-01-05')))['rows'],[entry])
        with self.assertRaises(ValueError):
            run('2024-01-01','2024-01-03')

    @given(st.integers(2020,2090))
    def test_only_interim_and_annual_move_comparison(self,year):
        from collect_leaders import comparison_period
        old,h1,full = f'{year-1}-12-31', f'{year}-06-30',f'{year}-12-31'
        def row(d):return {'披露日期':d}
        notices = {'A':{old:row(f'{year}-04-30'),h1:row(f'{year}-08-31'),
                        f'{year}-09-30':row(f'{year}-10-30'),full:row(f'{year+1}-04-30')},
                   'B':{full:row(f'{year+1}-03-01')}}
        self.assertEqual(comparison_period(['A','B'],notices,f'{year+1}-02-28'),(h1,old))
        self.assertEqual(comparison_period(['A','B'],notices,f'{year+1}-03-01'),(full,h1))
        self.assertEqual(comparison_period(['A'],notices,f'{year+1}-03-01'),(h1,old))
        self.assertEqual(comparison_period(['A'],notices,f'{year}-08-30'),(old,f'{year-1}-06-30'))

    def test_dividend_source_scope_matches_model(self):
        import gzip
        import collect_dividend_history as dividends
        raw = json.loads(gzip.decompress(dividends.DEFAULT_RAW.read_bytes()))
        self.assertEqual(set(raw['query']['codes']), set(STOCKS))
        self.assertTrue(all(r['SECURITY_CODE'] in {c[:6] for c in STOCKS} for r in raw['rows']))
        with patch.object(dividends,'fetch_rows',return_value=[{'SECURITY_CODE':'600002'}]):
            pending=[]
            with self.assertRaisesRegex(ValueError,'范围外'):
                dividends._load_raw(dividends.DEFAULT_RAW,['600001.SH'],day,True,pending=pending)
            self.assertFalse(pending)

    def test_past_comparison_cannot_redate_live_members(self):
        import collect_leaders as peers
        with patch.object(peers,'download') as net:
            peers.refresh_peer_file({'asof':'2000-01-01'}, {})
            with self.assertRaisesRegex(ValueError,'历史基准日'):
                peers.refresh_peer_file({'asof':'2000-01-01'}, {},force=True)
            net.assert_not_called()

    def test_external_challenger_and_asof_do_not_expand_pool(self):
        from collect_leaders import collect
        code='600001.SH'
        companies=[dict(code=code,name='甲')]
        mapping={code:dict(group='g',url='src')}
        stamps={code:{'2025-06-30':{'披露日期':'2025-08-30'},'2024-12-31':{'披露日期':'2025-04-01'}}}
        for competitor,expected in [(1,3),(2,2),(3,1),(9,0),(10,0),(20,0)]:
            peers=dict(asof='2025-09-01',period='2024-12-31',
                       groups={'g':{'600001':['甲',10],'600002':['乙',competitor]}})
            for day in ('2025-08-31','2025-09-01'):
                groups=collect(companies,stamps,day,lambda *args:1e9,mapping,peers)
                audit.refresh_leaders(dict(stocks=companies,leaders=groups))
                self.assertEqual(companies[0]['leader_bonus'],expected if day==peers['asof'] else 0)
                self.assertEqual(len(companies),1)
                if day < peers['asof']:
                    self.assertIsNone(companies[0]['leader_rank'])

    def test_field_is_a_roster_and_profit_is_an_explicit_cumulative_field(self):
        from collect_leaders import earnings,direction
        names='<p class="threecate fl">分类<span>甲 -- 乙 -- 丙 （共</span></p>'
        rows=json.dumps({'2025-06-30':[['600001','甲','7.5亿']]})
        self.assertEqual(direction(names+f"""<input id="fieldsChartData" value='{rows}'>""",3),('丙',{'600001':'甲'}))
        statement=dict(title=['时间',['净利润','元'],['扣非净利润','元']],
                       report=[['2024-12-31','2025-06-30'],['700亿','100亿'],['1000万','-2亿']])
        page='<p id="main">'+json.dumps(statement)+'</p>'
        self.assertAlmostEqual(earnings(page,'2024-12-31'),.1)
        self.assertEqual(earnings(page,'2025-06-30'),-2)
        with self.assertRaises(ValueError):
            earnings(page,'2025-12-31')

    def test_unavailable_peer_is_never_a_zero(self):
        from collect_leaders import collect
        companies=[dict(code=c,name=c) for c in ('A','B')]
        mapping={c:dict(group='g',url='src') for c in ('A','B','X')}
        stamps={'A':{'2025-06-30':{'披露日期':'2025-08-31'},'2024-12-31':{'披露日期':'2025-04-01'}},
                'B':{'2024-12-31':{'披露日期':'2025-09-04'}}}
        def profit(c,p,day):
            self.assertNotEqual(c,'X')
            self.assertTrue(c!='B' or day>='2025-09-04')
            return 1e9 if c=='A' else 1e8
        for when,award in [('2025-09-03',0),('2025-09-04',3)]:
            groups=collect(companies,stamps,when,profit,mapping)
            audit.refresh_leaders(dict(stocks=companies,leaders=groups))
            self.assertEqual(companies[0]['leader_bonus'],award)
            self.assertEqual(groups['g']['second_amount'],None if not award else 1)
        groups=collect(companies[:1],stamps,'2025-09-04',profit,mapping)
        audit.refresh_leaders(dict(stocks=companies[:1],leaders=groups))
        self.assertFalse(companies[0]['leader_bonus'])
        self.assertIsNone(groups['g']['second_code'])

    def test_mixed_exceptions_rebuild_reports_and_workbook(self):
        """从利润表和行情输入开始注入故障，完整重算发布产物，不修改工作区。"""
        import gzip
        import subprocess
        import sys
        import dashboard_update as jobs
        from openpyxl import load_workbook
        with TemporaryDirectory() as tmp:
            stage = Path(tmp)
            jobs.prepare(ROOT,stage,'market')
            data = stage/'模型/数据'
            def save(name,obj):
                (data/name).write_text(json.dumps(obj,ensure_ascii=False,allow_nan=False),'utf8')
            def run(script,*args):
                result = subprocess.run([sys.executable,'-X','utf8','-B',script,*args],cwd=stage,
                    encoding='utf8',capture_output=True)
                self.assertEqual(result.returncode,0,result.stdout[-500:]+result.stderr[-1300:])
            loss = next(c for c,s in STOCKS.items() if s['selected'] and s['sector'] not in controls.FINANCIAL)
            ok,pe,pb,mismatch,aux,conflict,both = [c for c,s in STOCKS.items() if s['selected'] and c!=loss][:7]
            bad = {loss,pe,pb,mismatch,aux,conflict,both}
            path=stage/cache.relative_to(ROOT)/(loss+'-benefit.json.gz')
            rows=json.loads(gzip.decompress(path.read_bytes()))
            current=next(row for row in rows if row['REPORT_DATE'][:10]==STOCKS[loss]['period'])
            current['THS_parent_holder_net_profit']='-1000000000000'
            path.write_bytes(gzip.compress(json.dumps(rows).encode()))
            off=deepcopy(official)
            off['stocks'][ok]['pe']={'field':'stock_pe','value':None,'missing':True}
            off['stocks'][pe]['pe']['value']=-11
            off['stocks'][pb]['pb']['value']=-3
            off['stocks'][both]['pe']={'field':'stock_pe','value':None,'missing':True}
            save('同花顺估值分位.json',off)
            independent=deepcopy(external)
            independent['rows'][loss]['disclosure']['PARENT_NETPROFIT']=-10**12
            independent['rows'][mismatch]['PE_TTM']*=2
            independent['rows'][both]['PE_TTM']*=.1
            save('独立行情核对.json',independent)
            em=read('东方财富辅助估值分位.json')
            em['stocks'][aux]['pe'].update(value=None,percentile_fraction=None)
            save('东方财富辅助估值分位.json',em)
            source=read('行情股本与分红.json')
            source['quote_holds']={conflict:'收盘价来源冲突'}
            save('行情股本与分红.json',source)
            shared='模型/代码/shared/'
            run(shared+'assemble_model.py','--output','priced.json')
            run('采集/代码/collect_leaders.py','--snapshot','priced.json')
            run(shared+'industry_valuation.py','--snapshot','priced.json','--output','模型/数据/model.json')
            run(shared+'rebuild.py','--write-snapshot')
            output=json.loads((data/'model.json').read_bytes())
            stocks={s['code']:s for s in output['stocks']}
            self.assertEqual(set(stocks),set(STOCKS))
            self.assertEqual({c for c,s in stocks.items() if s['publication_hold']},bad)
            self.assertIn('归母净利润为负',stocks[loss]['publication_hold'])
            self.assertIn('收盘价来源冲突',stocks[conflict]['publication_hold'])
            self.assertTrue(stocks[ok]['pe_fallback'])
            self.assertFalse(stocks[pe]['pe_fallback'])
            self.assertIn('仅供核对',stocks[both]['valuation_source'])
            self.assertEqual(stocks[ok]['pe'],stocks[ok]['em_pe'])
            self.assertIsNone(stocks[ok]['pe_pos'])
            self.assertEqual(stocks[ok]['factor5_basis'],'PB')
            for code,s in stocks.items():
                if code in bad:
                    self.assertFalse(s['selected'])
                    for k in ('rank','global_rank','val_stress','val_central_final','val_recovery'):
                        self.assertIsNone(s.get(k),(code,k))
                else:
                    self.assertGreater(s['val_central_final'],0)
            book=load_workbook(stage/'投资优先级与估值模型.xlsx',read_only=True)
            try:
                self.assertEqual(len(book.sheetnames),7)
            finally:
                book.close()

    @given(codes, st.sampled_from(['parent','pe','pb']), st.integers(-10**10,0))
    def test_nonpositive_earnings_or_multiple_never_released(self,code,field,value):
        s=dict(STOCKS[code],**{field:value})
        self.assertTrue(controls.reconcile(s,external,official,day)[1])
        self.assertFalse(controls.reconcile(STOCKS[code],external,official,day)[1])

    @given(codes)
    def test_dividend_failure_is_a_deduction_without_a_veto(self,code):
        s=dict(STOCKS[code],score=MODEL['selection']['min_score'],dividend_quality_label='未达标')
        self.assertEqual(controls.reasons(s,MODEL['selection']),
                         controls.reasons(dict(s,dividend_quality_label='达标'),MODEL['selection']))
        base=STOCKS[code]
        self.assertEqual(base['dividend_penalty'],8 if base['dividend_quality_label']=='未达标' else 0)

    def test_conflicting_quote_is_local_and_clears_after_recovery(self):
        import update_daily_market as daily
        a,b=list(STOCKS)[:2]
        samples=dict(stocks=[STOCKS[a],STOCKS[b]])
        quotes={c[:6]:dict(price=STOCKS[c]['price'],ths_close=STOCKS[c]['price'],
                tencent_close=STOCKS[c]['price'],quote_verified=True) for c in (a,b)}
        src=read('行情股本与分红.json')
        with patch.object(daily,'quotes',return_value=quotes),patch.object(daily,'verify_quotes'),\
                patch.object(daily,'pboc_rate',return_value=.9):
            quotes[a[:6]].update(quote_verified=False,quote_errors=['东财收盘价冲突'])
            output,_=daily.update_market_snapshot(samples,src,day,None)
            self.assertEqual(set(output['quote_holds']),{a})
            self.assertIn('东财收盘价冲突',output['quote_holds'][a])
            quotes[a[:6]].update(quote_verified=True,quote_errors=[])
            clean,_=daily.update_market_snapshot(samples,output,day,None)
            self.assertFalse(clean['quote_holds'])

    def test_primary_pe_gap_does_not_extend_or_borrow_a_quantile(self):
        import update_daily_market as daily
        import gzip, requests
        a,b=list(STOCKS)[:2]
        samples=dict(stocks=[STOCKS[a],STOCKS[b]])
        ref=dict(official,stocks={c:official['stocks'][c] for c in (a,b)})
        def gap(session,code,metric):
            raw=gzip.decompress((daily.DEFAULT_CACHE/f'{code}-{metric}.json.gz').read_bytes())
            payload=json.loads(raw)
            if metric=='pe' and code==a:
                rows=payload['data']['trend_list']
                rows[:]=[r for r in rows if str(r['date'])<day.replace('-','')]
                payload['data']['latest']['value']=rows[-1]['value']
            return json.dumps(payload).encode(),payload
        with requests.Session() as client,patch.object(daily.ths,'request_payload',side_effect=gap):
            result,_,_=daily.update_official_snapshot(samples,ref,read('行情股本与分红.json'),day,
                                                      client,daily.DEFAULT_CACHE,delay=0)
        pe=result['stocks'][a]['pe']
        self.assertTrue(pe['missing'])
        self.assertIsNone(pe['value'])
        self.assertNotIn('quantile_fraction',pe)
        self.assertEqual(result['stocks'][b],ref['stocks'][b])

    @given(codes, st.sampled_from([(True, None), (True, '公式核验失败'),
                                   (False, None), (False, '公式核验失败')]))
    def test_primary_pe_fallback_requires_missing_without_error(self, code, state):
        """只有 missing 明确为真且没有 error 才可降级；其他组合都 fail closed。"""
        import valuation_percentiles as vp
        missing, error = state
        data = deepcopy(MODEL)
        off = deepcopy(official)
        aux = read('东方财富辅助估值分位.json')
        off['stocks'][code]['pe'].update(value=None, missing=missing, error=error,
                                         quantile=None, quantile_fraction=None)
        with TemporaryDirectory() as tmp:
            op, ap = Path(tmp) / 'official.json', Path(tmp) / 'aux.json'
            op.write_text(json.dumps(off, ensure_ascii=False), 'utf8')
            ap.write_text(json.dumps(aux, ensure_ascii=False), 'utf8')
            vp.apply_percentiles(data, op, ap)
        stock = next(s for s in data['stocks'] if s['code'] == code)
        allowed = missing and not error
        self.assertEqual(stock['pe_fallback'], allowed)
        if allowed:
            self.assertEqual(stock['pe'], stock['em_pe'])
            self.assertIsNone(stock['pe_pos'])
            self.assertEqual(stock['valuation_source'].split('，')[0], '同花顺PE缺失')
        else:
            self.assertEqual(len(stock['multiple_issues']), 2)
        _, reason = controls.reconcile(stock, external, off, day)
        self.assertEqual(not bool(reason), allowed, (code, state, reason))

    @given(codes)
    def test_primary_report_gap_is_checked_even_when_both_match_eastmoney(self, code):
        """反例：只比 THS↔EM、报表↔EM，两项各差 <1%，但 THS↔报表可差 1.48%。"""
        s = deepcopy(STOCKS[code])
        primary = s.get('em_pe')
        if not (isinstance(primary, (int, float)) and primary > 0):
            return
        stock = s
        stock['multiple_issues'] = []
        stock['quote_hold'] = None
        stock['pe_fallback'] = False
        # 扰动实际进入 PE 三方核验的归母口径，分段经营利润另由 audit_basis 验证。
        field = 'pe_denominator' if stock.get('pe_denominator') is not None else 'parent'
        stock[field] = stock['market'] / (primary * 1.015)
        stock['pe'] = primary
        stock['em_pe'] = primary * 1.006
        off = deepcopy(official)
        off['stocks'][code]['pe'] = dict(field='市盈率TTM', value=primary, sample_end=day,
                                        quantile_points=50.0)
        ext = deepcopy(external)
        ext['rows'][code]['PE_TTM'] = primary * 1.006
        ext['quote_errors'] = {k: v for k, v in (external.get('quote_errors') or {}).items()
                               if k != code}
        notes, reason = controls.reconcile(stock, ext, off, day)
        self.assertIn('PE TTM同花顺/报表还原', reason)
        self.assertAlmostEqual(notes['PE TTM同花顺/报表还原']['gap'], -0.015 / 1.015, places=6)
        self.assertLess(abs(notes['PE TTM同花顺/东财']['gap']), .01)
        self.assertLess(abs(notes['PE TTM报表还原']['gap']), .01)

    def test_moat_company_period_page_and_grade(self):
        import re
        evidence=read('公司护城河年报证据.json')
        self.assertEqual(set(evidence),set(STOCKS))
        for code,entry in evidence.items():
            s=STOCKS[code]
            self.assertTrue(entry['period']<=entry['notice']<=day)
            self.assertEqual(entry['name'],s['name'])
            self.assertEqual(set(entry['dimensions']),{'intangible','switching','network','cost'})
            self.assertEqual(len(s['moat_dimensions']),4)
            for index,item in enumerate(s['moat_dimensions'],9):
                raw=entry['dimensions'][item['dimension']]
                self.assertEqual(item['url'],entry['url']+'#page='+str(raw['page']))
                self.assertEqual(item['grade'],raw['grade'])
                self.assertEqual(item['locator'],raw['locator'])
                w={'A':1,'B':.5,'C':.25,'D':0}[raw['grade']]
                self.assertEqual(s['factor'+str(index)],50+w*(item['raw']-50))
            path=ROOT/entry['path']
            if path.is_file():
                import pymupdf
                with pymupdf.open(path) as doc:
                    for item in entry['dimensions'].values():
                        text=re.sub(r'\s+','',doc[item['page']-1].get_text())
                        self.assertIn(re.sub(r'\s+','',item['locator']),text,(code,item['page']))

    def test_stale_tencent_cannot_block_two_independent_same_day_quotes(self):
        import update_daily_market as daily
        code=next(iter(STOCKS))
        price=STOCKS[code]['price']
        q=['']*46
        q[2],q[3],q[30],q[45]=code[:6],'1','19990101','123'
        session=Mock()
        ths={f'hs_{code[:6]}':{'1':day.replace('-',''),'11':price}}
        em=Mock()
        em.json.return_value={'data':{'code':code[:6],'klines':[f'{day},0,{price}']}}
        session.get.side_effect=[Mock(text='v="' + '~'.join(q) + '"'),Mock(text='fn('+json.dumps(ths)+')'),em,Mock(text='')]
        with patch.object(daily,'pboc_rate',return_value=.9):
            result,_=daily.update_market_snapshot(dict(stocks=[STOCKS[code]]),read('行情股本与分红.json'),
                                                  day,session,delay=0)
        self.assertNotIn(code,result['tencent_confirmed'])
        self.assertEqual(result['eastmoney_confirmed'][code],price)
        self.assertFalse(result['quote_holds'])
