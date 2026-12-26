"""更新指定交易日的行情、股本分红、同花顺估值分位。

用途：
1. 用同花顺当日收盘为主更新 A 股日行情（腾讯日线报价、东方财富、新浪交叉
   核验；同花顺缺失时用腾讯备选并写入 price_fallback）；腾讯不复权日线补齐
   上一快照日至目标日之间缺失的交易日。
2. 检查区间内实施分配的除息事件，追加到行情快照的分红记录。
3. 重采同花顺 F10 估值走势。若官方最新趋势日早于目标日，则用同花顺当日
   收盘相对官方末日的比例延伸估值倍数，并按官方含等值公式在官方历史样本上
   续算分位；原始响应和各条记录的 extension 一并保留，供复核。
4. 原子写回 `行情股本与分红.json` 与 `同花顺估值分位.json`。东方财富辅助
   分位随后由 `validate_valuation_percentiles_em.py` 生成，模型价格、A/H、
   行业估值和发布物仍由原有流水线重建。
"""
import argparse
from contextlib import closing
import copy
import gzip
import json
import math
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / '模型/数据'
CODE = Path(__file__).resolve().parent
SHARED = ROOT / '模型/代码/shared'
for _path in (CODE, SHARED):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import ths_valuation_percentiles as ths
from cross_listing import pboc_rate
from market_batch import fetch_ordered
from screen_latest import dividend_records, quotes, verify_quotes

DEFAULT_MODEL = DATA / 'model.json'
DEFAULT_SOURCE = DATA / '行情股本与分红.json'
DEFAULT_OFFICIAL = DATA / '同花顺估值分位.json'
DEFAULT_CACHE = ROOT / '采集/数据/采集缓存/valuation'
KLINE = 'https://web.ifzq.gtimg.cn/appstock/app/kline/kline'
METRICS = ('pe', 'pb')


def _json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def _iso(day):
    return f'{day[:4]}-{day[4:6]}-{day[6:]}'


def _key(day):
    return day.replace('-', '')


def _period_label(report_date):
    text = str(report_date or '')[:10]
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', text):
        return text
    year, month = text[:4], text[5:7]
    suffix = {'03': '一季报', '06': '中报', '09': '三季报', '12': '年报'}.get(month, text)
    return f'{year}{suffix}'


def kline_days(session, symbol, start, end, retries=3):
    """腾讯不复权日线，仅返回 [日期, 开, 收, 高, 低, 量]。"""
    error = None
    for attempt in range(retries):
        try:
            response = session.get(KLINE, params={'param': f'{symbol},day,{start},{end},640,'}, timeout=30)
            response.raise_for_status()
            payload = response.json()
            if payload.get('code') != 0:
                raise ValueError(f'腾讯日线返回 code={payload.get("code")}')
            data = payload.get('data')
            if not isinstance(data, dict) or symbol not in data:
                raise ValueError(f'腾讯日线缺少 {symbol}')
            rows = data[symbol].get('day') or []
            if not isinstance(rows, list):
                raise ValueError('腾讯日线 day 字段格式异常')
            return rows
        except (requests.RequestException, ValueError, TypeError, KeyError) as exc:
            error = exc
            if attempt + 1 < retries:
                time.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f'{symbol} 腾讯日线请求失败：{error}')


def merge_kline_prices(prices, code, rows, start, end):
    """把区间内腾讯日线收盘并入 prices[code]；已有日期不得与官方收盘冲突。"""
    target = prices.setdefault(code, {})
    added = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 3:
            raise ValueError(f'{code} 腾讯日线记录格式异常：{row!r}')
        day, close = str(row[0]), float(row[2])
        if not start <= day <= end:
            continue
        if not math.isfinite(close) or close <= 0:
            raise ValueError(f'{code} {day} 腾讯日线收盘非正：{close}')
        key = _key(day)
        if key in target:
            if not math.isfinite(float(target[key])) or abs(float(target[key]) - close) > 0.005:
                raise ValueError(f'{code} {day} 已有收盘 {target[key]} 与腾讯日线 {close} 不一致')
            continue
        target[key] = close
        added.append(day)
    return added


def _count_less_equal(history, current):
    less = equal = 0
    for value in history:
        if math.isclose(value, current, rel_tol=1e-12, abs_tol=1e-12):
            equal += 1
        elif value < current:
            less += 1
    return less, equal


