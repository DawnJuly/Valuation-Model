"""Legacy 2026-12-14.4 upgrade entry and shared financial helpers.

The revise path only accepts a 2026-12-14.2 snapshot. Current releases use
industry_valuation.py for valuation and refresh_prices.py for repricing;
helper functions here are still imported by audit_policy.py, forecast.py,
refresh_prices.py and 数据维护/化工扩样.py.
"""

import argparse
import csv
import gzip
import json
import math
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from statistics import pstdev, mean

from apply_review import earnings_inputs, growth, leader_guard, median, number, read
from industry_models import for_sector
from industry_models.common import bank_factor2, insurance_factor2, roe_grade
from refresh_prices import ago, clip, pct, pos, q, ratio, update_prices_and_scores

PACKAGE = Path(__file__).resolve().parents[1]
VERSION = '2026-12-14.4'
BASE_FACTORS = (0, 1, 2, 3, 4, 6, 7, 8, 9, 10, 11, 12)
FINANCIAL = ('银行', '保险')
SERIES = {
    '保险': (47,54,58,'看债券收益率、权益波动和新单价值。','看保障型需求、代理人产能和利差风险。','老龄化提供需求，长期回报受资本管理及产品定价约束。'),
    '电力': (57,66,70,'看用电负荷、水情、煤价和市场电价。','电网消纳、核水电在建容量和容量电价影响稳定回报。','电气化提高电力需求，增量回报看调度与价格机制。'),
    '计算机设备': (48,58,64,'看回款、政企订单和海外合规。','关注设备升级、边缘推理需求及其实际收入。','保有量与软硬件生态支撑更新，硬件同质化压缩溢价。'),
    '高速公路': (51,49,47,'看假期车流、货运周转和路网分流。','存量车流较稳，改扩建支出与剩余收费期逐步分化。','关注收费权到期与替代路线，成熟路网限制增长。'),
    '航运': (46,51,49,'看运价、绕航时间与船舶交付。','新船交付与联盟调度影响供给，补库和贸易重构影响需求。','增长看跨境贸易，旧船更新和环保合规抬高资本开支。'),
    '化工': (47,54,61,'看库存、开工率、补库及原料价差。','建筑通用化工消化产能，电子与能源材料取决于验证及订单。','电气化和算力带来材料增量，通用产能扩张约束利润。'),
    '家电': (48,52,54,'看以旧换新、终端动销和原材料。','新房交付处于较低中枢，更新需求和出口缓冲。','长期增长依赖存量更换、高端品类及全球渠道。'),
    '煤炭': (51,47,43,'看电厂库存、迎峰煤耗及长协兑现。','长协平滑现金流，风光替代和电煤需求增速放缓。','煤电承担保供和调峰，煤量与新增资本回报承压。'),
    '汽车及零部件': (51,61,63,'看终端降价、订单及供应链回款。','新能源渗透和出海扩张，产能利用与价格战决定利润。','具备平台规模、核心零部件和海外合规的公司更有韧性。'),
    '食品饮料': (51,55,57,'看渠道库存、终端销量与原料成本。','渗透率、渠道效率和品类扩张推动差异。','常规消费靠人口结构、健康需求及品牌复购。'),
    '白酒': (39,46,49,'关注批价、回款、商务场景和去库存。','地产财富效应变弱，供给收缩与价格恢复决定去库存进度。','人口结构和饮酒场景转变压低行业增速，品牌份额或集中。'),
    '通信': (55,63,67,'看算网项目验收与运营商资本开支。','算力网络、企业云和制造业连接带来增量，关注利用率。','网络与数据基础设施需求增长，回报取决于资本效率。'),
    '养殖': (48,51,53,'看猪价、饲料和能繁母猪去化。','低成本与生物安全决定周期份额，产能错配仍大。','行业集中及育种效率改善，终端需求增长趋缓。'),
    '医疗器械': (50,59,64,'看招采执行、医械更新和医院回款。','国产替代、医疗设备更新和海外渠道决定增量。','老龄化与诊疗技术升级支撑需求，支付与合规决定转化率。'),
    '银行': (44,49,52,'关注中美利率、息差、信贷需求和资产质量。','地产及城投资产消化与信用需求结构变化决定拨备压力。','存量经济下，低成本负债、客户结构与资本纪律更重要。'),
    '油气与石化': (49,47,45,'关注实际装运、库存和炼化价差。','上下游受供需错配和电动化影响不同，关注低成本储量及装置。','交通燃料受替代，竞争力向低成本油气和差异化原料集中。'),
    '动力电池': (56,67,75,'看排产、价格、材料成本和储能招标。','电动化和储能需求扩张，技术迭代、利用率与出海分化。','规模、材料体系及回收决定竞争力，资本回报受技术变化约束。'),
    '医疗研发外包': (49,59,65,'看海外生物医药融资、订单和合规。','客户研发预算、在手订单及商业化项目转化决定产能兑现。','复杂制程与研发外包需求增加，跨境规则影响供应链布局。'),
    '创新药': (52,61,67,'看关键读出、审批、销售和授权回款。','临床兑现、适应证扩展和海外商业化拉开差距。','创新管线复用、支付能力与专利到期约束长期净现金流。'),
    '中药': (50,54,56,'看渠道销量、药材价格及集采回款。','OTC 消费和院内产品分化，品牌与循证决定提价空间。','人口老龄化支持需求，质量标准与品牌复购决定份额。'),
    '电气设备': (59,68,74,'关注电网招标、海外交付和配电回款。','电网改造、并网和数据中心负荷带来配网与输变电需求。','电气化推动存量更新，设备认证与资本开支约束回报。'),
}


