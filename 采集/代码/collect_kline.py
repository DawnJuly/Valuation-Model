"""同步看板不复权日线，成交量单位为股。收盘与除权参考同时用于总回报 β。"""
import argparse
import gzip
import hashlib
import json
import math
import re
import sys
import zlib
from datetime import date
from pathlib import Path

import requests
import turnover

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / '模型/代码/shared'))
from market_batch import fetch_ordered
import ex_rights
from update_daily_market import kline_days

CACHE = ROOT / '采集/数据/采集缓存/kline'
URL = 'https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData'
START = '2000-01-01'


def validate(bars):
    """下载和复用本地缓存都要检查日历、唯一性、价格边界和股数。"""
    previous = ''
    for stamp, o, h, l, c, volume in bars:
        if (not previous < stamp or stamp < START or date.fromisoformat(stamp).isoformat() != stamp
                or not all(type(x) in (int, float) and math.isfinite(x) for x in (o, h, l, c))
                or not 0 < l <= min(o, c) <= max(o, c) <= h
                or type(volume) is not int or not 0 <= volume < 2**53):
            raise ValueError(f'{stamp} 日线无效')
        previous = stamp
    if not previous:
        raise ValueError('缺少日线')


def normalize(rows, day, price):
    """将新浪原始记录规范化为 [日期, 开, 高, 低, 收, 股数]。"""
    bars = []
    for row in rows:
        stamp = date.fromisoformat(row['day']).isoformat()
        if stamp > day or stamp < START:
            continue
        fields = ('open', 'high', 'low', 'close')
        if any(isinstance(row[k], bool) for k in fields):
            raise ValueError(f'{stamp} 价格不能是布尔值')
        o, h, l, c = (float(row[k]) for k in fields)
        bars.append([stamp, o, h, l, c, int(str(row['volume']))])
    validate(bars)
    if bars[-1][0] != day or bars[-1][4] != price:
        raise ValueError('日线与估值收盘日或价格不符')
    return bars


def series_bytes(code):
    if not re.fullmatch(r'[0-9]{6}\.(SH|SZ)', code):
        raise ValueError('证券代码无效')
    try:
        return (CACHE / (code + '.json.gz')).read_bytes()
    except OSError:
        return b''


def cached_series(code, raw=None):
    try:
        cached = json.loads(gzip.decompress(series_bytes(code) if raw is None else raw))
        if cached['code'] == code:
            validate(cached['bars'])
            if 'amounts' in cached:
                amounts = cached['amounts'] if isinstance(cached['amounts'], dict) else {}
                cached['amounts'] = {b[0]: amounts[b[0]] for b in cached['bars']
                                     if turnover.valid_amount(b, amounts.get(b[0]))}
            return cached
    except (OSError, EOFError, zlib.error, ValueError, TypeError, KeyError, OverflowError):
        pass
    return {'code': code, 'bars': []}


def discrepancies(bars, monthly):
    indexed = {row[0]: row for row in bars}
    if not monthly.keys() <= indexed.keys():
        raise ValueError('日线缺少模型月末交易日')
    return [(indexed[d], price) for d, price in monthly.items() if indexed[d][4] != price]


def reconcile(client, symbol, series, monthly):
    """历史收盘冲突时只接受腾讯同日实测且与底稿相符的记录，保留两端证据。"""
    for row, price in discrepancies(series['bars'], monthly):
        stamp, o, h, l, close, _ = row
        quotes = kline_days(client, symbol, stamp, stamp, retries=1)
        if (len(quotes) != 1 or len(quotes[0]) < 5 or quotes[0][0] != stamp
                or list(map(float, quotes[0][1:5])) != [o, price, h, l]):
            raise ValueError(f'{stamp} 日线与模型月价无法交叉核验')
        series.setdefault('checks', {})[stamp] = {'sina_close': close, 'tencent_day': quotes[0]}
        row[4] = float(quotes[0][2])


def download(client, symbol, day, price, series):
    previous = series['bars']
    short = previous and 0 < (date.fromisoformat(day) - date.fromisoformat(previous[-1][0])).days < 60
    for count in ([100, 10000] if short else [10000]):
        response = client.get(URL, params=dict(symbol=symbol, scale=240, ma='no', datalen=count), timeout=8)
        response.raise_for_status()
        bars = normalize(response.json(), day, price)
        if count == 100:
            overlap = [b for b in previous if b[0] >= bars[0][0]]
            if not overlap or overlap != bars[:len(overlap)]:
                continue
            return {**series, 'bars': previous[:-len(overlap)] + bars}
        if not {b[0] for b in previous} <= {b[0] for b in bars}:
            raise ValueError('行情源返回的历史不完整，保留原日线')
        # 全量重取时只复用行情未变化的日期，金额必须随对应的交易日一起核验。
        prior = {b[0]: b for b in previous}
        checks = {}
        for b in bars:
            check = series.get('volume_checks', {}).get(b[0])
            if (check and b[:5] == prior[b[0]][:5] and b[5] == check['sina_volume']
                    and prior[b[0]][5] == check['bao_volume']):
                b[5] = check['bao_volume']
                checks[b[0]] = check
        amounts = series.get('amounts', {})
        return {'code': series['code'], 'bars': bars, 'volume_checks': checks,
                'amounts': {b[0]: amounts[b[0]] for b in bars if b[0] in amounts and prior.get(b[0]) == b}}


def matches(stock, series):
    bars = series['bars']
    return bars and bars[-1][0] == stock['date'] and bars[-1][4] == stock['price']


