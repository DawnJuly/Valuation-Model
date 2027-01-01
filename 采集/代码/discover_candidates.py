"""按同花顺行业或外部公司清单找候选。只输出初筛结果，不写入样本或研究池。"""
import argparse
import csv
import json
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import requests

import collect_dividend_history as history
import collect_leaders
import collect_market_checks as market
import dividend_events
from controls import CAP_LIMITS, finite
from dividend_quality import YIELD_FLOOR, annual_metrics
from screen_latest import exact_market, quotes, verify_quotes


def candidates(rows, member=None, read_page=collect_leaders.fetch_page):
    result = {}
    for row in rows:
        code, name, sector = (row[field].strip() for field in ('代码', '公司', '行业'))
        if not re.fullmatch(r'(?:6\d{5}\.SH|[03]\d{5}\.SZ)', code) or not name or not sector or code in result:
            raise ValueError(f'候选代码、名称或行业无效或重复 {code}')
        result[code] = (name, sector)
    if not member:
        return result
    sector = result[member][1]
    label, peers = collect_leaders.direction(read_page(member[:6], 'field'), 3)
    if not label or member[:6] not in peers:
        raise ValueError('同花顺行业对比范围不完整')
    return {key + ('.SH' if key[0] == '6' else '.SZ'): (name, sector)
            for key, name in peers.items() if key[0] in '036'}


def threshold(sector, cap, income):
    if not finite(cap) or cap <= 0 or not finite(income) or income < 0:
        return '待核'
    limit = CAP_LIMITS.get(sector, 500)
    enough = cap > limit if sector in CAP_LIMITS else cap >= limit
    return '待补完整证据' if enough and income >= YIELD_FLOOR else '未过初筛'


def discover(companies, day):
    cutoff = date.fromisoformat(day)
    year = cutoff.year - 1
    codes = sorted(companies)
    amounts = defaultdict(list)
    for row in history.fetch_rows(codes, day, year):
        if str(row['REPORT_DATE'])[:4] == str(year):
            amounts[row['SECURITY_CODE']].append(row)
    announcements = history._json(history.DATA / '分派实施公告.json')
    reports = {}
    with requests.Session() as session:
        session.trust_env = False
        checks = market.collect(session, codes, day)
        q = verify_quotes(session, codes, day, quotes(codes, day, session, optional=True), workers=4)
        for i in range(0, len(codes), 50):
            ids = ','.join(f'"{code[:6]}"' for code in codes[i:i+50])
            rows = market.request_rows(session, reportName='RPT_LICO_FN_CPD',
                columns='SECURITY_CODE,REPORTDATE,NOTICE_DATE,PARENT_NETPROFIT',
                filter=f"(SECURITY_CODE in ({ids}))(REPORTDATE='{year}-12-31')(NOTICE_DATE<='{day}')",
                pageSize=100)
            reports.update(market.disclosures(rows, codes[i:i+50], day))

    def check(code):
        name, sector = companies[code]
        item = dict(code=code, name=name, sector=sector, year=year, status='待核')
        try:
            price = checks['rows'][code]
            quote = q[code[:6]]
            if not quote['quote_verified']:
                raise ValueError('收盘价无独立核验或不一致')
            cap = exact_market(quote, price, day, code)
            item['market'] = cap
            if not reports.get(code[:6]):
                raise ValueError('未取得该年度已披露年报')
            events = [e for e in dividend_events.fetch(code, day, f'{year}-01-01')
                      if dividend_events.report_date(e['period'])[:4] == str(year)]
            known = [n for n in announcements if n['report'][:4] == str(year)]
            rows = history.verified_events(amounts[code[:6]], known, code, day)
            verified = dividend_events.verify(code, events, rows)
            if not any(r[2] == f'{year}-12-31' for r in verified):
                raise ValueError('未见末期分配，须核实年报及不分配决议')
            record = history.compute_company(rows, {}, day, [year])
            result = annual_metrics(dict(record,window=[year]), cap, day)
            total = sum(e.get('reported_amount') or 0 for e in events)
            if (not any(n['code']==code for n in known) and all(e.get('reported_amount') is not None for e in events)
                    and abs(total - result['div_cash'] * 1e8) > len(events)*500000.01):
                raise ValueError('同花顺派现总额与实施股本推算有差异')
            item.update(div_cash=result['div_cash'], div_yield=result['div_yield'],
                        div_count=result['div_count'], status=threshold(sector,cap,result['div_yield']))
        except (ValueError, TypeError, KeyError, requests.RequestException) as exc:
            item['reason'] = str(exc)
        return item

    with ThreadPoolExecutor(4) as pool:
        return list(pool.map(check, codes))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--date', required=True)
    parser.add_argument('--file', type=Path, default=history.ROOT/'采集/数据/companies.csv')
    parser.add_argument('--peer-of', help='使用文件中指定证券的同花顺同业名单，行业归属仍需复核')
    args = parser.parse_args()
    with args.file.open(encoding='utf-8-sig', newline='') as stream:
        universe = candidates(csv.DictReader(stream), args.peer_of)
    print(json.dumps(discover(universe, args.date), ensure_ascii=False, allow_nan=False, indent=2))


if __name__ == '__main__':
    main()