def table_cache(cache, code, kind):
    with gzip.open(cache / f'{code}-{kind}.json.gz', 'rt', encoding='utf-8') as stream:
        return {row['REPORT_DATE'][:10]:row for row in json.load(stream)}


def field(rows, period, key):
    return number(rows.get(period, {}).get('THS_' + key))


def ttm(rows, period, key):
    stamp = date.fromisoformat(period)
    latest = field(rows, period, key)
    if stamp.month == 12:
        return latest
    prior = field(rows, ago(stamp,1).isoformat(), key)
    annual = field(rows, f'{stamp.year-1}-12-31', key)
    return annual + latest - prior if None not in (annual, latest, prior) else None


def finance_history(stock, cache, exceptions, data):
    symbol = stock['code']
    earnings_inputs(stock, cache)
    pnl, debt, cash = (table_cache(cache, symbol, kind) for kind in ('benefit','debt','cash'))
    end = date.fromisoformat(stock['period'])
    year = end.year - (end.month != 12)
    annual = [f'{year-i}-12-31' for i in range(10)]
    adjusted = [field(pnl, day, 'index_deduct_holder_net_profit') for day in annual]
    roe, fcf, conversion = [], [], []
    display = []
    for day, adjusted_profit in zip(annual[:5], adjusted[:5]):
        parent = field(pnl, day, 'parent_holder_net_profit')
        before = field(debt, ago(date.fromisoformat(day),1).isoformat(), 'parent_holder_equity_total')
        after = field(debt, day, 'parent_holder_equity_total')
        ocf = field(cash, day, 'act_cash_flow_net')
        capex = field(cash, day, 'pay_fixed_assets_etc_cash')
        roe.append(ratio(parent, (before+after)/2) if None not in (before, after) else None)
        fcf.append((ocf-capex)/1e8 if None not in (ocf,capex) else None)
        conversion.append(ratio(ocf,parent))
        display.append({'year':int(day[:4]), 'adj':None if adjusted_profit is None else adjusted_profit/1e8,
                        'roe':roe[-1], 'fcf':None if stock['sector'] in FINANCIAL else fcf[-1]})
    adj3 = median(adjusted[:3],2)
    stock.update(annual_finance=display, roe3=median(roe[:3],2),
                 adj3annual=None if adj3 is None else adj3/1e8,
                 fcf3=median(fcf[:3],2) if stock['sector'] not in FINANCIAL else None,
                 cfo3pct=median(conversion[:3],2) if stock['sector'] not in FINANCIAL else None)
    stock['roe_anchor'] = blend((stock['roe3'],7), (stock['roe5'],3))
    stock['fcf_anchor'] = blend((stock['fcf3'],7), (stock['fcf5'],3))
    stock['anchor_profit'] = blend((stock['adj'],50),(stock['adj3annual'],35),(stock['adj5'],15))
    stock['anchor_uncapped'] = stock['anchor_profit']
    stock['anchor_review'] = '历史盈利基准不可比'
    if pos(stock['adj5']) and stock['adj'] is not None:
        level=stock['adj']/stock['adj5']
        stock['anchor_review'] = ('盈利下移，复核恢复假设' if level<.7 else
                                  '盈利高于历史，复核持续性' if level>1.3 else '当前盈利在历史参照范围')
        if pos(stock['adj']) and level<.7:
            stock['anchor_profit']=min(stock['anchor_profit'],stock['adj']*1.3)
    stock['roe_anchor'] = blend((stock['roe'],30), (stock['roe3'],50), (stock['roe5'],20))
    if stock['sector']=='保险':
        recent_comparable=median([record['roe'] for record in display if record['year']>=2024],2)
        stock['roe_anchor']=blend((stock['roe'],50),(recent_comparable,50))
        if pos(stock['roe']):
            stock['roe_anchor']=min(stock['roe_anchor'],1.10*stock['roe'])
    stock['valuation_review_hold']=symbol=='002432.SZ' and end.isoformat()=='2026-09-30'
    if stock['valuation_review_hold']:
        stock.update(anchor_review='投资类收益占比较高，估值分上限 50',
                     valuation_review_url='https://disc.static.szse.cn/disc/disk03/finalpage/2026-10-30/bf5b84a1-29b5-46c2-bf59-c3bc64f307f6.PDF#page=3')
        if pos(stock['adj3annual']):
            stock['anchor_profit']=min(stock['anchor_profit'],stock['adj3annual'])
    stock['factor0'] = roe_grade(for_sector(stock['sector']), stock['roe_anchor'])
    observed = [x for x in adjusted[:3] if x is not None]
    if len(observed) >= 2:
        normalized_spread = pstdev(observed)/adj3 if pos(adj3) else 1
        stock['factor1'] = 60*mean(x>0 for x in observed) + .4*clip(100*(1-normalized_spread))
    else:
        stock['factor1'] = None
    if stock['sector'] not in FINANCIAL:
        fcfs = [x for x in fcf[:3] if x is not None]
        cash_grade = clip((stock['cfo3pct']-.5)*100) if stock['cfo3pct'] is not None else None
        fcf_grade = 100*mean(x>0 for x in fcfs) if len(fcfs)>=2 else None
        stock['factor2'] = blend((cash_grade,1),(fcf_grade,1))
    available = [x for x in adjusted if x is not None]
    positive = sum(x>0 for x in available)
    stock.update(years10=len(available), profitable10=positive)
    previous_ttm = ttm(pnl, ago(end,1).isoformat(), 'index_deduct_holder_net_profit')
    latest_ttm = ttm(pnl, end.isoformat(), 'index_deduct_holder_net_profit')
    changes=[(day, growth(a,b)) for day,a,b in zip(annual[:3],adjusted[:3],adjusted[1:4]) if pos(b) and b>=1e8]
    if pos(previous_ttm) and previous_ttm>=1e8:
        changes.append(('TTM '+end.isoformat(),growth(latest_ttm,previous_ttm)))
    declines = [(label, value) for label,value in changes if value is not None]
    weights=dict(zip(annual[:3], (1, .75, .5)))
    weights['TTM '+end.isoformat()]=1
    stock['risk_history']=[{'period':label,'drop':value,'age_weight':weights[label]} for label,value in declines]
    worst = min(declines, key=lambda item:item[1], default=(None,None))
    case = exceptions.get(symbol)
    if case and not ago(date.fromisoformat(data['asof']),3).isoformat() < case['date'] <= data['asof']:
        case = None
    stock.update(worst_drop=worst[1], worst_period=worst[0], correction=bool(case),
                 correction_url=case['url'] if case else None, correction_note=case['note'] if case else None)
    if symbol=='000858.SZ' and case and end.isoformat()=='2026-09-30':
        stock.update(growth3=None,ytd_cagr2=None, factor3=None,
                     growth_note='2025 年重述后，同口径单季同比用于景气；原口径跨期 CAGR 留空')
        stock['factor7']=clip(50+200*max(-.25,min(.25,stock['q_yoy']))) if stock['q_yoy'] is not None else None
    return pnl,debt


