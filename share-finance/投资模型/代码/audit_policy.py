"""Cross-statement consistency checks for the 2026-12-15.5 revision."""
from statistics import mean, median



def leader_premium(ratio):
    return .02 * min(4, ratio-1) if ratio is not None and ratio >= 2 else 0.


def refresh_leaders(data):
    for item in data['leaders'].values():
        a,b = item['first'][2],item['second'][2]
        x,y = item['ttm_first'],item.get('ttm_rival',item['ttm_second'])
        ratio = a/b if a and b and a>0 and b>0 else None
        trailing = x/y if x and y and x>0 and y>0 else None
        annual = leader_premium(ratio)
        incomplete = ('candidate_count' in item and
                      min(item['sample'], item['ttm_count']) < item['candidate_count'])
        status = ('主营利润口径待核验' if item.get('hold') else
                  '同行样本少于3家' if item['sample']<3 else
                  '同花顺主数据缺项' if incomplete else '年报倍数未达标' if not annual
                  else 'TTM数据不可比' if trailing is None else 'TTM倍数低于2' if trailing<2 else '通过双期核验')
        item.update(ratio=ratio,ttm_ratio=trailing,annual_premium=annual,premium_status=status,
                    premium=annual if status=='通过双期核验' else 0.)
    for s in data['stocks']:
        item=data['leaders'][s['track']]
        s['premium']=item['premium'] if item['first'][0]==s['code'] else 0.


def cash_quality(data, cache, *, book_only=False):
    from revise_model import field, table_cache, ttm
    from refresh_prices import ratio, clip
    for s in data['stocks']:
        if s['sector'] in ('银行','保险'):
            s['cover']=s['cfo3pct']=s['cfo5pct']=None
            continue
        pnl, debt, cash=(table_cache(cache,s['code'],k) for k in ('benefit','debt','cash'))
        periods=[str(row['year'])+'-12-31' for row in s['annual_finance']]
        conversion, fractions=[], []
        for i,day in enumerate(periods):
            income=field(pnl,day,'net_profit')
            conversion.append(ratio(field(cash,day,'act_cash_flow_net'),income))
            portion=ratio(field(pnl,day,'parent_holder_net_profit'),income)
            if i<3 and portion is not None and 0<portion<=1:
                fractions.append(portion)
        day=s['period']
        book=ratio(field(debt,day,'parent_holder_equity_total'),field(debt,day,'holder_equity_total'))
        use_income=len(fractions)>=2 and not book_only
        share=median(fractions) if use_income else book
        if share is None or share<=0:
            raise ValueError(s['code']+' 缺少现金归属依据')
        share=min(1.,share)
        for n in (3,5):
            values=[v for v in conversion[:n] if v is not None]
            s[f'cfo{n}pct']=median(values) if len(values)>=2 else None
        s['cash_net_ttm']=ttm(pnl,day,'net_profit')
        if s['cash_net_ttm'] is not None:
            s['cash_net_ttm']/=1e8
        s['cover']=ratio(s['cfo'],s['cash_net_ttm'])
        positive=[r['fcf']>0 for r in s['annual_finance'][:3] if r['fcf'] is not None]
        components=[]
        if s['cfo3pct'] is not None:
            components.append(clip(100*(s['cfo3pct']-.5)))
        if len(positive)>=2:
            components.append(100*mean(positive))
        s['factor2']=mean(components) if components else None
        # Only the consolidated CFO-capex term needs attribution. Already attributable
        # earnings, FCFF / net debt bridges, NAV, SOTP and pipeline cases stay untouched.
        method=s.get('forecast_inputs',{}).get('method')
        applies=(method in ('owner_cycle','revenue') and s['sector']!='创新药' or
                 method is None and data['industry_valuation'][s['sector']]['family']!='toll'
                 and s['code']!='600674.SH')
        s.update(cash_parent_share=share if applies else None,
                 cash_share_basis=('三年利润占比中位' if use_income else '期末权益占比') if applies else '',
                 cash_parent_book=book, cash_share_samples=fractions, cash_conversion_series=conversion)
        if applies and method:
            f=s['forecast_inputs']
            if f.get('begin') is not None and f.pop('observed_cash',False):
                f['begin']*=share
            if method=='revenue' and f.get('cash_median') is not None:
                observed=f['cash_median']*share
                expected=f.get('expected_margin')
                f['anchor']=(.45*expected+.55*max(.35*expected,min(1.25*expected,observed))
                             if expected is not None and expected>0 else observed)


def dividend_check(s):
    dps,earnings=s.get('dps'),s.get('parent')
    s['payout_proxy']=None
    if dps is None:
        state='分红待核'
    elif dps==0:
        state='无现金分红'
    elif earnings is None:
        state='盈利待核'
    elif earnings<=0:
        state='亏损期分红'
    else:
        s['payout_proxy']=dps*s['shares']/earnings
        state='股息超过盈利' if s['payout_proxy']>1 else '盈利覆盖'
    s['payout_flag']=state
