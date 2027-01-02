"""Industry forecasts derived from audited periods in the local THS cache."""

from common import bounded, value_or_zero


def prepare(data, cache):
    """Build forecast inputs through each industry module's ownership rules."""
    from registry import for_sector, models
    from base import IndustryModel
    from forecast import ForecastEnv, cash_bridge
    from post_period import apply_post_period
    from restricted_cash import restricted_cash

    # 相对估值在 prepare 阶段取账面值，必须在行业预测前完成期后分派与资本调整。
    apply_post_period(data)
    restricted_cash(data)

    for name, model in models().items():
        if name not in data['industry_valuation']:
            continue
        if not data.get('forecast_revision') and model.legacy_range:
            data['sectors'][name][1:3] = list(model.legacy_range)
        data['industry_valuation'][name]['method'] = model.method

    from history import evidence
    from cash_reconciliation import deposit_index, deposit_neutral
    movements = deposit_index(evidence('经营保证金变动.json')['rows'], data['asof'])
    revision = data.get('conflict_revision', {})
    non_equity_dcf = ('银行', '保险', '证券', '高速公路')

    def attach_credit(env, stock, liquidity):
        if env is None or liquidity is not None or stock['sector'] in non_equity_dcf or env.latest is None:
            return
        credit = env.interest_cash_credit()
        if credit:
            stock['interest_cash_credit'] = credit

    for stock in data['stocks']:
        stock.pop('forecast_inputs', None)
        stock.pop('equity_cash', None)
        stock.pop('interest_cash_credit', None)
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
            attach_credit(env, stock, liquidity)
            if env.latest is None:
                forecast = {'method': 'unavailable', 'note': '缺少建模所需报表，暂停估值'}
            else:
                forecast = cash_bridge(env) if liquidity else model.forecast(env)
                if forecast is None:
                    forecast = {'method': 'unavailable'}
        elif special:
            env = ForecastEnv(data, stock, cache, revision, liquidity)
            attach_credit(env, stock, liquidity)
        if special and env is not None and env.latest is not None and (
                forecast is not None or getattr(model, 'special_without_forecast', False)):
            forecast = model.apply_special(env, forecast or {}, special)
        if (forecast is None and data['industry_valuation'][sector]['family'] != 'roy'
                and not hasattr(model, 'scenarios')):
            env = ForecastEnv(data, stock, cache, revision, liquidity)
            attach_credit(env, stock, liquidity)
            stock['equity_cash'] = env.equity_cash()
        # 股权所有者收益以货币资金总额为资产起点。内部划转不得同时外推为经营现金。
        if stock.get('equity_cash') and (forecast is None or forecast.get('owner_earnings')):
            neutral = deposit_neutral(stock, movements.get(code, {}))
            if neutral:
                stock['equity_cash']['deposit_neutral'] = neutral
        if forecast is not None:
            if forecast['method']=='enterprise' and sector in ('煤炭','油气与石化','化工'):
                # 长协煤与一体化业务调整较慢，现货化工与原油响应更快。
                forecast['midcycle_path'] = ([.24,.58,1] if sector=='煤炭' else [.50,.82,1])
                forecast['note'] = forecast['note'].rstrip('。') + '。三年向中枢收敛进度' + '/'.join(f'{w:.0%}' for w in forecast['midcycle_path'])
            stock['forecast_inputs'] = forecast
        method = (stock.get('forecast_inputs') or {}).get('method')
        if method not in (None, 'owner_cycle') or stock['sector'] in non_equity_dcf:
            stock.pop('interest_cash_credit', None)
        # 利息与超额现金归因只服务所有者收益DCF：owner_cycle或基础行业输入的通用路径。
        # 有色金属等自定义inputs以价格锚计算盈利，不消费owner_earnings_detail，故不保留归因。
        owner_cash_path = (method == 'owner_cycle' or
                           (method is None and stock['sector'] not in non_equity_dcf
                            and data['industry_valuation'][sector]['family'] != 'roy'
                            and not hasattr(model, 'scenarios')
                            and type(model).inputs is IndustryModel.inputs))
        stock['owner_cash_path'] = owner_cash_path
        if not owner_cash_path:
            stock.pop('interest_cash_credit', None)
    # 现金流/单年盈利不能代表经济价值时，使用有明确假设的相对估值或NAV/SOTP。
    # 先计算行业盈利中枢，再按行业参数应用相对估值；不使用证券代码或名称分派。
    from relative_valuation import forecast as relative_forecast, load_specs
    specs = load_specs()
    for stock in data['stocks']:
        spec = specs.get(stock['sector'])
        if spec:
            env = ForecastEnv(data, stock, cache, revision, revision.get('cash_bridge', {}).get(stock['code']))
            stock['forecast_inputs'] = relative_forecast(env, spec, stock.get('forecast_inputs'))
    from environmental_obligations import environmental_obligations
    environmental_obligations(data)
    from cost_of_capital import attach
    attach(data, cache)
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


def record_dcf(stock, rate, growth, horizon, flows, terminal, bridge):
    """未截零股权价值 = 显式现值 + 终值现值 + 经营外净调整。单位为元/股。"""
    shares = stock['shares']
    stock['central_dcf'] = dict(rate=rate, growth=growth, years=horizon,
                                explicit=flows / shares, terminal=terminal / shares,
                                bridge=bridge / shares)


