#!/usr/bin/env python3

"""根据当前样本池、已核实财报与行情重建估值快照。"""
import argparse
import csv
import json
import re
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
SHARED = Path(__file__).resolve().parent
PACKAGE = CODE.parent
ROOT = PACKAGE.parent
for _path in (SHARED, CODE, ROOT/'采集/代码'):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from audit import cash_quality, refresh_leaders
from history import evidence, evidence_batch, gross_margin, quarter_basis, FINANCIAL, ago, field, finance_history, growth, median, reprice, table_cache, ttm
from refresh_prices import clip, pos, ratio, update_prices_and_scores
from valuation_engines import prepare

DATA = PACKAGE / '数据'
COLLECTION = ROOT / '采集/数据'
CACHE = COLLECTION / '采集缓存/finance/ths'
MANIFEST = COLLECTION / '采集清单.csv'
COMPANIES = COLLECTION / 'companies.csv'
SOURCE = DATA / '行情股本与分红.json'

STALE_VAL_KEYS = ('val_stress', 'val_central', 'val_recovery', 'val_central_final', 'val_ev_multiple',
                  'val_nonoperating_per_share', 'val_partial', 'val_note', 'val_start', 'val_normal',
                  'val_term', 'val_ri_lo', 'val_ri_hi', 'val_ev_lo', 'val_ev_hi',
                  'val_central_lo', 'val_central_hi', 'valuation_review_hold', 'valuation_disagreement',
                  'post_period_dividend_yi', 'post_period_book_dividend_yi', 'post_period_capital_yi',
                  'post_period_dividend_ps', 'post_period_book_dividend_ps', 'post_period_capital_ps',
                  'book_value_ps', 'cash_distributed', 'excess_cash_ps', 'excess_cash_amount',
                  'excess_cash_before_distribution_yi', 'environmental_obligation_yi',
                  'environmental_related_dta_yi', 'environmental_dedicated_assets_yi',
                  'environmental_remaining_yi', 'environmental_report_date', 'environmental_basis',
                  'owner_earnings_components')
