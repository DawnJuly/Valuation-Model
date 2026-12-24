#!/usr/bin/env python3

"""根据当前样本池、已核实财报与行情重建估值快照。"""
import argparse
import csv
import json
import sys
from collections import defaultdict
from copy import deepcopy
from datetime import date
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
SHARED = Path(__file__).resolve().parent
PACKAGE = CODE.parent
ROOT = PACKAGE.parent
for _path in (SHARED, CODE):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from audit import cash_quality, refresh_leaders
from history import FINANCIAL, ago, field, finance_history, growth, median, reprice, table_cache, ttm
from refresh_prices import clip, pos, ratio, update_prices_and_scores
from valuation_engines import prepare

DATA = PACKAGE / '数据'
COLLECTION = ROOT / '采集/数据'
CACHE = COLLECTION / '采集缓存/finance/ths'
MANIFEST = COLLECTION / '采集清单.csv'
COMPANIES = COLLECTION / 'companies.csv'
SOURCE = DATA / '行情股本与分红.json'

PERIOD = '2026-09-30'
STALE_VAL_KEYS = ('val_stress', 'val_central', 'val_recovery', 'val_central_final', 'val_ev_multiple',
                  'val_nonoperating_per_share', 'val_partial', 'val_note', 'val_start', 'val_normal',
                  'val_term', 'val_ri_lo', 'val_ri_hi', 'val_pipeline_central', 'val_ev_lo', 'val_ev_hi',
                  'val_central_lo', 'val_central_hi', 'valuation_review_hold', 'valuation_disagreement')
# 东方财富独立核验字段与专项复核链接由采集/研究环节写入，重建基础财务时保留。
PRESERVE_FIELDS = ('adjem', 'adjdiff', 'assets_em', 'assets_diff', 'q3em', 'q3diff', 'valuation_review_url')
# 金融企业不适用自由现金流口径，沿用快照中的既有约定，避免重建时改变估值输入。
FINANCIAL_FCF_FIELDS = ('fcf', 'capex_ratio', 'fcf5', 'fcf3', 'cfo3pct', 'fcf_anchor', 'fcfy')


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def manifest_rows():
    with MANIFEST.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def notices_by_code(rows):
    table = defaultdict(dict)
    for row in rows:
        if row.get('披露日期') and row.get('报告期'):
            table[row['证券代码']][row['报告期']] = row
    return table


