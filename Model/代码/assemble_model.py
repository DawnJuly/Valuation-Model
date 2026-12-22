#!/usr/bin/env python3

"""从年报、披露缓存与研究输入构建118家统一模型快照。

幂等重建：保留快照中已有的其他公司，按行业连续性补齐并重算14家采用分部收入路径的
电子材料、封测、玻纤、树脂与动力电池公司，再运行行情、评分、风险扣分和行业估值。
正式输出由 industry_valuation.py 或 --output 指定路径写出。

输入位于 Model/数据：
- 制造材料行业评分配置.json：行业展望、sectors 三元组与行业 profile
- 公司护城河与周期研究.json：护城河四维、周期输入、track 与判断依据
- 公司治理风险核查.json：已证实的治理风险 flags
- 行情股本与分红.json：118家公司行情、股本与分红
"""
import argparse
import csv
import json
import sys
from collections import defaultdict
from copy import deepcopy
from datetime import date
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
ROOT = PACKAGE.parent
CODE = PACKAGE / '代码'
if str(CODE) not in sys.path:
    sys.path.insert(0, str(CODE))

from audit import cash_quality, refresh_leaders
from history import ago, field, finance_history, growth, median, reprice, table_cache, ttm
from refresh_prices import clip, pos, ratio, update_prices_and_scores
from valuation_engines import prepare

DATA = PACKAGE / '数据'
COLLECTION = ROOT / '采集/数据'
CACHE = COLLECTION / '采集缓存/finance/ths'
MANIFEST = COLLECTION / '采集清单.csv'
COMPANIES = COLLECTION / 'companies.csv'
SOURCE = DATA / '行情股本与分红.json'

PERIOD = '2026-09-30'
STOCK_CODES = ('002463.SZ', '002916.SZ', '002938.SZ', '600183.SH', '002384.SZ', '300476.SZ', '002636.SZ',
             '600584.SH', '002156.SZ', '002185.SZ', '600176.SH', '002080.SZ', '605589.SH', '300014.SZ')
BATTERY_TRACK = '动力及储能电芯'
STALE_VAL_KEYS = ('val_stress', 'val_central', 'val_recovery', 'val_central_final', 'val_ev_multiple',
                  'val_nonoperating_per_share', 'val_partial', 'val_note', 'val_start', 'val_normal',
                  'val_term', 'val_ri_lo', 'val_ri_hi', 'val_pipeline_central', 'val_ev_lo', 'val_ev_hi',
                  'val_central_lo', 'val_central_hi', 'valuation_review_hold', 'valuation_disagreement')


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
                 price=None, shares=None, pe=None, pb=None, div_yield=None,
                 pe_em_pct=None, pb_em_pct=None, overlap_n=0, overlap_pe=None, overlap_pb=None,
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
    stock['governance_note'] = (event.get('summary') or '').strip()
    stock['risk_event_note'] = stock['governance_note']
    stock['risk_event_url'] = (event.get('url') or next((x['url'] for x in stock['capital_events']), '')).strip()


def build_leader(track, stocks):
    rows = sorted(stocks, key=lambda s: (-(s.get('annual_parent_2025') or -1e9), s['code']))
    amounts = [(s.get('annual_parent_2025'), s.get('parent')) for s in rows]
    first = [rows[0]['code'], rows[0]['name'], amounts[0][0], '同花顺', amounts[0][0]]
    if len(rows) > 1:
        second = [rows[1]['code'], rows[1]['name'], amounts[1][0], '同花顺', amounts[1][0]]
    else:
        second = ['', '', None, '', '']
    ttm_first = amounts[0][1]
    ttm_second = amounts[1][1] if len(rows) > 1 else None
    item = dict(first=first, second=second, sample=len(rows), candidate_count=len(rows),
                ttm_count=sum(v is not None for _, v in amounts), ttm_first=ttm_first,
                ttm_second=ttm_second, ttm_rival=ttm_second,
                ttm_rival_name=rows[1]['name'] if len(rows) > 1 else None, ttm_period=PERIOD,
                scope=f'统一主模型的同方向可比样本。候选 {len(rows)} 家',
                classification_url=f'https://basic.10jqka.com.cn/{rows[0]["code"][:6]}/field.html',
                quality_note=None, quality_url=None, hold=False, ratio=None, ttm_ratio=None,
                annual_premium=0.0, premium_status='同行待核验', premium=0.0)
    members = [dict(code=s['code'], name=s['name'], annual=annual, prior=None, current=s.get('q3ths'),
                    ttm=ttm, eastmoney=annual,
                    source=f'https://basic.10jqka.com.cn/{s["code"][:6]}/finance.html')
               for s, (annual, ttm) in zip(rows, amounts)]
    return item, members