def save(series):
    path = CACHE / (series['code'] + '.json.gz')
    payload = json.dumps(series, allow_nan=False, separators=(',', ':')).encode()
    tmp = path.with_suffix('.part')
    raw = gzip.compress(payload, compresslevel=5, mtime=0)
    tmp.write_bytes(raw)
    tmp.replace(path)
    return raw


def collect(client, stock, series=None, record=None):
    code, day, price = stock['code'], stock['date'], stock['price']
    if series is None:
        series = cached_series(code)
    symbol = code[-2:].lower() + code[:6]
    monthly = stock.get('monthly', {})
    try:
        if not matches(stock, series):
            series = download(client, symbol, day, price, series)
        elif not discrepancies(series['bars'], monthly) and not turnover.pending(series):
            return code, len(series['bars'])
        reconcile(client, symbol, series, monthly)
        if stock.get('history_backfill'):
            turnover.historical(series, lambda stamp: kline_days(client, symbol, stamp, stamp, retries=1))
        turnover.supplement(client, series, stock.get('chart_quote'))
        raw = save(series)
        missing = turnover.pending(series)
        if record:
            record(stock, series, raw, not missing)
        if missing:
            return code, f'日线已保存，{len(missing)} 个交易日的成交额待核'
        return code, len(series['bars'])
    except (ValueError, KeyError, IndexError, TypeError, OverflowError, RuntimeError, requests.RequestException) as error:
        return code, str(error)


INDEX = '日线校验.json.gz'


def read_index():
    try:
        index = json.loads(gzip.decompress((CACHE / INDEX).read_bytes()))
    except (OSError, EOFError, ValueError, zlib.error):
        return {}
    return index if isinstance(index, dict) else {}


def receipt(stock, raw, first, count, rules):
    # 校验依据包括完整压缩字节、模型月价、快照日、股价和核验程序。日期和行数也绑定到摘要。
    inputs = [stock['code'], stock['date'], stock['price'], stock['monthly'], first, count]
    digest = hashlib.sha256(raw)
    digest.update(rules)
    digest.update(json.dumps(inputs, sort_keys=True, separators=(',', ':')).encode())
    return [first, count, digest.hexdigest()]


def sync(client, stocks, first_days=None):
    prior, verified = read_index(), {}
    rules = hashlib.sha256(Path(__file__).read_bytes()+Path(turnover.__file__).read_bytes()).digest()
    if first_days is None:
        first_days = {}
    first_days.clear()

    def record(stock, series, raw, complete):
        code, bars = stock['code'], series['bars']
        first_days[code] = bars[0][0]
        if complete:
            verified[code] = receipt(stock, raw, bars[0][0], len(bars), rules)

    pending = []
    for stock in stocks:
        code = stock['code']
        raw = series_bytes(code)
        old = prior.get(code)
        if (raw and isinstance(old, list) and len(old) == 3 and isinstance(old[0], str)
                and type(old[1]) is int and old[1] > 0
                and old == receipt(stock, raw, old[0], old[1], rules)):
            verified[code] = old
            first_days[code] = old[0]
            yield code, old[1]
            continue
        series = cached_series(code, raw)
        if matches(stock, series):
            try:
                if not discrepancies(series['bars'], stock['monthly']) and not turnover.pending(series):
                    record(stock, series, raw, True)
                    yield code, len(series['bars'])
                    continue
            except ValueError:
                series = {'code': code, 'bars': []}
        pending.append((stock, series))
    # BaoStock 使用进程级会话，手工回补时逐家执行。
    workers = 1 if any(s.get('history_backfill') for s, _ in pending) else 4
    yield from fetch_ordered(client, pending, lambda c, item: collect(c, *item, record=record), workers=workers, delay=.1)
    if verified != prior:
        target = CACHE / INDEX
        tmp = target.with_suffix('.part')
        tmp.write_bytes(gzip.compress(json.dumps(verified, sort_keys=True).encode(), mtime=0))
        tmp.replace(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--chart-quotes', type=Path, help='同日行情核对时取得的量额')
    parser.add_argument('--backfill', action='store_true', help='使用 BaoStock 和 AKShare 补缺历史成交额')
    parser.add_argument('--snapshot', type=Path, default=ROOT/'模型/数据/model.json')
    args = parser.parse_args()
    quotes = json.loads(args.chart_quotes.read_bytes()) if args.chart_quotes else {}
    model = json.loads(args.snapshot.read_bytes())
    stocks = model['stocks']
    monthly = {s['code']: {} for s in stocks}
    for code, _, stamp, close, *_ in model['history']:
        if stamp >= START:
            monthly[code][stamp] = close
    for stock in stocks:
        stock['monthly'] = monthly[stock['code']]
        stock['chart_quote'] = quotes.get(stock['code'][:6])
        stock['history_backfill'] = args.backfill
    CACHE.mkdir(parents=True, exist_ok=True)
    failures = []
    first_days = {}
    with requests.Session() as client:
        for i, (code, result) in enumerate(sync(client, stocks, first_days), 1):
            if isinstance(result, str):
                failures.append(code)
                print(code, result, flush=True)
            if i % 5 == 0 or i == len(stocks):
                print(f'日线核验 {i}/{len(stocks)}', flush=True)
        source = json.loads((ROOT/'模型/数据/行情股本与分红.json').read_bytes())
        referenced = ex_rights.publish(client,CACHE,model,first_days,source['dividends'])
    warning = f'，{len(failures)} 家未取得有效日线，详见采集日志' if failures else ''
    print(f'日线已核对 {len(stocks)-len(failures)}/{len(stocks)} 家{warning}，除权参考可用 {referenced}/{len(stocks)} 家。')


if __name__ == '__main__':
    main()
