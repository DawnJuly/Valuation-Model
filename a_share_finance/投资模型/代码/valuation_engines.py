"""Industry forecasts derived from audited periods in the local THS cache."""

from datetime import date
from statistics import median


ENTERPRISE = {'化工': (.08, .105), '煤炭': (.082, .112), '航运': (.09, .125), '油气与石化': (.085, .115)}
REVENUE = {'计算机设备', '动力电池', '医疗器械', '医疗研发外包', '电气设备'}
OWNERS_CYCLE = {'汽车及零部件', '养殖'}


def value_or_zero(value):
    return value if value is not None else 0


def bounded(value, floor, ceiling):
    return max(floor, min(ceiling, value))


def prepare(data, cache):
    from revise_model import field, table_cache, ttm

    for name, (low, high) in ENTERPRISE.items():
        if not data.get('forecast_revision'):
            data['sectors'][name][1:3] = [low, high]
        data['industry_valuation'][name]['method'] = '正常化营业利润 FCFF'
    for name in REVENUE:
        data['industry_valuation'][name]['method'] = '收入与现金利润率分阶段折现'
    for name in OWNERS_CYCLE:
        data['industry_valuation'][name]['method'] = '中周期净利率与股东现金流'
    data['industry_valuation']['创新药']['method'] = '商业化 DCF＋管线组合 rNPV'
    data['industry_valuation']['电气设备']['method'] = '设备现金流／综合集团分部估值'
    data['industry_valuation']['医疗器械']['method'] = '设备耗材 DCF／投资型企业 NAV'

    revision=data.get('conflict_revision',{})
    for stock in data['stocks']:
        stock.pop('forecast_inputs',None)
        code, sector, period = (stock[key] for key in ('code', 'sector', 'period'))
        liquidity=revision.get('cash_bridge',{}).get(code)
        if not liquidity and sector not in ENTERPRISE.keys() | REVENUE | OWNERS_CYCLE | {'创新药'}:
            continue
        pnl = table_cache(cache, code, 'benefit')
        cash = table_cache(cache, code, 'cash')
        debt = table_cache(cache, code, 'debt')
        annual = sorted((key for key in pnl if key.endswith('-12-31') and key <= period), reverse=True)[:10]
        asof = date.fromisoformat(period)

        def at(table, day, key):
            return ttm(table, day, key) if day == period else field(table, day, key)

        def basics(day):
            revenue = at(pnl, day, 'operating_income_total') or at(pnl, day, 'operating_income')
            if not revenue or revenue <= 0:
                return None
            op = at(pnl, day, 'operating_profit')
            ebit = None if op is None else op + sum(value_or_zero(at(pnl, day, key))*sign for key,sign in (
                ('financial_interest_expenses', 1), ('financial_interest_income', -1),
                ('invest_income', -1), ('fair_changes_income', -1)))
            adj = at(pnl, day, 'index_deduct_holder_net_profit')
            ocf, capex = (at(cash, day, key) for key in ('act_cash_flow_net','pay_fixed_assets_etc_cash'))
            return (revenue / 1e8, None if ebit is None else ebit / revenue,
                    None if adj is None else adj / revenue,
                    None if None in (ocf, capex) else (ocf - capex) / revenue)

        def center(index, count):
            rows = [basics(day) for day in annual[:count]]
            observed = [row[index] for row in rows if row and row[index] is not None]
            return median(observed) if len(observed) >= min(3,count) else None

        def cash_or_debt(key):
            return value_or_zero(field(debt, period, key)) / 1e8

        latest = basics(period)
        if latest is None:
            stock['forecast_inputs']={'method':'unavailable'}
            continue
        revenue, ebit_margin, adj_margin, cash_margin = latest
        forecast = {'revenue': revenue}
        if liquidity:
            operating_margin_3, operating_margin_5=center(3,3),center(3,5)
            normal=operating_margin_3 if operating_margin_5 is None else operating_margin_5 if operating_margin_3 is None else .7*operating_margin_3+.3*operating_margin_5
            obligations=sum(cash_or_debt(key) for key in ('short_term_loans','year_non_current_debt','long_term_loan',
                                                         'bonds_payable','lease_debt','minority_equity'))
            forecast.update(method='cash_bridge',begin=cash_margin,anchor=normal,cash_balance=cash_or_debt('cash'),
                            trading_assets=cash_or_debt('trade_financial_assets'),bridge=obligations,**liquidity,
                            note='经营现金流折现后加可核对流动资产，扣营运现金储备、融资及少数股东权益。')
        elif code == '002432.SZ':
            if period=='2026-09-30':
                funding=sum(cash_or_debt(key) for key in ('short_term_loans','year_non_current_debt','long_term_loan',
                                                         'bonds_payable','lease_debt','deferred_tax_debt','minority_equity'))
                forecast.update(method='assets',begin=cash_or_debt('trade_financial_assets'),anchor=265.1334951063,
                                bridge=funding-max(0,cash_or_debt('cash')-.15*revenue),partial=True,
                                source='https://static.cninfo.com.cn/finalpage/2026-10-30/1225645012.PDF#page=8',
                                note='单列金融资产账面价值压力测试并扣债务税项；主营现金流与投资穿透仍待验证')
            else:
                forecast.update(method='unavailable')
        elif code == '600276.SH' and period == '2026-09-30':
            forecast.update(method='pharma_segments', innov_sales=138.71*4/3, generic_sales=76.05*4/3,
                            innovation_cash_margin=.235,generic_cash_margin=.14,
                            cash_adjustment=427.9513-4.22-.15*(138.71+76.05)*4/3,
                            license_payment=1.75*7*.85, source='https://static.cninfo.com.cn/finalpage/2026-10-28/1225629197.PDF#page=4',
                            licensing_source='https://www.sec.gov/Archives/edgar/data/14272/000001427226000024/bmy-20260930.htm')
        elif code=='688235.SH' and period=='2026-09-30':
            forecast.update(method='revenue',partial=True,begin=.16,anchor=.185,extra=.05,
                            note='按已商业化产品的收入及公司运营指引估算；未上市管线及净现金另行核对',
                            source='https://ir.beonemedicines.com/news/beone-medicines-announces-third-quarter-2026-financial-results-and-business-updates/090a271d-e1d2-4195-b14c-36ffab8c3614')
        elif sector in ENTERPRISE and code!='600028.SH':
            current_loan = sum(cash_or_debt(key) for key in ('short_term_loans','year_non_current_debt',
                                                           'long_term_loan','bonds_payable','lease_debt'))
            surplus = max(0, cash_or_debt('cash')-.04*revenue)
            equity = cash_or_debt('parent_holder_equity_total')
            minority = max(0, cash_or_debt('holder_equity_total')-equity) if cash_or_debt('holder_equity_total') else max(
                0, cash_or_debt('assets_total')-cash_or_debt('total_debt')-equity)
            margin = center(1,5)
            long = center(1,10)
            if margin is not None and long is not None:
                margin = .8*margin + .2*long
            note = '以现有收入规模和历史经营利润率估计周期中枢；企业价值扣净融资负债及少数股东权益'
            if code=='600309.SH' and period=='2026-09-30' and margin is not None:
                # Product gross margins from H1 2026 and H1 2025, before operating overhead.
                segments=[(449.566,327.959,368.878,274.158),(477.376,444.896,349.336,350.635),
                          (225.477,188.778,156.281,141.355),(130.474,120.059,113.298,96.920)]
                gross=sum(now*(1-(cost/now+prior_cost/prior)/2)
                          for now,cost,prior,prior_cost in segments)/sum(segment[0] for segment in segments)
                # Scale the product margin change back to consolidated revenue after intersegment eliminations.
                weight=sum(segment[0] for segment in segments)/1184.488
                product_actual=sum(revenue-cost for revenue,cost,_,_ in segments)/1184.488
                current_gross=(1184.488-983.133)/1184.488
                product_normal=gross*weight + (current_gross-product_actual)
                margin=.70*margin+.30*(ebit_margin+product_normal-current_gross)
                note='聚氨酯、石化、新材料按披露收入和毛利校验；未披露产品级净利润和维护资本开支'
                forecast['source']='https://static.cninfo.com.cn/finalpage/2026-08-25/1225497561.PDF#page=180'
            forecast.update(method='enterprise', begin=ebit_margin, anchor=margin, bridge=current_loan-surplus+minority,
                            secondary=bounded(revenue*(margin or 0)*.75/max(1,equity+current_loan-surplus+minority),.065,.28),
                            tax=.25,note=note)
        elif sector in OWNERS_CYCLE or code=='600028.SH':
            margin = center(2,5)
            long = center(2,10)
            if margin is not None and long is not None:
                margin = .85*margin + .15*long
            if revision and stock['track'] in ('商用车','汽车零部件'):
                recent=center(2,3)
                if recent is not None and margin is not None:
                    margin=.60*margin+.40*recent
            if revision and margin is not None and margin>0 and adj_margin is not None:
                start=cash_margin if cash_margin is not None else adj_margin*data['industry_valuation'][sector]['conversion']
                start=bounded(start,-2*margin,max(.12,2*margin))
            elif margin is not None and margin > 0 and adj_margin is not None:
                actual_cash = cash_margin if cash_margin is not None else adj_margin
                start = min(adj_margin,actual_cash)
                start = bounded(start,-2*margin,1.35*margin)
            else:
                start = None
            forecast.update(method='owner_cycle',begin=start,anchor=margin,observed_cash=cash_margin is not None,
                            note='近年与十年扣非净利率按当前收入统一量纲；亏损和现金压力在显式期保留')
            if revision:
                forecast.update(direct_cash_path=True,note='实际现金率过渡到中周期净利率乘可分配率；起点现金率不再二次打折')
            if code=='600028.SH':
                forecast['note']='综合炼化采用普通股盈利现金流；租赁、贸易融资、联营权益有待分部桥接'
        elif sector in REVENUE:
            m = center(3,5)
            profit = center(2,5)
            current = adj_margin
            conversion = data['industry_valuation'][sector]['conversion']
            if current is not None and profit is not None:
                expected=(.55*current+.45*profit)*conversion
                normal = .45*expected+.55*bounded(m,.35*expected,1.25*expected) if m is not None and expected>0 else expected
            else:
                normal = m
            baseline = ttm(pnl,asof.replace(year=asof.year-1).isoformat(),'operating_income_total')
            observed = revenue*1e8/baseline-1 if baseline and baseline>0 else None
            growth_limit=.035 if revenue>2000 else .07
            forecast.update(method='revenue',begin=cash_margin,anchor=normal,observed_cash=cash_margin is not None,
                            cash_median=m,expected_margin=expected if current is not None and profit is not None else None,
                            extra=bounded((observed-data['industry_valuation'][sector]['growth'])*.30,-.035,growth_limit)
                            if observed is not None else 0,
                            note='八年收入和现金利润率分别推演；研发及资本开支已压低历史现金流')
            service=revision.get('service_split',{}).get(code)
            if service and service['period']==period:
                forecast.update(service_sales=service['reported_service_sales']*12/service['reported_months'],
                                service_margin=service['cash_margin'],service_growth=service['growth'],
                                source=service['source'],note='设备和装机后服务独立预测；服务先从集团现金率中拆出，防止重复相加')
            if code=='600089.SH':
                forecast.update(partial=True,note='电气、煤炭和硅料业务结构差异较大；集团现金流试算等待分部修正',
                                source='https://static.cninfo.com.cn/finalpage/2026-08-22/1225493638.PDF')
        else:
            forecast.update(method='unavailable')
        special=data.get('special_valuation',{}).get(code)
        if special and special['review_period']==period:
            forecast.update(special,partial=False)
            if code=='688235.SH':
                cash=forecast['cash_usd_million']*forecast['cash_availability']
                cash-=forecast['debt_usd_million']+forecast['royalty_liability_usd_million']
                forecast['cash_adjustment']=cash*forecast['usd_cny_assumption']/100-.06*revenue
            elif code=='600089.SH':
                profit=forecast['forecast_attributable_profit']
                totals=[sum(earnings*factors[i]*multiples[i] for earnings,factors,multiples in
                            zip(profit,forecast['profit_factors'],forecast['multiples'])) for i in range(3)]
                forecast.update(method='segments_pe',begin=sum(profit),anchor=totals[1],segments_values=totals)
        stock['forecast_inputs']=forecast
    data['forecast_revision']=True


