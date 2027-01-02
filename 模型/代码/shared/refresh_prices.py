"""Reprice a model snapshot with one complete closing-date data set."""
import argparse
import json
import math
import sys
from pathlib import Path

CODE=Path(__file__).resolve().parents[1]
SHARED=Path(__file__).resolve().parent
for _path in (SHARED, CODE):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from audit import dividend_check,refresh_leaders
from dividend_quality import yield_score
from cross_listing import DEFAULT_AH_POLICY, bonus as ah_bonus, current_spreads, tier as ah_tier
from industry_valuation import run_cases
from diagnostics import company_notes as diagnostic_notes, replace_company_note
from valuation_percentiles import trailing_peg, valuation_position
from valuation_engines import nonoperating_per_share
import statistics
from collections import defaultdict
from datetime import date, timedelta
from itertools import product

PACKAGE=CODE.parent
FINANCIAL_SECTORS=('银行','保险','证券')


def industry_quota(count, settings):
    requested=(settings["small_limit"] if count<=settings["small_threshold"]
               else math.ceil(count*settings["ratio"]))
    return min(count,settings["cap"],requested)


def ago(stamp, years):
    try:
        return stamp.replace(year=stamp.year-years)
    except ValueError:
        return stamp.replace(year=stamp.year-years,day=28)


def pos(n):return isinstance(n,(float,int)) and n>0
def ratio(x,y):
 return x/y if isinstance(x,(float,int)) and pos(y) else None
def pct(xs,c):
 vals=[x for x in xs if pos(x)]
 if not vals or not pos(c):return None
 return (sum(x<c for x in vals)+.5*sum(x==c for x in vals))/len(vals)
def q(xs,p):
 a=sorted(x for x in xs if pos(x))
 if not a:return None
 i=(len(a)-1)*p;l=int(i)
 return a[l]+(a[math.ceil(i)]-a[l])*(i-l)
def med(vals):
 vals=[x for x in vals if pos(x)]
 return statistics.median(vals) if vals else None
def clip(x):return max(0,min(100,x))


def multiple_cases(data, sector, roe, anchor, corrected_ps):
    """Return the multiple and terminal-value share for each valid valuation case."""
    typ,rlo,rhi,glo,ghi,*_=data['sectors'][sector]
    if not pos(anchor) or not 0<rlo<=rhi or glo>ghi:
        return []
    if typ in ('PB','PE'):
        if not pos(roe) or rlo<=min(ghi,.8*roe):
            return []
        cases=[]
        for r,raw_g in product((rlo,rhi),(glo,ghi)):
            g=min(raw_g,.8*roe)
            multiple=(roe-g)/(r-g) if typ=='PB' else (1-g/roe)*(1+g)/(r-g)
            cases.append((multiple,None))
        return cases
    if rlo<=ghi:
        return []
    if typ=='FCF':
        return [((1+g)/(r-g),None) for r,g in product((rlo,rhi),(glo,ghi))]
    returns=data['innov_reinvestment']
    margins=data['innov_margin']
    ramp=data['innov_growth']
    if returns<=ghi or margins[0]<=0 or margins[0]>margins[1] or ramp[0]>ramp[1] or ramp[0]<=-1:
        return []
    if corrected_ps and ramp[1]>returns:
        return []
    cases=[]
    for r,g,margin,h in product((rlo,rhi),(glo,ghi),margins,ramp):
        discount=(1+h)/(1+r)
        mature_margin=margin*(1-g/returns)
        early_margin=margin*(1-h/returns) if corrected_ps else mature_margin
        phase=early_margin*sum((year/5)*discount**year for year in range(1,6))
        terminal=mature_margin*discount**5*(1+g)/(r-g)
        value=phase+terminal
        if value>0:
            cases.append((value,terminal/value))
    return cases


def tier_points(pct, cutoffs, points):
    """Thresholds are inclusive lower bounds in percentage points."""
    from bisect import bisect_right
    return points[bisect_right(cutoffs, pct)]


def exposure_pct(event, shares):
    if event.get('shares_affected') and shares:
        return event['shares_affected'] / (shares * 1e6)  # 总股本单位为亿股，结果为百分点
    return event.get('ratio_pct')


