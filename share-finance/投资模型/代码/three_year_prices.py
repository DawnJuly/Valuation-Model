"""Replay 36-month adjusted-price forecasts with an expanding information set."""
import argparse
import csv
import json
import math
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from statistics import mean, median

import requests


PACKAGE = Path(__file__).resolve().parents[1]
DATA = PACKAGE / '数据'
QUOTE_FILE = DATA / '腾讯后复权月收盘.csv'
ENDPOINT = 'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get'


def month(day):
    return int(day[:4]) * 12 + int(day[5:7]) - 1


def read_json(name):
    return json.loads((DATA / name).read_text('utf8'))


def save_rows(path, headings, rows):
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', newline='', encoding='utf-8-sig') as stream:
        writer = csv.writer(stream)
        writer.writerow(headings)
        writer.writerows(rows)
    tmp.replace(path)


def fetch_quotes(code, asof):
    ticker, exchange = code.split('.')
    symbol = exchange.lower() + ticker
    last_month = date.fromisoformat(asof).replace(day=1) - timedelta(days=1)
    quotes = {}
    with requests.Session() as session:
        session.trust_env = False
        for interval, start, end, count in (
            ('month', '2016-01-01', last_month.isoformat(), 500),
            ('day', asof, asof, 10),
        ):
            param = f'{symbol},{interval},{start},{end},{count},hfq'
            response = session.get(ENDPOINT, params={'param': param}, timeout=25)
            response.raise_for_status()
            series = response.json()['data'][symbol]
            rows = series.get('hfq' + interval)
            if rows is None and interval in series:
                alternate = session.get(ENDPOINT, params={'param': param[:-3] + 'qfq'}, timeout=25)
                alternate.raise_for_status()
                shared = alternate.json()['data'][symbol].get(interval)
                if shared != series[interval]:
                    raise ValueError(f'{code} 前后复权公共序列不一致')
                rows = shared
            for row in rows or []:
                day, close = row[0], float(row[2])
                if start <= day <= end and math.isfinite(close) and close > 0:
                    quotes[day] = close
    if asof not in quotes or len(quotes) < 2:
        raise ValueError(f'{code} 后复权行情缺失')
    return [(code, day, value) for day, value in sorted(quotes.items())]


def signals(history, now, family):
    row = history[now]
    # Use positive multiples only. Revenue multiples are unavailable historically.
    index = {'净资产': 6, '周期': 6, '盈利': 5}.get(family)
    prior = [record[index] for m, record in history.items()
             if index and now - 60 <= m < now and record[index] and record[index] > 0]
    ratio = 1.0
    if index and len(prior) >= 12 and row[index] and row[index] > 0:
        ratio = min(2.0, max(0.5, median(prior) / row[index]))
    return ratio


def evaluate(data, profiles, quotes):
    histories = defaultdict(dict)
    for row in sorted(data['history'], key=lambda r: r[2]):
        if row[2] <= data['asof'] and row[9] and row[9] <= row[2]:
            histories[row[0]][month(row[2])] = row
    settled = defaultdict(list)
    backtest, predictions = [], []
    stocks = {s['code']: s for s in data['stocks']}
    months = sorted({m for rows in histories.values() for m in rows})
    for origin in months:
        for code, hist in histories.items():
            if origin not in hist:
                continue
            row = hist[origin]
            day, spot = row[2:4]
            adjusted = quotes[code].get(day)
            if adjusted is None or spot <= 0:
                continue
            track = stocks[code]['track']
            ratio = signals(hist, origin, profiles[track]['历史估值锚'])
            # Only completed outcomes strictly before the forecast month enter calibration.
            past = [r for r in settled[track] if r[0] < origin]
            drift = median(r[1] for r in past) if len(past) >= 12 else 1.0
            candidate = max(0.5, min(2.0, drift)) * math.sqrt(ratio)
            use_candidate = (len({r[0] for r in past}) >= 8 and
                             sum(r[2] for r in past) < sum(r[3] for r in past))
            multiple = candidate if use_candidate else 1.0
            forecast = spot * multiple
            if day == data['asof']:
                predictions.append((code, stocks[code]['name'], track, day, spot, adjusted,
                                    round(forecast, 4), round(adjusted * multiple, 4),
                                    '估值修正' if use_candidate else '平价基准'))
                continue
            # Score quarter-end origins. Partial months (including the live snapshot)
            # must never stand in for a completed target month.
            if int(day[5:7]) % 3 or origin + 36 >= month(data['asof']):
                continue
            target = next((d for d in quotes[code] if month(d) == origin + 36), None)
            if target is None:
                continue
            realized = spot * quotes[code][target] / adjusted
            candidate_error = abs(spot * candidate - realized)
            settled[track].append((origin + 36, realized / (spot * math.sqrt(ratio)),
                                   candidate_error, abs(spot - realized)))
            backtest.append((code, track, day, target, spot, forecast, realized,
                             abs(forecast - realized), abs(spot - realized), candidate_error,
                             adjusted * multiple, quotes[code][target],
                             abs(adjusted * multiple - quotes[code][target]),
                             abs(adjusted - quotes[code][target])))
    return backtest, predictions