def build_stock(code, name, sector, meta, notice_row, cache, data, exceptions, governance):
    track = meta['track']
    pnl, debt, cash = (table_cache(cache, code, kind) for kind in ('benefit', 'debt', 'cash'))
    end = date.fromisoformat(PERIOD)
    annual = [f'{end.year-year}-12-31' for year in range(1, 6)]
    year_ago = ago(end, 1).isoformat()
    stock = dict(code=code, name=name, sector=sector, track=track, period=PERIOD,
                 date=data['asof'], notice=notice_row['披露日期'], pdf=notice_row['来源'],
                 dir=code[:6]+name, moat=meta['thesis'], moat_evidence_type='公司专属核验线索',
                 cycle_reason=meta['cycle_reason'], moat_scores=list(meta['moat_scores']),
                 cycle_input=list(meta['cycle_input']),
                 price=meta.get('price'), shares=meta.get('shares'), market=meta.get('market'),
                 pe=None, pb=None, div_yield=None,
                 pe_em_pct=None, pb_em_pct=None, em_pe=None, em_pb=None,
                 q3em=None, q3diff=None, adjem=None, adjdiff=None, assets_em=None, assets_diff=None,
                 valuation_review_url=notice_row['来源'])
    for table, values in (
        (pnl, dict(rev='operating_income_total', parent='parent_holder_net_profit',
                   adj='index_deduct_holder_net_profit')),
        (cash, dict(cfo='act_cash_flow_net', capex='pay_fixed_assets_etc_cash')),
    ):
        for key, column in values.items():
            amount = ttm(table, PERIOD, column)
            stock[key] = amount/1e8 if amount is not None else None
    for key, column in dict(eq='parent_holder_equity_total', asset='assets_total', liab='total_debt').items():
        amount = field(debt, PERIOD, column)
        stock[key] = amount/1e8 if amount is not None else None
    adj_key = 'index_deduct_holder_net_profit'
    raw_profit = ttm(pnl, PERIOD, 'net_profit')
    prior_eq = field(debt, year_ago, 'parent_holder_equity_total')
    prior_asset = field(debt, year_ago, 'assets_total')
    prior_eq = prior_eq/1e8 if prior_eq is not None else None
    prior_asset = prior_asset/1e8 if prior_asset is not None else None
    prior_roe, prior_fcf = [], []
    for day in annual:
        then = field(debt, day, 'parent_holder_equity_total')
        before = field(debt, ago(date.fromisoformat(day), 1).isoformat(), 'parent_holder_equity_total')
        prior_roe.append(ratio(field(pnl, day, 'parent_holder_net_profit'), (then+before)/2)
                         if None not in (then, before) else None)
        ocf, capex = (field(cash, day, col) for col in ('act_cash_flow_net', 'pay_fixed_assets_etc_cash'))
        prior_fcf.append((ocf-capex)/1e8 if None not in (ocf, capex) else None)
    quarter_start, prior_q_start = f'{end.year}-06-30', f'{end.year-1}-06-30'
    adj = lambda day: field(pnl, day, adj_key)
    latest_quarter, prior_quarter = adj(PERIOD)-adj(quarter_start), adj(year_ago)-adj(prior_q_start)
    cogs = ttm(pnl, PERIOD, 'operating_costs')
    if cogs is None:
        cogs = ttm(pnl, PERIOD, 'operating_cost')
    adj5 = median([adj(day)/1e8 if adj(day) is not None else None for day in annual], 3)
    cagr = growth(stock['adj']*1e8, ttm(pnl, ago(end, 3).isoformat(), adj_key), 3) if stock['adj'] is not None else None
    fcf = stock['cfo']-stock['capex'] if None not in (stock['cfo'], stock['capex']) else None
    annual_parent = field(pnl, '2025-12-31', 'parent_holder_net_profit')
    stock.update(fcf=fcf, capex_ratio=ratio(stock['capex'], stock['rev']),
                 roe=ratio(stock['parent'], (stock['eq']+prior_eq)/2) if None not in (stock['eq'], prior_eq) else None,
                 roe5=median(prior_roe, 3),
                 roa=ratio(raw_profit/1e8, (stock['asset']+prior_asset)/2) if raw_profit is not None and None not in (stock['asset'], prior_asset) else None,
                 gross=1-cogs/(stock['rev']*1e8) if cogs is not None and pos(stock['rev']) else None,
                 net_margin=ratio(raw_profit/1e8, stock['rev']) if raw_profit is not None else None,
                 leverage=ratio(stock['liab'], stock['asset']),
                 adj5=adj5, fcf5=median(prior_fcf, 3), growth3=cagr,
                 q_yoy=growth(latest_quarter, prior_quarter),
                 ytd_yoy=growth(adj(PERIOD), adj(year_ago)) if adj(PERIOD) is not None and adj(year_ago) is not None else None,
                 q3ths=field(pnl, PERIOD, 'parent_holder_net_profit')/1e8 if field(pnl, PERIOD, 'parent_holder_net_profit') is not None else None,
                 adjths=adj(PERIOD)/1e8 if adj(PERIOD) is not None else None,
                 factor3=clip(100*(cagr+.15)/.35) if cagr is not None else None,
                 annual_parent_2025=annual_parent/1e8 if annual_parent is not None else None)
    for index, score in enumerate(meta['moat_scores']):
        stock[f'factor{9+index}'] = score
    finance_history(stock, cache, exceptions, data)
    # Cycle fields follow history.cycles() without overwriting the existing 26-sector outlook.
    sd, ease, stress_sd, ld, *_ = stock['cycle_input']
    md = round((sd + ld) / 2)
    stock['cycle_input'] = [sd, ease, stress_sd, ld, md]
    short, medium, long = [clip(x) for x in data['outlook'][sector][:3]]
    stock.update(cycle_short=clip(short+sd), cycle_medium=clip(medium+md), cycle_long=clip(long+ld),
                 cycle_ease=clip(short+sd+ease), cycle_stress=clip(short+sd+stress_sd),
                 factor8=(clip(short+sd)*30+clip(medium+md)*40+clip(long+ld)*30)/100)
    stock['eps5'] = ratio(stock['adj5'], stock['shares'])
    return stock