def capital_adjustments(events, asof, shares=None, central=None):
    from calendar import monthrange

    end = date.fromisoformat(asof)

    def start(months):
        y, m = divmod(end.year * 12 + end.month - 1 - months, 12)
        return date(y, m+1, min(end.day, monthrange(y, m+1)[1]))

    annual, half = start(12), start(6)
    bands = {
        '发行或转股': ([.5, 2, 5, 10], [.5, 1, 2, 4, 6]),
        '激励': ([.1, .5], [.25, .5, 1]),
        '流通增加': ([.5, 2, 5], [.25, .5, 1, 2]),
        '质押': ([.5, 2, 5], [.5, 1, 2, 4]),
        '司法拍卖': ([1, 5], [2, 4, 6]),
    }

    def eligible(event):
        disclosed = date.fromisoformat(event['published'])
        when = date.fromisoformat(event.get('date') or event['published'])
        return (event.get('url') and event.get('confirmed')
                and disclosed <= end and annual <= when <= end)

    # 同一批股份先计入发行、后在限售期届满时计入流通增加，只能扣一次。
    issued_lots={event.get('lot_id') for event in events
                 if event['kind']=='发行或转股' and event.get('lot_id') and eligible(event)}
    applied, bonus = {}, 0
    for event in events:
        kind = event['kind']
        if not eligible(event):
            continue
        disclosed = date.fromisoformat(event['published'])
        when = date.fromisoformat(event.get('date') or event['published'])
        if kind=='流通增加' and event.get('lot_id') in issued_lots:
            continue
        if kind == '回购注销':
            if (when >= half and event.get('date') and event.get('market_buyback')
                    and event.get('cancelled') and event.get('before', 0) > 0
                    and event['before'] <= 100 * event['cancelled'] <= 100 * event['before']):
                size = 100 * event['cancelled'] / event['before']
                price = event.get('average_price')
                value = tier_points(size, [2, 3], [2, 3, 4])
                if pos(price) and pos(central):
                    value += 1 if price <= .8*central else -1 if price > central else 0
                else:
                    value = 1
                bonus = max(bonus, value)
        elif not (event.get('clearly_positive') and event.get('reason', '').strip()):
            pct = exposure_pct(event, shares)
            band = '激励' if kind=='发行或转股' and event.get('incentive') and pct is not None and pct<2 else kind
            points = tier_points(pct or 0, *bands[band])
            applied[kind] = max(applied.get(kind, 0), points)
    return applied, bonus