def blend(*pairs):
    valid=[(value,weight) for value,weight in pairs if value is not None]
    return sum(v*w for v,w in valid)/sum(w for _,w in valid) if valid else None


def common_equity(debt, period):
    row=debt.get(period,{})
    equity=number(row.get('THS_parent_holder_equity_total'))
    other=next((number(row.get('THS_'+name)) for name in ('other_equity_tools','other_equity_instruments')
                if number(row.get('THS_'+name)) is not None),0)
    return equity-other if equity is not None else None


def share_count(shares, day):
    return next((value for label,value in reversed(shares) if label<=day),None)


def disclosed_periods(manifest):
    notices=defaultdict(dict)
    with manifest.open(encoding='utf-8-sig',newline='') as stream:
        for row in csv.DictReader(stream):
            if row['披露日期'] and row['报告期']:
                notices[row['证券代码']][row['报告期']]=row['披露日期']
    return notices


def reprice(data, ths, cache, manifest, market_rows, dividend_events, *, preserve_history=False):
    target=date.fromisoformat(ths['asof'])
    previous=date.fromisoformat(data['asof'])
    month_distance=(target.year-previous.year)*12+target.month-previous.month
    if target<previous or month_distance>1:
        raise ValueError('使用同日或逐月更新的收盘快照')
    symbols={s['code'][:6] for s in data['stocks']}
    market={row['SECURITY_CODE']:row for row in market_rows}
    if market_rows and (set(market)!=symbols or any(row['TRADE_DATE'][:10]!=ths['asof'] for row in market_rows)):
        raise ValueError('提供东方财富辅助行情时，须覆盖全部公司且交易日相同')
    start=(ago(target,1)+timedelta(days=1)).isoformat()
    verification=[e for e in data['dividends'] if start<=e[1]<=ths['asof']]
    for e in dividend_events:
        day=e['EX_DIVIDEND_DATE'][:10]
        if e['SECURITY_CODE'] in symbols and start<=day<=ths['asof'] and e['ASSIGN_PROGRESS']=='实施分配':
            record=[e['SECURITY_CODE'],day,e['REPORT_DATE'][:10],e['PRETAX_BONUS_RMB'],e['TOTAL_SHARES'],
                    e['BONUS_IT_RATIO'],e['NOTICE_DATE'][:10]]
            if record not in verification:
                verification.append(record)
    data['dividends']=verification
    data['asof']=ths['asof']
    if target != previous:
        data.pop('eastmoney_verification', None)
    data['price_fallback'] = ths.get('price_fallback', {})
    window=(ago(target,10)+timedelta(days=1)).isoformat()
    data['history']=[row for row in data['history'] if window<=row[2] and row[2][:7]!=ths['asof'][:7]]
    for stock in data['stocks']:
        code=stock['code'][:6]
        row=market.get(code,{})
        quote_keys = ('em_close','em_pe','em_pb','em_shares','em_div_yield')
        for key in quote_keys:
            if target != previous:
                stock[key] = None
            else:
                stock.setdefault(key, None)
        if row:
            stock.update(em_close=row.get('CLOSE_PRICE'),em_pe=row.get('PE_TTM'),em_pb=row.get('PB_MRQ'),
                         em_shares=ratio(row.get('TOTAL_SHARES'),1e8))
        if row and (dividend_events or target==previous):
            records=[x for x in verification if x[0]==code]
            distributions=[x for x in records if pos(x[5])]
            per_share=sum(x[3]/10/math.prod(1+d[5]/10 for d in distributions if d[1]>=x[1]) for x in records)
            stock['em_div_yield']=per_share/row['CLOSE_PRICE']
        data['history'].append([stock['code'],stock['name'],ths['asof'],None,None,None,None,'',None,None])
    books={s['code']:(table_cache(cache,s['code'],'benefit'),table_cache(cache,s['code'],'debt')) for s in data['stocks']}
    original_coverage=data.get('history_coverage')
    refresh_history(data,ths,books,disclosed_periods(manifest),preserve_history=preserve_history)
    if target==previous and original_coverage and original_coverage.get('usable_months')==len(data['history']):
        data['history_coverage']=original_coverage
    for stock in data['stocks']:
        stock['date']=ths['asof']
    return update_prices_and_scores(data,ago(target,5).isoformat())


