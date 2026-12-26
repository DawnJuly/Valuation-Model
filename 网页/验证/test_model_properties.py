"""Run against production entry points, with independent oracles and generated perturbations."""
import math
import unittest
from copy import deepcopy
from datetime import date, timedelta
from unittest.mock import patch

from context import MODEL, STOCKS, read, ROOT
from hypothesis import given, strategies as st, settings, example
from openpyxl import load_workbook
import audit
import cross_listing as ah
import diagnostics
import dividend_quality as dq
import forecast
import history
import industry_valuation as iv
import refresh_prices as prices
import valuation_engines as engines
import valuation_percentiles as vp

ratio = st.integers(0, 10000).map(lambda v: v/10000)
positive = st.integers(1, 10000)
codes = st.sampled_from(sorted(STOCKS))
official = read('同花顺估值分位.json')
auxiliary = read('东方财富辅助估值分位.json')
source = read('行情股本与分红.json')


class ModelProperties(unittest.TestCase):
    @given(codes, st.sampled_from(['pe','pb']), st.sampled_from([0, -1, float('nan'), float('inf'), True, None, 'wrong']))
    def test_invalid_or_inconsistent_auxiliary_multiple_rejected(self, code, metric, value):
        entry = deepcopy(auxiliary['stocks'][code])
        entry[metric]['value'] = (official['stocks'][code][metric]['value'] * 1.01 if value == 'wrong' else value)
        with patch.object(vp,'_read',side_effect=[dict(official,stocks={code:official['stocks'][code]}),
                                                 dict(auxiliary,stocks={code:entry})]):
            with self.assertRaises(ValueError):
                vp.apply_percentiles(dict(asof=MODEL['asof'],stocks=[dict(STOCKS[code])]))

    @given(st.dates(date(2000, 1, 1), date(2099, 12, 31)), positive, positive)
    @example(date(2026, 12, 24), 1466, 3387)
    @example(date(2024, 2, 29), 10, 20)
    def test_ttm_left_open_right_closed(self, end, old, cash):
        start = prices.ago(end, 1)
        events = [dict(date=d.isoformat(),cash_per_ten=v,shares_per_ten=0)
                  for d,v in [(start,old),(end,cash),(end+timedelta(days=1),old)]]
        valid = history.trailing_events(events,end.isoformat())
        self.assertEqual(valid, events[1:2])
        self.assertAlmostEqual(history.cash_per_share(valid),cash/10)

    @given(positive, positive, st.integers(1, 20))
    def test_split_only_adjusts_dividends_already_paid(self, a, b, split):
        events = [dict(date=d,cash_per_ten=c,shares_per_ten=n)
                  for d,c,n in [('01',a,0),('02',0,split),('03',b,0)]]
        self.assertAlmostEqual(history.cash_per_share(events[::-1]), a/(10+split)+b/10)

    @given(st.permutations([('2024-12-01',10),('2025-05-17',12),('2026-02-01',21)]))
    def test_share_date_independent_of_input_order(self, shares):
        self.assertEqual(history.share_count(shares,'2025-12-01'),12)
        self.assertIsNone(history.share_count(shares,'2024-11-30'))

    @given(positive, positive, st.sampled_from(['other_equity_tools','other_equity_instruments']))
    def test_common_equity_excludes_other_instruments(self, net, other, key):
        row={'THS_parent_holder_equity_total':net+other, 'THS_'+key:other}
        self.assertEqual(history.common_equity({'x':row},'x'),net)

    @given(st.lists(st.sampled_from([-.01,0,.5,1,1.0001,1.02,1.029999,1.03,1.3]),min_size=5,max_size=5),
           st.integers(0,40), st.integers(2020,2099))
    @example([.5,.5,.5,.5,1.029999],3,2026)
    @example([.5,.5,.5,.5,1.03],3,2027)
    def test_single_mild_exception_and_repeated_breaches(self, vals, streak, year):
        row=dict(payout=dict(zip(map(str,range(year-5,year)),vals)), payout_avg=.6,payout_cum=.7,
                 dividend_5y=20,streak=streak)
        q=dq.assess(row,100,str(year)+'-06-30')
        ok=min(vals)>=0 and max(vals)<1.03 and sorted(vals)[-2]<=1
        self.assertEqual(q['dividend_quality_ok'],ok and streak>=3)
        self.assertEqual(q['factor13'],50*ok+min(10,streak)*2.5+25)
        self.assertIsNone(dq.assess(row,100,str(year+1)+'-06-30')['factor13'])

    @given(codes, st.sampled_from([None,0,-1,float('nan'),float('inf')]))
    def test_invalid_market_cap_is_pending(self, code, cap):
        q=dq.assess(source['dividend_history']['companies'][code],cap)
        self.assertEqual(q['dividend_quality_label'],'待核')
        self.assertIsNone(q['factor13'])

    @given(codes, st.sampled_from([0,None,1,-1]),ratio)
    def test_zero_pe_and_auxiliary_isolation(self, code, pe, other):
        s=dict(STOCKS[code],pe=pe)
        one={'asof':MODEL['asof'],'stocks':[s]}
        off=dict(official,stocks={code:official['stocks'][code]})
        entry=deepcopy(auxiliary['stocks'][code])
        entry['pe'].update(percentile_fraction=other,percentile_points=other*100)
        aux=dict(auxiliary,stocks={code:entry})
        with patch.object(vp,'_read',side_effect=[off,aux]):
            vp.apply_percentiles(one)
        self.assertEqual(s['pe_start'],off['stocks'][code]['pe']['sample_start'])
        self.assertEqual(s['pe_pos'],off['stocks'][code]['pe']['quantile_fraction'])
        self.assertEqual(s['em_vs_model_pe'] is None,not pe)
        if not pe or pe<0:
            self.assertEqual(s['factor5_basis'],'PB')
            self.assertAlmostEqual(s['factor5'],100*(1-s['pb_pos']))

    @given(codes, st.sampled_from(['pe','pb']))
    def test_stale_auxiliary_rejected(self, code, metric):
        record=deepcopy(auxiliary['stocks'][code])
        record[metric]['sample_end']='2001-01-01'
        with patch.object(vp,'_read',side_effect=[dict(official,stocks={code:official['stocks'][code]}),
                                                 dict(auxiliary,stocks={code:record})]):
            with self.assertRaises(ValueError):
                vp.apply_percentiles(dict(asof=MODEL['asof'],stocks=[dict(STOCKS[code])]))

    @given(ratio,ratio)
    def test_official_lower_position_is_better_and_missing_is_not_zero(self, p, q):
        s=dict(parent=1,pe=1,pe_pos=p,pb=1,pb_pos=q)
        self.assertAlmostEqual(vp.valuation_position(s)[0],100-50*(p+q))
        self.assertEqual(vp.valuation_position(dict(s,parent=0,pb=0)),(None,None))

    @given(st.lists(st.integers(0,100),min_size=4,max_size=4),st.integers(0,3),ratio)
    @example([10,20,30,40],2,0)
    def test_evidence_preserved_only_for_supported_dimension(self, vals, axis, shrink):
        s=dict(code='x',moat_scores=vals)
        iv.apply_moat_factors(s,dict(supported=True,dimension=axis),{},shrink)
        for i,x in enumerate(vals):
            self.assertAlmostEqual(s[f'factor{9+i}'],x if i==axis else 50+(x-50)*shrink)

    @given(positive,positive)
    def test_only_first_can_receive_threefold_bonus_and_never_price_premium(self, a,b):
        data=dict(stocks=[dict(code=c,leader_group='g',premium=99) for c in 'AB'],
                  leaders={'g':dict(first_code='A',first_amount=a,second_amount=b)})
        audit.refresh_leaders(data)
        self.assertEqual([s['leader_bonus'] for s in data['stocks']],[3*int(a>=3*b),0])
        self.assertEqual([s['premium'] for s in data['stocks']],[0,0])

    @given(st.integers(-1000,1000),st.booleans())
    @example(-30,True)
    @example(-50,True)
    def test_ah_bonus_has_both_gates(self, points, below):
        edge=points/1000
        self.assertEqual(ah.bonus(edge,below), (int(points<=-30)+int(points<=-50))*below)
        self.assertEqual(ah.bonus(edge,below,{'enabled':False}),0)

    @given(st.lists(st.sampled_from([0,59.9999,60,60.0001,80,100]),min_size=1,max_size=20),st.booleans())
    def test_reranking_full_precision_quota_and_no_stale_ranks(self, scores,pending):
        stocks=[dict(code=f'{i:06}',score=x,sector='S',fair_plo=5,fair_phi=15,price=10,
                     factor13=None if pending and not i else 20,dividend_quality_label='未达标',
                     global_rank=999,price_rank=999) for i,x in enumerate(scores)]
        data=dict(stocks=stocks[::-1],selection=MODEL['selection'],review_policy=True)
        chosen=prices.model_ranks(data)
        ordered=sorted(stocks,key=lambda s:(-s['score'],s['code']))
        cap=min(len(stocks),3 if len(stocks)<=6 else min(5,math.ceil(len(stocks)/2)))
        self.assertEqual(chosen,[s for s in ordered[:cap] if s['score']>=60 and s['factor13'] is not None])
        self.assertEqual([s['full_rank'] for s in ordered],list(range(1,len(stocks)+1)))
        self.assertTrue(all(('global_rank' in s)==s['selected'] and 'price_rank' not in s for s in stocks))

    @given(st.booleans(),st.booleans(),st.booleans(),positive)
    def test_only_eligible_issuance_suppresses_same_lot_unlock(self,confirmed,in_window,has_url,lot):
        event=dict(published='2026-08-20',confirmed=True,lot_id=lot,url='u',ratio_pct=1)
        issue=dict(event,kind='发行或转股',confirmed=confirmed,url='u' if has_url else '',
                   date='2026-03-01' if in_window else '2025-01-01')
        unlock=dict(event,kind='流通增加')
        expected={'发行或转股':1} if confirmed and in_window and has_url else {'流通增加':.5}
        for seq in ([issue,unlock],[unlock,issue,unlock]):
            self.assertEqual(prices.capital_adjustments(seq,MODEL['asof'])[0],expected)

    @given(positive,positive,st.sampled_from(['银行','保险','证券','港口']))
    def test_risk_cap_exemptions_and_watch_only_dilution(self, amount, sold, sector):
        s=dict(sector=sector,asset=100,liab=20,bond_risk=True,reduction_risk=True,
               disclosure_risk=True,risk_inputs=dict(bond_yi=amount,sold_pct=sold,material=True))
        prices.governance_score(s,MODEL['risk_settings'],MODEL['asof'])
        if sector!='港口': self.assertEqual(s['bond_penalty'],0)
        self.assertEqual(s['conduct_penalty'],min(s['ordinary_raw'],6)+2)
        old=s['conduct_penalty']
        s['pending_dilution']=[{'stage':'待核'}]
        prices.governance_score(s,MODEL['risk_settings'],MODEL['asof'])
        self.assertEqual(old,s['conduct_penalty'])

    @given(st.integers(1,100),positive)
    def test_cancellation_requires_market_purchase_and_depends_on_price(self, size, unit):
        e=dict(kind='回购注销',date='2026-11-01',published='2026-11-01',url='u',confirmed=True,
               before=100,cancelled=size,market_buyback=True)
        def bonus(p):
            return prices.capital_adjustments([dict(e,average_price=p)],MODEL['asof'],central=unit)[1]
        self.assertEqual(bonus(unit/2),bonus(unit*2)+2)
        e['market_buyback']=False
        self.assertEqual(bonus(unit/2),0)

    @given(positive,st.integers(1,1000),st.sampled_from([.4,.6,1.6,2.0]))
    def test_normalized_margin_continuous_and_spike_capped(self,x,y,k):
        base,long=x/10000,y/1000
        f=forecast._normalized_margin
        eps=base*1e-9
        for a,b in [(k*base,3*base),(3*base,k*base)]:
            self.assertAlmostEqual(f(base,long,a-eps,b-eps),f(base,long,a+eps,b+eps),places=7)
        self.assertAlmostEqual(f(base,long,3*base,3*base),f(base,long,2*base,2*base))

    @given(ratio)
    def test_ri_compounds_retained_book_without_extra_growth(self,payout):
        bank=dict(STOCKS['600036.SH'],payout_fy2025=payout)
        params=MODEL['sectors']['银行']
        value=iv.run_cases(bank,MODEL['industry_valuation']['银行'],params,MODEL['asof'])[1]
        r,g=sum(params[1:3])/2,sum(params[3:5])/2
        book=value0=bank['bps']
        for t in range(1,6):
            roe=((5-t)*bank['val_start']+t*bank['val_normal'])/5
            value0+=book*(roe-r)/(1+r)**t
            book*=1+roe*(1-payout)
        self.assertAlmostEqual(value,value0+book*(bank['val_normal']-r)/(r-g)/(1+r)**5)

    @given(st.integers(1,65))
    def test_ri_near_singular_endpoint_does_not_publish_partial_range(self, g):
        params=['PB',(g+1)/100,.85,0,g/100]
        self.assertEqual(iv.run_cases(dict(STOCKS['600036.SH']),MODEL['industry_valuation']['银行'],
                                      params,MODEL['asof']),[None]*3)

    @given(positive,positive,st.sampled_from(['fcff','ev_ebitda']))
    def test_segment_values_respond_to_discount_rate(self, cash,shares,engine):
        path=dict(annual_cash=[cash]*6,capital=cash,nopat=cash,rate_spread=0,growth_spread=0)
        inputs=dict(method='segment_fcff',primary_engine=engine,bridge=0,cash_paths=[path]*3,
                    exit_ebitda=[cash]*3,exit_multiples=[8]*3,cases=[999]*3)
        def run(r):
            return engines.cases_for(dict(shares=shares,forecast_inputs=inputs),
                                     dict(growth=0,down=0,up=0),['FCF',r,r,.02,.02])[1]
        self.assertGreater(run(.08),run(.11))

    @given(positive,positive)
    def test_assets_have_zero_floor_and_no_stale_review_hold(self,a,b):
        s=dict(price=b,shares=1,forecast_inputs=dict(method='assets',begin=a,anchor=a,bridge=b),
               valuation_review_hold=True,valuation_disagreement=True)
        values=iv.run_cases(s,dict(growth=0,down=0,up=0),['PB',.08,.10,0,.02],MODEL['asof'])
        self.assertFalse(s['valuation_review_hold'])
        self.assertAlmostEqual(values[1],max(0,1.6*a-b))
        self.assertTrue(all(x>=0 for x in values))

    @given(positive,positive)
    def test_investments_affect_equity_not_operating_terminal(self,extra,shares):
        s=deepcopy(STOCKS['601298.SH'])
        f=s['forecast_inputs']
        s['shares']=shares
        f['investment_value']=[0]*3
        def run(): return engines.cases_for(s,MODEL['industry_valuation']['港口'],MODEL['sectors']['港口'])[1]
        base=run()
        operating=s['terminal_share_lo']
        f['investment_value']=[extra]*3
        changed=run()
        self.assertAlmostEqual(changed-base,extra/shares)
        self.assertEqual(s['terminal_share_lo'],operating)
        self.assertAlmostEqual(s['terminal_share_equity_lo']*changed,base*operating*(base*shares+f['bridge'])/(base*shares),places=7)

    @given(st.sampled_from(diagnostics.NOTE_PREFIXES),st.sampled_from(diagnostics.NOTE_PREFIXES),positive)
    def test_rebuilding_diagnostics_is_idempotent(self,old,new,n):
        expected='经营假设。'+new+str(n)
        text=diagnostics.replace_company_note('经营假设。'+old+'旧',new+str(n))
        self.assertEqual(diagnostics.replace_company_note(text,new+str(n)),expected)

    @given(codes)
    def test_no_financial_source_loss_and_complete_static_workbook(self,code):
        s=STOCKS[code]
        self.assertAlmostEqual(s['eps5'],s['adj5']/s['shares'])
        if s['sector'] in ['银行','保险','证券']: self.assertIsNone(s['gross'])
        if s.get('cash_parent_share') is not None:
            self.assertTrue(0<s['cash_parent_share']<=1)
            self.assertNotIn(s.get('forecast_inputs',{}).get('method'),['enterprise','assets','cash_bridge'])
        if s['sector']=='航运': self.assertNotIn('nav_floor',s['forecast_inputs'])
        row=self.sheet[s['full_rank']+5]
        self.assertEqual(row[1].value,code)
        self.assertEqual(row[17].value,s['val_note'])
        self.assertTrue(all(c.data_type!='f' and len(str(c.value))<=32767 for c in row))
        for c in (row[10],row[12]):
            if c.value!='—': self.assertIn('0.00%',c.number_format)

    @classmethod
    def setUpClass(cls):
        cls.book=load_workbook(ROOT/'投资优先级与估值模型.xlsx',data_only=False)
        cls.sheet=cls.book['企业估值']

    @classmethod
    def tearDownClass(cls):
        cls.book.close()
