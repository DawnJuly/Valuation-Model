"""Collect public Tonghuashun price, dividend and comparable-profit inputs."""

import argparse
import concurrent.futures
import json
import re
import threading
import time
from datetime import date, timedelta
from pathlib import Path

import requests
from bs4 import BeautifulSoup

PRICE = 'https://d.10jqka.com.cn/v6/line/hs_{code}/{period}/{page}.js'
DIVIDEND = 'https://basic.10jqka.com.cn/{code}/bonus.html'
EQUITY = 'https://basic.10jqka.com.cn/{code}/equity.html'
FINANCE = 'https://basic.10jqka.com.cn/basicapi/finance/index/v1/app_data/'
SESSION = threading.local()


def request(url, *, direct, params=None):
    if not hasattr(SESSION, 'client'):
        SESSION.client = requests.Session()
        SESSION.client.trust_env = not direct
        SESSION.client.headers.update({
            'User-Agent': 'Mozilla/5.0',
            'Referer': 'https://stockpage.10jqka.com.cn/',
        })
    for attempt in range(2):
        try:
            response = SESSION.client.get(url, params=params, timeout=(5, 10))
            if response.ok:
                return response
            if response.status_code in (403, 404):
                break
        except requests.RequestException:
            pass
        time.sleep(.15 * (attempt + 1))
    return None


def prices(code, period, page, direct):
    response = request(PRICE.format(code=code, period=period, page=page), direct=direct)
    if response is None:
        return {}
    match = re.fullmatch(r'quotebridge_v6_line_\w+\s*\((.*)\);?\s*', response.text, re.S)
    if not match:
        return {}
    rows = json.loads(match[1]).get('data', '').split(';')
    result = {}
    for row in rows:
        fields = row.split(',')
        if len(fields) >= 5 and re.fullmatch(r'\d{8}', fields[0]):
            result[fields[0]] = float(fields[4])
    return result


def latest_and_history(code, days, direct):
    yearly = {}
    current_year = days[-1][:4]
    current = prices(code, '00', current_year, direct)
    if days[-1] not in current:
        current.update(prices(code, '00', 'last', direct))
    yearly.update(current)
    remaining = [d for d in days if d not in yearly and d[:4] < current_year]
    if remaining:
        yearly.update(prices(code, '20', 'last', direct))
    for year in sorted({d[:4] for d in remaining if d not in yearly}):
        yearly.update(prices(code, '00', year, direct))
    return {day: yearly[day] for day in days if yearly.get(day, 0) > 0}


def dividend_rows(code, direct, start, end):
    response = request(DIVIDEND.format(code=code), direct=direct)
    if response is None:
        return None
    document = BeautifulSoup(response.content.decode('gb18030', errors='replace'), 'html.parser')
    for table in document.find_all('table'):
        rows = [[cell.get_text(' ', strip=True) for cell in row.find_all(['th', 'td'])]
                for row in table.find_all('tr')]
        if not rows or 'A股除权除息日' not in rows[0]:
            continue
        columns = {label: rows[0].index(label) for label in
                   ('报告期', '实施公告日', '分红方案说明', 'A股除权除息日', '方案进度')}
        events = []
        for row in rows[1:]:
            if len(row) <= max(columns.values()):
                continue
            period, notice, plan, day, progress = (row[i] for i in columns.values())
            if progress != '实施方案' or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day) or not start <= day <= end:
                continue
            cash = re.search(r'派(?:发现金红利)?\s*(\d+(?:\.\d+)?)\s*元', plan)
            distribution = sum(float(x) for x in re.findall(r'(?:送|转增|转)\s*(\d+(?:\.\d+)?)\s*股', plan))
            if not cash and not distribution:
                return None
            events.append({'date': day, 'notice': notice, 'period': period, 'plan': plan,
                           'cash_per_ten': float(cash[1]) if cash else 0, 'shares_per_ten': distribution})
        return events
    return None


