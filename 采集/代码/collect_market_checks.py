"""按同一交易日批量读取独立总股本、总市值、PE TTM、PB MRQ。"""
import argparse
import json
import math
import time
import re
from datetime import date, timedelta
from pathlib import Path
import sys
import requests

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / '模型/数据'
sys.path.insert(0, str(ROOT / '模型/代码/shared'))
API = 'https://datacenter-web.eastmoney.com/api/data/v1/get'
FIELDS = 'TOTAL_SHARES TOTAL_MARKET_CAP CLOSE_PRICE PE_TTM PB_MRQ TRADE_DATE SECUCODE'.split()


def shares_on_day(html, day):
    table = html.split('id="astockchange"',1)[-1].split('</table>',1)[0]
    if '总股本' not in table:
        return None
    items = []
    for row in re.findall('<tr[^>]*>(.*?)</tr>',table,re.S):
        cells = [re.sub('<[^>]*>','',v).strip() for v in re.findall('<td[^>]*>(.*?)</td>',row,re.S)]
        if len(cells)<3 or cells[0]>day or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',cells[0]):
            continue
        try:
            date.fromisoformat(cells[0])
        except ValueError:
            continue
        match=re.fullmatch(r'([0-9]+(?:[.][0-9]+)?)(亿|万)?',cells[2].replace(',',''))
        if match:
            shares = float(match[1])*{'亿':1e8,'万':1e4,None:1}[match[2]]
            if math.isfinite(shares) and shares > 0:
                items.append((cells[0],shares))
    if not items:
        return None
    effective, shares = max(items)
    if any(d == effective and n != shares for d,n in items):
        raise ValueError('同一生效日存在多个总股本')
    return effective, shares


def fetch_shares(client, code, day):
    url = f'https://basic.10jqka.com.cn/{code[:6]}/equity.html'
    try:
        res = client.get(url,headers={'User-Agent':'Mozilla/5.0','Referer':'https://basic.10jqka.com.cn/'},timeout=12)
        res.raise_for_status()
        item = shares_on_day(res.content.decode('gb18030','ignore'),day)
    except requests.RequestException:
        item = None
    except ValueError as exc:
        return code, dict(error=str(exc), url=url)
    return code, dict(effective=item[0],shares=item[1],url=url) if item else None


def checked_rows(response):
    """两类查询的上限均可覆盖整批数据，响应被分页或截断时不能取第一页发布。"""
    response.raise_for_status()
    payload = response.json()
    result = payload.get('result') if isinstance(payload, dict) else None
    if not isinstance(result, dict) or payload.get('success') is not True:
        raise ValueError('东方财富未返回成功的核对结果')
    records = result.get('data')
    if (not isinstance(records, list) or type(result.get('pages')) is not int or result['pages'] != 1
            or type(result.get('count')) is not int or result['count'] != len(records)):
        raise ValueError('东方财富独立核对响应被分页或记录数不符')
    return records


def request_rows(session, **params):
    """仅重试短暂网络故障。业务响应异常、分页、限流均交给调用方处理。"""
    for attempt in range(3):
        try:
            return checked_rows(session.get(API, params=params, timeout=(6,20)))
        except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as exc:
            if (attempt == 2 or isinstance(exc, requests.exceptions.SSLError)
                    or isinstance(exc, requests.HTTPError)
                    and (exc.response is None or exc.response.status_code not in (502,503,504))):
                raise
            time.sleep(0.5 * 2**attempt)


def disclosures(reports, codes, day):
    """按报告期、可得日选取。最新同日有冲突时不能凭接口排序任选一条。"""
    universe = {code[:6] for code in codes}
    best, result = {}, {}
    for report in reports:
        symbol = report['SECURITY_CODE']
        if symbol not in universe:
            raise ValueError(f'{symbol} 不在本批财报核对范围')
        period, notice = (str(report[k])[:10] for k in ('REPORTDATE','NOTICE_DATE'))
        date.fromisoformat(period)
        date.fromisoformat(notice)
        if not period <= notice <= day:
            continue
        stamp = period, notice
        if symbol not in best or stamp > best[symbol]:
            best[symbol] = stamp
            result[symbol] = report
        elif (stamp == best[symbol] and result[symbol] is not None
              and result[symbol].get('PARENT_NETPROFIT') != report.get('PARENT_NETPROFIT')):
            result[symbol] = None
    return result


