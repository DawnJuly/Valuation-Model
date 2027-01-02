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
import controls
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
external = read('独立行情核对.json')
official = read('同花顺估值分位.json')
auxiliary = read('东方财富辅助估值分位.json')
source = read('行情股本与分红.json')


class ModelProperties(unittest.TestCase):
    @given(codes, st.permutations(MODEL['factor_ids']), st.sets(st.integers(0,13),max_size=13))
    def test_factors_are_a_bijection_and_missing_values_renormalize(self, code, order, missing):
        definitions = dict(zip(MODEL['factor_ids'], MODEL['factors']))
        model = dict(factor_ids=order, factors=[definitions[i] for i in order])
        weights = controls.score_weights(model)
        row = dict(STOCKS[code])
        for i in missing:
            row[f'factor{i}'] = None
        valid = [(row[f'factor{i}'], f[1]) for i,f in definitions.items() if row.get(f'factor{i}') is not None]
        if valid:
            base, present = controls.weighted_score(row, weights)
            self.assertEqual(present, sum(w for _,w in valid))
            self.assertAlmostEqual(base, math.fsum(x*w for x,w in valid)/present)
        for ids in [order[:-1], [order[1],*order[1:]], [True,*order[1:]], [99,*order[1:]]]:
            with self.assertRaises(ValueError):
                controls.score_weights(dict(model, factor_ids=ids))
        for value in [False, -1, 101, float('inf'), float('nan'), '50', None]:
            with self.assertRaises(ValueError):
                controls.weighted_score({weights[0][0]:value}, weights)

    @given(st.integers(1,99), st.integers(0,100))
    def test_experimental_weights_cannot_be_published(self, w, value):
        spec = dict(factor_ids=[0,1],factors=[['收益',w],['估值',0]])
        with self.assertRaises(ValueError):
            controls.score_weights(spec)
        self.assertEqual(controls.weighted_score(dict(factor0=value, factor1=100), controls.score_weights(spec, sensitivity=True)),(value,w))

    @given(ratio, st.booleans(), st.sampled_from(['pe','pb','parent','pe_pos','pb_pos']))
    def test_boolean_is_not_a_percentile_or_multiple(self, p, flag, field):
        row = dict(parent=1, pe=1, pb=1, pe_pos=p, pb_pos=p)
        row[field] = flag
        self.assertEqual(vp.valuation_position(row), (100*(1-p), 'PE' if field.startswith('pb') else 'PB'))

    @given(codes,positive,positive)
    @example('999996.SZ',11,21)
    def test_issuer_code_cannot_override_profit_basis_or_engine(self,code,adj,parent):
        from specialized import _normalised_base, Securities
        stock=dict(fiscal_year=2025,annual_parent=parent,annual_finance=[dict(year=2025,adj=adj)],
                   track='综合券商',roe=.1,roe_anchor=.08)
        expected=Securities().inputs(dict(stock,code='ZZZ'),{},'2026-01-01')
        for key in (code,'999999.SH','999998.SH','999997.SH'):
            self.assertEqual(_normalised_base(dict(stock,code=key),'铝')[0],adj)
            self.assertEqual(Securities().inputs(dict(stock,code=key),{},'2026-01-01'),expected)

    @given(codes)
    def test_associate_rights_require_documented_owner(self,code):
        from materials import associate_for
        asset=MODEL['julong_valuation']
        self.assertEqual(associate_for(MODEL,code),asset if code==asset['holder'] else None)
        with self.assertRaises(ValueError):
            associate_for(dict(julong_valuation=dict(asset,holder='999999.SH')),code)

    @given(codes, positive, st.integers(0,10000), positive, positive)
    def test_central_gap_uses_only_central_and_close_within_valid_bounds(self, code, price, center, width, scale):
        stock=dict(STOCKS[code], price=price, val_central_final=center, fair_plo=0,
                   fair_phi=center+width, val_partial=False, publication_hold='', fair_gap=999)
        data=dict(stocks=[stock],selection=MODEL['selection'],review_policy=True)
        for factor in (1,scale):
            stock.update(price=price*factor,val_central_final=center*factor,fair_phi=center*factor+width)
            prices.model_ranks(data)
            self.assertAlmostEqual(stock['central_gap'], (center-price)/price)
            self.assertNotIn('fair_gap',stock)
        for changes in (dict(publication_hold='暂停'),dict(val_partial=True),dict(price=0),
                        dict(val_central_final=None),dict(val_central_final=float('nan')),dict(fair_phi=center*scale-1)):
            row=dict(stock,**changes)
            self.assertFalse(prices.model_ranks(dict(data,stocks=[row])))
            self.assertIsNone(row['central_gap'])

    @given(st.lists(st.integers(-99,300),max_size=40),st.integers(-1000,1000),st.integers(0,120))
    def test_proxy_excludes_not_yet_matured_returns(self,values,unknown,days):
        from benchmark import sector_estimate, matured_returns
        cutoff = date(2024,2,29)
        day = cutoff.isoformat()
        base=[{'终点':'2024-02-28','实际涨跌':v/100,'赛道':'银行'} for v in values]
        after=base+[{'终点':(cutoff+timedelta(days=days)).isoformat(),'实际涨跌':unknown,'赛道':'银行'}]
        self.assertEqual(matured_returns(after,day),matured_returns(base,day))
        self.assertEqual(sector_estimate(after,day,'银行'),sector_estimate(base,day,'银行'))
        self.assertEqual(sector_estimate(after,day,'电力'),0)

    @given(codes, st.sampled_from(['pe','pb']), st.sampled_from([0, -1, float('nan'), float('inf'), True, None, 'wrong']))
    def test_invalid_or_inconsistent_auxiliary_multiple_rejected(self, code, metric, value):
        entry = deepcopy(auxiliary['stocks'][code])
        base = official['stocks'][code][metric]['value']
        if value == 'wrong':
            value = (base if base is not None else entry[metric]['value']) * 1.01
        entry[metric]['value'] = value
        with patch.object(vp,'_read',side_effect=[dict(official,stocks={code:official['stocks'][code]}),
                                                 dict(auxiliary,stocks={code:entry})]):
            s=dict(STOCKS[code])
            vp.apply_percentiles(dict(asof=MODEL['asof'],stocks=[s]))
            self.assertTrue(controls.reconcile(s,external,official,MODEL['asof'])[1])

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
        self.assertAlmostEqual(q['factor13'],100-25*sum(min(1,abs(a-b)) for a,b in zip(vals,vals[1:])))
        self.assertEqual(q['factor13'],dq.assess(row,750)['factor13'])
        self.assertEqual(q['factor13'],dq.assess(row,100,str(year+1)+'-06-30')['factor13'])
        self.assertIsNone(dq.assess(row,100,str(year+2)+'-06-30')['factor13'])

    @given(codes, st.sampled_from([None,0,-1,float('nan'),float('inf')]))
    def test_invalid_market_cap_is_pending(self, code, cap):
        q=dq.assess(source['dividend_history']['companies'][code],cap)
        self.assertEqual(q['dividend_quality_label'],'待核')
        self.assertIsNone(q['factor13'])

    @given(positive, positive, st.sampled_from([0, -1, None, True, math.inf, math.nan]))
    def test_peg_requires_positive_finite_pe_and_growth(self, pe, points, invalid):
        self.assertAlmostEqual(vp.trailing_peg(pe,points/100),pe/points)
        self.assertIsNone(vp.trailing_peg(invalid,points/100))
        self.assertIsNone(vp.trailing_peg(pe,invalid))

    @given(st.sampled_from([None,0,1.25]), st.sampled_from([None,0,.5]))
    def test_cross_listing_missing_values_do_not_mask_zero(self, price, percentile):
        from build_workbook import Workbook, _add_cross_listing
        row = [0]*16
        row[10],row[12] = price,percentile
        book = Workbook()
        _add_cross_listing(book,dict(asof=MODEL['asof'],cross_listing=[row]))
        for col, x in [(11,price),(13,percentile)]:
            self.assertEqual(book['两地定价'].cell(6,col).value,'—' if x is None else x)
        book.close()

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
        raw_pe = off['stocks'][code]['pe']
        if raw_pe.get('missing'):
            self.assertTrue(s['pe_fallback'])
            self.assertIsNone(s['pe_pos'])
            self.assertIsNone(s['pe_start'])
            self.assertEqual(s['pe'], s['em_pe'])
            self.assertEqual(s['pe_pos_source'], '无可用同花顺分位')
            self.assertEqual(vp.valuation_position(s)[1], 'PB')
        else:
            self.assertEqual(s['pe_start'],raw_pe['sample_start'])
            self.assertEqual(s['pe_pos'],raw_pe['quantile_fraction'])
            self.assertEqual(s['pe'],raw_pe['value'])
            self.assertEqual(vp.valuation_position(dict(s,pe=pe))[1], 'PB' if not pe or pe<0 else 'PE+PB')

    @given(codes, st.sampled_from(['pe','pb']))
    def test_stale_auxiliary_rejected(self, code, metric):
        record=deepcopy(auxiliary['stocks'][code])
        record[metric]['sample_end']='2001-01-01'
        with patch.object(vp,'_read',side_effect=[dict(official,stocks={code:official['stocks'][code]}),
                                                 dict(auxiliary,stocks={code:record})]):
            s=dict(STOCKS[code])
            vp.apply_percentiles(dict(asof=MODEL['asof'],stocks=[s]))
            self.assertTrue(controls.reconcile(s,external,official,MODEL['asof'])[1])

    @given(ratio,ratio)
    def test_official_lower_position_is_better_and_missing_is_not_zero(self, p, q):
        s=dict(parent=1,pe=1,pe_pos=p,pb=1,pb_pos=q)
        self.assertAlmostEqual(vp.valuation_position(s)[0],100-50*(p+q))
        self.assertEqual(vp.valuation_position(dict(s,parent=0,pb=0)),(None,None))

    @given(st.lists(st.integers(0,100),min_size=4,max_size=4),st.integers(0,3),ratio)
    @example([10,20,30,40],2,0)
    def test_evidence_preserved_only_for_supported_dimension(self, vals, axis, shrink):
        s=dict(code='x',period='2024-12-31',moat_scores=vals)
        iv.apply_moat_factors(s,dict(supported=True,dimension=axis,period=s["period"],url="source",fact="report"),{},shrink)
        for i,x in enumerate(vals):
            self.assertAlmostEqual(s[f'factor{9+i}'],x if i==axis else 50)

    @given(positive,positive)
    def test_only_first_can_receive_threefold_bonus_and_never_price_premium(self, a,b):
        data=dict(stocks=[dict(code=c,period='p',leader_group='g',premium=99) for c in 'AB'],
                  leaders={'g':dict(first_code='A',first_amount=a,second_amount=b,period='p',declared_count=2,members=[dict(code='A',amount_yi=a),dict(code='B',amount_yi=b)])})
        audit.refresh_leaders(data)
        self.assertEqual([s['leader_bonus'] for s in data['stocks']],[sum(a>=k*b for k in (3,5,7)),0])
        self.assertEqual([s['premium'] for s in data['stocks']],[0,0])

    @given(st.integers(-1000,1000),st.booleans())
    @example(-30,True)
    @example(-50,True)
    def test_ah_bonus_has_both_gates(self, points, below):
        edge=points/1000
        self.assertEqual(ah.bonus(edge,below), (int(points<=-30)+int(points<=-50))*below)
        self.assertEqual(ah.bonus(edge,below,{'enabled':False}),0)

    @given(st.integers(0,3),st.sampled_from([None,'','2025-03-31']))
    def test_moat_without_a_valid_period_cannot_award_points(self,axis,period):
        stock=dict(code='x',period='2024-12-31',moat_scores=[90]*4)
        iv.apply_moat_factors(stock,dict(dimension=axis,supported=True,period=period,url='url',fact='fact'),{},.5)
        self.assertEqual(stock[f'factor{9+axis}'],50)

    @given(st.lists(st.sampled_from([0,59.9999,60,60.0001,80,100]),min_size=1,max_size=20),st.booleans())
    def test_reranking_full_precision_quota_and_no_stale_ranks(self, scores,pending):
        stocks=[dict(code=f'{i:06}',score=x,sector='S',gross=.25,div_yield=.03,market=500,ocf_per_share=0,fair_plo=5,fair_phi=15,val_central_final=10,price=10,
                     factor13=None if pending and not i else 20,dividend_quality_label='未达标',
                     global_rank=999,price_rank=999) for i,x in enumerate(scores)]
        data=dict(stocks=stocks[::-1],selection=MODEL['selection'],review_policy=True)
        chosen=prices.model_ranks(data)
        ordered=sorted(stocks,key=lambda s:(-s['score'],s['code']))
        valid=[s for s in ordered if s['score']>=60 and s['factor13'] is not None]
        cap=min(len(valid),3 if len(valid)<=6 else min(5,math.ceil(len(valid)/2)))
        self.assertEqual(chosen,valid[:cap])
        self.assertEqual([s.get('global_rank') for s in chosen],list(range(1,len(chosen)+1)))
        self.assertTrue(all(s['rank'] is None for s in stocks if s not in valid))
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
        from cost_of_capital import scenario_parameters
        bank=dict(STOCKS['600036.SH'],payout_fy=payout)
        params=MODEL['sectors']['银行']
        value=iv.run_cases(bank,MODEL['industry_valuation']['银行'],params,MODEL['asof'])[1]
        effective=scenario_parameters(bank,params)
        r=sum(effective[1:3])/2
        book=value0=bank['bps']
        for t in range(1,6):
            roe=((5-t)*bank['val_start']+t*bank['val_normal'])/5
            value0+=book*(roe-r)/(1+r)**t
            book*=1+roe*(1-payout)
        for step in range(1,iv.RI_FADE_YEARS+1):
            roe=bank['val_normal']+(r-bank['val_normal'])*step/iv.RI_FADE_YEARS
            value0+=book*(roe-r)/(1+r)**(5+step)
            book*=1+roe*(1-payout)
        self.assertAlmostEqual(value,max(0,value0))

    @given(st.integers(1,65))
    def test_ri_near_singular_endpoint_does_not_publish_partial_range(self, g):
        params=['PB',.06,.085,0,g/100]
        values=iv.run_cases(dict(STOCKS['600036.SH']),MODEL['industry_valuation']['银行'],
                            params,MODEL['asof'],market_rates=False)
        self.assertEqual(len(values),3)
        self.assertTrue(all(x is not None and math.isfinite(x) and x>=0 for x in values))
        bad=list(params); bad[3]=-.01
        self.assertEqual(iv.run_cases(dict(STOCKS['600036.SH']),MODEL['industry_valuation']['银行'],
                                      bad,MODEL['asof'],market_rates=False),[None]*3)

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
        s=deepcopy(next(r for r in STOCKS.values() if (r.get('forecast_inputs') or {}).get('method')=='enterprise' and r['val_central_final'] > 0))
        f=s['forecast_inputs']
        s['shares']=shares
        f['investment_value']=[0]*3
        def run(): return engines.cases_for(s,MODEL['industry_valuation'][s['sector']],MODEL['sectors'][s['sector']])[1]
        base=run()
        operating=s['terminal_share_lo']
        equity_terminal = s['terminal_share_equity_lo'] * base
        f['investment_value']=[extra]*3
        changed=run()
        self.assertAlmostEqual(changed-base,extra/shares)
        self.assertEqual(s['terminal_share_lo'],operating)
        self.assertAlmostEqual(s['terminal_share_equity_lo']*changed,equity_terminal,places=7)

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
        row=self.sheet[s['full_rank']+5]
        self.assertEqual(row[1].value,code)
        by_label = {h.value: cell for h, cell in zip(self.sheet[5],row)}
        note = by_label['估值方法与说明'].value
        self.assertTrue(note.endswith(s['val_note']))
        peg = s['pe']/(100*s['growth3']) if (s['pe'] or 0)>0 and (s['growth3'] or 0)>0 else None
        self.assertEqual(s['peg'],peg)
        for label,key in [('PEG','peg'),('ROA TTM','roa'),('归母净利润 TTM 亿元','parent'),
                          ('扣非净利润 TTM 亿元','adj'),('自由现金流 TTM 亿元','fcf'),('经营现金流 TTM 亿元','cfo')]:
            actual = by_label[label].value
            if s[key] is None:
                self.assertEqual(actual,'—')
            else:
                self.assertAlmostEqual(actual,s[key],places=8)
        self.assertIn(s['period'],note)
        self.assertTrue(all(c.data_type!='f' and len(str(c.value))<=32767 for c in row))
        for c in (by_label['PE TTM 十年分位'],by_label['PB MRQ 十年分位']):
            if c.value!='—': self.assertIn('0.00%',c.number_format)

    @classmethod
    def setUpClass(cls):
        cls.book=load_workbook(ROOT/'投资优先级与估值模型.xlsx',data_only=False)
        cls.sheet=cls.book['企业估值']

    @classmethod
    def tearDownClass(cls):
        cls.book.close()

