"""重放 2026 年 12 月化工样本扩充；日常估值从行业模型入口运行。"""

import argparse
import csv
import json
import sys
from datetime import date
from pathlib import Path

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from audit_policy import cash_quality
from refresh_prices import ago, clip, ratio, update_prices_and_scores
from revise_model import (PACKAGE, cycles, field, finance_history, growth, median,
                          reprice, table_cache, ttm)
from valuation_engines import prepare


def new_stock(item, period, notices, cache, data, exceptions):
    code, name, track, thesis = item
    pnl, debt, cash = (table_cache(cache, code, kind) for kind in ('benefit', 'debt', 'cash'))
    end = date.fromisoformat(period)
    annual = [f'{end.year-year}-12-31' for year in range(1, 6)]
    year_ago = ago(end, 1).isoformat()
    stock = dict(code=code, name=name, sector='化工', track=track, period=period,
                 date=data['asof'], notice=notices[period]['披露日期'], pdf=notices[period]['来源'],
                 dir=code[:6]+name, moat=thesis, moat_evidence_type='公司线索待量化',
                 cycle_reason=thesis, moat_scores=[50]*4, cycle_input=[0]*5,
                 price=None, shares=None, pe=None, pb=None, div_yield=None,
                 pe_em_pct=None, pb_em_pct=None, overlap_n=0, overlap_pe=None, overlap_pb=None,
                 q3em=None, q3diff=None, adjem=None, adjdiff=None, assets_em=None, assets_diff=None)
    stock.update({f'factor{i}': 50 for i in range(9, 13)})
    for table, values in (
        (pnl, dict(rev='operating_income_total', parent='parent_holder_net_profit',
                   adj='index_deduct_holder_net_profit')),
        (cash, dict(cfo='act_cash_flow_net', capex='pay_fixed_assets_etc_cash')),
    ):
        for key, column in values.items():
            stock[key] = ttm(table, period, column)/1e8
    for key, column in dict(eq='parent_holder_equity_total', asset='assets_total', liab='total_debt').items():
        stock[key] = field(debt, period, column)/1e8
    adj_key = 'index_deduct_holder_net_profit'
    raw_profit = ttm(pnl, period, 'net_profit')
    prior_eq = field(debt, year_ago, 'parent_holder_equity_total')/1e8
    prior_asset = field(debt, year_ago, 'assets_total')/1e8
    prior_roe, prior_fcf = [], []
    for day in annual:
        then = field(debt, day, 'parent_holder_equity_total')
        before = field(debt, ago(date.fromisoformat(day), 1).isoformat(), 'parent_holder_equity_total')
        prior_roe.append(ratio(field(pnl, day, 'parent_holder_net_profit'), (then+before)/2)
                         if None not in (then, before) else None)
        ocf, capex = (field(cash, day, col) for col in ('act_cash_flow_net', 'pay_fixed_assets_etc_cash'))
        prior_fcf.append((ocf-capex)/1e8 if None not in (ocf, capex) else None)
    quarter_start = f'{end.year}-06-30'
    prior_q_start = f'{end.year-1}-06-30'
    adj = lambda day: field(pnl, day, adj_key)
    latest_quarter, prior_quarter = adj(period)-adj(quarter_start), adj(year_ago)-adj(prior_q_start)
    cogs = ttm(pnl, period, 'operating_cost')
    adj5 = median([adj(day)/1e8 if adj(day) is not None else None for day in annual], 3)
    cagr = growth(stock['adj']*1e8, ttm(pnl, ago(end, 3).isoformat(), adj_key), 3)
    stock.update(fcf=stock['cfo']-stock['capex'], capex_ratio=ratio(stock['capex'], stock['rev']),
                 roe=ratio(stock['parent'], (stock['eq']+prior_eq)/2), roe5=median(prior_roe, 3),
                 roa=ratio(raw_profit/1e8, (stock['asset']+prior_asset)/2),
                 gross=1-cogs/(stock['rev']*1e8) if cogs is not None else None,
                 net_margin=ratio(raw_profit/1e8, stock['rev']), leverage=ratio(stock['liab'], stock['asset']),
                 adj5=adj5, fcf5=median(prior_fcf, 3), growth3=cagr,
                 q_yoy=growth(latest_quarter, prior_quarter), ytd_yoy=growth(adj(period), adj(year_ago)),
                 q3ths=field(pnl, period, 'parent_holder_net_profit')/1e8, adjths=adj(period)/1e8,
                 factor3=clip(100*(cagr+.15)/.35) if cagr is not None else None)
    finance_history(stock, cache, exceptions, data)
    return stock