def portfolio_rnpv(forecast, rate, position):
    mix=forecast['pipeline_phase3_mix']
    approval=min(1,(.578*.906*(mix+(1-mix)*.289))*(.75,1,1.20)[position])
    peak=forecast['pipeline_peak']*(.55,1,1.50)[position]*forecast['pipeline_margin']*approval
    launch=forecast['pipeline_years_to_launch']
    lifespan=forecast['pipeline_sales_years']
    revenue_pv=sum(peak*min(1,i/3)*.9**max(0,i-lifespan+3)/(1+rate)**(launch+i)
                   for i in range(1,lifespan+1))
    costs=forecast['pipeline_cost']*sum(weight/(1+rate)**year for year,weight in enumerate((.50,.30,.20),1))
    return revenue_pv-costs


def nonoperating_per_share(stock):
    f=stock.get('forecast_inputs',{})
    if f.get('method')!='cash_bridge':
        return 0
    return (max(0,f['cash_balance']+f['trading_assets']*f['financial_asset_factor']-f['revenue']*f['reserve_ratio'])
            -f['bridge'])/stock['shares']


def cases_for(stock, profile, parameters):
    f = stock.get('forecast_inputs')
    if not f:
        return None
    method=f['method']
    _, rlo, rhi, glo, ghi, *_=parameters
    empty=[None]*3
    if method=='unavailable' or not (0<=glo<=ghi<rlo<=rhi) or not stock['shares']>0:
        return empty
    cases, terminal_shares=[], []
    stock['val_pipeline_central']=None
    for i,(r,g) in enumerate(((rhi,glo),((rhi+rlo)/2,(glo+ghi)/2),(rlo,ghi))):
        shock=(-profile['down'],0,profile['up'])[i]
        h=profile['growth']*(.5,1,1.5)[i]
        if method=='assets':
            equity=f['begin']*f.get('short_factors',(.85,.95,1))[i]+f['anchor']*f.get('long_factors',(.45,.65,.85))[i]-f['bridge']
            if 'operating_margins' in f:
                operating_cash=f['revenue']*f['operating_margins'][i]
                equity+=operating_cash*((1+g)/(r-g) if operating_cash>=0 else sum((1+r)**-t for t in range(1,6)))
            cases.append(max(0,equity/stock['shares']))
            terminal_shares.append(None)
            continue
        if method=='segments_pe':
            cases.append(f['segments_values'][i]/(1+r)/stock['shares'])
            terminal_shares.append(None)
            continue
        if method=='pharma_segments':
            innov, generic = f['innov_sales'],f['generic_sales']
            grow_i=(.055,.12,.185)[i]+profile['growth']-.075
            grow_m=(-.12,-.075,-.025)[i]
            margin_i=f['innovation_cash_margin']*(1+shock)
            margin_m=f['generic_cash_margin']*(1+shock)
            def cash(t):
                i_sales=innov*(1+grow_i)**min(t,5)*(1+(grow_i+g)/2)**max(0,t-5)
                m_sales=generic*(1+grow_m)**t
                return i_sales*margin_i,m_sales*margin_m
            flows=sum(sum(cash(t))/(1+r)**t for t in range(1,9))
            innovation, mature=cash(8)
            terminal=(innovation*(1+g)/(r-g)+mature*.98/(r+.02))/(1+r)**8
            license_value=f['license_payment']/(1+r)
            equity=flows+terminal+f['cash_adjustment']+license_value
        else:
            start,normal=f.get('begin'),f.get('anchor')
            if start is None or normal is None or normal<=0:
                return empty
            end=normal*(1+shock)
            if method=='cash_bridge':
                horizon=5
                target=f['revenue']*end*(1+h)**horizon
                opening=f['revenue']*start
                flows=sum((opening+(target-opening)*t/horizon)/(1+r)**t for t in range(1,horizon+1))
                terminal=target*(1+g)/(r-g)/(1+r)**horizon
                equity=flows+terminal+nonoperating_per_share(stock)*stock['shares']
            elif method in ('enterprise','owner_cycle'):
                horizon=3
                def cash(t):
                    margin=start+(end-start)*t/horizon
                    reinvestment=(1-f['tax'])*(1-max(0,h)/f['secondary']) if method=='enterprise' else profile['conversion']
                    if f.get('direct_cash_path'):
                        return f['revenue']*(1+h)**t*(start+(end*reinvestment-start)*t/horizon)
                    return f['revenue']*(1+h)**t*margin*reinvestment
                terminal_reinvestment=(1-f['tax'])*(1-g/f['secondary']) if method=='enterprise' else profile['conversion']
                terminal=f['revenue']*(1+h)**horizon*(1+g)*end*terminal_reinvestment/(r-g)/(1+r)**horizon
                flows=sum(cash(t)/(1+r)**t for t in range(1,horizon+1))
                equity=flows+terminal-(f['bridge'] if method=='enterprise' else 0)
            else:
                horizon=8
                h=bounded(h+f['extra']*(.5,1,1.5)[i],-.035,.28)
                service=f.get('service_sales',0)
                service_margin=f.get('service_margin',0)
                equipment=f['revenue']-service
                start_margin=(f['revenue']*bounded(start,-.4,.4)-service*service_margin)/equipment
                end_margin=(f['revenue']*end-service*service_margin*(1+shock))/equipment
                def cash(t):
                    sales=equipment*(1+h)**min(t,4)*(1+(h+g)/2)**max(0,t-4)
                    margin=start_margin+(end_margin-start_margin)*t/horizon
                    if not service:
                        return sales*margin
                    sh=f['service_growth'][i]
                    service_sales=service*(1+sh)**min(t,4)*(1+(sh+g)/2)**max(0,t-4)
                    return sales*margin+service_sales*service_margin*(1+shock*t/horizon)
                terminal=cash(horizon)*(1+g)/(r-g)/(1+r)**horizon
                flows=sum(cash(t)/(1+r)**t for t in range(1,horizon+1))
                equity=flows+terminal
        extra=portfolio_rnpv(f,r,i) if f.get('pipeline_peak') else 0
        if i==1 and f.get('pipeline_peak'):
            stock['val_pipeline_central']=extra/stock['shares']
        equity+=extra
        if method=='revenue' and f.get('pipeline_peak'):
            equity+=f['cash_adjustment']
        cases.append(max(0,equity/stock['shares']))
        terminal_shares.append(terminal/(flows+terminal+extra) if flows+terminal+extra>0 else None)
    stock['terminal_share_lo'],stock['terminal_share_hi']=terminal_shares[1:]
    return cases


