"""按同花顺 F10 行业对比成员，累计扣非利润仅取已披露年报或中报的上一期。"""
import argparse
from datetime import date
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT/'模型/数据'
GROUPS = ROOT/'采集/数据/采集缓存/leaders/细分方向.json'
sys.path[:0] = [str(ROOT/'模型/代码/shared'), str(ROOT/'模型/代码')]


import html
import re
from concurrent.futures import ThreadPoolExecutor
import requests

PEERS = GROUPS.with_name('行业对比.json')


def direction(body, level):
    """行业对比中展示的净利润与扣非不是同一字段，只取证券身份。"""
    labels = re.findall(r'<p class="threecate[^"]*">[^<]+<span[^>]*>([^<]+)', body)
    index, ident = (1,'fieldsChart2Data') if level == 2 else (0,'fieldsChartData')
    group = labels[index].split('（')[0].strip().split(' -- ')[-1].strip()
    payload = re.search(r'id="'+ident+r'"[^>]*?value=\'(.*?)\'',body,re.S)
    rows = json.loads(html.unescape(payload[1]))
    names = {}
    for stamp in sorted(rows):
        for code,name,*_ in rows[stamp]:
            if not re.fullmatch(r'\d{6}',code) or not name:
                raise ValueError('行业成员标识无效')
            names[code]=name
    return group,names


def earnings(body,period):
    raw = json.loads(re.search(r'<p id="main">(.*?)</p>',body,re.S)[1])
    columns = [i for i,k in enumerate(raw['title']) if isinstance(k,list) and k[:2]==['扣非净利润','元']]
    if len(columns)!=1:
        raise ValueError('扣非净利润字段不唯一')
    series=raw['report']
    if series[0].count(period)!=1:
        raise ValueError('缺少同一报告期')
    text=series[columns[0]][series[0].index(period)].replace(',','').strip()
    match=re.fullmatch(r'(-?\d+(?:\.\d+)?)(亿|万|元)?',text)
    if not match:
        raise ValueError('扣非金额或单位无效')
    value=float(match[1])*{'亿':1,'万':.0001,'元':1e-8,None:1e-8}[match[2]]
    if not math.isfinite(value):
        raise ValueError('扣非金额非有限')
    return value


def fetch_page(code,section):
    url=f'https://basic.10jqka.com.cn/{code}/{section}.html'
    response=requests.get(url,headers={'User-Agent':'Mozilla/5.0'},timeout=15)
    response.raise_for_status()
    return response.content.decode('gb18030','replace')


def download(mapping, period, day, fetch=fetch_page):
    """逐页核对方向归属，同一方向多家样本的可见代码集必须一致。"""
    def field(pair):
        security,row=pair
        group,names=direction(fetch(security[:6],'field'),row.get('level',3))
        if group!=row['group'] or security[:6] not in names:
            raise ValueError(f'{security} 分类不符 {group}')
        return group,names
    groups={}
    with ThreadPoolExecutor(4) as pool:
        for group,names in pool.map(field,mapping.items()):
            if group in groups and names.keys()!=groups[group].keys():
                raise ValueError(f'{group} 成员不同步')
            groups[group]=names
        def report(code):
            return code,earnings(fetch(code,'finance'),period)
        amounts=dict(pool.map(report,sorted({c for names in groups.values() for c in names})))
    return dict(asof=day,period=period,groups={g:{c:[name,amounts[c]] for c,name in sorted(names.items())}
                                               for g,names in groups.items()})


def comparison_inputs(payload, mapping):
    """保留样本公司的身份和样本外同行的扣非分布，避免退出后再写回公司档案。"""
    members = {code[:6] for code in mapping}
    groups, outside = {}, {}
    for group, rows in payload['groups'].items():
        groups[group] = {c: r for c, r in rows.items() if c in members}
        outside[group] = sorted((r[1] for c, r in rows.items() if c not in members),
                                key=lambda x: (x is None, -(x or 0)))
    return dict(payload, groups=groups, outside=outside)


def refresh_peer_file(model, notices, force=False):
    mapping=json.loads(GROUPS.read_bytes())
    day=model['asof']
    _,period=comparison_period(mapping,notices,day)
    current=json.loads(PEERS.read_bytes()) if PEERS.is_file() else {}
    # 历史重放只能读当时的行业表，禁止把当天抓到的名单写成更早的基准日。
    published = DATA/'model.json'
    if day < max(current.get('asof',''), json.loads(published.read_bytes())['asof'] if published.exists() else ''):
        if force:
            raise ValueError('历史基准日禁止联网回填同行名单')
        return
    if not force and current.get('period')==period and current.get('asof','')<=day and current.get('groups'):
        return
    if not period:
        raise ValueError('没有可用行业比较期')
    target=PEERS.with_suffix('.part')
    try:
        payload=comparison_inputs(download(mapping,period,day), mapping)
    except (requests.RequestException, ValueError, IndexError, KeyError, TypeError) as exc:
        if force:
            raise
        print(f'同行数据采集失败，跨期数据不用于加分：{exc}',flush=True)
        return
    target.write_text(json.dumps(payload,ensure_ascii=False,allow_nan=False,indent=1)+'\n',encoding='utf8')
    target.replace(PEERS)


def visible(period, notice, day):
    try:
        return (date.fromisoformat(period).isoformat() == period and
                date.fromisoformat(notice).isoformat() == notice and period <= notice <= day)
    except (TypeError, ValueError):
        return False


