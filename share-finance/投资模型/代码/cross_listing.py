"""Compare same-issuer, one-for-one ordinary shares in RMB at local closes."""
import argparse
import csv
import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from statistics import mean

import requests


DATA = Path(__file__).resolve().parents[1] / '数据'
FILE = DATA / '两地普通股同日行情.csv'
KLINE = 'https://web.ifzq.gtimg.cn/appstock/app/kline/kline'
FX = 'https://api.frankfurter.dev/v1'
# Explicit pairs. Hong Kong incorporated and overseas issuers can have comparable
# ordinary shares without issuing PRC H shares. Subsidiaries and ADRs are excluded.
PAIRS = dict(item.split('/') for item in """
601318/02318 601319/01339 601336/01336 601601/02601 601628/02628
002714/02714 600276/01276 688235/06160 300750/03750 300759/03759 603259/02359
000333/00300 600690/06690 000338/02338 002594/01211 600660/03606 601633/02333
600028/00386 600938/00883 601857/00857 601088/01088 601898/01898
003816/01816 600011/00902 600875/01072 601919/01919 600941/00941 601728/00728
600036/03968 601288/01288 601328/03328 601398/01398 601658/01658 601939/00939
601988/03988 601998/00998 600600/00168 603288/03288 605499/09980 600377/00177
""".split())


def request(url, params=None):
    with requests.Session() as session:
        session.trust_env = False
        response = session.get(url, params=params, timeout=25)
        response.raise_for_status()
        return response.json()


def collect(model):
    asof = model['asof']
    end = date.fromisoformat(asof).replace(day=1) - timedelta(days=1)
    fx = request(f'{FX}/2016-01-01..{asof}', {'base': 'HKD', 'symbols': 'CNY'})['rates']
    domestic = {(r[0], r[2]): r[3] for r in model['history']}
    def one(stock):
        code = stock['code']
        symbol = 'hk' + PAIRS[code[:6]]
        rows = []
        for interval, start, stop in [('month','2016-01-01',end.isoformat()), ('day',asof,asof)]:
            quotes = request(KLINE, {'param': f'{symbol},{interval},{start},{stop},500,'})['data'][symbol]
            for q in quotes[interval]:
                day = q[0]
                a = domestic.get((code, day))
                if start <= day <= stop and a and day in fx and float(q[2]) > 0 and float(q[5]) > 0:
                    rows.append((code, symbol[2:], stock['name'], quotes['qt'][symbol][1],
                                 day, a, float(q[2]), fx[day]['CNY']))
        return rows
    with ThreadPoolExecutor(max_workers=5) as pool:
        groups = list(pool.map(one, [s for s in model['stocks'] if s['code'][:6] in PAIRS]))
    # Keep the previous complete snapshot if a provider changes its schema.
    if not groups or any(not group for group in groups):
        raise ValueError('行情表不完整')
    tmp = FILE.with_suffix('.tmp')
    with tmp.open('w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(('A代码','港股代码','A简称','港股简称','日期','A股元','港股港元','元每港元'))
        for group in groups:
            w.writerows(group)
    tmp.replace(FILE)


def observations():
    with FILE.open(encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            a, h, fx = (float(r[k]) for k in ('A股元','港股港元','元每港元'))
            yield r, a, h, fx, a / (h * fx) - 1


def snapshot(model):
    stocks = {s['code']: s for s in model['stocks']}
    result = []
    history = defaultdict(list)
    boundary = date.fromisoformat(model['asof']).toordinal() - 1095
    for r, a, h, fx, spread in observations():
        if boundary <= date.fromisoformat(r['日期']).toordinal() and r['日期'] < model['asof']:
            history[r['A代码']].append(spread)
        if r['日期'] != model['asof'] or r['A代码'] not in stocks:
            continue
        stock = stocks[r['A代码']]
        if abs(stock['price'] - a) > .005:
            raise ValueError(f"{stock['code']} A股收盘与快照冲突")
        center = stock.get('val_central') if not stock.get('val_partial') else None
        result.append([stock['code'],stock['name'],r['港股代码'],r['港股简称'],r['日期'],
                       a,h,fx,h*fx,spread,center])
    for row in result:
        past = history[row[0]]
        percentile = mean((1 if s < row[9] else .5 if s == row[9] else 0) for s in past) if len(past)>=12 else None
        flag = 'A股平价或溢价'
        if row[9] < 0:
            flag = ('折价，基本面待核验' if row[10] is None else
                    '折价且低于中性价' if row[5] < row[10] else '折价但已达中性价')
        row.extend([len(past), percentile, flag])
    return sorted(result, key=lambda row: row[9])


def history_check():
    with (DATA / '三年价格回测.csv').open(encoding='utf-8-sig') as f:
        outcomes = {(r['代码'],r['起点']):r for r in csv.DictReader(f)}
    by_track = defaultdict(list)
    for row in outcomes.values():
        ret = float(row['实际折合起点元']) / float(row['起点价']) - 1
        by_track[row['赛道'],row['起点']].append((row['代码'],ret))
    counts = defaultdict(list)
    for r, _, _, _, spread in observations():
        key = (r['A代码'], r['日期'])
        if key not in outcomes:
            continue
        o = outcomes[key]
        ret = float(o['实际折合起点元']) / float(o['起点价']) - 1
        others = [v for c,v in by_track[o['赛道'],r['日期']] if c != key[0]]
        counts[spread < 0].append((key[0],ret,ret - mean(others) if others else None))
    for discount, group in sorted(counts.items()):
        relative = [x[2] for x in group if x[2] is not None]
        print('折价' if discount else '平价或溢价',len(group),'公司季',len(set(x[0] for x in group)),
              '家公司；三年平均回报',f'{mean(x[1] for x in group):.2%}',
              '同赛道同日同业可比笔数',len(relative),'平均超额',f'{mean(relative):.2%}' if relative else '—')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch', action='store_true')
    args = parser.parse_args()
    model = json.loads((DATA/'model.json').read_text('utf8'))
    if args.fetch:
        collect(model)
    rows = snapshot(model)
    print(model['asof'],len(rows),'对，其中折价',sum(r[9]<0 for r in rows))
    for r in rows[:6]:
        print(r[1], r[5:9], f'{r[9]:.2%}',r[10])
    history_check()