def governance_score(s, risk, asof):
    """Keep accounting, disclosure and documented debt distress outside the ordinary cap."""
    charges, bonus = capital_adjustments(s.get('capital_events', []), asof, s.get('shares'), s.get('val_central_final'))
    equity = sum(charges.values())
    inputs = s.get('risk_inputs', {})
    distress = inputs.get('debt_distress') or {}
    severe = distress.get('points', 0)
    if severe and (severe not in (4,6,8) or not distress.get('url') or not distress.get('reason')):
        raise ValueError('严重偿债风险需要公告依据及4、6或8分的分级')
    notes = [s.get('governance_note','')]
    bond = reduction = disclosure = 0
    if severe:
        notes.append(f"偿债压力 −{severe} {distress['reason']}")
    elif s.get('bond_risk'):
        if s['sector'] in FINANCIAL_SECTORS:
            notes.append(f"{s['sector']}发债豁免")
        else:
            amount = inputs.get('bond_yi')
            net = s['asset'] - s['liab']
            if amount and net>0:
                size = 100*amount/net
                bond = tier_points(size, [2,5,10,20], [.5,1,1.5,2,3])
                notes.append(f'核实发债额占净资产 {size:.2f}%')
            else:
                bond = 1
                notes.append('缺可比融资比例，暂计1分')
    if s.get('reduction_risk'):
        pct = inputs.get('sold_pct')
        reduction = tier_points(pct or 0, [.1,.5,1,2,5], [.5,1,2,3,4,5])
        notes.append(f'核实高位减持 {pct:.5g}%' if pct else '减持比例待核')
    if s.get('disclosure_risk'):
        disclosure = 2 if inputs.get('material') else 1
    # Excel uses these same unit exposures, scaled by the adjustable category maxima.
    s.update(bond_factor=bond/3, reduction_factor=reduction/5, disclosure_factor=disclosure/2)
    bond = risk['bond_penalty'] * s['bond_factor']
    reduction = risk['reduction_penalty'] * s['reduction_factor']
    disclosure = risk['disclosure_penalty'] * s['disclosure_factor']
    raw = equity + bond + reduction
    ordinary = min(6, raw)
    s.update(bond_penalty=bond, reduction_penalty=reduction, disclosure_penalty=disclosure,
             equity_penalty=equity, buyback_bonus=bonus, distress_penalty=severe,
             ordinary_raw=raw, ordinary_penalty=ordinary, conduct_penalty=ordinary+disclosure+severe)
    notes.extend(f'{name} −{points:g}' for name,points in
                 [*charges.items(),('发债',bond),('高位减持',reduction)] if points)
    if raw>ordinary:
        notes.append(f'普通风险合计 {raw:g}，封顶6分')
    if disclosure:
        notes.append(f'披露 −{disclosure:g}')
    if bonus:
        notes.append(f'大规模回购注销 +{bonus}')
    if s.get('pending_dilution'):
        notes.append('待实施或潜在稀释（仅观察，未计分）：'+'；'.join(
            item.get('note') or item.get('stage') or '待核' for item in s['pending_dilution']))
    s['risk_event_note']='；'.join(filter(None,notes)).replace('。；','；')


def central_ratio(stock):
    from controls import finite
    price, value = stock.get('price'), stock.get('val_central_final')
    if (stock.get('publication_hold') or stock.get('val_partial') or
            not finite(price) or price <= 0 or not finite(value) or value < 0):
        return None
    result = value / price
    return result if math.isfinite(result) else None


def model_ranks(d):
    """Recalculate the full-sample, industry-balanced and price-screened orders."""
    from controls import finite, reasons
    stocks = d['stocks']
    if len({s['code'] for s in stocks}) != len(stocks):
        raise ValueError('样本证券代码重复')
    if any(not finite(s.get('score')) or not 0 <= s['score'] <= 100 for s in stocks):
        raise ValueError('样本得分须为 0 至 100 的有限数')
    ordered = sorted(stocks, key=lambda s: (-s['score'], s['code']))
    groups = defaultdict(list)
    for stock in ordered:
        groups[stock['sector']].append(stock)
    for industry in groups.values():
        for stock in industry:
            stock.pop('global_rank', None)
            stock.pop('price_rank', None)
            lo, hi, price = stock['fair_plo'], stock['fair_phi'], stock['price']
            stock.pop('fair_gap', None)
            multiple = central_ratio(stock)
            valid = (multiple is not None and finite(lo) and finite(hi)
                     and 0 <= lo <= stock['val_central_final'] <= hi)
            stock['central_gap'] = multiple - 1 if valid else None
            stock['price_status'] = ('暂停估值' if stock.get('publication_hold') else '估值缺失' if not valid
                                     else '低于区间' if price < lo else '高于区间' if price > hi
                                     else '区间内')
            if d.get('conflict_revision'):
                central=stock.get('val_central_final')
                stock['valuation_conflict'] = multiple_conflict(stock['price_status'],stock['pe_pos'],stock['pb_pos'],
                                                                valid and price<central)
            why = reasons(stock, d['selection'])
            stock.update(eligibility_reasons=why, eligible=not why, rank=None, selected=False)
        eligible = [s for s in industry if s['eligible']]
        quota = industry_quota(len(eligible), d['selection'])
        for rank, stock in enumerate(eligible, 1):
            stock.update(rank=rank, selected=rank <= quota)
    for i, stock in enumerate(ordered, 1):
        stock['full_rank'] = i
    # run_cases rebuilds the method note for each company; append cross-check caveats only after all repricing is complete.
    if d.get('diagnostics'):
        diagnostic_map=diagnostic_notes(d['diagnostics'])
        for stock in d['stocks']:
            if stock['code'] in diagnostic_map:
                stock['val_note']=replace_company_note(stock.get('val_note'), diagnostic_map[stock['code']])
    chosen = [s for s in ordered if s['selected']]
    for i, stock in enumerate(chosen, 1):
        stock['global_rank'] = i
    if not d.get('review_policy'):
        candidates = [s for s in chosen if s['price_status'] in ('低于区间', '区间内')]
        for i, stock in enumerate(candidates, 1):
            stock['price_rank'] = i
    return chosen