def expand(data, source, manifest, properties, cache, verification):
    period = data['periods']['ttm']
    exceptions = json.loads((PACKAGE/'数据/已核实会计事项.json').read_text(encoding='utf-8'))
    with manifest.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    with verification.open(encoding='utf-8-sig', newline='') as stream:
        checks = {(row['证券代码'],row['科目']):row for row in csv.DictReader(stream)
                  if row['报告期']==period}
    insert_at = max(i for i,s in enumerate(data['stocks']) if s['sector']=='化工')+1
    for item in properties['companies']:
        code, _, track, _ = item
        assert code not in {s['code'] for s in data['stocks']}, code
        notices = {r['报告期']:r for r in rows if r['证券代码']==code and r['披露日期']}
        stock = new_stock(item, period, notices, cache, data, exceptions)
        for subject, primary, other, difference in (
            ('资产总额','asset','assets_em','assets_diff'),
            ('归母净利润','q3ths','q3em','q3diff'),
            ('扣非归母净利润','adjths','adjem','adjdiff'),
        ):
            observed = checks.get((code,subject),{}).get('东方财富金额')
            if observed:
                stock[other] = float(observed)/1e8
                stock[difference] = ratio(stock[primary]-stock[other],abs(stock[other]))
        data['stocks'].insert(insert_at,stock)
        insert_at += 1
        data['leaders'][track] = dict(sample=0, first=['','',None,'',''], second=['','',None,'',''],
                                     ratio=None, ttm_ratio=None, ttm_first=None, ttm_second=None,
                                     ttm_period=period, premium=0, annual_premium=0,
                                     premium_status='同行待核验', scope='按主营产品定义赛道，同行扣非待核验')
        history = source['prices'][code]
        monthly = {day[:6]:day for day in sorted(history) if day <= source['asof'].replace('-', '')}
        for day in monthly.values():
            stamp = f'{day[:4]}-{day[4:6]}-{day[6:]}'
            data['history'].append([code, stock['name'], stamp, None, None, None, None, '', None, None])
    cycles(data)
    prepare(data, cache)
    cash_quality(data, cache)
    reprice(data, source, cache, manifest, [], [], preserve_history=True)
    data['price_fallback'] = source.get('price_fallback', {})
    data['chemical_cycle'] = properties['screen']
    for stock in data['stocks']:
        if stock['sector']!='化工':
            continue
        code = stock['code']
        pnl, cash = (table_cache(cache, code, kind) for kind in ('benefit', 'cash'))
        end = date.fromisoformat(period)
        years = [str(year) for year in range(end.year-5, end.year)]
        def annual(table, key):
            return [field(table, year+'-12-31', key)/1e8 for year in years]
        record = data['chemical_cycle']['companies'][code]
        record.update(years=years, cfo=annual(cash, 'act_cash_flow_net'),
                      capex=annual(cash, 'pay_fixed_assets_etc_cash'),
                      earnings=annual(pnl, 'index_deduct_holder_net_profit'),
                      prior_ttm_capex=ttm(cash, ago(end, 1).isoformat(), 'pay_fixed_assets_etc_cash')/1e8,
                      dividends=source['cycle_dividends'].get(code))
    data['model_version'] = '2026-12-16.1'
    update_prices_and_scores(data, ago(date.fromisoformat(data['asof']), 5).isoformat())
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('snapshot', 'source', 'manifest', 'properties', 'verification', 'output'):
        parser.add_argument('--'+name, required=True, type=Path)
    args = parser.parse_args()
    def load(path):
        return json.loads(path.read_text(encoding='utf-8'))
    data = expand(load(args.snapshot), load(args.source), args.manifest, load(args.properties),
                  PACKAGE.parent/'数据/采集缓存/finance/ths', args.verification)
    args.output.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')


if __name__ == '__main__':
    main()