def apply_governance(stock, governance):
    event = governance['companies'][stock['code']]
    stock['bond_risk'] = bool((event.get('bond') or {}).get('flag'))
    stock['reduction_risk'] = bool((event.get('reduction') or {}).get('flag'))
    stock['disclosure_risk'] = bool((event.get('disclosure') or {}).get('flag'))
    b, r = event['bond'], event['reduction']
    stock['risk_inputs'] = dict(bond_yi=b.get('amount_yi') or b.get('min_amount_yi'),
                                sold_pct=r.get('ratio_pct') or r.get('observed_pct'),
                                material=event['disclosure'].get('material', False),
                                debt_distress=event.get('debt_distress'))
    stock['capital_events'] = event.get('capital_events', [])
    stock['pending_dilution'] = event.get('pending_dilution', [])
    stock['governance_note'] = (event.get('summary') or '').strip()
    stock['risk_event_note'] = stock['governance_note']
    stock['risk_event_url'] = (event.get('url') or next((x['url'] for x in stock['capital_events']), '')).strip()


def build(args):
    data = read_json(args.snapshot)
    profiles = read_json(args.profiles)
    source = read_json(args.source)
    governance = read_json(args.governance)
    exceptions_path = DATA / '已核实会计事项.json'
    exceptions = read_json(exceptions_path) if exceptions_path.exists() else {}
    notices = notices_by_code(manifest_rows())
    with COMPANIES.open(encoding='utf-8-sig') as handle:
        companies = {r['代码'] for r in csv.DictReader(handle)}
    if companies != {s['code'] for s in data['stocks']}:
        raise ValueError('公司清单和估值快照范围不一致')
    if set(profiles) != set(data['sectors']):
        raise ValueError('行业配置范围不一致')
    if governance['asof'] > source['asof']:
        raise ValueError('治理核查日晚于行情日期')
    data['industry_valuation'] = profiles
    data['special_valuation'] = read_json(DATA / '专项估值假设.json')
    for stock in data['stocks']:
        before = deepcopy(stock)
        meta = {key: stock[key] for key in ('track', 'moat', 'cycle_reason', 'moat_scores', 'cycle_input',
                                             'price', 'shares', 'market')}
        meta['thesis'] = meta.pop('moat')
        notice_row = notices.get(stock['code'], {}).get(PERIOD)
        if notice_row is None:
            notice_row = {'披露日期': stock['notice'], '来源': stock['pdf']}
        fresh = build_stock(stock['code'], stock['name'], stock['sector'], meta, notice_row,
                            args.cache, data, exceptions, governance)
        for key in PRESERVE_FIELDS:
            fresh[key] = before.get(key)
        if stock['sector'] in FINANCIAL:
            for key in FINANCIAL_FCF_FIELDS:
                fresh[key] = before.get(key)
            old_fcf = {row['year']: row.get('fcf') for row in before.get('annual_finance', [])}
            for row in fresh.get('annual_finance', []):
                row['fcf'] = old_fcf.get(row['year'], row.get('fcf'))
        stock.update(fresh)
        apply_governance(stock, governance)
        for key in STALE_VAL_KEYS:
            stock.pop(key, None)
    refresh_leaders(data)
    prepare(data, args.cache)
    cash_quality(data, args.cache)
    reprice(data, source, args.cache, MANIFEST, [], [], preserve_history=True)
    for stock in data['stocks']:
        stock['ocf_per_share'] = stock['cfo'] / stock['shares'] if stock.get('cfo') is not None and stock.get('shares') else None
    return data, profiles


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', type=Path, default=DATA/'model.json')
    parser.add_argument('--profiles', type=Path, default=DATA/'行业估值方法.json')
    parser.add_argument('--governance', type=Path, default=DATA/'公司治理风险核查.json')
    parser.add_argument('--source', type=Path, default=SOURCE)
    parser.add_argument('--cache', type=Path, default=CACHE)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    data, profiles = build(args)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    print(f'wrote {args.output}: {len(data["stocks"])} stocks, {len(data["sectors"])} sectors, '
          f'{sum(s["selected"] for s in data["stocks"])} selected')


if __name__ == '__main__':
    main()