def multiple_conflict(status, pe, pb, below_central=False):
    ratios=[v for v in (pe,pb) if v is not None]
    if status=='高于区间':
        hits=sum(v<=.25 for v in ratios)
        title='低分位／高于区间'
    elif status=='低于区间' or (status=='区间内' and below_central):
        hits=sum(v>=.75 for v in ratios)
        title='高分位／低于区间' if status=='低于区间' else '高分位／低于中性'
    else:
        return ''
    return title+('（双项）' if hits==2 else '（单项）') if hits else ''


def update_prices_and_scores(d, eligibility_date, *, sensitivity=False):
    if d.get('audit_revision'):
        refresh_leaders(d)
        for stock in d['stocks']:
            dividend_check(stock)
    groups = defaultdict(list)
    from controls import score_weights, weighted_score
    import quality
    latest_div_year = quality.prepare(d)
    weights = score_weights(d, sensitivity=sensitivity)
    total_weight = sum(w for _, w in weights)
    risk=d.get('risk_settings')
    policy=d.get('review_policy')
    industry=d.get('industry_valuation')
    ah_policy=d.get('ah_policy') or DEFAULT_AH_POLICY
    ah_spreads=current_spreads(d) if ah_policy.get('enabled',True) else {}
    for stock in d['stocks']:
        stock['peg'] = trailing_peg(stock.get('pe'), stock.get('growth3'))
        groups[stock['sector']].append(stock)
    for group, ss in groups.items():
     mature=[s for s in ss if s['first']<=eligibility_date]
     h=[len(mature),*(med(s[k] for s in mature) for k in ('pe25','pe75','pb25','pb75')),
        *(sum(pos(s[k+'25']) and pos(s[k+'75']) for s in mature) for k in ('pe','pb'))]
     d['valuation_history'][group]=h
     typ=d['sectors'][group][0]
     for s in ss:
      if d.get('audit_revision') and d.get('suppress_premium'):
       s['premium']=0
      s['eps_anchor']=ratio(s.get('anchor_profit',s['adj5']),s['shares'])
      anchor={'PB':s['bps'],'PE':s['eps_anchor'],'PS':ratio(s['rev'],s['shares']),
              'FCF':ratio(s.get('fcf_anchor',s['fcf5']),s['shares'])}[typ]
      pb=typ=='PB'
      if risk:
       cases=multiple_cases(d,group,s['roe_anchor'],anchor,bool(policy))
       multiples_only=[case[0] for case in cases]
       s['fair_mlo']=min(multiples_only,default=None)
       s['fair_mhi']=max(multiples_only,default=None)
       if policy:
        terminal_shares=[share for _,share in cases if share is not None]
        s['terminal_share_lo']=min(terminal_shares,default=None)
        s['terminal_share_hi']=max(terminal_shares,default=None)
        ttm_eps=ratio(s['adj'],s['shares'])
        ttm_anchor=s['bps'] if pb else ttm_eps
        ttm_cases=multiple_cases(d,group,s['roe'],ttm_anchor,True) if typ in ('PB','PE') else []
        ttm_prices=[multiple*ttm_anchor for multiple,_ in ttm_cases]
        s['ttm_fund_lo']=min(ttm_prices,default=None)
        s['ttm_fund_hi']=max(ttm_prices,default=None)
      multiples=h[3:5] if pb else h[1:3]
      current=s['pb'] if pb else s['pe']
      active=typ in ('PB','PE') and s['first']<=eligibility_date and h[6 if pb else 5]>=2 and pos(current) and all(pos(x) for x in multiples)
      s['history_applied']=bool(active)
      for j,k in enumerate(('lo','hi')):
       fund=s['fair_m'+k]*anchor if pos(anchor) and s['fair_m'+k] is not None else None
       s['fund_'+k]=fund
       if fund is None:
        s['fair_p'+k]=None
       else:
        ref=s['price']*multiples[j]/current if active else None
        if ref is not None:
         w=d['historical_weight'];fund=(1-w)*fund+w*max(.6*fund,min(1.4*fund,ref))
        s['fair_p'+k]=fund*(1+s['premium'])
      if s['fair_plo'] is not None:
       s['fair_plo'],s['fair_phi']=sorted((s['fair_plo'],s['fair_phi']))
      if industry:
       ev=d.get('insurance_ev',{}).get(s['code'])
       s['val_ev_multiple']=ratio(s['market'],ev['amount']) if ev else None
       s['history_reference']=bool(active)
       s['history_applied']=False
       s.pop('central_dcf',None)
       s['terminal_share_lo']=s['terminal_share_hi']=None
       s['terminal_share_equity_lo']=s['terminal_share_equity_hi']=None
       # 银行正常化ROE分支由Banks.inputs按年报ROE路径统一判定；不再传递整个字典的真值。
       stress, central, recovery=((None,None,None) if s.get('publication_hold') else
                                  run_cases(s,industry[group],d['sectors'][group],d['asof'],False))
       s.update(val_stress=stress,val_central=central,val_recovery=recovery)
       if s.get('publication_hold'):
        s.update(val_stress=None,val_central=None,val_recovery=None,val_partial=True,
                 val_note='暂停发布。'+s['publication_hold'])
       if None in (stress, central, recovery) or s.get('val_partial'):
        s['fair_mlo']=s['fair_mhi']=s['fund_lo']=s['fund_hi']=s['fair_plo']=s['fair_phi']=None
        s['val_central_final']=None
       else:
        s['fund_lo'],s['fund_hi']=min(stress,central,recovery),max(stress,central,recovery)
        s['fair_mlo']=ratio(s['fund_lo'],anchor) if pos(anchor) else None
        s['fair_mhi']=ratio(s['fund_hi'],anchor) if pos(anchor) else None
        assets=nonoperating_per_share(s) if d.get('conflict_revision') else 0
        s['val_nonoperating_per_share']=assets
        s['fair_plo']=max(0,s['fund_lo']+max(0,s['fund_lo']-assets)*s['premium'])
        s['fair_phi']=max(0,s['fund_hi']+max(0,s['fund_hi']-assets)*s['premium'])
        s['val_central_final']=max(0,central+max(0,central-assets)*s['premium'])
      central_multiple=central_ratio(s)
      s['ah_spread']=ah_spreads.get(s['code'])
      s['ah_tier']=ah_tier(s['ah_spread']) if s['ah_spread'] is not None else None
      s['ah_below_central']=bool(s.get('val_central_final') is not None and pos(s['price'])
                                 and s['price']<s['val_central_final'])
      s['ah_bonus']=ah_bonus(s['ah_spread'],s['ah_below_central'],ah_policy)
      s['factor6']=(50+50*math.tanh(math.log(central_multiple)/policy['valuation_scale']) if policy else
                    clip(100*(central_multiple-.5))) if pos(central_multiple) else None
      if industry and s['factor6'] is None:
       s['factor6']=50 if s['val_central_final'] is None else (0 if s['val_central_final']==0 else None)
      if policy and s.get('valuation_review_hold') and s['factor6'] is not None:
       s['factor6']=min(50,s['factor6'])
      s['factor4']=yield_score(s.get('div_yield'))
      s['factor5'], s['factor5_basis'] = valuation_position(s)
      if d.get('suppress_leader_bonus'):
       s['leader_bonus']=0.0
      quality.grade(s,d['asof'],latest_div_year)
      base_score, s['weight_present'] = weighted_score(s, weights)
      s['score_base']=base_score
      if risk:
       observed, positive=s['years10'],s['profitable10']
       s['bonus']=risk['long_bonus']*(3 if positive==observed==10 else 2 if observed>=8 and positive/observed>=.9
                                     else 1 if observed>=8 and positive/observed>=.8 else 0)/3
       correction=risk['correction_penalty'] if s['correction'] else 0
       dividend=risk.get('dividend_penalty',0) if s.get('dividend_quality_label')=='未达标' else 0
       s['dividend_penalty']=float(dividend)
       governance_score(s,risk,d['asof'])
       if policy:
        width=policy['shock_saturation_width']
        scored=[max(0,min(1,(risk['earnings_cutoff']-row['drop'])/width))*row['age_weight'] for row in s['risk_history']]
        s['shock_penalty']=risk['earnings_penalty']*max(scored,default=0)
        s['penalty']=max(correction,s['shock_penalty'])+s['conduct_penalty']+dividend
        note=('重大会计差错，取较重项' if correction and correction>=s['shock_penalty'] else
              '按降幅与时间计算盈利压力' if s['shock_penalty'] else '')
        if dividend:
         note=('红利质量未达标，按最严档扣分'+('；'+note if note else ''))
        if s.get('risk_event_note'):
         note+=('；' if note else '')+s['risk_event_note']
        s['risk_note']=note
       else:
        s['penalty']=correction+s['conduct_penalty']+dividend
        if s['worst_drop'] is not None and s['worst_drop']<=risk['earnings_cutoff']:
         s['penalty']+=risk['earnings_penalty']
        if dividend:
         s['risk_note']='红利质量未达标，按最严档扣分'+(
             '；'+s['risk_event_note'] if s.get('risk_event_note') else '')
       s['score']=clip(base_score+s['bonus']+s['ah_bonus']+s['buyback_bonus']+s.get('leader_bonus',0.0)-s['penalty'])
      else:
       s['score']=clip(base_score+s['ah_bonus']+s.get('leader_bonus',0.0))
      s['eligibility_score']=s['score']
      s['weight_coverage']=s['weight_present']/total_weight
    return model_ranks(d)


