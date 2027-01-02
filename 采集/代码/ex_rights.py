"""核对除权除息参考序列，用于 K 线可比前收和总回报 β。"""
from datetime import date
import gzip
import json
import math
import re
import zlib

import requests
from market_batch import fetch_ordered

NAME = '除权参考.json.gz'
URL = 'https://finance.sina.com.cn/realstock/company/{}/{}.js'


def decode(text, symbol, kind):
    # 只解码指定证券的 JSON，不执行行情源脚本。
    prefix = re.match(r'\s*var\s+' + re.escape(symbol + kind) + r'\s*=\s*',text)
    if not prefix:
        raise ValueError('复权证券或口径不符')
    payload, _ = json.JSONDecoder().raw_decode(text, prefix.end())
    rows = payload['data']
    if not isinstance(rows,list) or not rows or payload['total'] != len(rows):
        raise ValueError('复权记录数量不符')
    result = {}
    for row in reversed(rows):
        stamp, value = row['d'], float(row['f'])
        if (date.fromisoformat(stamp).isoformat() != stamp or stamp <= next(reversed(result),'')
                or not math.isfinite(value) or value <= 0):
            raise ValueError('复权日期或系数无效')
        result[stamp] = value
    return result


def factors(symbol, day, first, events, raw):
    forward, backward = (decode(raw[k],symbol,k) for k in ('qfq','hfq'))
    if forward.keys() != backward.keys() or not any(d <= first for d in backward):
        raise ValueError('两种因子日期不匹配或无法覆盖首根日线')
    base = next(iter(forward.values())) * next(iter(backward.values()))
    if not math.isfinite(base) or base <= 0 or not all(
            math.isclose(forward[d]*v, base, rel_tol=1e-7) for d,v in backward.items()):
        raise ValueError('前后复权因子换算不一致')
    if any(first < d <= day and d not in backward for d in events):
        raise ValueError('复权记录缺少已知除权除息日')
    # 仅保留快照日前已生效的系数。前收按两个周期末系数之比换算。
    return [[d,v] for d,v in backward.items() if d <= day]


def load_factors(client, task):
    code, day, first, events = task
    symbol = code[-2:].lower() + code[:6]
    try:
        raw = {}
        for kind in ('qfq','hfq'):
            response = client.get(URL.format(symbol,kind),timeout=8,
                headers={'User-Agent':'Mozilla/5.0','Referer':'https://finance.sina.com.cn/'})
            response.raise_for_status()
            raw[kind] = response.content.decode('latin1')
        return code, factors(symbol,day,first,events,raw), None
    except (requests.RequestException, ValueError, TypeError, IndexError, KeyError, OverflowError) as exc:
        return code, None, str(exc)


def cached_rows(path, day):
    try:
        prior = json.loads(gzip.decompress(path.read_bytes()))
    except (OSError, EOFError, ValueError, zlib.error):
        return {}
    if isinstance(prior, dict) and prior.get('asof') == day and isinstance(prior.get('rows'), dict):
        return prior['rows']
    return {}


def reusable(row, price, first, day, events):
    """逐股校验，缓存损坏时只补取受影响的证券。"""
    if not isinstance(row, dict) or row.get('price') != price or row.get('events') != events:
        return False
    data = row.get('factors')
    if not isinstance(data, list) or not data:
        return False
    previous = ''
    dates = set()
    try:
        for stamp, value in data:
            if (not previous < stamp <= day or date.fromisoformat(stamp).isoformat() != stamp
                    or type(value) not in (int, float) or not math.isfinite(value) or value <= 0):
                return False
            previous = stamp
            dates.add(stamp)
    except (TypeError, ValueError, OverflowError):
        return False
    return data[0][0] <= first and all(d in dates for d in events if first < d <= day)


def publish(client, folder, model, first_days, dividends):
    path = folder / NAME
    day = model['asof']
    prior = cached_rows(path, day)
    rows, jobs = {}, []
    for s in model['stocks']:
        code = s['code']
        first = first_days.get(code)
        if not first or s['date'] != day:
            continue
        price = s['price']
        events = sorted({v['date'] for v in dividends.get(code,[]) if v.get('date') and v['date'] <= day})
        row = rows[code] = dict(price=price,events=events)
        old = prior.get(code)
        if reusable(old, price, first, day, events):
            row['factors'] = old['factors']
        else:
            jobs.append((code,day,first,events))
    for code, data, error in fetch_ordered(client,jobs,load_factors,workers=5,delay=.08):
        if error:
            print(code,'除权参考不可用',error,flush=True)
        else:
            rows[code]['factors'] = data
    if rows == prior and rows:
        return sum('factors' in row for row in rows.values())
    payload=json.dumps(dict(asof=day,rows=rows),allow_nan=False,separators=(',',':')).encode()
    tmp=path.with_suffix('.part')
    tmp.write_bytes(gzip.compress(payload,mtime=0))
    tmp.replace(path)
    return sum('factors' in row for row in rows.values())
