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
    flat = profile.get("zero_growth", False)
    if flat:
        glo = ghi = 0
    empty=[None]*3
    if method=='unavailable' or not (0<=glo<=ghi<rlo<=rhi) or not stock['shares']>0:
        return empty
    cases, terminal_shares, equity_terminal_shares=[], [], []
    for i,(r,g) in enumerate(((rhi,glo),((rhi+rlo)/2,(glo+ghi)/2),(rlo,ghi))):
        shock=(-profile['down'],0,profile['up'])[i]
        terminal=None
        h=0 if flat else (profile['growth']+f.get('growth_offset',0))*(.5,1,1.5)[i]
        if method=='assets':
            equity=f['begin']*f.get('short_factors',(.85,.95,1))[i]+f['anchor']*f.get('long_factors',(.45,.65,.85))[i]-f['bridge']
            if 'operating_margins' in f:
                operating_cash=f['revenue']*f['operating_margins'][i]
                equity+=operating_cash*((1+g)/(r-g) if operating_cash>=0 else sum((1+r)**-t for t in range(1,6)))
            cases.append(max(0,equity/stock['shares']))
            terminal_shares.append(None)
            equity_terminal_shares.append(None)
            continue
        if method in ('ev_ebitda','normalized_pe','book_nav','sotp_core_investments'):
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
        start,normal=f.get('begin'),f.get('anchor')
        if start is None or normal is None or normal<=0:
            return empty
        end=normal*(1+shock)
        if flat:
            # 保持起点现金流，阻断利润率回升、设备及服务分段增速、增长再投资。
            horizon = {'cash_bridge': 5, 'enterprise': 3, 'owner_cycle': 3}.get(method, 8)
            opening = f['revenue'] * start
            adjustment = 0
            if method == 'enterprise':
                opening *= 1 - f['tax']
                adjustment = -f['bridge']
            elif method == 'owner_cycle' and not f.get('direct_cash_path'):
                opening *= profile['conversion']
            elif method == 'cash_bridge':
                adjustment = nonoperating_per_share(stock) * stock['shares']
            elif method == 'revenue':
                opening = f['revenue'] * bounded(start, -.4, .4)
            terminal = opening / r / (1+r)**horizon
            flows = opening / r - terminal
            equity = flows + terminal + adjustment
        elif method=='cash_bridge':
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
        if associate := f.get('associate'):
            equity+=associate_equity(associate,i)
        if f.get('investment_value') is not None:
            equity+=f['investment_value'][i]
        cases.append(max(0,equity/stock['shares']))
        terminal_shares.append(terminal/(flows+terminal) if flows+terminal>0 else None)
        equity_terminal_shares.append(terminal/equity if terminal is not None and terminal>0 and equity>0 else None)
    # 字段名为兼容保留：lo 存中性情景、hi 存修复情景的终值占比（不是最小/最大）。
    stock['terminal_share_lo'],stock['terminal_share_hi']=terminal_shares[1:]
    stock['terminal_share_equity_lo'],stock['terminal_share_equity_hi']=equity_terminal_shares[1:]
    return cases