class RankingIntegrity(unittest.TestCase):
    @given(st.sampled_from([s['code'] for s in STOCKS.values() if s['eligible']]), positive)
    def test_invalid_bounds_never_consume_quota(self, code, width):
        for lo,hi in [(-width,10000),(False,10000),(0,math.inf),('0',10000)]:
            row=dict(STOCKS[code],fair_plo=lo,fair_phi=hi)
            chosen=prices.model_ranks(dict(stocks=[row],selection=MODEL['selection']))
            self.assertFalse(chosen)
            self.assertIsNone(row['central_gap'])
            self.assertEqual(row['price_status'],'估值缺失')

    @given(codes,st.sampled_from([math.nan,math.inf,-1,101,True]))
    def test_ranking_requires_unique_codes_and_bounded_scores(self, code, invalid):
        stock = dict(STOCKS[code])
        for rows in ([stock,dict(stock)], [dict(stock,score=invalid)]):
            with self.assertRaises(ValueError):
                prices.model_ranks(dict(stocks=rows,selection=MODEL['selection']))

    @given(st.integers(165,300),st.booleans())
    def test_inverse_bracket_does_not_depend_on_residual_scale(self, power, decreasing):
        slope = (-1 if decreasing else 1)*10.0**(-power)
        self.assertAlmostEqual(diagnostics._bisect(lambda x:slope*x,0,1,slope*.75),.75,places=12)
        with self.assertRaises(ValueError):
            diagnostics._bisect(lambda x:slope*x,0,1,slope*2)

    @given(st.integers(1,100), st.sampled_from([math.inf,math.nan,-math.inf]))
    def test_bad_dcf_inputs_and_discontinuities_are_not_roots(self,n,bad):
        for i in range(7):
            args=[n,n,.1,.2,.03,.1,.02]
            args[i]=bad
            with self.assertRaises(ValueError):
                diagnostics.dcf_detail(*args)
        for fn in (lambda x: bad if x==.5 else x,lambda x: int(x>.5)):
            with self.assertRaises(ValueError):
                diagnostics._bisect(fn,0,1,.5)

    @given(st.lists(st.tuples(st.integers(1,8),st.integers(1,7),st.sampled_from(['甲','乙']),
                             st.integers(-100,300)),min_size=1,max_size=60))
    def test_rolling_estimates_equal_strict_past_oracle(self, inputs):
        from benchmark import rolling_estimates, sector_estimate, matured_returns
        from statistics import median
        rows=[{'起点':d,'终点':d+length,'赛道':s,'实际涨跌':v/100} for d,length,s,v in inputs]
        medians,sectors=rolling_estimates(rows)
        self.assertEqual((medians,sectors),rolling_estimates(rows[::-1]))
        for day,_,sector,_ in inputs:
            self.assertEqual(medians[day],median(matured_returns(rows,day) or [0]))
            self.assertEqual(sectors[day,sector],sector_estimate(rows,day,sector))