def refresh_history(data, source, books, notices, *, preserve_history=False):
    original=data['history']
    legacy={s['code']:s for s in data['stocks']}
    rows_by=defaultdict(list)
    for row in original:
        rows_by[row[0]].append(row)
    updated=[]
    data['dividends_ths']={symbol:source['dividends'][symbol] for symbol in legacy}
    for symbol, stock in legacy.items():
        pnl,debt=books[symbol]
        shares=list(source['shares'][symbol].items())
        days=source['prices'][symbol]
        disclosures=sorted((period,stamp) for period,stamp in notices[symbol].items())
        original_rows=rows_by[symbol]
        ths_rows=[]
        for original_row in original_rows:
            code,name,day,stored_price,_,_,_,original_provider,_,_ = original_row
            current=day==data['asof']
            if preserve_history and not current and pos(stored_price) and '回算' in original_provider:
                ths_rows.append(original_row)
                continue
            price=days.get(day.replace('-',''))
            if price is None:
                continue
            # The same-day securities market and the financial statement have independent dates.
            period,notice=next(((p,n) for p,n in reversed(disclosures) if n<=day), (None,None))
            share=share_count(shares,day)
            if not share or not period:
                continue
            capital=price*share
            profit=ttm(pnl,period,'parent_holder_net_profit')
            equity=common_equity(debt,period)
            alternate = source.get('price_fallback', {}).get(symbol) if current else None
            provider = '腾讯收盘／同花顺回算' if alternate or original_provider=='腾讯收盘／同花顺回算' else '同花顺回算'
            ths_rows.append([code,name,day,price,capital,ratio(capital,profit),ratio(capital,equity),provider,period,notice])
            if current:
                report=stock['period']
                report_date=date.fromisoformat(report)
                cap=capital/1e8
                prior='{}-12-31'.format(report_date.year-(report_date.month!=12))
                parent_ttm=ttm(pnl,report,'parent_holder_net_profit')
                bps=ratio(common_equity(debt,report),share)
                stock.update(price=price,market=cap,shares=share/1e8,
                             bps=bps,pe=ratio(capital,parent_ttm),pb=ratio(price,bps),
                             pe_static=ratio(capital,field(pnl,prior,'parent_holder_net_profit')),
                             pe_dyn=ratio(capital,(field(pnl,report,'parent_holder_net_profit') or 0)*12/report_date.month),
                             ps=ratio(cap,stock['rev']),pcfo=ratio(cap,stock['cfo']),
                             valuation_source=('腾讯未复权日线（新浪核对）／同花顺股本与财报回算'
                                               if alternate else '同花顺股价/股本/财报回算'),
                             close_url=alternate['source'] if alternate else None,dyn_source='同花顺累计归母年化与股本',
                             pe_calc=ratio(capital,parent_ttm),pb_calc=ratio(price,bps))
        if not ths_rows or ths_rows[-1][2]!=data['asof']:
            raise ValueError(f'{symbol} 缺同花顺期末价格或股本，不能完成同源估值')
        stock['first'],stock['histn']=ths_rows[0][2],len(ths_rows)
        stock['early_n']=sum(row[2]<'2018-01-01' for row in ths_rows)
        for key,col in (('pe',5),('pb',6)):
            values=[row[col] for row in ths_rows]
            stock[key+'_pos']=pct(values,stock[key])
            stock[key+'_n']=sum(pos(x) for x in values)
            stock[key+'25'],stock[key+'75']=(q(values,cut) for cut in (.25,.75))
            reference=[r[col] for r in original_rows if r[7]=='东方财富']
            if reference:
                stock[key+'_em_pct']=pct(reference,stock['em_'+key])
        stock['fcfy'],stock['earn_yield']=ratio(stock['fcf'],stock['market']),ratio(stock['parent'],stock['market'])
        stock['peg']=ratio(stock['pe'],100*stock['growth3']) if pos(stock['growth3']) else None
        events=source['dividends'][symbol]
        if events is None:
            stock['dps']=stock['div_yield']=stock['div_count']=None
        else:
            stock['dps']=sum(e['cash_per_ten']/10/math.prod(1+r['shares_per_ten']/10 for r in events if r['date']>=e['date']) for e in events)
            stock['div_count']=sum(e['cash_per_ten']>0 for e in events)
            stock['div_yield']=stock['dps']/price
        stock['div_source']=f'https://basic.10jqka.com.cn/{symbol[:6]}/bonus.html'
        stock['share_source']=f'https://basic.10jqka.com.cn/{symbol[:6]}/equity.html'
        stock['factor4']=clip(100*stock['div_yield']/.08) if stock['div_yield'] is not None else None
        stock.pop('factor5',None)
        updated.extend(ths_rows)
    data['history']=sorted(updated,key=lambda row:(row[0],row[2]))
    data['history_coverage']={'candidate_months':len(original), 'usable_months':len(updated)}


