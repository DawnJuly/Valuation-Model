"""按同花顺实施方案重建分派明细、年度支付率和连续分红记录。

分派以除息日为界，按报告年度归集。用东方财富核验实施股本和税前现金，
遇到特别股息、差异化分派时按巨潮公告的实际参与分配股数计算。
归母净利润取同花顺财报。缓存、分派明细和年度汇总一起写回。
"""
import argparse
import gzip
import json
import math
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from datetime import date
from pathlib import Path

import requests
import dividend_events
from ashare_finance import disclosure_deadline
from ths_valuation_percentiles import _commit_cache_group

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / '模型/数据'
DEFAULT_MODEL = DATA / 'model.json'
DEFAULT_SOURCE = DATA / '行情股本与分红.json'
DEFAULT_CACHE = ROOT / '采集/数据/采集缓存/finance/ths'
DEFAULT_RAW = ROOT / '采集/数据/采集缓存/dividends/em_sharebonus.json.gz'
API = 'https://datacenter-web.eastmoney.com/api/data/v1/get'
START_YEAR = 2015


def _json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def fetch_rows(codes, asof, start_year=START_YEAR):
    """Fetch implemented cash dividend events since start_year through ``asof``."""
    rows = []
    with requests.Session() as session:
        session.trust_env = False
        for offset in range(0, len(codes), 20):
            batch = codes[offset:offset + 20]
            quoted = ','.join('"' + code[:6] + '"' for code in batch)
            query = (f"(SECURITY_CODE in ({quoted}))"
                     f"(EX_DIVIDEND_DATE>='{start_year}-01-01')(EX_DIVIDEND_DATE<='{asof}')")
            page = 1
            while True:
                response = session.get(API, params={
                    'reportName': 'RPT_SHAREBONUS_DET', 'columns': 'ALL', 'filter': query,
                    'pageSize': 100, 'pageNumber': page,
                    'sortColumns': 'EX_DIVIDEND_DATE', 'sortTypes': -1,
                    'source': 'WEB', 'client': 'WEB',
                }, timeout=30)
                response.raise_for_status()
                obj = response.json()
                if obj.get('code') == 9201 and obj.get('result') is None:
                    break
                if not obj.get('success'):
                    raise ValueError(f'分红查询未成功：{obj.get("message")}')
                result = obj.get('result')
                if not result:
                    break
                rows.extend(result.get('data') or [])
                if page >= result['pages']:
                    break
                page += 1
    return rows


def advance_raw(content, start, end, codes, events):
    """同月仅追加已查询区间，跨月重采全表以捕获回溯更正。"""
    if start >= end or start[:7] != end[:7]:
        return None
    payload = json.loads(gzip.decompress(content))
    query = payload.get('query') or {}
    if (payload.get('asof') != start or query.get('end') != start or
            query.get('start') != f'{START_YEAR}-01-01' or set(query.get('codes',[])) != set(codes)):
        return None
    symbols = {c[:6] for c in codes}
    for row in events:
        date_key = str(row.get('EX_DIVIDEND_DATE') or '')[:10]
        if row.get('SECURITY_CODE') not in symbols or not start < date_key <= end:
            raise ValueError('增量分派超出证券或日期范围')
        payload['rows'].append(row)
    payload.update(asof=end,fetched_at=date.today().isoformat())
    query['end'] = end
    return gzip.compress(json.dumps(payload,ensure_ascii=False,allow_nan=False).encode(),mtime=0)