def collect(session, codes, day):
    rows, conflicts = {}, {}
    for start in range(0, len(codes), 60):
        batch = codes[start:start+60]
        ids = ','.join(f'"{c[:6]}"' for c in batch)
        prices = request_rows(session, reportName='RPT_VALUEANALYSIS_DET', columns='ALL',
            filter=f"(TRADE_DATE='{day}')(SECURITY_CODE in ({ids}))", pageSize=100)
        for row in prices:
            code = row['SECUCODE']
            if code not in batch:
                raise ValueError(f'{code} 不在请求的证券范围')
            if code in rows or code in conflicts or str(row.get('TRADE_DATE'))[:10] != day:
                conflicts[code] = '外部行情重复或错期'
                rows.pop(code,None)
                continue
            rows[code] = {key:row.get(key) for key in FIELDS}
        lower = (date.fromisoformat(day)-timedelta(days=365)).isoformat()
        reports = request_rows(session, reportName="RPT_LICO_FN_CPD",
            columns="SECURITY_CODE,REPORTDATE,NOTICE_DATE,PARENT_NETPROFIT",
            filter=f"(SECURITY_CODE in ({ids}))(REPORTDATE>='{lower}')(NOTICE_DATE<='{day}')",
            pageSize=500)
        periods = disclosures(reports, batch, day)
        for code in batch:
            if code in rows:
                rows[code]['disclosure'] = periods.get(code[:6])
                if code[:6] in periods and periods[code[:6]] is None:
                    conflicts[code] = '同一报告期与披露日存在多个归母净利润'
    return dict(asof=day, api=API, report='RPT_VALUEANALYSIS_DET', basis='A股不复权收盘×全部普通股，元、股。PE_TTM，PB_MRQ', rows=rows, quote_errors=conflicts)


def refresh_shares(session, source, *, workers=5, delay=.08):
    """在估值走势续算前写入同花顺生效股本，独立行情核对复用同批证据。"""
    from market_batch import fetch_ordered
    day = source['asof']
    evidence = dict(fetch_ordered(session, source['shares'], lambda client, c: fetch_shares(client, c, day),
                                  workers=workers, delay=delay))
    errors = {}
    for code, item in evidence.items():
        if item and item.get('error'):
            errors[code] = item['error']
            evidence[code] = None
        elif item and item['effective'] <= day:
            stamps = source['shares'][code]
            effective = max((k for k in stamps if k <= day), default='')
            if item['effective'] > effective:
                stamps[item['effective']] = item['shares']
    return {'asof': day, 'ths_shares': evidence, 'share_errors': errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--share-checks', type=Path, help='同批收盘采集的股本证据')
    args = parser.parse_args()
    source = json.loads((DATA/'行情股本与分红.json').read_bytes())
    day = source['asof']
    model = json.loads((DATA/'model.json').read_bytes())
    codes = [s['code'] for s in model['stocks']]
    with requests.Session() as session:
        session.trust_env = False
        if args.share_checks:
            checks = json.loads(args.share_checks.read_bytes())
            if checks['asof'] != day or set(checks['ths_shares']) != set(codes):
                raise ValueError('收盘日或股本证据范围不匹配')
        else:
            checks = refresh_shares(session, source)
        result = collect(session, codes, day)
        result['ths_shares'] = checks['ths_shares']
        for code, message in checks.get('share_errors', {}).items():
            errors = result['quote_errors']
            errors[code] = '，'.join(filter(None, [errors.get(code), message]))
        result['reports'] = 'RPT_LICO_FN_CPD，按公告可得日筛选'
    from ths_valuation_percentiles import _commit_cache_group
    pending = []
    if not args.share_checks:
        pending.append((DATA/'行情股本与分红.json', json.dumps(source,ensure_ascii=False,allow_nan=False).encode()))
    pending.append((DATA/'独立行情核对.json', json.dumps(result,ensure_ascii=False,allow_nan=False,indent=1).encode()))
    _commit_cache_group(pending)
    print(day, '独立行情', len(result['rows']), '笔')


if __name__ == '__main__':
    main()