def server_quantile(history, current):
    """服务端口径：(小于数 + 等于数 − 1) / (样本数 − 1) × 100。"""
    if len(history) < 2:
        raise ValueError('至少需要两个历史样本才能核验官方分位公式')
    less, equal = _count_less_equal(history, current)
    return Decimal(100 * (less + equal - 1)) / Decimal(len(history) - 1)


def continuation_quantile(history, current):
    """追加新值后的官方分位：等于新值的历史样本计入高侧，新值自身不计。"""
    if not history:
        raise ValueError('历史样本为空，无法续算分位')
    less, equal = _count_less_equal(history, current)
    return Decimal(100 * (less + equal)) / Decimal(len(history))


def _quantile_fields(value):
    raw = format(value.quantize(Decimal('0.00000001'), rounding=ROUND_HALF_UP), 'f')
    points = Decimal(raw)
    return {
        'quantile_points': float(points),
        'quantile_fraction': float(points / Decimal(100)),
        'quantile_points_raw': raw,
    }


def _payload_trend(payload):
    rows = (payload.get('data') or {}).get('trend_list') or []
    if len(rows) < 2:
        raise ValueError('官方 trend_list 样本不足')
    history = []
    previous = ''
    for row in rows:
        raw_day = str(row.get('date') or '')
        if len(raw_day) != 8 or not raw_day.isdigit():
            raise ValueError(f'官方趋势日期异常：{raw_day!r}')
        day = _iso(raw_day)
        if day <= previous:
            raise ValueError(f'官方趋势日期未递增：{previous} → {day}')
        previous = day
        history.append((day, float(row['value'])))
    return history


def extend_official_record(record, payload, price_by_day, asof, *, history=None):
    """官方最新日早于 asof 时延伸倍数并续算分位；否则原样返回并标记未延伸。"""
    record = copy.deepcopy(record)
    history = history if history is not None else _payload_trend(payload)
    last = record['sample_end']
    if history[-1][0] != last:
        raise ValueError(f'{record.get("field", "估值")} 官方趋势末日 {history[-1][0]} 与解析结果 {last} 不一致')
    if not math.isclose(history[-1][1], record['value'], rel_tol=1e-9, abs_tol=1e-9):
        raise ValueError('官方 trend_list 末值与解析值不一致')
    checked = float(server_quantile([value for _, value in history], record['value']))
    if abs(checked - record['quantile_points']) > 0.01:
        raise ValueError(
            f'官方分位公式核验失败：服务端 {record["quantile_points"]}，本地 {checked:.6f}'
        )
    if last == asof:
        record['extension'] = {'extended': False, 'official_last_date': asof}
        return record
    if last > asof:
        raise ValueError(f'官方趋势日 {last} 晚于目标日 {asof}')
    base_price = price_by_day.get(_key(last))
    if not base_price or not math.isfinite(base_price) or base_price <= 0:
        raise ValueError(f'缺少官方末日 {last} 的同花顺收盘，无法延伸倍数')
    days = sorted(
        _iso(key) for key in price_by_day
        if re.fullmatch(r'\d{8}', str(key)) and last < _iso(key) <= asof
    )
    if not days or days[-1] != asof:
        raise ValueError(f'缺少 {last} 与 {asof} 之间完整的价格序列')
    values = [value for _, value in history]
    base = float(record['value'])
    for day in days:
        price = price_by_day.get(_key(day))
        if not price or not math.isfinite(price) or price <= 0:
            raise ValueError(f'{day} 缺少有效同花顺收盘')
        value = base * float(price) / float(base_price)
        if not math.isfinite(value):
            raise ValueError(f'{day} 延伸倍数无效')
        values.append(value)
    # 中间日期只贡献样本，不输出分位。一次扫描即可得到末日的含同值分位。
    final_value, final_ratio = values[-1], float(price) / float(base_price)
    fields = _quantile_fields(server_quantile(values, final_value))
    record.update(
        value=final_value,
        observations=len(values),
        sample_end=asof,
        history_min=min(values),
        history_max=max(values),
        extension={
            'extended': True,
            'official_last_date': last,
            'official_last_value': base,
            'official_last_quantile_points': record['quantile_points'],
            'added_dates': days,
            'price_ratio': final_ratio,
            'method': '同花顺收盘较官方末日比例延伸；分位按官方含等值公式在官方历史样本上续算',
        },
        **fields,
    )
    return record