def comparison_period(codes, notices, day):
    """任一在模公司披露年报或中报即推进一期，季度报告不触发。"""
    anchor = max((p for c in codes for p,r in notices.get(c,{}).items()
                  if p.endswith(('-06-30','-12-31')) and visible(p,r.get('披露日期'),day)), default=None)
    if not anchor:
        return None, None
    year = int(anchor[:4])
    return anchor, (f'{year}-06-30' if anchor.endswith('12-31') else f'{year-1}-12-31')


def collect(stocks, notices, day, read_profit, mapping, peers=None):
    codes = {s['code'] for s in stocks}
    if len(codes) != len(stocks) or not codes <= mapping.keys():
        raise ValueError('在模证券重复或同花顺细分方向缺失')
    anchor, period = comparison_period(codes, notices, day)
    result = {}
    for stock in stocks:
        code = stock['code']
        group = mapping[code]
        stock['leader_group'] = group['group']
        row = notices.get(code,{}).get(period,{})
        notice = row.get('披露日期')
        value = None
        if period and visible(period,notice,day):
            value = read_profit(code,period,day)
        amount = value / 1e8 if type(value) in (int,float) and math.isfinite(value) else None
        item = result.setdefault(group['group'], dict(members=[], period=period, anchor=anchor,
            metric='扣非净利润', unit='亿元', evidence_url=group['url'], ranks={}))
        item['members'].append(dict(code=code[:6],security=code,name=stock['name'],amount_yi=amount,
            period=period, notice=notice if amount is not None else None, amount_url=row.get('来源',''),
            field_url=group['url']))
    for group_name,item in result.items():
        members = item['members']
        if peers is not None:
            listed=peers.get('groups',{}).get(group_name,{})
            local={row['code']:row for row in members}
            usable=bool(period and peers.get('period')==period and period<=peers.get('asof','')<=day
                        and local.keys()<=listed.keys() and all(
                            re.fullmatch(r'\d{6}',code) and isinstance(pair,list) and len(pair)==2
                            and pair[0] and type(pair[1]) in (int,float) and math.isfinite(pair[1])
                            for code,pair in listed.items()))
            outside = peers.get('outside', {}).get(group_name, [])
            usable = usable and all(type(v) in (int, float) and math.isfinite(v) for v in outside)
            item['field_asof']=peers.get('asof')
            item['field_valid']=usable
            if usable:
                for i, value in enumerate(outside, 1):
                    ident = f'EXT{i:03d}'
                    members.append(dict(code=ident, security=ident, name='样本外同行', amount_yi=value,
                                        period=period, amount_url='', field_url=item['evidence_url']))
                for code,(name,value) in listed.items():
                    if code in local:
                        # 在模企业保留按元计量的报表精度，独立核对网页按亿显示的舍入值。
                        own=local[code]['amount_yi']
                        if own is not None and abs(own-value)>.00501:
                            item['field_valid']=False
                            item['field_error']=f'{code} 同期扣非金额与同花顺财务页不一致'
                        continue
                    suffix='SH' if code.startswith('6') else 'BJ' if code.startswith(('4','8','9')) else 'SZ'
                    members.append(dict(code=code,security=code+'.'+suffix,name=name,amount_yi=value,
                        period=period,amount_url=f'https://basic.10jqka.com.cn/{code}/finance.html',
                        field_url=item['evidence_url']))

        members.sort(key=lambda m:(m['amount_yi'] is None,-(m['amount_yi'] or 0),m['security']))
        valid = [m for m in members if m['amount_yi'] is not None]
        for i,m in enumerate(valid,1):
            m['rank'] = item['ranks'][m['security']] = i
        for i,key in enumerate(('first','second')):
            m = valid[i] if i < len(valid) else {}
            item[key+'_code'] = m.get('security')
            item[key+'_name'] = m.get('name')
            item[key+'_amount'] = m.get('amount_yi')
        item.update(members_count=len(members),declared_count=len(members),verified_count=len(valid),
                    missing_count=len(members)-len(valid),coverage_complete=item.get('field_valid',True) and len(members)==len(valid))
    return result


def from_model(model, cache, notices):
    from history import field, table_cache
    def profit(code, period, day):
        table = table_cache(cache,code,'benefit')
        stamp = str(table.get(period,{}).get('NOTICE_DATE') or '')[:10]
        if stamp and not visible(period,stamp,day):
            return None
        return field(table,period,'index_deduct_holder_net_profit')
    return collect(model['stocks'],notices,model['asof'],profit,json.loads(GROUPS.read_bytes()),json.loads(PEERS.read_bytes()) if PEERS.is_file() else {})


if __name__ == '__main__':
    from assemble_model import CACHE, notices_by_code, manifest_rows
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot',type=Path,default=DATA/'model.json')
    parser.add_argument('--refresh',action='store_true',help='联网重采同花顺行业对比及累计扣非')
    args = parser.parse_args()
    model = json.loads(args.snapshot.read_bytes())
    notices=notices_by_code(manifest_rows())
    refresh_peer_file(model,notices,args.refresh)
    updated = from_model(model,CACHE,notices)
    (DATA/'同行业核验.json').write_text(json.dumps(updated,ensure_ascii=False,indent=1,allow_nan=False)+'\n',encoding='utf8')
