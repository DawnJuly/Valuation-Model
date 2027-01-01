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


def parse(html, code, asof, start=START, *, proposals=None):
    soup = BeautifulSoup(html, 'lxml')
    if not soup.title or code[:6] not in soup.title.get_text() or 'A股除权除息日' not in soup.get_text():
        raise ValueError(f'{code} 同花顺分红表缺失或证券不符')
    rows = []
    for tr in soup.select('tr'):
        cells = [td.get_text(' ', strip=True) for td in tr.select('td')]
        if (proposals is not None and len(cells)>=9 and re.match(r'^\d{4}(年报|中报|一季报|三季报)',cells[0])
                and cells[8] in ('董事会预案','股东大会预案','股东大会通过','实施方案')
                and (cells[6]=='--' or cells[6]>asof) and '派' in cells[4] and '不派' not in cells[4]):
            known = [d for d in cells[1:4] if re.fullmatch(r'\d{4}-\d{2}-\d{2}',d) and start<=d<=asof]
            if known and not any(d>asof and d!='--' for d in cells[1:4]):
                entry = dict(period=cells[0],notice=max(known),plan=cells[4],amount=cells[7],status=cells[8])
                if entry not in proposals:
                    proposals.append(entry)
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


def fetch(code, asof, start=START, *, proposals=None):
    with requests.Session() as session:
        session.trust_env = False
        response = session.get(URL.format(code=code[:6]), timeout=(5, 16),
                               headers={'User-Agent': 'Mozilla/5.0', 'Referer':'https://basic.10jqka.com.cn/'})
        response.raise_for_status()
        return parse(response.content.decode('gb18030', 'replace'), code, asof, start, proposals=proposals)


def load(path, codes, asof, refresh, pending, *, totals=None, proposals=None):
    """主源和交叉核验缓存随快照一起发布。离线重放不发起网络请求。"""
    if refresh:
        plans = {code:[] for code in codes}
        def download(code):
            return fetch(code, asof, proposals=plans[code]) if proposals is not None else fetch(code, asof)
        with ThreadPoolExecutor(max_workers=4) as pool:
            companies = dict(zip(codes, pool.map(download, codes)))
        if path.is_file():
            previous = json.loads(gzip.decompress(path.read_bytes()))
            for code, rows in companies.items():
                known = {(e['date'], e['period']) for e in previous['companies'].get(code,[]) if e['date']<=asof}
                if known - {(e['date'], e['period']) for e in rows}:
                    raise ValueError(f'{code} 同花顺已实施分派缺行，停止覆盖')
        payload = dict(source=URL, start=START, asof=asof, companies=companies, proposals=plans)
        if pending is not None:
            raw = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
            pending.append((path, gzip.compress(raw, mtime=0)))
    else:
        payload = json.loads(gzip.decompress(path.read_bytes()))
    if (payload.get('start') != START or payload.get('asof', '') < asof
            or not set(codes) <= set(payload.get('companies', {}))):
        raise ValueError('同花顺分红缓存日期或公司覆盖不足')
    if proposals is not None and payload['asof']==asof:
        proposals.update(payload.get('proposals',{}))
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

    rows = list(rows)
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

    primary_rows, secondary_rows = list(primary()), list(evidence())
    actual, periods = index(primary_rows)
    expected, reports = index(secondary_rows)
    # 只有可追溯的合并实施公告允许把特别股息和常规股息合并核对。
    combined = {str(r['EX_DIVIDEND_DATE'])[:10] for r in rows if r.get('COMBINED_NOTICE')}
    by_period = {(d, p): (c, s) for d, p, c, s in primary_rows if d not in combined}
    for day, period, cash, shares in secondary_rows:
        if day not in combined and by_period.get((day, period)) != (cash, shares):
            raise ValueError(f'{code} {day} {period} 同花顺分派与东财、实施公告不一致')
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