def _load_raw(path, codes, asof, refresh, *, pending=None):
    path = Path(path)
    if path.exists() and not refresh:
        payload = json.loads(gzip.decompress(path.read_bytes()))
        if payload.get('schema') != 'eastmoney-sharebonus-raw/1' or not isinstance(payload.get('rows'), list):
            raise ValueError('分红缓存格式错误，请加 --refresh 重新采集')
        if payload.get('asof', '') < asof:
            raise ValueError('分红原始缓存早于目标日，请加 --refresh 重新采集')
        rows = payload['rows']
        # 缺失 query 时，只有出现过的证券能确认曾被查询。
        query = payload.get('query')
        if query is None:
            covered = {str(r.get('SECURITY_CODE')) for r in rows}
            missing = [code for code in codes if code[:6] not in covered]
        else:
            if query.get('start', '') != f'{START_YEAR}-01-01' or query.get('end', '') < asof:
                raise ValueError('分红缓存查询日期范围不足，请加 --refresh 重新采集')
            missing = sorted(set(codes) - set(query.get('codes') or []))
        if missing:
            raise ValueError(f'分红缓存未覆盖 {missing}，请加 --refresh 重新采集')
    else:
        rows = fetch_rows(codes, asof)
        symbols = {c[:6] for c in codes}
        if any(row.get('SECURITY_CODE') not in symbols for row in rows):
            raise ValueError('分派响应包含查询范围外证券')
        payload = {
            'schema': 'eastmoney-sharebonus-raw/1',
            'fetched_at': date.today().isoformat(),
            'asof': asof,
            'query': {'start': f'{START_YEAR}-01-01', 'end': asof, 'codes': sorted(codes)},
            'source': API,
            'report': 'RPT_SHAREBONUS_DET',
            'rows': rows,
        }
        if pending is not None:
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf8')
            pending.append((path, gzip.compress(data, mtime=0)))
    # A later cache may contain rows after the requested as-of date.
    return [row for row in rows if str(row.get('EX_DIVIDEND_DATE') or '')[:10] <= asof]


def _benefit_profit(cache, code):
    path = Path(cache) / f'{code}-benefit.json.gz'
    if not path.exists():
        raise FileNotFoundError(f'缺少归母净利润缓存：{path}')
    rows = json.loads(gzip.decompress(path.read_bytes()))
    # 同花顺缓存中的归母净利润单位为元；本项目金额口径为亿元。
    return {str(row.get('REPORT_DATE') or '')[:10]: (
                float(row['THS_parent_holder_net_profit']) / 1e8
                if row.get('THS_parent_holder_net_profit') is not None else None)
            for row in rows}


def compute_company(rows, profit_by_date, asof, window):
    """Aggregate implemented cash dividends and dividend-quality metrics."""
    cash_year = defaultdict(Decimal)
    counts = defaultdict(int)
    if not window or min(window) < START_YEAR:
        raise ValueError(f'分红历史从 {START_YEAR} 年起，无法覆盖所需年度')
    last_year = window[-1]
    seen = {}
    for row in rows:
        if row.get('ASSIGN_PROGRESS') != '实施分配':
            continue
        cash_per_ten = float(row.get('PRETAX_BONUS_RMB') or 0)
        shares = float(row.get('TOTAL_SHARES') or 0)
        ex_date = str(row.get('EX_DIVIDEND_DATE') or '')[:10]
        report = str(row.get('REPORT_DATE') or '')[:10]
        if ex_date > asof or cash_per_ten == 0:
            continue
        if not ex_date or not report or date.fromisoformat(report) > date.fromisoformat(ex_date):
            raise ValueError('实施分红报告期或除息日无效')
        if cash_per_ten < 0 or shares <= 0:
            raise ValueError('实施分红金额为负或参与股本缺失')
        if not math.isfinite(cash_per_ten) or not math.isfinite(shares):
            raise ValueError('实施分红的金额或股本不是有限数值')
        # 接口分页可能重叠。不同报告期或不同除息日的分派仍须分别计入。
        key = row.get('SECURITY_CODE'), report, ex_date
        other = (row.get('OTHER_CASH_PER_TEN', 0), row.get('OTHER_SHARES', 0))
        declared = row.get('DECLARED_CASH')
        amounts = cash_per_ten, shares, other, declared
        if key in seen:
            if seen[key] != amounts:
                raise ValueError(f'{key} 同一笔分红的金额或股本存在冲突')
            continue
        seen[key] = amounts
        year = int(report[:4])
        if START_YEAR <= year <= last_year:
            counts[year] += 1
            amount = (Decimal(str(declared)) if declared is not None else
                      (Decimal(str(cash_per_ten)) * Decimal(str(shares))
                       + Decimal(str(other[0])) * Decimal(str(other[1]))) / 10)
            if not amount.is_finite() or amount <= 0:
                raise ValueError(f'{key} 派现总额无效')
            cash_year[year] += amount / 100_000_000
    cash = {str(year): float(cash_year[year])
            for year in range(START_YEAR, last_year + 1)}
    years = [str(year) for year in window]
    profits = {str(year): (float(profit_by_date.get(f'{year}-12-31'))
                           if profit_by_date.get(f'{year}-12-31') is not None else None)
               for year in window}
    payout = {}
    invalid = []
    for year in window:
        key = str(year)
        p = profits[key]
        if p is None:
            payout[key] = None
            invalid.append(f'{year}年归母净利润缺失')
        elif p == 0:
            payout[key] = None
            invalid.append(f'{year}年归母净利润为零')
        else:
            # 亏损年度仍按实际现金分红÷归母净利润计算支付率；亏损年
            # 派现会得到负支付率，直接参与“任一年在 0–1”的判断。
            payout[key] = cash[key] / p
    complete_payout = all(payout[key] is not None for key in years)
    payout_avg = (sum(payout[key] for key in years) / len(years)
                  if complete_payout else None)
    total_cash = sum(cash[key] for key in years)
    total_profit = (sum(profits[key] for key in years)
                    if all(profits[key] is not None for key in years) else None)
    payout_cum = (total_cash / total_profit
                  if total_profit is not None and total_profit != 0 else None)
    if payout_cum is None and total_profit == 0:
        invalid.append('五年累计归母净利润为零')
    streak = 0
    for year in range(last_year, START_YEAR - 1, -1):
        if cash[str(year)] > 0:
            streak += 1
        else:
            break
    return {
        'cash_dividend': {key: cash[key] for key in years},
        'cash_count': {key: counts[int(key)] for key in years},
        'parent_profit': {key: profits[key] for key in years},
        'payout': {key: (round(payout[key], 10) if payout[key] is not None else None)
                   for key in years},
        'payout_avg': round(payout_avg, 10) if payout_avg is not None else None,
        'payout_cum': round(payout_cum, 10) if payout_cum is not None else None,
        'dividend_5y': round(total_cash, 6),
        'streak': streak,
        'dividend_years': [str(year) for year in range(START_YEAR, last_year + 1)
                           if cash[str(year)] > 0],
        'invalid_reasons': invalid,
    }


