"""Industry forecasts derived from audited periods in the local THS cache."""

from common import bounded


def prepare(data, cache):
    """Build forecast inputs through each industry module's ownership rules."""
    from registry import for_sector, models
    from forecast import ForecastEnv, cash_bridge

    for name, model in models().items():
        if name not in data['industry_valuation']:
            continue
        if not data.get('forecast_revision') and model.legacy_range:
            data['sectors'][name][1:3] = list(model.legacy_range)
        data['industry_valuation'][name]['method'] = model.method

    revision = data.get('conflict_revision', {})
    for stock in data['stocks']:
        stock.pop('forecast_inputs', None)
        code, sector, period = (stock[key] for key in ('code', 'sector', 'period'))
        liquidity = revision.get('cash_bridge', {}).get(code)
        model = for_sector(sector)
        special = data.get('special_valuation', {}).get(code)
        if special and special.get('review_period') != period:
            special = None
        forecast = None
        env = None
        if model.wants_forecast(stock, bool(liquidity)):
            env = ForecastEnv(data, stock, cache, revision, liquidity)
            if env.latest is None:
                forecast = {'method': 'unavailable', 'note': '缺少建模所需报表，暂停估值'}
            else:
                forecast = cash_bridge(env) if liquidity else model.forecast(env)
                if forecast is None:
                    forecast = {'method': 'unavailable'}
        elif special:
            env = ForecastEnv(data, stock, cache, revision, liquidity)
        if special and env is not None and env.latest is not None and (
                forecast is not None or getattr(model, 'special_without_forecast', False)):
            forecast = model.apply_special(env, forecast or {}, special)
        if forecast is not None:
            from operations import apply_growth
            apply_growth(env, forecast)
            if forecast['method']=='enterprise' and sector in ('煤炭','油气与石化','化工'):
                # 长协煤与一体化业务调整较慢，现货化工与原油响应更快。
                forecast['midcycle_path'] = ([.24,.58,1] if sector=='煤炭' else [.50,.82,1])
                forecast['note'] += '。三年向中枢收敛进度' + '/'.join(f'{w:.0%}' for w in forecast['midcycle_path'])
            stock['forecast_inputs'] = forecast
    # 现金流/单年盈利不能代表经济价值时，使用有明确假设的相对估值或NAV/SOTP。
    # 先计算行业盈利中枢，再按公司参数应用相对估值。
    from relative_valuation import forecast as relative_forecast, load_specs
    specs = load_specs()
    for stock in data['stocks']:
        spec = specs.get(stock['code'])
        if spec:
            env = ForecastEnv(data, stock, cache, revision, revision.get('cash_bridge', {}).get(stock['code']))
            stock['forecast_inputs'] = relative_forecast(env, spec, stock.get('forecast_inputs'))
    data['forecast_revision'] = True


def portfolio_rnpv(forecast, rate, position):
    mix=forecast['pipeline_phase3_mix']
    approval=min(1,(.578*.906*(mix+(1-mix)*.289))*(.75,1,1.20)[position])
    peak=forecast['pipeline_peak']*(.55,1,1.50)[position]*forecast['pipeline_margin']*approval
    # 开发延迟、商业化爬坡与专利期末竞争分别改变现金流时序。
    launch=forecast['pipeline_years_to_launch']+(2,0,-1)[position]
    ramp=(6,5,4)[position]
    erosion=(.65,.80,.90)[position]
    lifespan=max(1,forecast['pipeline_sales_years']-(2,0,-1)[position])
    revenue_pv=sum(peak*min(1,i/ramp)*erosion**max(0,i-lifespan+3)/(1+rate)**(launch+i)
                   for i in range(1,lifespan+1))
    costs=forecast['pipeline_cost']*sum(weight/(1+rate)**year for year,weight in enumerate((.50,.30,.20),1))
    return revenue_pv-costs


def nonoperating_per_share(stock):
    f=stock.get('forecast_inputs',{})
    if f.get('method')!='cash_bridge':
        return 0
    return (max(0,f['cash_balance']+f['trading_assets']*f['financial_asset_factor']-f['revenue']*f['reserve_ratio'])
            -f['bridge'])/stock['shares']