def leader_sources(data, books, source):
    latest=date.fromisoformat(data['stocks'][0]['period'])
    periods=[ago(latest,1).isoformat(),latest.isoformat()]
    same={period:{} for period in periods}
    annual=f'{int(periods[-1][:4])-1}-12-31'
    for leader in data['leaders'].values():
        for side in ('first','second'):
            row=leader[side]
            symbol=row[0]
            if not symbol:
                continue
            if symbol in books:
                ths={p:field(books[symbol][0],p,'index_deduct_holder_net_profit') for p in [annual,*periods]}
            else:
                ths=source['peers'].get(symbol,{})
            amount=ths.get(annual)
            row[2],row[3]=(amount/1e8,'同花顺') if amount is not None else (None,'同花顺缺失')
            for period in periods:
                primary=ths.get(period)
                same[period][symbol[:6]]={'DEDUCT_PARENT_NETPROFIT':primary}
        leader['first'],leader['second']=sorted((leader['first'],leader['second']),key=lambda row:row[2] if row[2] is not None else -math.inf,reverse=True)
        leader['ratio']=ratio(leader['first'][2],leader['second'][2])
    leader_guard(data,same)
    data['periods']['leader_annual']=annual
    data['periods']['leader_ttm']=periods[-1]
    for leader in data['leaders'].values():
        if leader['second'][0]=='002432.SZ':
            leader['quality_note']='九安披露投资类公允价值和处置收益列经常损益；待核对同口径税后经营扣非及替代同行。'
            leader['quality_url']='https://disc.static.szse.cn/disc/disk03/finalpage/2026-10-30/bf5b84a1-29b5-46c2-bf59-c3bc64f307f6.PDF#page=3'