# 东方财富独立核验字段与专项复核链接由采集/研究环节写入，重建基础财务时保留。
PRESERVE_FIELDS = ('adjem', 'adjdiff', 'assets_em', 'assets_diff', 'q3em', 'q3diff', 'valuation_review_url')
# 银行、保险不计算工业口径的自由现金流。券商保留当期三表推算值。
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
    period = notice_row['报告期']
    end = date.fromisoformat(period)
    fiscal = end.year - (end.month != 12)
    annual = [f'{fiscal-year}-12-31' for year in range(5)]
    year_ago = ago(end, 1).isoformat()
    stock = dict(code=code, name=name, sector=sector, track=track, period=period,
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
            amount = ttm(table, period, column)
            stock[key] = amount/1e8 if amount is not None else None
    for key, column in dict(eq='parent_holder_equity_total', asset='assets_total', liab='total_debt').items():
        amount = field(debt, period, column)
        stock[key] = amount/1e8 if amount is not None else None
    adj_key = 'index_deduct_holder_net_profit'
    raw_profit = ttm(pnl, period, 'net_profit')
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
    adj = lambda day: field(pnl, day, adj_key)
    def quarter(stamp):
        annual = f'{stamp.year}-12-31'
        raw = evidence('季度披露口径.json').get(stock['code'],{}).get(annual,{})
        disclosed = raw.get(f'q{stamp.month//3}',{}).get(adj_key)
        if disclosed is not None:
            return disclosed * raw['unit']
        current = adj(stamp.isoformat())
        if stamp.month == 3 or current is None:
            return current
        prior = adj(f'{stamp.year}-' + {6:'03-31', 9:'06-30', 12:'09-30'}[stamp.month])
        return current-prior if prior is not None else None
    latest_quarter, prior_quarter = quarter(end), quarter(ago(end,1))
    basis = quarter_basis(pnl, period)
    stock['flow_basis'] = '原报第四季度加当期累计，合并范围分段' if basis else '同花顺三表'
    denominator = ttm(pnl,period,'parent_holder_net_profit',vendor=True) if basis else None
    stock['pe_denominator'] = denominator/1e8 if denominator is not None else None
    adj5 = median([adj(day)/1e8 if adj(day) is not None else None for day in annual], 3)
    cagr = growth(stock['adj']*1e8, ttm(pnl, ago(end, 3).isoformat(), adj_key), 3) if stock['adj'] is not None else None
    revenue_base = ttm(pnl, ago(end, 5).isoformat(), 'operating_income_total')
    revenue_cagr5 = (growth(stock['rev'], revenue_base/1e8, 5)
                     if stock['rev'] is not None and revenue_base and revenue_base > 0 else None)
    profit_base = ttm(pnl, ago(end, 1).isoformat(), adj_key)
    profit_yoy = growth(stock['adj'], profit_base/1e8) if stock['adj'] is not None and profit_base else None
    fcf = stock['cfo']-stock['capex'] if None not in (stock['cfo'], stock['capex']) else None
    annual_parent = field(pnl, annual[0], 'parent_holder_net_profit')
    stock.update(fcf=fcf, capex_ratio=ratio(stock['capex'], stock['rev']),
                 roe=ratio(stock['parent'], (stock['eq']+prior_eq)/2) if None not in (stock['eq'], prior_eq) else None,
                 roe5=median(prior_roe, 3),
                 roa=ratio(raw_profit/1e8, (stock['asset']+prior_asset)/2) if raw_profit is not None and None not in (stock['asset'], prior_asset) else None,
                 gross=None if sector in FINANCIAL else gross_margin(pnl,period),
                 net_margin=ratio(raw_profit/1e8, stock['rev']) if raw_profit is not None else None,
                 leverage=ratio(stock['liab'], stock['asset']),
                 adj5=adj5, fcf5=median(prior_fcf, 3), growth3=cagr,
                 rev5_cagr=revenue_cagr5, adj_yoy=profit_yoy,
                 q_yoy=growth(latest_quarter, prior_quarter) if None not in (latest_quarter, prior_quarter) else None,
                 ytd_yoy=growth(adj(period), adj(year_ago)) if adj(period) is not None and adj(year_ago) is not None else None,
                 q3ths=field(pnl, period, 'parent_holder_net_profit')/1e8 if field(pnl, period, 'parent_holder_net_profit') is not None else None,
                 adjths=adj(period)/1e8 if adj(period) is not None else None,
                 factor3=clip(100*(cagr+.15)/.35) if cagr is not None else None,
                 fiscal_year=fiscal, annual_parent=annual_parent/1e8 if annual_parent is not None else None)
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


def apply_daily_facts(stock, facts, news, day):
    from registry import for_sector
    from common import bank_factor2
    code=stock['code']
    financial=facts['companies'][code]
    period=stock['period']
    direct=financial['periods'].get(period,{}).get('report',{})
    peer=financial.get('eastmoney',{})
    stock['financial_check']=dict(day=facts['asof'],period=period,source=financial['url'],
                                  indicators=direct)
    if stock['sector']=='银行':
        if str(peer.get('REPORT_DATE'))[:10]!=period:
            peer={}
        for key, name, field in [('capital','核心一级资本充足率','HXYJBCZL'),
                                  ('npl','不良贷款率','NONPERLOAN'),('provision','拨备覆盖率','BLDKBBL')]:
            raw=direct.get(name)
            value=float(raw[:-1]) if isinstance(raw,str) and raw.endswith('%') else peer.get(field)
            if value is not None:
                stock[key]=value/100
        stock['factor2']=bank_factor2(for_sector('银行'),stock['capital'],stock['npl'],stock['provision'])
    # 只把公告作为风险证据。授信、预案、登记和实际成交不得按标题混为一笔。
    events=sorted((e for e in news['events'].values() if e['code']==code and e['date']<=day),
                  key=lambda e:(e['date'],e['url']))
    stock['governance_through']=news['through']
    stock['governance_notices']=events
    if events:
        titles='、'.join(dict.fromkeys(e.get('finding',e['title']) for e in events
                                     if e.get('finding') or not re.search('律师事务所|验资报告|合规性|提示性公告',e['title'])))
        if not titles:
            titles=events[-1]['title']
        stock['governance_note']+='。' if stock['governance_note'] else ''
        stock['governance_note']+='巨潮公告 '+titles
        stock['risk_event_note']=stock['governance_note']
        stock['risk_event_url']=events[-1]['url']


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
    return assemble(read_json(args.snapshot),args.cache,args.profiles,args.source,args.governance, inputs_only=getattr(args, "inputs_only", False))


def company_codes(rows, stocks):
    identities = [(r['代码'], r['公司'], r['行业']) for r in rows]
    expected = [(s['code'], s['name'], s['sector']) for s in stocks]
    codes = {item[0] for item in identities}
    if not codes or len(identities) != len(codes) or sorted(identities) != sorted(expected):
        raise ValueError('公司清单存在重复或证券代码、名称、行业与估值快照不一致')
    return codes


def verify_balance(row):
    from decimal import Decimal
    values = [Decimal(str(row['THS_'+key])) for key in
              ('assets_total','total_debt','holder_equity_total','debt_and_equity_total')]
    if not all(x.is_finite() for x in values):
        raise ValueError('资产负债表含非有限金额')
    assets, debt, equity, total = values
    tolerance = max(Decimal('1'),abs(assets)*Decimal('0.00000001'))
    if assets<=0 or max(abs(assets-debt-equity), abs(assets-total))>tolerance:
        raise ValueError(f"{row.get('SECUCODE')} {row.get('REPORT_DATE')} 资产与负债权益不平")


@evidence_batch()
def assemble(data, cache, profiles_path=DATA/'行业估值方法.json', source_path=SOURCE,
             governance_path=DATA/'公司治理风险核查.json', *, inputs_only=False):
    """从磁盘输入重算财务与行情，调用者提供可修改的行业研究底稿。"""
    from industry_valuation import attach_moat_inputs
    attach_moat_inputs(data)
    data.pop('diagnostics', None)
    data.pop('previous_valuation', None)
    profiles = read_json(profiles_path)
    source = read_json(source_path)
    governance = read_json(governance_path)
    facts = evidence('同花顺财务指标.json')
    news = read_json(DATA/'治理公告跟踪.json')
    if facts['asof'] != source['asof'] or news['through'] != source['asof']:
        raise ValueError('同花顺财务指标与治理公告未覆盖收盘日')
    exceptions_path = DATA / '已核实会计事项.json'
    exceptions = read_json(exceptions_path) if exceptions_path.exists() else {}
    notices = notices_by_code(manifest_rows())
    with COMPANIES.open(encoding='utf-8-sig') as handle:
        companies = company_codes(csv.DictReader(handle), data['stocks'])
    if (sorted(companies) != news.get('coverage') or companies != set(facts['companies'])
            or any(e.get('code') not in companies or not news['from_date'] < e['date'] <= source['asof']
                   for e in news['events'].values())):
        raise ValueError('财务或公告覆盖不完整，或存在跨日记录')
    if set(profiles) != set(data['sectors']):
        raise ValueError('行业配置范围不一致')
    if governance['asof'] > source['asof']:
        raise ValueError('治理核查日晚于行情日期')
    data['industry_valuation'] = profiles
    data['special_valuation'] = read_json(DATA / '专项估值假设.json')
    data['julong_valuation'] = read_json(DATA / '巨龙铜业权益假设.json')
    chemical_cycle = read_json(DATA / '化工公司周期底稿.json')
    chemical_codes = {stock['code'] for stock in data['stocks'] if stock['sector'] == '化工'}
    if set(chemical_cycle.get('companies') or {}) != chemical_codes:
        raise ValueError('化工周期底稿覆盖的公司与化工行业样本不一致')
    data['chemical_cycle'] = chemical_cycle
    data.pop('chemical_company_research', None)
    resources = read_json(DATA / '资源储量与转化.json')
    if resources.get('asof') != source['asof']:
        raise ValueError('资源储量与转化数据未覆盖估值日')
    by_code = {stock['code']: stock for stock in data['stocks']}
    data['resource_conversion'] = {}
    for row in resources.get('companies') or []:
        stock = by_code.get(row['code'])
        if stock is None or row.get('sector') != stock['sector']:
            raise ValueError('资源储量与转化记录与股票样本或行业不一致')
        series = row.get('conversion_series') or []
        report_year = int(row['reserve_report_date'][:4])
        if len(series) != 5 or sorted(item['year'] for item in series) != list(range(report_year - 4, report_year + 1)):
            raise ValueError(f"{row['code']} 缺少完整五年FCF/NOPAT序列")
        if row['proved_reserve_life_years'] <= 0 or row['proved_reserve_life_years'] >= 15:
            raise ValueError(f"{row['code']} 资源寿命记录超出短寿命规则范围")
        median_ratio = sorted(item['fcf_to_nopat'] for item in series)[2]
        if abs(median_ratio - row['median_fcf_to_nopat']) > 1e-6:
            raise ValueError(f"{row['code']} FCF/NOPAT中位与序列不一致")
        data['resource_conversion'][row['code']] = row
    for stock in data['stocks']:
        before = stock.copy()
        meta = {key: stock[key] for key in ('track', 'moat', 'cycle_reason', 'moat_scores', 'cycle_input',
                                             'price', 'shares', 'market')}
        meta['thesis'] = meta.pop('moat')
        from screen_latest import latest_disclosed
        rows = notices[stock['code']]
        tables = [table_cache(cache,stock['code'],kind) for kind in ('benefit','debt','cash')]
        period = latest_disclosed(tables, {k:v['披露日期'] for k,v in rows.items()}, source['asof'])
        if not period:
            raise ValueError(f"{stock['code']} 未找到已披露的完整三表")
        import hashlib
        verify_balance(tables[1][period])
        stock['statement_evidence'] = [
            dict(source=f"https://basic.10jqka.com.cn/{stock['code'][:6]}/finance.html",
                 period=period, kind=kind, sha256=hashlib.sha256(json.dumps(table[period],
                     sort_keys=True,allow_nan=False,ensure_ascii=False).encode()).hexdigest())
            for kind,table in zip(('利润表','资产负债表','现金流量表'),tables)]

        notice_row = dict(rows.get(period, {}), 报告期=period)
        notice_row['披露日期'] = max([notice_row.get('披露日期', '')]+[str(t[period].get('NOTICE_DATE') or '')[:10] for t in tables])
        notice_row.setdefault('来源', f"https://basic.10jqka.com.cn/{stock['code'][:6]}/finance.html")
        fresh = build_stock(stock['code'], stock['name'], stock['sector'], meta, notice_row,
                            cache, data, exceptions, governance)
        for key in PRESERVE_FIELDS:
            if period == before['period']:
                fresh[key] = before.get(key)
        stock.pop('annual_parent_2025',None)
        if stock['sector'] in ('银行','保险'):
            fresh.update(dict.fromkeys(FINANCIAL_FCF_FIELDS))
        stock.update(fresh)
        apply_governance(stock, governance)
        apply_daily_facts(stock,facts,news,source['asof'])
        for key in STALE_VAL_KEYS:
            stock.pop(key, None)
    reference = max(s['period'] for s in data['stocks'])
    data['periods']['ttm'] = reference
    data['periods']['leader_annual'] = f"{max(s['fiscal_year'] for s in data['stocks'])}-12-31"
    for stock in data['stocks']:
        stock['period_status'] = ('同批报告期' if stock['period']==reference else
            f"沿用已披露期 {stock['period']}，同批已有 {reference}")
    from collect_leaders import from_model
    data['leaders'] = from_model(dict(data, asof=source['asof']), cache, notices)
    data['periods']['leader_ttm'] = next(iter(data['leaders'].values()))['period']
    refresh_leaders(data)
    # 先按目标日刷新股数和市值。WACC 和每股现金不能使用输入快照的股本。
    reprice(data, source, cache, MANIFEST, [], [], preserve_history=True, score=False)
    if 'dividend_verification' in source:
        data['dividends'] = source['dividend_verification']
    if not inputs_only:
        prepare(data, cache)
        cash_quality(data, cache)
        update_prices_and_scores(data, ago(date.fromisoformat(data['asof']),5).isoformat())
    return data, profiles


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', type=Path, default=DATA/'model.json')
    parser.add_argument('--profiles', type=Path, default=DATA/'行业估值方法.json')
    parser.add_argument('--governance', type=Path, default=DATA/'公司治理风险核查.json')
    parser.add_argument('--source', type=Path, default=SOURCE)
    parser.add_argument('--cache', type=Path, default=CACHE)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--inputs-only', action='store_true', help='仅组装同日财务、行情和月线，供同步日线后定价')
    args = parser.parse_args()
    data, profiles = build(args)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    print(f'已组装 {len(data["stocks"])} 家公司、{len(data["sectors"])} 个行业的基础财务，输出到 {args.output}')


if __name__ == '__main__':
    main()
