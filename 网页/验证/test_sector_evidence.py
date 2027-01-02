"""行业缓冲、现金分红、逐路段重估与故障恢复的性质。"""
import json
from pathlib import Path
import tempfile
import time
import unittest

from hypothesis import given, strategies as st
import context
import quality
from controls import screen
from assemble_model import verify_balance
from ashare_finance import cache_records, checkpoint
from dividend_quality import annual_metrics
from infrastructure import Expressways
from broker_risk import extract


class Evidence(unittest.TestCase):
    @given(st.integers(0,3),st.floats(.01,3,allow_nan=False))
    def test_weakest_buffer_controls_pass(self,i,m):
        ratios = [1,.08,1,1]
        ratios[i] *= m
        points,passed=quality.broker_score(ratios)
        self.assertEqual(passed,m>=1)
        self.assertAlmostEqual(points,min(25,max(0,(m-1)*25)))
        ratios[i]=None
        self.assertEqual(quality.broker_score(ratios),(None,None))

    @given(st.sampled_from(['银行','保险','证券']),st.integers(-500,500))
    def test_cashflow_sign_applies_only_to_industry(self,sector,cash):
        s=dict(div_yield=.03,market=2100,ocf_per_share=cash,gross=.25)
        self.assertEqual(screen(dict(s,sector=sector)),([],[]))
        self.assertEqual(bool(screen(dict(s,sector='电力'))[0]),cash<0)

    @given(st.integers(1,100),st.integers(-10,120),st.integers(-10,120))
    def test_income_confirmation(self,cash,adj,normal):
        s=dict(div_cash=cash,adj=adj,adj3annual=normal,sector='银行')
        quality.grade(s,'2026-12-31',2025)
        self.assertEqual(s['income_review'],cash>max(adj,normal))

    @given(st.integers(2016,2070))
    def test_no_stale_window_in_july(self,year):
        rec=dict(window=list(range(year-6,year-1)),cash_dividend={str(year-2):4})
        self.assertEqual(annual_metrics(rec,100,f'{year}-06-30')['div_yield'],.04)
        self.assertIsNone(annual_metrics(rec,100,f'{year}-07-01')['div_yield'])

    @given(st.integers(1,10**10),st.integers(2,1000000))
    def test_balance_must_reconcile(self,x,delta):
        r=dict(THS_assets_total=x,THS_total_debt=x,THS_holder_equity_total=0,THS_debt_and_equity_total=x)
        verify_balance(r)
        r['THS_total_debt']+=max(delta,x/100)
        with self.assertRaises(ValueError):
            verify_balance(r)

    @given(st.integers(0,999999))
    def test_restart_cache_binds_time_and_issuer(self,code):
        name=f'{code:06}.SH'
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'one.gz'
            rows=[dict(SECUCODE=name,REPORT_DATE='2026-09-30')]
            cache_records(f,rows)
            now=f.stat().st_mtime
            self.assertEqual(checkpoint(f,name,now),rows)
            self.assertIsNone(checkpoint(f,name,now+600))
            self.assertIsNone(checkpoint(f,name+'x',now))
            cache_records(f,rows+rows)
            self.assertIsNone(checkpoint(f,name,time.time()))

    @given(st.sampled_from(['600350.SH','600377.SH']),st.integers(1,70))
    def test_road_value_is_independent_of_quote_and_dividend(self,code,price):
        profile=json.loads((context.DATA/'行业估值方法.json').read_text('utf8'))['高速公路']
        stock=dict(code=code,shares=45,eq=460)
        def cases():
            return Expressways().scenarios(stock,profile,[None,.075,.105],'2026-12-31')
        original=cases()
        stock.update(price=price,div_cash=price*12)
        self.assertEqual(original,cases())
        self.assertEqual(original,sorted(original))
        for r in stock['road_values']:
            if not r['end']:
                self.assertEqual(r['present'],[None]*3)
            elif r['end']<'2026-12-31':
                self.assertEqual(r['present'],[0]*3)
        profile['concessions'][code]['roads']*=2
        with self.assertRaises(ValueError):
            cases()

    @given(st.integers(100,300))
    def test_broker_uses_current_column_and_rejects_conflicts(self,x):
        text='风险覆盖率 %s.00 101.00\n资本杠杆率 12.00 11.00\n流动性覆盖率 150.00 122.00\n净稳定资金率 159.00 110.00'%x
        self.assertEqual(extract(text)[0],x/100)
        with self.assertRaises(ValueError):
            extract(text+'\n风险覆盖率 500.00 101.00')

    @given(st.integers(1,28))
    def test_proposal_is_not_income_until_ex_date(self,day):
        import dividend_events
        date=f'2026-12-{day:02}'
        cells=['2026中报','2026-08-28','--','2026-11-28','10派1元','--',date,'5亿','实施方案']
        html='<title>000001</title>A股除权除息日<table><tr>'+''.join(f'<td>{c}</td>' for c in cells)+'</tr></table>'
        pending=[]
        self.assertFalse(dividend_events.parse(html,'000001','2026-11-30',proposals=pending))
        self.assertEqual(len(pending),1)
        pending=[]
        self.assertEqual(len(dividend_events.parse(html,'000001',date,proposals=pending)),1)
        self.assertFalse(pending)

    @given(st.integers(1,500),st.integers(1,150),st.integers(0,60))
    def test_associate_does_not_dilute_operating_returns(self,capital,holding,dividend):
        from types import SimpleNamespace
        from materials import separate_operating_capital
        day='2026-09-30'
        row={'THS_parent_holder_equity_total':(capital+holding+dividend+2)*10**8,
             'THS_long_term_equity_investment':holding*10**8,'THS_dividends_receivable':dividend*10**8}
        env=SimpleNamespace(debt={day:row},period=day,code='test')
        f=dict(revenue=capital,anchor=.2,tax=.25,bridge=-2)
        separate_operating_capital(env,f,dict(dividend_receivable=dividend))
        self.assertAlmostEqual(f['secondary'],.15)
        self.assertEqual(f['capital_split']['operating'],capital)
        self.assertEqual(f['bridge'],-2)
        with self.assertRaises(ValueError):
            separate_operating_capital(env,f,dict(dividend_receivable=dividend+1))
        row['THS_parent_holder_equity_total']=0
        with self.assertRaises(ValueError):
            separate_operating_capital(env,f,dict(dividend_receivable=dividend))

    @given(st.sampled_from(['000408.SZ','600066.SH','600660.SH','600886.SH','600236.SH','002415.SZ']),
           st.integers(100,250))
    def test_reverse_driver_reprices_without_changing_model(self,code,percent):
        from copy import deepcopy
        from diagnostics import implied_driver
        from industry_valuation import run_cases
        m=context.MODEL
        stock=deepcopy(context.STOCKS[code])
        sector=stock['sector']
        profile,params=m['industry_valuation'][sector],m['sectors'][sector]
        original=deepcopy(stock)
        stock['price']=stock['val_central_final']*percent/100
        before=deepcopy(stock)
        _,_,current,required=implied_driver(stock,profile,params)
        self.assertEqual(stock,before)
        self.assertAlmostEqual(run_cases(deepcopy(stock),profile,params,m['asof'])[1],original['val_central_final'])
        if percent==100:
            self.assertAlmostEqual(current,required)
        else:
            self.assertGreater(required,current)
        if sector=='电力':
            from cost_of_capital import scenario_parameters
            effective=scenario_parameters(stock,params)
            r=sum(effective[1:3])/2
            g=min(sum(effective[3:5])/2,r-0.02)
            end=required*(1+profile['growth'])**5
            pv=sum((required+(end-required)*i/5)/(1+r)**i for i in range(1,6))
            price=(pv+end*(1+g)/(r-g)/(1+r)**5)/stock['shares']+(stock.get('excess_cash_ps') or 0)
        else:
            f=stock['forecast_inputs']
            if f.get('associate'):
                f['associate']['net_profit_per_ton'][1]=required
            else:
                f['anchor']=required
            price=run_cases(stock,profile,params,m['asof'])[1]
        self.assertAlmostEqual(price,before['price'])