def associate_equity(associate, position):
    annual_profit = associate['production'][position]*associate['net_profit_per_ton'][position]
    annual_cash = annual_profit*associate['ownership']*associate['payout'][position]
    rate = associate['discount_rate'][position]
    annuity = (1-(1+rate)**-associate['years'])/rate
    return annual_cash*annuity+associate['dividend_receivable']


def cases_for(stock, profile, parameters):
    f = stock.get('forecast_inputs')
    if not f:
        return None
    method=f['method']
    _, rlo, rhi, glo, ghi, *_=parameters
    empty=[None]*3
    if method=='unavailable' or not (0<=glo<=ghi<rlo<=rhi) or not stock['shares']>0:
        return empty
    cases, terminal_shares, equity_terminal_shares=[], [], []
    stock['val_pipeline_central']=None
    for i,(r,g) in enumerate(((rhi,glo),((rhi+rlo)/2,(glo+ghi)/2),(rlo,ghi))):
        shock=(-profile['down'],0,profile['up'])[i]
        terminal=None
        h=(profile['growth']+f.get('growth_offset',0))*(.5,1,1.5)[i]
        if method=='assets':
            equity=f['begin']*f.get('short_factors',(.85,.95,1))[i]+f['anchor']*f.get('long_factors',(.45,.65,.85))[i]-f['bridge']
            if 'operating_margins' in f:
                operating_cash=f['revenue']*f['operating_margins'][i]
                equity+=operating_cash*((1+g)/(r-g) if operating_cash>=0 else sum((1+r)**-t for t in range(1,6)))
            cases.append(max(0,equity/stock['shares']))
            terminal_shares.append(None)
            equity_terminal_shares.append(None)
            continue
        if method == 'segment_fcff' and f.get('primary_engine') == 'ev_ebitda':
            path = f['cash_paths'][i]
            q = 1 + r + path['rate_spread']
            explicit = sum(v/q**t for t,v in enumerate(path['annual_cash'][:3],1))
            exit_pv = f['exit_ebitda'][i]*f['exit_multiples'][i]/q**3
            cases.append(max(0., (explicit+exit_pv-f['bridge'])/stock['shares']))
            terminal_shares.append(exit_pv/(explicit+exit_pv) if explicit+exit_pv>0 else None)
            equity_terminal_shares.append(None)
            continue
        if method == 'segment_fcff' and f.get('primary_engine') == 'fcff':
            from segment_fcff import discount
            path = f['cash_paths'][i]
            value, share = discount(path, f['bridge'], stock['shares'],
                                    r + path['rate_spread'], g + path['growth_spread'])
            if value is None:
                return empty
            cases.append(value)
            terminal_shares.append(share)
            equity_terminal_shares.append(None)
            continue
        if method in ('segment_fcff','ev_ebitda','normalized_pe','book_nav','sotp_core_investments'):
            values=list(f.get('cases') or [])
            if len(values)!=3:
                return empty
            stock['terminal_share_lo'],stock['terminal_share_hi']=None,None
            stock['terminal_share_equity_lo'],stock['terminal_share_equity_hi']=None,None
            return values
        if method=='segments_pe':
            cases.append(f['segments_values'][i]/(1+r)/stock['shares'])
            terminal_shares.append(None)
            equity_terminal_shares.append(None)
            continue
        if method=='pharma_segments':
            innov, generic = f['innov_sales'],f['generic_sales']
            grow_i=f.get('innovation_growth',.12)+(-.065,0,.065)[i]+profile['growth']-.075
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
                    weight=f['midcycle_path'][t-1] if f.get('midcycle_path') else t/horizon
                    margin=start+(end-start)*weight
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
        if associate := f.get('associate'):
            equity+=associate_equity(associate,i)
        if f.get('investment_value') is not None:
            equity+=f['investment_value'][i]
        if method=='revenue' and f.get('pipeline_peak'):
            equity+=f['cash_adjustment']
        cases.append(max(0,equity/stock['shares']))
        terminal_shares.append(terminal/(flows+terminal+extra) if flows+terminal+extra>0 else None)
        equity_terminal_shares.append(terminal/equity if terminal is not None and terminal>0 and equity>0 else None)
    # 字段名为兼容保留：lo 存中性情景、hi 存修复情景的终值占比（不是最小/最大）。
    stock['terminal_share_lo'],stock['terminal_share_hi']=terminal_shares[1:]
    stock['terminal_share_equity_lo'],stock['terminal_share_equity_hi']=equity_terminal_shares[1:]
    return cases