def verified_events(rows, notices, code, asof):
    """同一除息日以实施公告中的实际参与分配股数替换接口总股本。"""
    rows = list(rows)
    seen = set()
    for event in notices:
        day = event['ex_date']
        if event['code'] != code or day > asof:
            continue
        required = [event.get('shares'), event.get('cash_per_ten')]
        if 'other_shares' in event or 'other_cash_per_ten' in event:
            required.extend((event.get('other_shares'), event.get('other_cash_per_ten')))
        if 'cash_total' in event:
            required.append(event['cash_total'])
        key = day, event['report']
        if key in seen or not event.get('url') or any(
                type(value) not in (int, float) or not math.isfinite(value) or value <= 0
                for value in required):
            raise ValueError(f'{code} {day} 实施公告冲突或缺少证据')
        seen.add(key)
        same = [r for r in rows if (str(r.get('EX_DIVIDEND_DATE'))[:10],
                                    str(r.get('REPORT_DATE'))[:10]) == key]
        allowed = {event['cash_per_ten'], event.get('em_cash_per_ten', event['cash_per_ten'])}
        if any(float(r.get('PRETAX_BONUS_RMB') or 0) not in allowed or
               str(r.get('REPORT_DATE'))[:10] != event['report'] for r in same):
            raise ValueError(f'{code} {day} 实施公告与分派金额冲突')
        rows = [r for r in rows if r not in same]
        rows.append(dict(SECURITY_CODE=code[:6], ASSIGN_PROGRESS='实施分配',
            REPORT_DATE=event['report'], EX_DIVIDEND_DATE=day,
            PRETAX_BONUS_RMB=event['cash_per_ten'], TOTAL_SHARES=event['shares'],
            BONUS_IT_RATIO=same[0].get('BONUS_IT_RATIO') if same else 0,
            DECLARED_CASH=event.get('cash_total'),
            COMBINED_NOTICE='em_cash_per_ten' in event,
            OTHER_SHARES=event.get('other_shares', 0),
            OTHER_CASH_PER_TEN=event.get('other_cash_per_ten', 0)))
    return rows