def build(args):
    data = read_json(args.snapshot)
    # 雅戈尔和上港不再使用未完成的旧分部利润法：前者改为账面NAV/PB，后者改为
    # 核心经营PE＋股权投资组合NAV，均由 relative_valuation.py 明确定义。
    for code in ('600177.SH', '600018.SH'):
        data.get('special_valuation', {}).pop(code, None)
    data['special_valuation'] = read_json(DATA / '专项估值假设.json')
    cfg = read_json(args.config)
    meta = read_json(args.meta)
    profiles = read_json(args.profiles)
    governance = read_json(args.governance) if Path(args.governance).exists() else {'companies': {}}
    source = read_json(args.source)
    companies_rows = list(csv.DictReader(COMPANIES.open(encoding='utf-8-sig')))
    companies = {r['代码']: r for r in companies_rows}
    ASOF = source['asof']
    if governance['asof'] != ASOF:
        raise ValueError('治理核查日和行情日期不一致')
    assert set(STOCK_CODES) == set(meta['codes']) == {r['代码'] for r in companies_rows if r['代码'] in STOCK_CODES}

    # Start from the 104-company base every run (idempotent).
    data['stocks'] = [s for s in data['stocks'] if s['code'] not in STOCK_CODES]
    base_codes = {s['code'] for s in data['stocks']}
    assert len(base_codes) == 104, len(base_codes)
    for sector, entry in cfg['sectors'].items():
        data['sectors'][sector] = entry['sector_row']
        data['outlook'][sector] = entry['outlook']
        profiles[sector] = entry['profile']
        data['evidence'][sector] = [
            f'行业护城河：{entry["sector_row"][5]}',
            entry['sector_row'][6],
            '网络效应只在客户/开发者/供应链形成可验证的互补增益时计分；产能规模本身计成本优势。',
            f'成本与资源：{entry["sector_row"][7]}',
        ]
        data['valuation_history'].setdefault(sector, [0, None, None, None, None, 0, 0])
    # Remove and rebuild the five new tracks. Existing battery track already lists EVE as a peer.
    new_tracks = sorted({m['track'] for m in meta['codes'].values()} - {BATTERY_TRACK})
    for track in new_tracks:
        data['leaders'].pop(track, None)
        data['leader_members'].pop(track, None)
    data['industry_valuation'] = profiles
    data.setdefault('audit_revision', True)
    data['risk_settings']['bond_penalty'] = 3
    data['risk_settings']['reduction_penalty'] = 5
    data['risk_settings'].setdefault('disclosure_penalty', 2)

    notices = notices_by_code(manifest_rows())
    cache = Path(args.cache)
    exceptions = read_json(DATA / '已核实会计事项.json')
    base_by_code = {s['code']: s for s in data['stocks']}
    built_stocks = {}
    for code in STOCK_CODES:
        m = dict(meta['codes'][code])
        row = companies[code]
        assert m['sector'] == row['行业'], (code, m['sector'], row['行业'])
        assert PERIOD in notices[code], code
        built_stocks[code] = build_stock(code, row['公司'], row['行业'], m, notices[code][PERIOD],
                                     cache, data, exceptions, governance)
        data['company_evidence'][code] = list(m.get('moat_evidence') or [
            m['thesis'], '核查客户认证、迁移成本与替代供应商。', '仅计可验证的生态互补，不把规模当网络。',
            '比较单位成本、良率、产能利用和资本开支。'])
    # Workbook sector formulas assume every sector is one contiguous block. Preserve the
    # original 104-stock block order, append EVE inside the existing battery block, then
    # append the four new sectors in the requested order with their new members grouped.
    ordered = []
    base_ordered = list(base_by_code.values())
    for sector in dict.fromkeys([s['sector'] for s in base_ordered] + list(cfg['sectors'])):
        ordered.extend(s for s in base_ordered if s['sector'] == sector)
        ordered.extend(built_stocks[code] for code in STOCK_CODES if built_stocks[code]['sector'] == sector)
    assert len(ordered) == 118 and len({s['code'] for s in ordered}) == 118
    data['stocks'] = ordered
    all_by_code = {s['code']: s for s in ordered}
    for track in new_tracks:
        group = [s for s in ordered if s['track'] == track]
        leader, members = build_leader(track, group)
        data['leaders'][track] = leader
        data['leader_members'][track] = members
    for stock in data['stocks']:
        assert stock['track'] in data['leaders'], (stock['code'], stock['track'])
        assert stock['sector'] in data['sectors'], stock['code']

    # Remove prior valuation state and extension-only metadata.
    for stock in data['stocks']:
        apply_governance(stock, governance)
        for key in STALE_VAL_KEYS:
            stock.pop(key, None)
    # History placeholders for the 14 new codes (old 104 rows are preserved).
    asof_compact = ASOF.replace('-', '')
    history = [row for row in data['history'] if row[0] not in STOCK_CODES]
    for code, stock in built_stocks.items():
        prices = source['prices'][code]
        monthly = {day[:6]: day for day in sorted(prices) if day <= asof_compact}
        for day in monthly.values():
            stamp = f'{day[:4]}-{day[4:6]}-{day[6:]}'
            if stamp[:7] == ASOF[:7]:
                continue
            history.append([code, stock['name'], stamp, None, None, None, None, '', None, None])
    data['history'] = sorted(history, key=lambda row: (row[0], row[2]))

    # Preliminary same-day price/shares so forecast construction can divide by shares;
    # reprice() below recomputes all price-derived fields and history consistently.
    for code, stock in built_stocks.items():
        stock['price'] = source['prices'][code][ASOF.replace('-', '')]
        share_days = sorted((day, value) for day, value in source['shares'][code].items() if day <= ASOF)
        assert share_days, code
        stock['shares'] = share_days[-1][1] / 1e8
        stock['market'] = stock['price'] * stock['shares']
    refresh_leaders(data)
    prepare(data, cache)
    cash_quality(data, cache)
    reprice(data, source, cache, MANIFEST, [], [], preserve_history=True)
    data['price_fallback'] = source.get('price_fallback', {})
    data['model_version'] = args.model_version
    data.pop('eastmoney_verification', None)
    asof_rows = {row[0] for row in data['history'] if row[2] == ASOF}
    missing = {s['code'] for s in data['stocks']} - asof_rows
    assert not missing, f'缺少 {ASOF} 历史行: {sorted(missing)}'
    return data, profiles


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', type=Path, default=DATA/'model.json')
    parser.add_argument('--config', type=Path, default=DATA/'制造材料行业评分配置.json')
    parser.add_argument('--meta', type=Path, default=DATA/'公司护城河与周期研究.json')
    parser.add_argument('--profiles', type=Path, default=DATA/'行业估值方法.json')
    parser.add_argument('--governance', type=Path, default=DATA/'公司治理风险核查.json')
    parser.add_argument('--source', type=Path, default=SOURCE)
    parser.add_argument('--cache', type=Path, default=CACHE)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--model-version', default='2026-12-21.1')
    args = parser.parse_args()
    data, profiles = build(args)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    print(f'wrote {args.output}: {len(data["stocks"])} stocks, {len(data["sectors"])} sectors, '
          f'{len(data["leaders"])} tracks, {sum(s["selected"] for s in data["stocks"])} selected')


if __name__ == '__main__':
    main()
