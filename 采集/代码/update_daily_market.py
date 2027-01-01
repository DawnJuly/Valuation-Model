"""更新指定交易日的行情、股本分红、同花顺估值分位。

用途：
1. 用同花顺当日收盘为主更新 A 股日行情（腾讯日线报价、东方财富、新浪交叉
   核验；同花顺缺失时用腾讯备选并写入 price_fallback）；腾讯不复权日线补齐
   上一快照日至目标日之间缺失的交易日。
2. 检查区间内实施分配的除息事件，追加到行情快照的分红记录。
3. 采集同花顺 F10 估值走势。PE 当日缺失时标记缺项，不按价格延伸、不借用
   东财分位，由模型核对东财同日 PE；PB 走势滞后时核对股本，按收盘比和适用的股本比延伸并
   记录 extension。个股收盘冲突写入 quote_holds。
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
    year = text[:4]
    suffix = {'03-31': '一季报', '06-30': '中报', '09-30': '三季报', '12-31': '年报'}.get(text[5:])
    return f'{year}{suffix}' if suffix else text


def merge_distribution(events, event):
    from dividend_events import report_date
    def key(row):
        return row['date'], report_date(row['period'])
    for prior in events:
        if key(prior) != key(event):
            continue
        if any(prior.get(k, 0) != event.get(k, 0) for k in ('cash_per_ten','shares_per_ten')):
            raise ValueError(f'{key(event)} 同一分派的税前现金或送转比例冲突')
        return False
    events.append(event)
    events.sort(key=lambda x: x['date'], reverse=True)
    return True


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
    target = prices.get(code, {})
    pending = {}
    added = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 3:
            raise ValueError(f'{code} 腾讯日线记录格式异常：{row!r}')
        day = str(row[0])
        if date.fromisoformat(day).isoformat() != day:
            raise ValueError(f'{code} 腾讯日线日期无效 {day}')
        if not start <= day <= end:
            continue
        close = ths._finite(row[2], f'{code} {day} 腾讯日线收盘')
        if close <= 0:
            raise ValueError(f'{code} {day} 腾讯日线收盘非正：{close}')
        key = _key(day)
        if key in target or key in pending:
            prev = ths._finite(target.get(key, pending.get(key)), '已有收盘')
            if prev <= 0 or abs(prev - close) > 0.005:
                raise ValueError(f'{code} {day} 已有收盘 {prev} 与腾讯日线 {close} 不一致')
            continue
        pending[key] = close
        added.append(day)
    # 调用方可能捕获个股异常后继续批处理，整批通过前不能留下部分价格。
    if pending:
        prices.setdefault(code, {}).update(pending)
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


def pb_share_change(stock, stamps, anchor, anchor_pb, anchor_price, asof):
    """识别末点隐含的旧股本。登记日可能早于估值走势切换日，不能只比较两个交易日的股本。"""
    period, notice = stock.get('period'), stock.get('notice')
    if not (period and notice and period <= notice <= anchor < asof):
        return None
    # 同花顺股本以股保存，快照每股净资产和亿股相乘还原报告期普通股权益。
    bps, shares = stock.get('bps'), stock.get('shares')
    if not all(type(v) in (int, float) and math.isfinite(v) and v > 0
               for v in (bps, shares, anchor_pb, anchor_price)):
        return None
    events = sorted((day, count) for day, count in stamps.items() if day <= asof)
    before = next((n for day, n in reversed(events) if day <= period), None)
    if not before:
        return None
    changes = []
    previous = before
    for day, count in events:
        if day > period and count != previous:
            changes.append((day, count))
            previous = count
    if len(changes) != 1:
        return None
    effective, after = changes[0]
    if not all(type(v) in (float, int) and math.isfinite(v) and v > 0 for v in (before, after)):
        return None
    implied = anchor_pb * (bps * shares * 1e8) / anchor_price
    # 股本页面通常精确到 0.01 亿股。无法唯一匹配旧值时，保留原核验结果。
    precision = min(500_000, before * .0005)
    if abs(implied - before) > precision or abs(implied - after) <= precision:
        return None
    return dict(period=period, effective=effective, before=before, after=after,
                implied=implied, ratio=after / before)


def extend_official_record(record, payload, price_by_day, asof, *, history=None, change=None):
    """官方末日早于 asof 时延伸倍数并续算分位；否则原样返回并标记未延伸。"""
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
        if change and day >= change['effective']:
            value *= change['ratio']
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
    if change:
        record['extension'].update(share_change=change, method='同花顺 PB 按收盘比及生效股本比续算')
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
    current = quotes(codes, asof, session, optional=True)
    verify_quotes(session, codes, asof, current, delay=max(delay, 0.6), workers=workers)
    holds = {}
    def hold(code, detail):
        holds[code] = '，'.join(filter(None, (holds.get(code), detail)))
    for code in codes:
        row = current[code[:6]]
        if not row.get('quote_verified'):
            hold(code, '收盘价核验异常 ' + '、'.join(row.get('quote_errors') or ['独立来源不足']))
        price = row.get('price')
        if price is None or not math.isfinite(price) or price <= 0:
            raise ValueError(f'{code} 同花顺/腾讯收盘无效：{price!r}')
        if row.get('ths_close') is not None and abs(row['ths_close'] - price) > 0.005:
            hold(code, f"同花顺收盘 {row['ths_close']} 与备选收盘 {price} 不一致")
            if math.isfinite(row['ths_close']) and row['ths_close'] > 0:
                row['price'] = float(row['ths_close'])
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
            try:
                return code, kline_days(client, symbol, start, asof), None
            except (RuntimeError, ValueError, requests.RequestException) as exc:
                return code, [], str(exc)
        for index, (code, rows, error) in enumerate(fetch_ordered(session, codes, load_days, workers, delay), 1):
            if error:
                hold(code, error)
            try:
                added = merge_kline_prices(prices, code, rows, start, asof)
            except (ValueError, TypeError) as exc:
                hold(code, f'日线异常 {exc}')
                added = []
            added_days.extend(added)
            expected = float(current[code[:6]]['price'])
            got = prices[code].get(_key(asof))
            if got is None or abs(float(got) - expected) > 0.005:
                hold(code, f'{asof} 腾讯日线 {got} 与采用收盘 {expected} 不一致')
                prices[code][_key(asof)] = expected
            if index % 10 == 0:
                print(f'日线补缺与核验 {index}/{len(codes)}', flush=True)
    for code in codes:
        if _key(asof) not in prices.get(code, {}):
            raise ValueError(f'{code} 行情快照缺少 {asof} 收盘')
        stored = float(prices[code][_key(asof)])
        if not math.isfinite(stored) or abs(stored - current[code[:6]]['price']) > .005:
            hold(code, f"已存收盘 {stored} 与当日行情 {current[code[:6]]['price']} 冲突")
            prices[code][_key(asof)] = current[code[:6]]['price']
    shares = source.get('shares') or {}
    latest_shares = {code: max((day for day in shares.get(code, {}) if day <= asof), default=None)
                     for code in codes}
    missing_shares = [code for code in codes if latest_shares[code] is None]
    if missing_shares:
        raise ValueError('行情快照缺少股本记录：' + ', '.join(missing_shares))
    events = source.get('dividends') or {}
    added_dividends = []
    raw_events = []
    if asof > old:
        start = (date.fromisoformat(old) + timedelta(days=1)).isoformat()
        raw_events = dividend_records(session, codes, start, asof)
        by_symbol = {code[:6]:code for code in codes}
        for row in raw_events:
            if row.get('ASSIGN_PROGRESS') != '实施分配':
                continue
            day = str(row.get('EX_DIVIDEND_DATE') or '')[:10]
            if not start <= day <= asof:
                continue
            code = by_symbol.get(str(row.get('SECURITY_CODE')))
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
            if merge_distribution(existing, event):
                added_dividends.append((code, event))
    pbc = pboc_rate(asof, session)
    source.update(
        asof=asof,
        prices=prices,
        dividends=events,
        price_fallback=fallback,
        quote_holds=holds,
        # 各来源仅保存当日实际返回的价格，不用采用价补齐未响应的来源。
        tencent_confirmed={code: current[code[:6]]['tencent_close'] for code in codes
                           if current[code[:6]].get('tencent_close') is not None},
        eastmoney_confirmed={code: current[code[:6]]['eastmoney_close'] for code in codes
                             if current[code[:6]].get('eastmoney_close') is not None},
        sina_confirmed={code: current[code[:6]]['sina_close'] for code in codes
                        if current[code[:6]].get('sina_close') is not None},
    )
    source.setdefault('sources', {})
    source['sources']['close'] = '同花顺当日收盘为主，腾讯备选。东方财富或新浪独立核验，实际取得的同日价格见各来源 confirmed 字段。'
    source['fx_reference'] = {'asof': asof, 'cny_per_hkd': pbc, 'provider': '中国人民银行'}
    source['sources']['fx'] = (
        f'https://api.frankfurter.dev/v1/2016-01-01..{asof}?base=HKD&symbols=CNY；'
        f'{asof} 人民银行中间价 {pbc:.5f} 元/港元用于核验，实际折算见两地普通股同日行情.csv 的元每港元列，偏差须小于 3%。'
    )
    return source, {
        'quotes': current,
        'added_days': sorted(set(added_days)),
        'fallback': fallback,
        'added_dividends': added_dividends,
        'raw_events': raw_events,
        'pbc_rate': pbc,
        'shares_dates': {code: latest_shares[code] for code in codes},
    }


def cutoff_record(record, payload, trend, asof):
    """截去目标日之后的所有点。服务端 quantile 只属于返回末日，不能移用。"""
    points = [(d,v) for d,v in trend if d <= asof]
    if not points or points[-1][0] != asof:
        raise ValueError(f'同花顺走势无 {asof} 交易日')
    values = sorted(v for d,v in points)
    value = points[-1][1]
    def quantile(q):
        pos = q*(len(values)-1)
        return values[int(pos)] + (values[math.ceil(pos)]-values[int(pos)])*(pos-int(pos))
    record.update(value=value, observations=len(points), sample_end=asof, history_min=min(values),
                  history_max=max(values), thirty=quantile(.3), seventy=quantile(.7),
                  industry_last=payload['data']['trend_list'][len(points)-1].get('industry'),
                  cutoff=True, extension=dict(extended=False,official_last_date=trend[-1][0]),
                  **_quantile_fields(server_quantile(values,value)))
    return record


def align_terminal(record,payload,trend,prices,asof, *, change=None):
    """处理日期已变但末点倍数原样重复的走势，末日只计一次。发布仍需同日双重核对。"""
    if len(trend)<2 or trend[-1][0]!=asof:
        return record
    (prior,base),(_,value)=trend[-2:]
    before,close=prices.get(_key(prior)),prices.get(_key(asof))
    if base!=value or not before or not close or (before==close and not change) or base<=0:
        return record
    if min(before,close)<=0 or not all(map(math.isfinite,(before,close))):
        raise ValueError('不可用的收盘价')
    ratio=close/before
    adjusted=base*ratio*(change['ratio'] if change else 1)
    if not math.isfinite(adjusted):
        raise ValueError('不可用的收盘倍数')
    aligned=cutoff_record(dict(record),payload,trend[:-1]+[(asof,adjusted)],asof)
    aligned.pop('cutoff',None)
    aligned['extension']=dict(extended=True,official_last_date=prior,official_last_value=base,
        raw_day=asof,raw_value=value,raw_quantile_points=record['quantile_points'],
        added_dates=[asof],price_ratio=ratio,method='同花顺末点重复，按同花顺收盘比还原，结合东财及报表独立核验')
    if change:
        aligned['extension'].update(share_change=change, method='同花顺 PB 末点重复，按收盘比及生效股本比还原')
    return aligned


def is_missing_response(payload, rows, target, asof, exc):
    """仅同花顺原始响应确无当日记录且没有解析异常时，才属于可降级缺失。"""
    return (isinstance(payload, dict) and not payload.get('error') and (
        not rows or (
            isinstance(rows, list)
            and all(isinstance(row, dict) and row.get('date') for row in rows)
            and str(exc) == f'同花顺走势无 {asof} 交易日')))


def update_official_snapshot(model, official, source, asof, session, cache_dir, *, delay=0.12, workers=1):
    """重采官方走势。PE 当日缺失则标记缺项交由东财同日倍数补缺；PB 才可延伸。"""
    official = copy.deepcopy(official)
    stocks = model['stocks']
    if not set(official.get('stocks', {})) <= {s['code'] for s in stocks}:
        raise ValueError('官方分位快照的公司范围与模型不一致')
    prices = source['prices']
    result = {}
    pending = []
    extended = []
    jobs = ((s['code'], metric) for s in stocks for metric in METRICS)
    def fetch(client, job):
        try:
            return ths.request_payload(client, *job)
        except (requests.RequestException, TimeoutError, RuntimeError, ValueError) as exc:
            return ths.failed_request(*job, asof, exc)
    with closing(fetch_ordered(session, jobs, fetch, workers, delay)) as replies:
        for index, stock in enumerate(stocks):
            symbol, name = stock['code'], stock['name']
            entry = {'code': symbol, 'name': name, 'sector': stock['sector']}
            for metric in METRICS:
                raw, payload = next(replies)
                rows, target = None, None
                try:
                    if payload.get('error'):
                        raise ValueError(payload['error'])
                    if isinstance(payload.get('status_code'), bool) or payload.get('status_code') not in (0, '0'):
                        raise ValueError('响应状态异常')
                    rows = payload['data']['trend_list']
                    if not isinstance(rows, list):
                        raise ValueError('走势格式异常')
                    if metric == 'pe':
                        target = next((r for r in reversed(rows) if str(r.get('date')) == _key(asof)),None)
                    if metric == 'pe' and (not rows or (target and target['value'] in (None, '', '--'))):
                        if (payload['data'].get('latest') or {}).get('value') not in (None, '', '--'):
                            raise ValueError('走势空值与接口末值矛盾')
                        if rows:
                            ths.normalize_metric(payload, symbol, metric, asof, None)
                        raise ValueError(f'同花顺走势无 {asof} 交易日')
                    # 复用解析器严格校验过的日序列，避免重复转换十年历史。
                    trend = []
                    record = ths.parse_metric(payload, symbol, metric, None, history=trend)
                    if metric == 'pe' and target is None:
                        raise ValueError(f'同花顺走势无 {asof} 交易日')
                    last = trend[-1][0]
                    change = None
                    repeated = last == asof and len(trend) >= 2 and trend[-1][1] == trend[-2][1]
                    if metric == 'pb' and (last < asof or repeated):
                        anchor, base = trend[-2] if repeated else trend[-1]
                        change = pb_share_change(stock, source.get('shares', {}).get(symbol, {}),
                                                 anchor, base, prices[symbol].get(_key(anchor)), asof)
                    extended_record = (cutoff_record(record, payload, trend, asof) if last > asof else
                        extend_official_record(record, payload, prices[symbol], asof, history=trend, change=change))
                    extended_record=align_terminal(extended_record,payload,trend,prices[symbol],asof,change=change)
                    if extended_record['extension'].get('extended'):
                        extended.append((symbol, metric, extended_record['extension']['official_last_date']))
                    entry[metric] = extended_record
                except (ValueError, TypeError, KeyError, ArithmeticError, IndexError, AttributeError) as exc:
                    # 仅 PE 超时或有效响应确无当日值时用东财同日 PE。格式、错期、公式异常保留错误。
                    timeout = ths.timed_out(payload, symbol, metric, asof)
                    missing = metric == 'pe' and (timeout or (
                        isinstance(rows, list) and str(exc) == f'同花顺走势无 {asof} 交易日'
                        and is_missing_response(payload, rows, target, asof, exc)))
                    entry[metric] = ths.pe_missing(asof, str(exc)) if missing else dict(
                        value=None, sample_end=asof, sample_start=None, observations=0, missing=False,
                        error=f'同花顺{metric.upper()}数据不可用 {exc}', missing_reason=None)
                pending.append((Path(cache_dir) / f'{symbol}-{metric}.json.gz',
                                gzip.compress(raw, compresslevel=1, mtime=0)))
            result[symbol] = entry
            if (index + 1) % 10 == 0:
                print(f'同花顺估值走势 {index + 1}/{len(stocks)}', flush=True)
    if extended:
        last_dates = sorted({item[2] for item in extended})
        official['source']['method'] = (
            '官方公开 F10 估值走势接口（period=10）及官方 quantile；'
            f'PE、PB 有效趋势末日为 {" 至 ".join(last_dates)}，晚于该日的 {asof} 续算点按同花顺收盘比还原，PB 另核对生效股本，'
            '当日 PE 缺失不延伸，交由东方财富同日 PE 补缺且 PE 分位留空；'
            '分位按官方含等值公式（(小于数+等于数−1)/(样本数−1)×100）在官方历史样本上续算。'
            '每项记录的 extension 标明官方末日、延伸日期与价格比例。'
        )
        official['source']['official_last_date'] = last_dates[0] if len(last_dates) == 1 else last_dates
        official['source']['extended_metric_count'] = len(extended)
        official['definition']['extension'] = (
            '走势滞后或末点重复时按收盘比续算。PB 末点确认沿用旧股本时，生效日起再乘股本比，详见 extension.share_change。'
            'quantile_points 按官方含等值口径在官方历史样本上按交易日续算；thirty/seventy 沿用官方末日值，'
            'industry_last 保留官方末日值。extension.extended=false 表示官方数据本身已到 asof。'
        )
    else:
        official['source'].pop('official_last_date', None)
        official['source'].pop('extended_metric_count', None)
        official['source']['method'] = '同花顺 F10 估值走势，使用截止日官方 quantile'
        official['definition'].pop('extension', None)
    cutoffs = sum(bool(v[k].get('cutoff')) for v in result.values() for k in METRICS)
    missing_metric_count = sum(bool(v[k].get('missing')) for v in result.values() for k in METRICS)
    official['source']['missing_metric_count'] = missing_metric_count
    official['source']['cutoff_count'] = cutoffs
    if cutoffs:
        official['source']['method'] = ('同花顺F10十年日度序列。取截至估值日的实际倍数，剔除其后观测，'
            '按同花顺含等值公式计算截止日分位。服务端末日等于估值日时直接取 quantile。')
    official['stocks'] = result
    official['asof'] = asof
    starts = sorted({item[k]['sample_start'] for item in result.values() for k in METRICS
                     if item[k].get('sample_start')}) or [None]
    window_start = starts[0]
    short = []
    for item in result.values():
        available = [item[k] for k in METRICS if item[k].get('sample_start')]
        if not available or all(meta['sample_start'] <= window_start for meta in available):
            continue
        short.append({'code': item['code'], 'name': item['name'],
                      'start': min(meta['sample_start'] for meta in available),
                      'observations': min(meta['observations'] for meta in available)})
    official['coverage'] = {
        'instrument_count': len(result),
        'metric_count': len(result) * len(METRICS),
        'missing_metric_count': missing_metric_count,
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
    parser.add_argument('--share-checks', type=Path, help='同批股本证据暂存路径')
    parser.add_argument('--chart-quotes', type=Path, help='同花顺成交量额暂存路径')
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
        from collect_market_checks import refresh_shares
        checks = refresh_shares(session, new_source, workers=args.workers, delay=args.delay)
        new_official, pending, official_info = update_official_snapshot(
            model, official, new_source, asof, session, args.cache_dir, delay=max(args.delay, 0.12), workers=args.workers
        )
    print(f'补录交易日收盘 {market_info["added_days"] or "无"}；同花顺缺失而用腾讯备选 {len(market_info["fallback"])} 只')
    print(f'补录实施分派 {len(market_info["added_dividends"])} 条；行情核验异常 {len(new_source.get("quote_holds",{}))} 只')
    print(f'官方走势：官方末日 {official_info["official_last_dates"]}；延伸指标 {len(official_info["extended"])}/{len(model["stocks"]) * len(METRICS)}')
    if args.dry_run:
        print('dry-run：未写入文件')
        return
    outputs = [(path, (json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + '\n').encode('utf-8'))
               for path, data in ((args.official, new_official), (args.source, new_source))]
    if args.share_checks:
        outputs.append((args.share_checks, json.dumps(checks, allow_nan=False).encode()))
    if args.chart_quotes:
        # 复用本次区间查询，仅在原始档案完整、交易日连续衔接时增量归集。
        from collect_dividend_history import DEFAULT_RAW, advance_raw
        if DEFAULT_RAW.is_file() and 'raw_events' in market_info:
            updated = advance_raw(DEFAULT_RAW.read_bytes(),source['asof'],asof,
                                  [s['code'] for s in model['stocks']],market_info['raw_events'])
            if updated is not None:
                outputs.append((DEFAULT_RAW,updated))
        quotes = {code: {key: row[key+'_trading'] for key in ('ths','sina') if row.get(key+'_trading')}
                  for code, row in market_info['quotes'].items() if row.get('quote_verified')}
        outputs.append((args.chart_quotes, json.dumps(quotes).encode()))
    ths._commit_cache_group([*pending, *outputs])
    print(f'已写入 {args.official} 与 {args.source}；官方原始响应缓存 {len(pending)} 份')


if __name__ == '__main__':
    main()