def cycles(data):
    data['horizon_weights']=[30,40,30]
    for sector in data['sectors']:
        data['outlook'][sector]=[*SERIES[sector],data['outlook'][sector][-1]]
    for stock in data['stocks']:
        sd,ease,stress,ld=stock['cycle_input'][:4]
        md=round((sd+ld)/2)
        stock['cycle_input']=[sd,ease,stress,ld,md]
        short,medium,long,*_=data['outlook'][stock['sector']]
        stock['cycle_short']=clip(short+sd)
        stock['cycle_medium']=clip(medium+md)
        stock['cycle_long']=clip(long+ld)
        stock['cycle_ease']=clip(short+sd+ease)
        stock['cycle_stress']=clip(short+sd+stress)
        stock['factor8']=(stock['cycle_short']*30+stock['cycle_medium']*40+stock['cycle_long']*30)/100


def update_insurance(data, insurance, group_insurance=None):
    companies=[s for s in data['stocks'] if s['sector']=='保险']
    periods={insurance[s['code']]['period'] for s in companies}
    if len(periods)!=1 or max(periods)>data['asof']:
        raise ValueError('寿险偿付率须使用同一报告日，且不晚于行情日')
    data['periods']['solvency']=periods.pop()
    for stock in companies:
        point=insurance[stock['code']]
        stock.update(f2_solvency=point['ratio'],f2_solvency_date=point['period'],
                     f2_solvency_entity=point['entity'],f2_solvency_url=point['source'])
        stock['factor2']=insurance_factor2(for_sector('保险'), point['ratio'])
        if group_insurance:
            group=group_insurance[stock['code']]
            stock.update(f2_group_solvency=group['ratio'],f2_group_entity=group['entity'],
                         f2_group_date=group['period'])