def update_market_snapshot(model, source, asof, session, *, delay=0.08, workers=1):
    """返回更新后的行情/分红快照副本；不改动传入对象。"""
    source = copy.deepcopy(source)
    old = source['asof']
    if asof < old:
        raise ValueError(f'目标日 {asof} 早于行情快照日 {old}')
    stocks = model['stocks']
    codes = [stock['code'] for stock in stocks]
    names = {stock['code']: stock['name'] for stock in stocks}
    current = quotes(codes, asof, session)
    verify_quotes(session, codes, asof, current, delay=max(delay, 0.6), workers=workers)
    bad = [code for code in codes if not current[code[:6]].get('quote_verified')]
    if bad:
        raise ValueError('行情未通过交叉核验：' + '；'.join(
            f'{code} {current[code[:6]].get("quote_errors")}' for code in bad
        ))
    for code in codes:
        row = current[code[:6]]
        price = row.get('price')
        if price is None or not math.isfinite(price) or price <= 0:
            raise ValueError(f'{code} 同花顺/腾讯收盘无效：{price!r}')
        if row.get('ths_close') is not None and abs(row['ths_close'] - price) > 0.005:
            raise ValueError(f'{code} 同花顺收盘与采用收盘不一致')
    fallback = {
        code: {
            'price': float(current[code[:6]]['price']),
            'source': f'https://qt.gtimg.cn/q={code[-2:].lower()}{code[:6]}',
        }
        for code in codes if current[code[:6]].get('ths_close') is None
    }
    prices = source['prices']
    added_days = []
    if asof > old:
        start = (date.fromisoformat(old) + timedelta(days=1)).isoformat()
        def load_days(client, code):
            symbol = code[-2:].lower() + code[:6]
            return code, kline_days(client, symbol, start, asof)
        for index, (code, rows) in enumerate(fetch_ordered(session, codes, load_days, workers, delay), 1):
            added = merge_kline_prices(prices, code, rows, start, asof)
            added_days.extend(added)
            expected = float(current[code[:6]]['price'])
            got = prices[code].get(_key(asof))
            if got is None:
                raise ValueError(f'{code} 腾讯日线缺少 {asof} 收盘')
            if abs(float(got) - expected) > 0.005:
                raise ValueError(f'{code} {asof} 腾讯日线 {got} 与同花顺/腾讯当日收盘 {expected} 不一致')
            if index % 10 == 0:
                print(f'日线补缺与核验 {index}/{len(codes)}', flush=True)
    for code in codes:
        if _key(asof) not in prices.get(code, {}):
            raise ValueError(f'{code} 行情快照缺少 {asof} 收盘')
        stored = float(prices[code][_key(asof)])
        if not math.isfinite(stored) or abs(stored - current[code[:6]]['price']) > .005:
            raise ValueError(f'{code} 已存收盘与当日核验行情冲突')
    shares = source.get('shares') or {}
    latest_shares = {code: max((day for day in shares.get(code, {}) if day <= asof), default=None)
                     for code in codes}
    missing_shares = [code for code in codes if latest_shares[code] is None]
    if missing_shares:
        raise ValueError('行情快照缺少股本记录：' + ', '.join(missing_shares))
    events = source.get('dividends') or {}
    added_dividends = []
    if asof > old:
        start = (date.fromisoformat(old) + timedelta(days=1)).isoformat()
        raw_events = dividend_records(session, codes, start, asof)
        for row in raw_events:
            if row.get('ASSIGN_PROGRESS') != '实施分配':
                continue
            day = str(row.get('EX_DIVIDEND_DATE') or '')[:10]
            if not start <= day <= asof:
                continue
            code = next((code for code in codes if code[:6] == str(row.get('SECURITY_CODE'))), None)
            if code is None:
                continue
            event = {
                'date': day,
                'notice': str(row.get('NOTICE_DATE') or '')[:10],
                'period': _period_label(row.get('REPORT_DATE')),
                'plan': row.get('IMPL_PLAN_PROFILE') or '',
                'cash_per_ten': float(row.get('PRETAX_BONUS_RMB') or 0),
                'shares_per_ten': float(row.get('BONUS_IT_RATIO') or 0),
            }
            existing = events.setdefault(code, [])
            if any(x.get('date') == event['date'] and
                   math.isclose(float(x.get('cash_per_ten', 0)), event['cash_per_ten'], abs_tol=1e-9)
                   for x in existing):
                continue
            existing.append(event)
            existing.sort(key=lambda x: x.get('date', ''), reverse=True)
            added_dividends.append((code, event))
    pbc = pboc_rate(asof, session)
    source.update(
        asof=asof,
        prices=prices,
        dividends=events,
        price_fallback=fallback,
        # 各来源仅保存当日实际返回的价格，不用采用价补齐未响应的来源。
        tencent_confirmed={code: current[code[:6]]['tencent_close'] for code in codes},
        eastmoney_confirmed={code: current[code[:6]]['eastmoney_close'] for code in codes
                             if current[code[:6]].get('eastmoney_close') is not None},
        sina_confirmed={code: current[code[:6]]['sina_close'] for code in codes
                        if current[code[:6]].get('sina_close') is not None},
    )
    source.setdefault('sources', {})
    source['sources']['close'] = '同花顺当日收盘为主，腾讯备选。东方财富或新浪独立核验，实际取得的同日价格见各来源 confirmed 字段。'
    source['sources']['fx'] = (
        f'https://api.frankfurter.dev/v1/2016-01-01..{asof}?base=HKD&symbols=CNY；'
        f'{asof} 采用中国人民银行授权公布的港元兑人民币中间价 {pbc:.5f} 元/港元'
    )
    source['sources']['688235.SH'] = '前收等于上一个交易日收盘，沿用上日后复权因子1'
    return source, {
        'quotes': current,
        'added_days': sorted(set(added_days)),
        'fallback': fallback,
        'added_dividends': added_dividends,
        'pbc_rate': pbc,
        'shares_dates': {code: latest_shares[code] for code in codes},
    }