def refresh(d, market_rows, dividend_events):
    market={v['SECURITY_CODE']:v for v in market_rows}
    assert set(market)=={s['code'][:6] for s in d['stocks']},'收盘数据必须覆盖模型内全部证券代码'
    assert len(market_rows)==len(market) and len({v['TRADE_DATE'][:10] for v in market_rows})==1
    assert all(pos(v['CLOSE_PRICE']) and pos(v['TOTAL_SHARES']) and pos(v['TOTAL_MARKET_CAP']) for v in market_rows)
    target=date.fromisoformat(market_rows[0]['TRADE_DATE'][:10])
    previous=date.fromisoformat(d['asof'])
    assert target>=previous,'请提供同日或更新的收盘数据'
    assert (target.year-previous.year)*12+target.month-previous.month<=1,'跨月陆续刷新，避免缺少中间月样本'
    from screen_latest import annual_evidence, DATA
    from dividend_quality import attach
    source = json.loads((DATA/'行情股本与分红.json').read_text(encoding='utf8'))
    evidence = annual_evidence(d, source, target.isoformat())
    records = evidence['dividend_history']['companies']
    d['asof']=target.isoformat()
    eligibility_date=ago(target,5).isoformat()
    first_date=(ago(target,10)+timedelta(days=1)).isoformat()
    dividend_start=(ago(target,1)+timedelta(days=1)).isoformat()
    d['history']=[r for r in d['history'] if first_date<=r[2] and r[2][:7]!=d['asof'][:7]]
    for s in d['stocks']:
        v=market[s['code'][:6]]
        d['history'].append([s['code'],s['name'],d['asof'],v['CLOSE_PRICE'],v['TOTAL_MARKET_CAP'],
                             v['PE_TTM'],v['PB_MRQ'],'东方财富',None,None])
    d['history'].sort(key=lambda h:(h[0],h[2]))
    hist=defaultdict(list)
    for row in d['history']:hist[row[0]].append(row)
    events=[x for x in d['dividends'] if dividend_start<=x[1]<=d['asof']]
    for x in dividend_events:
        key=x['SECURITY_CODE']
        day=x['EX_DIVIDEND_DATE'][:10]
        if key in market and dividend_start<=day<=d['asof'] and x['ASSIGN_PROGRESS']=='实施分配':
            row=[key,day,x['REPORT_DATE'][:10],x['PRETAX_BONUS_RMB'],x['TOTAL_SHARES'],
                 x['BONUS_IT_RATIO'],x['NOTICE_DATE'][:10]]
            if row not in events:events.append(row)
    d['dividends']=events
    for s in d['stocks']:
     k=s['code'][:6];m=market[k]
     assert m['TRADE_DATE'][:10]==d['asof']
     price=m['CLOSE_PRICE']; cap=m['TOTAL_MARKET_CAP']/1e8; shares=m['TOTAL_SHARES']/1e8
     s.update(market=cap, shares=shares)
     attach(s, records.get(s['code']), d['asof'])
     s.update(date=d['asof'],price=price,market=cap,shares=shares,pe=m['PE_TTM'],pe_static=m['PE_LAR'],
              pb=m['PB_MRQ'],ps=m['PS_TTM'],pcfo=m['PCF_OCF_TTM'],pe_dyn=ratio(cap,(s['q3ths'] or 0)*4/3),
              dyn_source='同花顺前三季归母年化＋东方财富市值',
              eps5=ratio(s['adj5'],shares),fcfy=ratio(s['fcf'],cap),earn_yield=ratio(s['parent'],cap),
              pe_calc=ratio(cap,s['parent']),pb_calc=ratio(price,s['bps']))
     hs=hist[s['code']]
     s['first']=hs[0][2]
     s['histn']=len(hs)
     s['early_n']=sum(r[7].startswith('回算') for r in hs)
     for metric,col in (('pe',5),('pb',6)):
      values=[r[col] for r in hs]
      for p in (.25,.75):s[metric+str(int(p*100))]=q(values,p)
      # 此旧式刷新分支不生成主分位；主分位仅由 valuation_percentiles 接入官方快照。
    return update_prices_and_scores(d, eligibility_date)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot',type=Path,default=PACKAGE/'数据/model.json')
    parser.add_argument('--market',type=Path)
    parser.add_argument('--dividends',type=Path)
    parser.add_argument('--ths',type=Path,help='当前模型的同花顺行情、股本和分红快照')
    parser.add_argument('--insurance',type=Path,help='可选的同报告日寿险经营主体偿付率文件')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    d=json.loads(args.snapshot.read_text(encoding='utf-8'))
    market=json.loads(args.market.read_text(encoding='utf-8')) if args.market else []
    dividends=json.loads(args.dividends.read_text(encoding='utf-8')) if args.dividends else []
    if 'factor_ids' in d:
        if not args.ths:
            parser.error('需用 --ths 提供同花顺主源快照；东方财富参数仅用于可选核验。')
        from history import reprice, update_insurance
        ths=json.loads(args.ths.read_text(encoding='utf-8'))
        selected=reprice(d,ths,PACKAGE.parent/'采集/数据/采集缓存/finance/ths',
                         PACKAGE.parent/'采集/数据/采集清单.csv',market,dividends,preserve_history=True)
        if args.insurance:
            if not d.get('review_policy'):
                parser.error('该快照不含寿险口径；请先用含 review_policy 的当前快照。')
            update_insurance(d,json.loads(args.insurance.read_text(encoding='utf-8')))
            selected=update_prices_and_scores(d,ago(date.fromisoformat(d['asof']),5).isoformat())
    else:
        if not args.market or not args.dividends:
            parser.error('缺少同花顺输入时需提供 --market 和 --dividends。')
        selected=refresh(d,market,dividends)
    assert args.output.resolve()!=args.snapshot.resolve(),'保留原快照，输出到新文件'
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(d,ensure_ascii=False,allow_nan=False),encoding='utf-8')
    print(f'{d["asof"]}，更新 {len(d["stocks"])} 家，入选 {len(selected)} 家')


if __name__=='__main__':
    main()