def implied_operating_margin(stock, profile, parameters):
    """Solve the central case for the applicable normalized margin at today's price."""
    forecast=stock.get('forecast_inputs',{})
    method=forecast.get('method')
    if method not in {'enterprise','owner_cycle','revenue'} or forecast.get('begin') is None or not forecast.get('anchor'):
        return None
    if method!='enterprise':
        first, second=.25,.50
        probe={**stock,'forecast_inputs':{**forecast,'anchor':first}}
        center1=cases_for(probe,profile,parameters)[1]
        probe['forecast_inputs']['anchor']=second
        center2=cases_for(probe,profile,parameters)[1]
        if center1 is None or center2 is None or not 0<center1<center2:
            return None
        per_margin=(center2-center1)/(second-first)
        return first+(stock['price']/(1+stock['premium'])-center1)/per_margin
    _,rlo,rhi,glo,ghi,*_=parameters
    r,g=(rlo+rhi)/2,(glo+ghi)/2
    if not 0<=g<r or stock['shares']<=0:
        return None
    h=profile['growth']
    after_tax=1-forecast['tax']
    roic=forecast['secondary']
    operating_investment=after_tax*(1-max(0,h)/roic)
    terminal_investment=after_tax*(1-g/roic)
    annual=[forecast['revenue']*((1+h)/(1+r))**t*operating_investment for t in (1,2,3)]
    intercept=sum(flow*forecast['begin']*(1-t/3) for t,flow in enumerate(annual,1))
    coefficient=sum(flow*t/3 for t,flow in enumerate(annual,1))
    coefficient+=forecast['revenue']*((1+h)/(1+r))**3*(1+g)*terminal_investment/(r-g)
    price_before_premium=stock['price']/(1+stock['premium'])
    implied_ev=price_before_premium*stock['shares']+forecast['bridge']
    return (implied_ev-intercept)/coefficient if coefficient>0 else None
