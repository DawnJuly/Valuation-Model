"""同花顺实施方案。保存按证券、除息日和报告期核对过的表格字段。"""
import gzip
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import requests
from bs4 import BeautifulSoup

URL = 'https://basic.10jqka.com.cn/{code}/bonus.html'
START = '2015-01-01'


def parse(html, code, asof, start=START):
    soup = BeautifulSoup(html, 'lxml')
    if not soup.title or code[:6] not in soup.title.get_text() or 'A股除权除息日' not in soup.get_text():
        raise ValueError(f'{code} 同花顺分红表缺失或证券不符')
    rows = []
    for tr in soup.select('tr'):
        cells = [td.get_text(' ', strip=True) for td in tr.select('td')]
        if len(cells) < 9 or cells[8] != '实施方案':
            continue
        period, notice, plan, day = cells[0], cells[3], cells[4], cells[6]
        if day == '--' or not start <= day <= asof:
            continue
        cash = re.search(r'社会公众股派([\d.]+)元', plan) or re.search(r'10股?(?:[送转]增?[\d.]+股?)*派([\d.]+)元', plan)
        shares = re.findall(r'[送转]增?([\d.]+)', plan)
        if not (cash or shares) or date.fromisoformat(day).isoformat() != day:
            raise ValueError(f'{code} {day} 无法解析同花顺分派方案 {plan}')
        total = re.fullmatch(r'([\d.]+)(亿|万)', cells[7])
        reported = round(float(total[1]) * (1e8 if total[2] == '亿' else 1e4)) if total else None
        rows.append(dict(date=day, notice=notice, period=period, plan=plan, reported_amount=reported,
                         cash_per_ten=float(cash[1]) if cash else 0,
                         shares_per_ten=sum(map(float, shares))))
    return rows


def fetch(code, asof, start=START):
    with requests.Session() as session:
        session.trust_env = False
        response = session.get(URL.format(code=code[:6]), timeout=(5, 16),
                               headers={'User-Agent': 'Mozilla/5.0', 'Referer':'https://basic.10jqka.com.cn/'})
        response.raise_for_status()
        return parse(response.content.decode('gb18030', 'replace'), code, asof, start)


def load(path, codes, asof, refresh, pending, *, totals=None):
    """主源和交叉核验缓存随快照一起发布。离线重放不发起网络请求。"""
    if refresh:
        with ThreadPoolExecutor(max_workers=4) as pool:
            companies = dict(zip(codes, pool.map(lambda code: fetch(code, asof), codes)))
        if path.is_file():
            previous = json.loads(gzip.decompress(path.read_bytes()))
            for code, rows in companies.items():
                known = {e['date'] for e in previous['companies'].get(code,[]) if e['date']<=asof}
                if known - {e['date'] for e in rows}:
                    raise ValueError(f'{code} 同花顺已实施分派缺行，停止覆盖')
        payload = dict(source=URL, start=START, asof=asof, companies=companies)
        if pending is not None:
            raw = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
            pending.append((path, gzip.compress(raw, mtime=0)))
    else:
        payload = json.loads(gzip.decompress(path.read_bytes()))
    if (payload.get('start') != START or payload.get('asof', '') < asof
            or not set(codes) <= set(payload.get('companies', {}))):
        raise ValueError('同花顺分红缓存日期或公司覆盖不足')
    companies = {}
    for code in codes:
        companies[code] = []
        for raw in payload['companies'][code]:
            if raw['date'] > asof:
                continue
            row = dict(raw)
            amount = row.pop('reported_amount', None)
            if totals is not None and amount is not None:
                totals[code, row['date']] = amount + totals.get((code, row['date']), 0)
            companies[code].append(row)
    return companies


def report_date(label):
    for suffix, end in [('年报', '12-31'), ('中报', '06-30'), ('三季报', '09-30'), ('一季报', '03-31')]:
        if label[4:] == suffix:
            return label[:4] + '-' + end
    return date.fromisoformat(label).isoformat()


def verify(code, events, rows):
    """同日可有多笔特别分红。按实施公告归集后核对，不按日期去重。"""
    from collections import defaultdict
    from decimal import Decimal

    def index(items):
        sums = defaultdict(lambda: [Decimal(0), Decimal(0)])
        periods = defaultdict(set)
        for day, period, cash, shares in items:
            sums[day][0] += Decimal(str(cash or 0))
            sums[day][1] += Decimal(str(shares or 0))
            periods[day].add(period)
        return sums, periods

    seen = set()
    reference = []
    notices = {e['date']: e.get('notice') for e in events}

    def primary():
        for e in events:
            day, period = e['date'], report_date(e['period'])
            if (day, period) in seen:
                raise ValueError(f'{code} {day} 同花顺分红记录重复')
            seen.add((day, period))
            yield day, period, e['cash_per_ten'], e['shares_per_ten']

    def evidence():
        known = {}
        for row in rows:
            if row.get('ASSIGN_PROGRESS') != '实施分配':
                continue
            day = str(row.get('EX_DIVIDEND_DATE') or '')[:10]
            period = str(row.get('REPORT_DATE') or '')[:10]
            cash, shares = row.get('PRETAX_BONUS_RMB') or 0, row.get('BONUS_IT_RATIO') or 0
            if not (cash or shares):
                continue
            if cash and not (row.get('TOTAL_SHARES') or 0) > 0:
                raise ValueError(f'{code} {day} 分红股本缺失')
            key = day, period
            if key in known:
                if known[key] != (cash, shares, row.get('TOTAL_SHARES')):
                    raise ValueError(f'{code} {day} 分派记录冲突')
                continue
            known[key] = cash, shares, row.get('TOTAL_SHARES')
            notice = str(row.get('NOTICE_DATE') or notices.get(day) or '')[:10]
            reference.append([code[:6], day, period, cash, row.get('TOTAL_SHARES'),
                              row.get('BONUS_IT_RATIO'), notice])
            yield day, period, cash, shares

    actual, periods = index(primary())
    expected, reports = index(evidence())
    for day in sorted(actual.keys() | expected.keys()):
        if actual.get(day) != expected.get(day) or not reports[day] <= periods[day]:
            raise ValueError(f'{code} {day} 同花顺分派与东财、实施公告不一致，'
                             f'每十股派现和送转分别为 {actual.get(day)}、{expected.get(day)}')
    return reference


def trailing_reference(records, asof):
    end = date.fromisoformat(asof)
    try:
        start = end.replace(year=end.year-1)
    except ValueError:
        start = end.replace(year=end.year-1, day=28)
    return sorted((r for r in records if start.isoformat() < r[1] <= asof), key=lambda r: r[:3])