def research_report(profiles, cases, live):
    lines = [
        '# 三年价格预测与赛道估值研究', '',
        f'预测起点为 {live[0][3]}，覆盖 {len(live)} 家公司。目标为三年后的腾讯后复权收盘价，遇休市取到期日之前最近的交易日。历史回放按季度末建仓，配对第 36 个月的月末收盘。', '',
        '每笔记录的预测误差取绝对值后等权平均。平价基准把起点后复权价作为预测值。为降低不同股票复权基数对比较的影响，逐笔表另列折合起点元的误差，即后复权误差乘起点实际收盘价、除以起点后复权价。', '',
        '旧版 2026-12-16.5 的企业中性价是当期估值。仓库没有同期发布、现已到期的旧版三年后复权股价预测。因此下表仅能检验相对平价基准的表现；旧版误差降至十分之一尚无可比证据。', '',
        '| 观察范围 | 公司季 | 模型后复权 MAE | 平价后复权 MAE | 模型 / 平价 |',
        '| --- | ---: | ---: | ---: | ---: |',
    ]
    def line(label, rows):
        model = mean(r[12] for r in rows)
        flat = mean(r[13] for r in rows)
        ratio = f'{model/flat:.3f}' if flat else '—'
        return f'| {label} | {len(rows)} | {model:.2f} | {flat:.2f} | {ratio} |'

    lines.append(line('全部', cases))
    last = max(int(r[3][:4]) for r in cases)
    lines.append(line(f'到期于 {last-1}–{last}', [r for r in cases if int(r[3][:4]) >= last-1]))
    lines.extend(['', '## 39 个赛道的研究口径与检验', '',
        '经营预测列列出逐项估值所需的业务数据，链接指向该赛道代表公司的披露。历史回放只使用当期可用的价格和有披露日期的历史倍数。正 PE 用于盈利型公司，正 PB 用于周期和净资产型公司，收入型公司缺少历史 PS，倍数修正取 1。', '',
        '候选目标等于起点价乘过去 60 个月有效倍数中位数与当前倍数之比的平方根，再乘本赛道已实现结果的中位校准系数。倍数比和校准系数均限于 0.5–2。至少有 8 个不同到期季度，且候选历史累计起点元误差低于平价，才启用候选。全部校准样本必须在预测月之前到期。', '',
        '| 赛道 | 财报驱动的估值设计 | 历史估值锚 | 经营披露样例 |', '| --- | --- | --- | --- |'])
    for name, profile in profiles.items():
        lines.append(f"| {name} | {profile['经营预测口径']} | {profile['历史估值锚']} | [{profile['披露样例']}]({profile['来源']}) |")
    lines.extend(['', '周期企业以中周期盈利为起点，并检验可采年限或维持性资本开支。银行和保险要处理监管资本及股东可分配收益。药品管线按适应证和研发阶段调整成功概率，收费公路按合同到期日处理剩余价值。[周期企业估值](https://pages.stern.nyu.edu/~adamodar/pdfiles/execs/val2day2022.pdf) · [金融企业估值](https://pages.stern.nyu.edu/~adamodar/pdfiles/papers/finfirm.pdf) · [临床阶段成功率](https://www.bio.org/clinical-development-success-rates-and-contributing-factors-2011-2020) · [特许经营安排](https://www.ifrs.org/issued-standards/list-of-standards/ifric-12-service-concession-arrangements/)', '',
        '## 逐赛道历史误差', '',
        '| 赛道 | 公司季 | 模型后复权 MAE | 平价后复权 MAE | 模型 / 平价 |',
        '| --- | ---: | ---: | ---: | ---: |'])
    for name in profiles:
        rows = [r for r in cases if r[1] == name]
        if rows:
            lines.append(line(name, rows))
    lines.extend(['', '样本取自今天仍在研究的公司，三年持有窗口相互重叠，财报历史值可能含后续追溯修订。这是按时间顺序回放的开发样本。筛选规则在查看首轮误差后加入，最近两年的数字也属于开发期结果。2026 年 12 月这一批预测在 2029 年 12 月到期后才能检验。', ''])
    (PACKAGE / '说明/三年预测检验.md').write_text('\n'.join(lines), encoding='utf8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch', action='store_true')
    args = parser.parse_args()
    data = read_json('model.json')
    profiles = {r['赛道']: r for r in read_json('三年预测赛道.json')}
    if args.fetch:
        with ThreadPoolExecutor(max_workers=5) as pool:
            groups = list(pool.map(lambda s: fetch_quotes(s['code'], data['asof']), data['stocks']))
        save_rows(QUOTE_FILE, ('代码', '日期', '后复权收盘'), (r for group in groups for r in group))
    quotes = defaultdict(dict)
    with QUOTE_FILE.open(encoding='utf-8-sig') as stream:
        for code, day, close in list(csv.reader(stream))[1:]:
            quotes[code][day] = float(close)
    cases, live = evaluate(data, profiles, quotes)
    if len(live) != len(data['stocks']) or not cases:
        raise ValueError(f'三年预测覆盖不足，当前预测 {len(live)}，历史样本 {len(cases)}')
    research_report(profiles, cases, live)
    save_rows(DATA / '三年价格回测.csv', ('代码','赛道','起点','终点','起点价','预测折合起点元','实际折合起点元','模型绝对误差','平价基准绝对误差','持续采用估值修正的误差','预测后复权价','实际后复权价','模型后复权绝对误差','平价后复权绝对误差'), cases)
    save_rows(DATA / '三年价格预测.csv', ('代码','公司','赛道','起点','起点收盘','起点后复权价','三年目标折合起点元','三年目标后复权价','采用方法'), live)
    for title, sample in [('全窗口', cases), ('最近两个已实现目标年份', [r for r in cases if int(r[3][:4]) >= int(data['asof'][:4])-1])]:
        new, flat = (mean(r[i] for r in sample) for i in (7, 8))
        print(f'{title} {len(sample)} 个公司季，模型 MAE {new:.4f} 元，平价基准 {flat:.4f} 元，比值 {new/flat:.4f}')
        new, flat = (mean(r[i] for r in sample) for i in (12, 13))
        print(f'后复权序列 MAE {new:.4f}，平价基准 {flat:.4f}，比值 {new/flat:.4f}')


if __name__ == '__main__':
    main()
