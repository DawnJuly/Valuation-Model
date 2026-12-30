"""按同一交易日批量读取独立总股本、总市值、PE TTM、PB MRQ。"""
import json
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
        match=re.fullmatch(r'([0-9.]+)(亿|万)?',cells[2].replace(',',''))
        if match:
            items.append((cells[0],float(match[1])*{'亿':1e8,'万':1e4,None:1}[match[2]]))
    return max(items,key=lambda item:item[0],default=None)


def fetch_shares(client, code, day):
    url = f'https://basic.10jqka.com.cn/{code[:6]}/equity.html'
    try:
        res = client.get(url,headers={'User-Agent':'Mozilla/5.0','Referer':'https://basic.10jqka.com.cn/'},timeout=12)
        res.raise_for_status()
        item = shares_on_day(res.content.decode('gb18030','ignore'),day)
    except requests.RequestException:
        item = None
    return code, dict(effective=item[0],shares=item[1],url=url) if item else None


def collect(session, codes, day):
    rows, conflicts = {}, {}
    for start in range(0, len(codes), 60):
        ids = ','.join(f'"{c[:6]}"' for c in codes[start:start+60])
        response = session.get(API, params=dict(reportName='RPT_VALUEANALYSIS_DET', columns='ALL',
            filter=f"(TRADE_DATE='{day}')(SECURITY_CODE in ({ids}))", pageSize=100), timeout=20)
        response.raise_for_status()
        payload = response.json()
        if not payload.get('success'):
            raise ValueError(payload.get('message'))
        for row in payload['result']['data']:
            code = row['SECUCODE']
            if code not in codes:
                raise ValueError(f'{code} 不在请求的证券范围')
            if code in rows or code in conflicts or str(row.get('TRADE_DATE'))[:10] != day:
                conflicts[code] = '外部行情重复或错期'
                rows.pop(code,None)
                continue
            rows[code] = {key:row.get(key) for key in FIELDS}
        lower = (date.fromisoformat(day)-timedelta(days=365)).isoformat()
        response = session.get(API,params=dict(reportName="RPT_LICO_FN_CPD",
            columns="SECURITY_CODE,REPORTDATE,NOTICE_DATE,PARENT_NETPROFIT",
            filter=f"(SECURITY_CODE in ({ids}))(REPORTDATE>='{lower}')(NOTICE_DATE<='{day}')",
            pageSize=500),timeout=20)
        response.raise_for_status()
        periods = {}
        for report in response.json()['result']['data']:
            c = report['SECURITY_CODE']
            if report['REPORTDATE'] > periods.get(c,{}).get('REPORTDATE',''):
                periods[c] = report
        for code in codes[start:start+60]:
            if code in rows:
                rows[code]['disclosure'] = periods.get(code[:6])
    return dict(asof=day, api=API, report='RPT_VALUEANALYSIS_DET', basis='A股不复权收盘×全部普通股，元、股。PE_TTM，PB_MRQ', rows=rows, quote_errors=conflicts)


def main():
    source = json.loads((DATA/'行情股本与分红.json').read_bytes())
    day = source['asof']
    model = json.loads((DATA/'model.json').read_bytes())
    codes = [s['code'] for s in model['stocks']]
    with requests.Session() as session:
        session.trust_env = False
        from market_batch import fetch_ordered
        ths = dict(fetch_ordered(session,source['shares'],lambda client,c:fetch_shares(client,c,day),workers=5,delay=.08))
        result = collect(session, codes, day)
        result['ths_shares'] = ths
        result['reports'] = 'RPT_LICO_FN_CPD，按公告可得日筛选'
    updated = False
    for c,item in ths.items():
        stamps = source['shares'][c]
        effective = max((k for k in stamps if k<=day),default='')
        if item and item['effective'] > effective:
            stamps[item['effective']] = item['shares']
            updated = True
    from ths_valuation_percentiles import _commit_cache_group
    pending = []
    if updated:
        pending.append((DATA/'行情股本与分红.json', json.dumps(source,ensure_ascii=False,allow_nan=False).encode()))
    pending.append((DATA/'独立行情核对.json', json.dumps(result,ensure_ascii=False,allow_nan=False,indent=1).encode()))
    _commit_cache_group(pending)
    print(day, '独立行情', len(result['rows']), '笔')


if __name__ == '__main__':
    main()