def peer_profits(symbol, direct):
    code, market = symbol.split('.')
    response = request(FINANCE, direct=direct, params={
        'code': code, 'market': {'SH': 17, 'SZ': 33, 'BJ': 151}[market],
        'id': 'client_stock_benefit', 'type': 'stock', 'page': 1, 'size': 16, 'period': 0,
    })
    if response is None:
        return {}
    payload = response.json()
    fields = (payload.get('data') or {}).get('data', [])
    amounts = {}
    for row in fields:
        raw = row.get('index_list', {}).get('index_deduct_holder_net_profit', {}).get('value')
        if raw not in (None, '', '--', '-'):
            amounts[row['date']] = float(raw)
    return amounts


def share_history(code, direct):
    response = request(EQUITY.format(code=code), direct=direct)
    if response is None:
        return {}
    document = BeautifulSoup(response.content.decode('gb18030', errors='replace'), 'html.parser')
    result = {}

    def shares(raw):
        match = re.fullmatch(r'([\d,.]+)\s*([亿万]?)', raw)
        return float(match[1].replace(',', '')) * {'亿':1e8, '万':1e4, '':1}[match[2]] if match else None

    for table in document.find_all('table'):
        rows = [[cell.get_text(' ', strip=True) for cell in row.find_all(['th','td'])]
                for row in table.find_all('tr')]
        if not rows or not rows[0]:
            continue
        if rows[0][0] == '股份构成':
            totals = next((r for r in rows[1:] if r and r[0] == '总股本(股)'), ())
            result.update({day: shares(raw) for day, raw in zip(rows[0][1:], totals[1:]) if shares(raw)})
        elif rows[0][0] == '变动日期':
            column = next((i for i, label in enumerate(rows[0]) if label.startswith('变动后') and '总股本' in label), None)
            if column is not None:
                result.update({r[0]:shares(r[column]) for r in rows[1:] if len(r)>column and shares(r[column])})
    return {day: value for day, value in sorted(result.items()) if re.fullmatch(r'\d{4}-\d{2}-\d{2}', day)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--asof', type=date.fromisoformat, help='行情交易日，默认使用快照日期')
    parser.add_argument('--threads', type=int, default=6, choices=range(1, 9))
    parser.add_argument('--direct', action='store_true')
    args = parser.parse_args()
    model = json.loads(args.snapshot.read_text(encoding='utf-8'))
    cutoff = args.asof or date.fromisoformat(model['asof'])
    asof=cutoff.isoformat()
    start = date(cutoff.year-1, cutoff.month, min(28, cutoff.day)) if cutoff.month == 2 and cutoff.day == 29 else cutoff.replace(year=cutoff.year-1)
    start = (start + timedelta(days=1)).isoformat()
    symbols = [stock['code'] for stock in model['stocks']]
    history_days = {symbol: {asof.replace('-', '')} for symbol in symbols}
    for symbol, _, day, *_ in model['history']:
        if day<asof:
            history_days[symbol].add(day.replace('-', ''))
    outsiders = sorted({lead[side][0] for lead in model['leaders'].values() for side in ('first', 'second')} - set(symbols))
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.threads) as pool:
        div_tasks = {s:pool.submit(dividend_rows, s[:6], args.direct, start, asof) for s in symbols}
        peer_tasks = {s:pool.submit(peer_profits, s, args.direct) for s in outsiders if s}
        share_tasks = {s:pool.submit(share_history, s[:6], args.direct) for s in symbols}
        price_tasks = {s:pool.submit(latest_and_history, s[:6], sorted(history_days[s]), args.direct) for s in symbols}
        dividends = {key: val.result() for key, val in div_tasks.items()}
        peer = {key: val.result() for key, val in peer_tasks.items()}
        shares = {key: val.result() for key, val in share_tasks.items()}
        print(f'Dividends {sum(v is not None for v in dividends.values())}/{len(dividends)}, peers {sum(bool(v) for v in peer.values())}/{len(peer)}',flush=True)
        price = {key: val.result() for key, val in price_tasks.items()}
    data = {'asof':asof, 'prices':price, 'dividends':dividends, 'peers':peer, 'shares':shares}
    args.output.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    print(f'Price: {sum(asof.replace("-","") in v for v in price.values())}/{len(price)} same-day, {sum(map(len, price.values()))} observations.')


if __name__ == '__main__':
    main()