def cases_for(stock, profile, parameters, rate_shift=0.0, market_rates=True):
    f = stock.get('forecast_inputs')
    if not f:
        return None
    method=f['method']
    if market_rates:
        from cost_of_capital import scenario_parameters
        parameters = scenario_parameters(stock, parameters)
    _, rlo, rhi, glo, ghi, *_=parameters
    rlo += rate_shift
    rhi += rate_shift
    flat = profile.get("zero_growth", False)
    if flat:
        glo = ghi = 0
    empty=[None]*3
    if method=='unavailable' or not (0<=glo<=ghi and 0.02<rlo<=rhi) or not stock['shares']>0:
        return empty
    cases, terminal_shares, equity_terminal_shares=[], [], []
    # 永续终值只在 (r - g) 足够大时才有经济意义；否则低利率修复情景会把
    # 终值放大成占主导的数学假象。这里统一下调该情景的终值增速，使
    # r - g 至少保留 2 个百分点，而不是接受近奇点的伪精确估值。
    MIN_TERMINAL_SPREAD = 0.02
    for i,(r,g) in enumerate(((rhi,glo),((rhi+rlo)/2,(glo+ghi)/2),(rlo,ghi))):
        g = min(g, r - MIN_TERMINAL_SPREAD)
        shock=(-profile['down'],0,profile['up'])[i]
        terminal=None
        h=0 if flat else (profile['growth']+f.get('growth_offset',0))*(.5,1,1.5)[i]
        if method=='assets':
            equity=f['begin']*f.get('short_factors',(.85,.95,1))[i]+f['anchor']*f.get('long_factors',(.45,.65,.85))[i]-f['bridge']
            if 'operating_margins' in f:
                operating_cash=f['revenue']*f['operating_margins'][i]
                equity+=operating_cash*((1+g)/(r-g) if operating_cash>=0 else sum((1+r)**-t for t in range(1,6)))
            equity+=value_or_zero(stock.get('post_period_capital_ps'))*stock['shares']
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
            cases.append(f['segments_values'][i]/(1+r)/stock['shares']
                         + value_or_zero(stock.get('post_period_capital_ps')))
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
                reinvestment=(1-f['tax'])*(1-max(0,h)/f['secondary']) if method=='enterprise' else (1.0 if f.get('owner_earnings') else profile['conversion'])
                if f.get('direct_cash_path'):
                    return f['revenue']*(1+h)**t*(start+(end*reinvestment-start)*t/horizon)
                return f['revenue']*(1+h)**t*margin*reinvestment
            if method == 'enterprise':
                terminal_conversion = 1 - g / f['secondary']
                if f.get('terminal_conversion_cap') is not None:
                    terminal_conversion = min(terminal_conversion, f['terminal_conversion_cap'])
                terminal_reinvestment = (1 - f['tax']) * terminal_conversion
            else:
                terminal_reinvestment = 1.0 if f.get('owner_earnings') else profile['conversion']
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
        attributable_terminal = terminal
        parent_share = 1.0
        if method == 'enterprise':
            if f.get('economic_minority'):
                # 合并口径 FCFF 减去净债务后，按经济少数股东份额计价；
                # 独立投资与期后资本仍在归母股权桥中单独加回。
                minority = f.get('minority_book', 0.0)
                parent_share = 1 - f['economic_minority']['share']
                equity = parent_share * (equity + minority)
                attributable_terminal = terminal * parent_share
            # 只调整估值日股权桥，不反向改变报告期投入资本和经营回报。
            equity -= stock.get('cash_distributed', 0.)
            environmental = stock.get('environmental_remaining_yi')
            if environmental is None:
                raise ValueError(f"{stock['code']} 缺少企业现金流路径的环境义务数据")
            # 复垦与弃置义务按与少数股东相同的经济份额归属于母公司；受限资金和
            # 专项资产已经在现金桥或净义务中扣除，不能再次扣减。
            equity -= environmental * parent_share
        if associate := f.get('associate'):
            equity+=associate_equity(associate,i)
        if f.get('investment_value') is not None:
            equity+=f['investment_value'][i]
        if method in ('owner_cycle','revenue'):
            equity+=value_or_zero(stock.get('excess_cash_ps'))*stock['shares']
        # 报告期后完成的定增、配售和期权行权净募集资金在估值日已进入股权资本。
        # 项目仍按报告期经营现金流估值，募资额只加回股权桥，不改写经营资本回报。
        equity+=value_or_zero(stock.get('post_period_capital_ps'))*stock['shares']
        if i == 1:
            record_dcf(stock, r, g, horizon, flows, terminal, equity - (flows + terminal))
        cases.append(max(0,equity/stock['shares']))
        terminal_shares.append(terminal/(flows+terminal) if flows+terminal>0 else None)
        equity_terminal_shares.append(attributable_terminal/equity
                                     if terminal is not None and attributable_terminal>0 and equity>0 else None)
    # 字段名为兼容保留：lo 存中性情景、hi 存修复情景的终值占比（不是最小/最大）。
    stock['terminal_share_lo'],stock['terminal_share_hi']=terminal_shares[1:]
    stock['terminal_share_equity_lo'],stock['terminal_share_equity_hi']=equity_terminal_shares[1:]
    return cases