def update_official_snapshot(model, official, source, asof, session, cache_dir, *, delay=0.12, workers=1):
    """重采官方走势；早于 asof 的指标按收盘比例延伸并续算分位。"""
    official = copy.deepcopy(official)
    stocks = model['stocks']
    if set(official.get('stocks', {})) != {s['code'] for s in stocks}:
        raise ValueError('官方分位快照的公司范围与模型不一致')
    prices = source['prices']
    result = {}
    pending = []
    extended = []
    jobs = ((s['code'], metric) for s in stocks for metric in METRICS)
    def fetch(client, job):
        return ths.request_payload(client, *job)
    with closing(fetch_ordered(session, jobs, fetch, workers, delay)) as replies:
        for index, stock in enumerate(stocks):
            symbol, name = stock['code'], stock['name']
            entry = {'code': symbol, 'name': name, 'sector': stock['sector']}
            for metric in METRICS:
                raw, payload = next(replies)
                trend = _payload_trend(payload)
                last = trend[-1][0]
                if last > asof:
                    raise ValueError(f'{symbol} {metric} 官方趋势日 {last} 晚于目标日 {asof}')
                record = ths.parse_metric(payload, symbol, metric, last, None)
                extended_record = extend_official_record(record, payload, prices[symbol], asof, history=trend)
                if extended_record['extension'].get('extended'):
                    extended.append((symbol, metric, extended_record['extension']['official_last_date']))
                entry[metric] = extended_record
                pending.append((Path(cache_dir) / f'{symbol}-{metric}.json.gz',
                                gzip.compress(raw, compresslevel=9, mtime=0)))
            result[symbol] = entry
            if (index + 1) % 10 == 0:
                print(f'同花顺估值走势 {index + 1}/{len(stocks)}', flush=True)
    if extended:
        last_dates = sorted({item[2] for item in extended})
        official['source']['method'] = (
            '官方公开 F10 估值走势接口（period=10）及官方 quantile；'
            f'官方最新趋势日为 {" 至 ".join(last_dates)}，晚于该日的 {asof} 估值倍数按同花顺收盘较官方末日比例延伸，'
            '分位按官方含等值公式（(小于数+等于数−1)/(样本数−1)×100）在官方历史样本上续算。'
            '每项记录的 extension 标明官方末日、延伸日期与价格比例。'
        )
        official['source']['official_last_date'] = last_dates[0] if len(last_dates) == 1 else last_dates
        official['source']['extended_metric_count'] = len(extended)
        official['definition']['extension'] = (
            '若截止日当天同花顺官方走势尚未更新，则 value=官方末日 value×当日收盘/末日收盘；'
            'quantile_points 按官方含等值口径在官方历史样本上加新增值续算；thirty/seventy 沿用官方末日值，'
            'industry_last 保留官方末日值。extension.extended=false 表示官方数据本身已到 asof。'
        )
    else:
        official['source'].pop('official_last_date', None)
        official['source'].pop('extended_metric_count', None)
        official['source']['method'] = '同花顺 F10 估值走势，使用截止日官方 quantile'
        official['definition'].pop('extension', None)
    official['stocks'] = result
    official['asof'] = asof
    starts = sorted(item['pe']['sample_start'] for item in result.values())
    window_start = starts[0]
    short = [
        {'code': item['code'], 'name': item['name'], 'start': item['pe']['sample_start'],
         'observations': item['pe']['observations']}
        for item in result.values()
        if item['pe']['sample_start'] > window_start or item['pb']['sample_start'] > window_start
    ]
    official['coverage'] = {
        'instrument_count': len(result),
        'metric_count': len(result) * len(METRICS),
        'earliest_sample_start': starts[0],
        'latest_sample_start': starts[-1],
        'full_window_count': len(result) - len(short),
        'shorter_history': short,
    }
    return official, pending, {
        'extended': extended,
        'official_last_dates': sorted({item['extension']['official_last_date']
                                       for item in result.values() for item in item.values()
                                       if isinstance(item, dict) and 'extension' in item}),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', type=Path, default=DEFAULT_MODEL)
    parser.add_argument('--source', type=Path, default=DEFAULT_SOURCE)
    parser.add_argument('--official', type=Path, default=DEFAULT_OFFICIAL)
    parser.add_argument('--cache-dir', type=Path, default=DEFAULT_CACHE)
    parser.add_argument('--asof', default=None, help='目标交易日 YYYY-MM-DD；缺省为北京时间当天')
    parser.add_argument('--delay', type=float, default=0.08, help='行情/公告请求间隔（秒）')
    parser.add_argument('--workers', type=int, default=4, choices=range(1, 9), help='并发请求上限，1 为串行')
    parser.add_argument('--dry-run', action='store_true', help='只抓取和校验，不写入任何文件')
    args = parser.parse_args()
    asof = args.asof or datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    date.fromisoformat(asof)
    model = _json(args.model)
    source = _json(args.source)
    official = _json(args.official)
    if source['asof'] != official['asof']:
        raise SystemExit(f'行情快照日 {source["asof"]} 与官方分位日 {official["asof"]} 不一致，请先对齐输入')
    with requests.Session() as session:
        session.trust_env = False
        session.headers.update({'User-Agent': 'Mozilla/5.0'})
        print(f'目标交易日 {asof}；当前快照 {source["asof"]}')
        new_source, market_info = update_market_snapshot(model, source, asof, session, delay=args.delay, workers=args.workers)
        new_official, pending, official_info = update_official_snapshot(
            model, official, new_source, asof, session, args.cache_dir, delay=max(args.delay, 0.12), workers=args.workers
        )
    print(f'新增交易日收盘 {market_info["added_days"] or "无"}；同花顺缺失而用腾讯备选 {len(market_info["fallback"])} 只')
    print(f'新增实施分派 {len(market_info["added_dividends"])} 条；行情核验通过 {len(market_info["quotes"])} 只')
    print(f'官方走势：官方末日 {official_info["official_last_dates"]}；延伸指标 {len(official_info["extended"])}/{len(model["stocks"]) * len(METRICS)}')
    if args.dry_run:
        print('dry-run：未写入文件')
        return
    outputs = [(path, (json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + '\n').encode('utf-8'))
               for path, data in ((args.official, new_official), (args.source, new_source))]
    ths._commit_cache_group([*pending, *outputs])
    print(f'已写入 {args.official} 与 {args.source}；官方原始响应缓存 {len(pending)} 份')


if __name__ == '__main__':
    main()