def annual_window(profit, rows, asof, disclosures=None, no_final=None):
    """凭年报和末期除息或不派现决议结转。超过观察期仍缺证据即待核。"""
    year = int(asof[:4])
    settled = {str(r.get('REPORT_DATE'))[:10] for r in rows if r.get('ASSIGN_PROGRESS') == '实施分配'
               and '0' < str(r.get('EX_DIVIDEND_DATE') or '')[:10] <= asof}
    def available(period):
        stamp = disclosures.get(period)
        if not stamp or not str(stamp).strip():
            stamp = disclosure_deadline(date.fromisoformat(period)).isoformat()
        try:
            return period <= date.fromisoformat(stamp).isoformat() <= asof
        except (TypeError, ValueError):
            return False

    for end in range(year-1, START_YEAR+3, -1):
        if end < year-2 or (end < year-1 and asof[5:] >= '07-01'):
            return []
        day = f'{end}-12-31'
        years = list(range(end-4, end+1))
        if profit.get(day) is None or (disclosures is not None
                and not all(available(f'{y}-12-31') for y in years)):
            continue
        decision = (no_final or {}).get(day) or {}
        stamp = decision.get('notice')
        confirmed = (bool(stamp) and bool(decision.get('url')) and
                     day <= date.fromisoformat(stamp).isoformat() <= asof)
        if confirmed and day in settled:
            raise ValueError(f'{day} 不分派决议和实际分派记录冲突')
        if day in settled or confirmed:
            return years
        if asof >= f'{end+1}-07-01':
            return []
    return []