def revise(data, cache, manifest, ths, exceptions, bank, insurance, group_insurance):
    if data.get('model_version')!='2026-12-14.2' or data.get('factor_ids'):
        raise ValueError('旧版升级入口仅接受 2026-12-14.2 快照；新版行情刷新请使用 refresh_prices.py。')
    assert ths['asof']==data['asof']
    data['model_version']=VERSION
    data['periods']={'ttm':data['stocks'][0]['period'],'macro_asof':data['asof'],
                     'solvency':next(iter(insurance.values()))['period']}
    data['review_policy']={'valuation_scale':.7,'shock_saturation_width':.30,'generic_moat_multiplier':.5}
    data['factor_ids']=list(BASE_FACTORS)
    data['factors']=[data['factors'][i] for i in BASE_FACTORS]
    factors=dict(zip(BASE_FACTORS,data['factors']))
    factors[0][2]='ROE 按 TTM／三年／五年 30%／50%／20%。险企另用可比年度及 TTM。'
    factors[1][1]=10
    factors[1][2]='近三年扣非正值率占60%，波动度占40%，至少两份年报。'
    factors[2][1:3]=[12,'非金融看三年现金转化及FCF正值率；银行看资本／不良率／拨备，保险看寿险主体偿付率。']
    factors[4][1:3]=[8,'实际除息、税前A股股息率TTM按0%–8%映射为0–100。']
    factors[6][1:3]=[16,'估值中值／现价的对数经平滑映射。等价为50分，折价与溢价连续计分。']
    factors[8][2]='半年、3–5年、8–10年默认30%、40%、30%。按行业基准与企业敞口评分。'
    factors[12][1]=6
    data['risk_settings']={'long_bonus':2,'earnings_penalty':4,'correction_penalty':8,'earnings_cutoff':-.40}
    books={s['code']:finance_history(s,cache,exceptions,data) for s in data['stocks']}
    update_insurance(data,insurance,group_insurance)
    for stock in data['stocks']:
        for offset,value in enumerate(stock['moat_scores'],9):
            stock[f'factor{offset}']=value if stock['code'] in data['company_evidence'] else 50+.5*(value-50)
        if stock['sector']!='银行':
            continue
        disclosure=bank[stock['code']]
        assert disclosure['period']==stock['period'], stock['code']
        stock.update(capital=disclosure['capital'],npl=disclosure['npl'],provision=disclosure['provision'],
                     bank_url=disclosure['url'])
        if disclosure['nim'] is not None:
            stock['nim']=disclosure['nim']
        stock['factor2']=bank_factor2(for_sector('银行'), stock['capital'], stock['npl'], stock['provision'])
    refresh_history(data,ths,books,disclosed_periods(manifest))
    leader_sources(data,books,ths)
    cycles(data)
    return update_prices_and_scores(data,ago(date.fromisoformat(data['asof']),5).isoformat())


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--ths',type=Path,required=True)
    parser.add_argument('--cache',type=Path,default=PACKAGE.parent/'数据/采集缓存/finance/ths')
    parser.add_argument('--manifest',type=Path,default=PACKAGE.parents[1]/'采集清单.csv')
    parser.add_argument('--exceptions',type=Path,default=PACKAGE/'数据/已核实会计事项.json')
    parser.add_argument('--insurance',type=Path,default=PACKAGE/'数据/保险寿险口径-2026H1.json')
    args=parser.parse_args()
    if args.snapshot.resolve()==args.output.resolve():
        parser.error('输入和输出必须使用不同的文件')
    data=read(args.snapshot)
    selected=revise(data,args.cache,args.manifest,read(args.ths),read(args.exceptions),
                    read(PACKAGE/'数据/银行监管指标-2026Q3.json'),read(args.insurance),
                    read(PACKAGE/'数据/保险偿付能力-2026H1.json'))
    args.output.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False),encoding='utf-8')
    print(f'{VERSION}，复算 {len(data["stocks"])} 家，研究池 {len(selected)} 家。')


if __name__=='__main__':
    main()