def collect(model, source, cache, raw, asof, refresh=False, *, dry_run=False, output=None, refresh_ths=False, verify_snapshot=False, evidence=None):
    """Compute ``dividend_history`` payload for all model companies."""
    asof = asof or source['asof']
    if asof != source['asof']:
        raise ValueError('分红历史基准日须与行情快照日期一致')
    try:
        normalized = date.fromisoformat(asof).isoformat()
    except ValueError:
        normalized = None
    if normalized != asof:
        raise ValueError('基准日须为 YYYY-MM-DD')
    codes = [stock['code'] for stock in model['stocks']]
    if len(codes) != len(set(codes)):
        raise ValueError('模型证券代码重复')
    pending = []
    ths_path = Path(raw).with_name('ths_bonus.json.gz')
    events, totals, proposals = None, {}, {}
    def load_primary(target):
        return dividend_events.load(ths_path, codes, asof, refresh_ths,
                                    None if dry_run else target, totals=totals, proposals=proposals)
    if refresh and refresh_ths:
        # 两个独立站点并行读取。各自暂存，在全批逐笔一致后才一次提交。
        primary = []
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(load_primary, primary)
            raw_rows = _load_raw(raw, codes, asof, True, pending=None if dry_run else pending)
            events = future.result()
        pending.extend(primary)
    else:
        raw_rows = _load_raw(raw, codes, asof, refresh, pending=None if dry_run else pending)
        if refresh_ths or ths_path.is_file() or verify_snapshot or output is not None:
            events = load_primary(pending)
    if verify_snapshot and set(source.get('dividends') or {}) != set(codes):
        raise ValueError('行情快照分红明细的公司范围不一致')
    window = []
    rows_by = defaultdict(list)
    for row in raw_rows:
        rows_by[str(row.get('SECURITY_CODE') or '')].append(row)
    import csv
    companies = {}
    reference = []
    manifest = ROOT / '采集/数据/采集清单.csv'
    dates = defaultdict(dict)
    if manifest.is_file():
        with manifest.open(encoding='utf-8-sig') as handle:
            for r in csv.DictReader(handle):
                if r.get('披露日期'):
                    dates[r['证券代码']][r['报告期']] = r['披露日期']
    path = ROOT / '模型/数据/分派实施公告.json'
    notices = _json(path) if path.is_file() else []
    for code in codes:
        profit = _benefit_profit(cache, code)
        rows = verified_events(rows_by[code[:6]], notices, code, asof)
        if events is not None:
            checked = dividend_events.verify(code, events[code], rows)
            # 同花顺总额按亿元保留两位，末位半个单位即 50 万元。
            announced = {n['ex_date'] for n in notices if n['code'] == code}
            inferred = defaultdict(float)
            for _, day, _, cash, shares, *_ in checked:
                if cash:
                    inferred[day] += cash / 10 * shares
            for day, amount in inferred.items():
                total = totals.get((code, day))
                if day not in announced and total is not None and abs(total - amount) > 500000.01:
                    raise ValueError(f'{code} {day} 分红总额与披露股本推算不符，请核对实施公告')
            reference.extend(checked)
            if verify_snapshot and events[code] != source['dividends'][code]:
                raise ValueError(f'{code} 分红明细与同花顺实施方案不一致，存在遗漏、重复或变更')
        years = annual_window(profit, rows, asof, dates[code],
                              (source.get('no_final_dividend') or {}).get(code))
        if not years:
            companies[code] = dict(window=[], invalid_reasons=['截至估值日无已披露且完成分派结转的年度'])
            continue
        record = compute_company(rows, profit, asof, years)
        record['window'] = years
        if code in proposals:
            record['proposals'] = proposals[code]
        fallback = {period: disclosure_deadline(date.fromisoformat(period)).isoformat()
                    for period in (f'{y}-12-31' for y in years)
                    if not (dates[code].get(period) or '').strip()}
        if fallback:
            record['disclosure_fallback'] = fallback
        companies[code] = record
    verification = dividend_events.trailing_reference(reference, asof)
    if verify_snapshot and verification != source.get('dividend_verification'):
        raise ValueError('滚动分红核验明细与东财、实施公告不一致')
    if companies:
        window = max(r['window'] for r in companies.values())
    try:
        raw_cache = str(Path(raw).resolve().relative_to(ROOT)).replace('\\', '/')
    except ValueError:
        raw_cache = str(Path(raw).resolve())
    payload = {
        'schema': 'dividend-quality-history/2',
        'asof': asof,
        'window': window,
        'start_year': START_YEAR,
        'source': ('同花顺分红融资实施方案，东方财富 RPT_SHAREBONUS_DET 与巨潮实施公告核验；'
                   '年度归母净利润采用同花顺财报缓存 THS_parent_holder_net_profit'),
        'method': ('年度现金分红按各类股东每10股税前现金红利/10×参与股数求和，公告单列总额时按公告；年度支付率='
                   '年度现金分红/当年归母净利润（亏损年度按负数计）；五年均值=各年支付率算术平均；'
                   '五年累计支付率=五年累计现金分红/五年累计归母净利润；'
                   '连续分红=2015年至最近完整年度每年均有实际除息现金分红'),
        'source_api': API,
        'distribution_source': dividend_events.URL,
        'raw_cache': raw_cache,
        'companies': companies,
    }
    if evidence is not None:
        evidence.update(dividends=events, dividend_history=payload, dividend_verification=verification)
    if not dry_run:
        if output is not None:
            updated = dict(source, dividends=events, dividend_history=payload,
                           dividend_verification=verification)
            data = json.dumps(updated, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf8')
            pending.append((output, data))
        if pending:
            _commit_cache_group(pending)
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', type=Path, default=DEFAULT_MODEL)
    parser.add_argument('--source', type=Path, default=DEFAULT_SOURCE)
    parser.add_argument('--cache', type=Path, default=DEFAULT_CACHE)
    parser.add_argument('--raw', type=Path, default=DEFAULT_RAW)
    parser.add_argument('--asof', default=None)
    parser.add_argument('--refresh', action='store_true', help='重新访问东方财富并覆盖原始缓存')
    parser.add_argument('--refresh-ths', action='store_true', help='重新获取同花顺实施方案')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    model = _json(args.model)
    source = _json(args.source)
    history = collect(model, source, args.cache, args.raw, args.asof, args.refresh,
                      dry_run=args.dry_run, output=args.source, refresh_ths=args.refresh_ths or args.refresh)
    complete = sum(row.get('payout_avg') is not None and row.get('payout_cum') is not None
                   for row in history['companies'].values())
    years = history['window']
    period = f'{years[0]}–{years[-1]}' if years else '无可用年度'
    print(f"已处理 {len(history['companies'])} 家，五年支付率完整 {complete} 家，"
          f"窗口 {period}，"
          f"写入 {args.source if not args.dry_run else 'dry-run 未写回'}")


if __name__ == '__main__':
    main()
