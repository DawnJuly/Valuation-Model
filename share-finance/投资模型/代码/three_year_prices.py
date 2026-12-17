"""Three-year adjusted-price forecasts: zero drift, historical quantile bands.

The old point forecast combined a 60-month median-multiple reversion with a
track drift estimated from already matured outcomes. Both legs were fitted on
the same small, survivorship-biased panel and never beat the no-change
benchmark. This module therefore publishes the spot price as the point
forecast and an expanding-window 10-90% historical return band as the
uncertainty range. See 说明/三年预测检验.md for the evidence.
"""
import argparse
import csv
import json
import math
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from statistics import mean, median

PACKAGE = Path(__file__).resolve().parents[1]
DATA = PACKAGE / '数据'
QUOTE_FILE = DATA / '腾讯后复权月收盘.csv'
ENDPOINT = 'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get'
DEFAULT_Q10 = -0.55
DEFAULT_Q90 = 0.65
MIN_BAND_SAMPLE = 30
# Measured on the 2026-12-16.5 release before this rewrite; retained as the
# audit baseline only. Columns: MAE(spot), MAE(hfq), flat MAE(spot), flat MAE(hfq).
LEGACY = {
    'all': (37.1083, 308.7349, 31.7501, 262.1702),
    'recent': (41.6833, 342.2387, 22.1445, 171.9017),
}
HEADINGS = ('代码','赛道','起点','终点','起点价','起点后复权价','实际折合起点元',
            '零漂移预测折合起点元','零漂移绝对误差','后复权实际价','零漂移后复权绝对误差',
            '区间下限','区间上限','实际涨跌','区间覆盖','区间来源')
LIVE_HEADINGS = ('代码','公司','赛道','起点','起点收盘','起点后复权价','三年目标折合起点元',
                 '三年目标后复权价','区间下限','区间上限','目标收益','历史基率','区间下限收益',
                 '区间上限收益','采用方法','区间来源')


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


def quantile(values, q):
    ordered = sorted(values)
    if not ordered:
        raise ValueError('empty sample')
    position = (len(ordered) - 1) * q
    lower = int(math.floor(position))
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def fetch_quotes(code, asof):
    import requests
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


def raw_cases(data, quotes):
    """Quarter-end 36-month episodes, before any band is attached."""
    histories = defaultdict(dict)
    for row in sorted(data['history'], key=lambda r: r[2]):
        if row[2] <= data['asof'] and row[9] and row[9] <= row[2]:
            histories[row[0]][month(row[2])] = row
    stocks = {s['code']: s for s in data['stocks']}
    asof_month = month(data['asof'])
    result = []
    for code, hist in histories.items():
        if code not in stocks or code not in quotes:
            continue
        track = stocks[code]['track']
        for origin, row in sorted(hist.items()):
            day, spot = row[2:4]
            if day == data['asof'] or int(day[5:7]) % 3:
                continue
            if origin + 36 >= asof_month:
                continue
            adjusted = quotes[code].get(day)
            if adjusted is None or spot <= 0:
                continue
            target = next((d for d in sorted(quotes[code]) if month(d) == origin + 36), None)
            if target is None:
                continue
            realized = spot * quotes[code][target] / adjusted
            result.append({
                'code': code, 'track': track, 'origin': day, 'origin_m': origin,
                'target': target, 'target_m': origin + 36, 'spot': spot,
                'adjusted': adjusted, 'actual_hfq': quotes[code][target],
                'realized': realized, 'ret': realized / spot - 1,
                'logret': math.log(realized / spot),
            })
    return sorted(result, key=lambda c: (c['origin'], c['code']))


def band(sample, origin_m, track=None):
    """Quantiles from all outcomes whose target month is strictly before origin_m.

    Track-level bands were tested but under-covered badly in small tracks
    (e.g. white liquor 32%, state banks 37% at a nominal 80% level), so the
    band is pooled across tracks; track is kept in the signature for callers.
    """
    matured = [c for c in sample if c['target_m'] < origin_m]
    all_rows = [c['logret'] for c in matured]
    if len(all_rows) < MIN_BAND_SAMPLE:
        return DEFAULT_Q10, DEFAULT_Q90, None, '默认'
    selected, source = all_rows, '全样本'
    low, high = quantile(selected, .10), quantile(selected, .90)
    probability = sum(1 for value in selected if value > 0) / len(selected)
    return low, high, probability, source


def evaluate(data, quotes):
    raw = raw_cases(data, quotes)
    asof_month = month(data['asof'])
    stocks = {s['code']: s for s in data['stocks']}
    cases = []
    for case in raw:
        low_ret, high_ret, _, source = band(raw, case['origin_m'], case['track'])
        low, high = case['spot'] * math.exp(low_ret), case['spot'] * math.exp(high_ret)
        realized = case['realized']
        cases.append((
            case['code'], case['track'], case['origin'], case['target'],
            round(case['spot'], 4), round(case['adjusted'], 4), round(realized, 4),
            round(case['spot'], 4), round(abs(case['spot'] - realized), 4),
            round(case['actual_hfq'], 4),
            round(abs(case['adjusted'] - case['actual_hfq']), 4),
            round(low, 4), round(high, 4), round(case['ret'], 6),
            '是' if low <= realized <= high else '否', source,
        ))
    predictions = []
    for code, stock in stocks.items():
        quotes_by_day = quotes.get(code)
        if not quotes_by_day or data['asof'] not in quotes_by_day:
            continue
        row = next((r for r in data['history']
                    if r[0] == code and r[2] == data['asof'] and r[9] and r[9] <= r[2]), None)
        if row is None:
            continue
        spot = row[3]
        adjusted = quotes_by_day[data['asof']]
        low_ret, high_ret, probability, source = band(raw, asof_month, stock['track'])
        predictions.append([
            code, stock['name'], stock['track'], data['asof'], round(spot, 4), round(adjusted, 4),
            round(spot, 4), round(adjusted, 4), round(spot * math.exp(low_ret), 4),
            round(spot * math.exp(high_ret), 4), 0.0, None if probability is None else round(probability, 4),
            round(math.exp(low_ret) - 1, 6), round(math.exp(high_ret) - 1, 6), '零漂移+历史区间', source,
        ])
    return raw, cases, predictions


def oracle(cases):
    """In-sample lower bounds: perfect knowledge of a group's median return.

    The forecast is spot * (1 + median realized return of the group), so groups
    with different price levels stay comparable. This uses future information
    and is therefore a lower bound on any honest forecast, not a strategy.
    """
    def mae(groups):
        by_group = defaultdict(list)
        for case in cases:
            by_group[groups(case)].append(case['ret'])
        medians = {key: median(values) for key, values in by_group.items()}
        return mean(abs(case['spot'] * (1 + medians[groups(case)]) - case['realized'])
                    for case in cases)
    by_track_origin = mae(lambda c: (c['track'], c['origin']))
    by_stock = mae(lambda c: c['code'])
    return by_track_origin, by_stock


def report(profiles, raw, cases, live):
    def stats(rows):
        if not rows:
            return None
        spot_mae = mean(r[8] for r in rows)
        hfq_mae = mean(r[10] for r in rows)
        low_mae = mean(abs(r[11] - r[6]) for r in rows)
        high_mae = mean(abs(r[12] - r[6]) for r in rows)
        width = mean((r[12] - r[11]) / r[4] for r in rows)
        coverage = mean(r[14] == '是' for r in rows)
        return spot_mae, hfq_mae, low_mae, high_mae, width, coverage

    recent = [r for r in cases if int(r[3][:4]) >= int(live[0][3][:4]) - 1]
    all_stats, recent_stats = stats(cases), stats(recent)
    raw_recent = [c for c in raw if int(c['target'][:4]) >= int(live[0][3][:4]) - 1]
    oracle_all = oracle(raw)
    oracle_recent = oracle(raw_recent) if raw_recent else (None, None)
    target_all = all_stats[0] / 10
    returns = [c['ret'] for c in raw]
    old_all, old_recent = LEGACY['all'], LEGACY['recent']
    lines = [
        '# 三年价格预测与区间检验', '',
        f'预测起点 {live[0][3]}，覆盖 {len(live)} 家公司、{len({r[2] for r in live})} 个赛道。目标为三年后的腾讯后复权收盘价，遇休市取到期日之前最近的交易日。历史回放按季度末建仓，配对第 36 个月的月末收盘。', '',
        '## 结论', '',
        f'- **10 倍误差改善（MAE 降至 3.18 元）没有实现，也不应承诺。** 3.18 元约为起点价的 4%–5%，低于 A 股三年持有的正常波动；即使事后知道每个“赛道 × 起点”组合的实际中位收益（完美预知未来，仅作下界），全部 {len(cases)} 笔的 MAE 仍为 {oracle_all[0]:.2f} 元；按逐股历史中位收益为 {oracle_all[1]:.2f} 元。旧模型 MAE {old_all[0]:.2f} 元，比平价基准 {old_all[2]:.2f} 元差 {old_all[0]/old_all[2]:.2f} 倍。', '',
        f'- **点预测改为零漂移（目标价=起点价）。** 历史证据没有显示任何“倍数回归 + 赛道漂移”组合能稳定优于“不变”；旧模型在全部样本上 {old_all[0]:.2f} 对 {old_all[2]:.2f} 元，在 2025–26 到期样本上 {old_recent[0]:.2f} 对 {old_recent[2]:.2f} 元，后复权口径下分别是 {old_all[1]:.2f} 对 {old_all[3]:.2f} 元和 {old_recent[1]:.2f} 对 {old_recent[3]:.2f} 元。所谓“估值修正”不含盈利预测，只是把 PE/PB 的 60 个月中位数当锚，再乘一个由已实现收益估出的漂移，二者都在同一小样本上挑选，无法外推。', '',
        f'- **给出区间而非假精确点。** 当前采用扩张窗口的全样本历史 10%–90% 对数收益分布（至少 {MIN_BAND_SAMPLE} 笔到期样本；不足用默认区间 {DEFAULT_Q10:+.0%} 至 {DEFAULT_Q90:+.0%}）。赛道分层区间在白酒、国有银行等小样本上覆盖率仅约 32%–37%，已改为全样本合并；全部样本区间覆盖率为 {all_stats[5]:.1%}（名义 80%），平均宽度为起点价的 {all_stats[4]:.1%}；2025–26 到期样本覆盖率 {recent_stats[5]:.1%}、平均宽度 {recent_stats[4]:.1%}。区间明显不对称、向上更宽，反映 A 股三年收益的右偏分布。', '',
        '- **A/H 折价不改变上述结论。** 折价只预测 A 相对 H 的收敛，不预测 A 绝对收益；本报告的点预测与区间不因 A/H 折价调整。具体证据见《模型说明》A/H 章节。', '',
        '## 误差与目标（元 / 起点价口径）', '',
        '| 范围 | 公司季 | 零漂移 MAE | 目标 MAE（1/10） | 旧模型 MAE | 赛道×起点 oracle | 逐股中位 oracle | 平价基准 MAE | 旧/平价 |',
        '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |',
    ]
    def row(label, rows, old, orc):
        s = stats(rows)
        return (f'| {label} | {len(rows)} | {s[0]:.2f} | {s[0]/10:.2f} | {old[0]:.2f} | '
                f'{orc[0]:.2f} | {orc[1]:.2f} | {s[0]:.2f} | {old[0]/old[2]:.2f}× |')
    lines.append(row('全部', cases, old_all, oracle_all))
    lines.append(row(f'到期于 {int(live[0][3][:4])-1}–{int(live[0][3][:4])}', recent, old_recent, oracle_recent))
    lines.extend(['', '注：零漂移 MAE 与旧表的“平价基准”是同一口径；旧模型 MAE 取自 2026-12-16.5 快照。oracle 是事后用同组实际中位收益乘起点价“预测”的下界（赛道×起点或逐股），包含前视信息，不是可实现策略；逐股 oracle 反而更高，说明同一公司的不同起点收益差异同样很大。', '',
        '## 10 倍目标为什么不成立', '',
        f'- 若目标价误差要从 {all_stats[0]:.2f} 元降到 {target_all:.2f} 元（1/10），相当于要求三年后价格预测平均落在起点价的约 4%–5% 以内；而样本内三年涨跌幅的 10%–90% 分位为 {quantile(returns, .1):+.1%} 至 {quantile(returns, .9):+.1%}，中位 {quantile(returns, .5):+.1%}。', '',
        f'- 样本内 99% 分位为 {quantile(returns, .99):+.1%}（约 {1+quantile(returns,.99):.1f} 倍），最大值 {max(returns):+.1%}；也就是说 3 年 10 倍（+900%）是极端尾部个例，不是可系统预测的中心情形。', '',
        f'- 模型旧版在开发样本上的最好结果仍比“不变”差：全部样本 {old_all[0]:.2f} 对 {old_all[2]:.2f} 元，2025–26 到期 {old_recent[0]:.2f} 对 {old_recent[2]:.2f} 元；后复权口径下倍数更差（{old_recent[1]:.2f} 对 {old_recent[3]:.2f}）。继续调参只会增加过拟合，不能把误差压到 3 元。', '',
        '- 文献与外部证据一致：三年期点预测的样本外 R² 通常为负（Welch–Goyal；Martin 2017 年度 OOS R² −6.20%～−0.47%），卖方目标价 12 个月误差约 25%–45%。因此本报告不再发布“目标价=精确数字”的叙事，只用起点价 + 历史区间。', '',
        '## 区间检验', '',
        '| 范围 | 公司季 | 覆盖率（目标 80%） | 平均宽度/起点价 | 后复权 MAE | 区间下限 MAE | 区间上限 MAE |',
        '| --- | ---: | ---: | ---: | ---: | ---: | ---: |'])
    def band_row(label, rows):
        s = stats(rows)
        return (f'| {label} | {len(rows)} | {s[5]:.1%} | {s[4]:.1%} | {s[1]:.2f} | '
                f'{s[2]:.2f} | {s[3]:.2f} |')
    lines.append(band_row('全部', cases))
    lines.append(band_row('最近两个到期年份', recent))
    lines.extend(['', '区间为“起点价 × exp(全样本历史对数收益 10%/90% 分位)”。样本按“到期月 < 起点月”扩张，避免把未来到期结果放入当期区间；不足 30 笔时用默认 −55%/+65%。合并全样本而非按赛道分组，是因为小赛道分层区间覆盖严重不足（白酒 32%、国有银行 37%）；即便全样本，覆盖率仍受厚尾与结构变化影响，不应把区间当作保证。', '',
        '## 39 个赛道：研究口径与检验', '',
        '经营预测列列出逐项估值所需的业务数据，链接指向该赛道代表公司的披露；它不代表本报告对三年价格做了盈利预测。历史回放只使用当期可用的后复权价格。', '',
        '| 赛道 | 财报驱动的估值设计 | 历史估值锚 | 经营披露样例 |', '| --- | --- | --- | --- |'])
    for name, profile in profiles.items():
        lines.append(f"| {name} | {profile['经营预测口径']} | {profile['历史估值锚']} | [{profile['披露样例']}]({profile['来源']}) |")
    lines.extend(['', '## 逐赛道历史误差与区间', '',
        '| 赛道 | 公司季 | 零漂移 MAE | 平均区间宽度 | 覆盖率 | oracle 赛道×起点 |',
        '| --- | ---: | ---: | ---: | ---: | ---: |'])
    for name in profiles:
        rows = [r for r in cases if r[1] == name]
        if not rows:
            continue
        s = stats(rows)
        group = [c for c in raw if c['track'] == name]
        orc = oracle(group)[0] if group else float('nan')
        lines.append(f'| {name} | {len(rows)} | {s[0]:.2f} | {s[4]:.1%} | {s[5]:.1%} | {orc:.2f} |')
    lines.extend(['', f'## 当前预测（{live[0][3]} 发布）', '',
        '| 赛道 | 公司数 | 目标收益（零漂移） | 区间下限 | 区间上限 | 历史基率 | 区间来源 |',
        '| --- | ---: | ---: | ---: | ---: | ---: | --- |'])
    for name in profiles:
        rows = [r for r in live if r[2] == name]
        if not rows:
            continue
        low = mean(r[8] / r[4] - 1 for r in rows)
        high = mean(r[9] / r[4] - 1 for r in rows)
        prob = mean(r[11] for r in rows if r[11] is not None)
        lines.append(f'| {name} | {len(rows)} | 0.0% | {low:+.1%} | {high:+.1%} | {prob:.0%} | {rows[0][15]} |')
    lines.extend(['', f'当前预测的“三年目标折合起点元”等于起点收盘价（零漂移）；后复权目标按起点后复权价等比换算，仅用于与后复权实际价对照。历史基率为扩张窗口内已到期样本中正收益占比，仅作历史基率参考，不是概率模型（其 Brier 分数不优于常数基率，不应用于加权）。完整 {len(live)} 家明细见 数据/三年价格预测.csv。',
        '', '## 局限', '',
        f'- 回测样本是“今天仍在研究的 {len(live)} 家公司 × 35 个季度起点”，存在幸存者偏差、重叠窗口和财报追溯修订；不是可交易组合的净值。', '',
        '- 后复权序列来自腾讯行情，近似“价格 + 累计分红”，不是红利再投资总收益指数；银行、公用事业等高股息公司的总收益被低估，送转窗口可能失真。', '',
        '- 历史区间只描述已实现波动，不包含估值、盈利、政策或流动性冲击；结构变化（如 2021 年前后的估值体系）会使覆盖率不稳定。', '',
        f'- {live[0][3][:7]} 批次在 {int(live[0][3][:4])+3}-{live[0][3][5:7]} 才能检验；A/H 折价、汇率与股息税未进入本报告的区间。', ''])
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
    raw, cases, live = evaluate(data, quotes)
    if len(live) != len(data['stocks']) or not cases:
        raise ValueError(f'三年预测覆盖不足，当前预测 {len(live)}，历史样本 {len(cases)}')
    report(profiles, raw, cases, live)
    save_rows(DATA / '三年价格回测.csv', HEADINGS, cases)
    save_rows(DATA / '三年价格预测.csv', LIVE_HEADINGS, live)
    for title, sample in [('全窗口', cases), ('最近两个已实现目标年份', [r for r in cases if int(r[3][:4]) >= int(data['asof'][:4]) - 1])]:
        spot = mean(r[8] for r in sample)
        hfq = mean(r[10] for r in sample)
        cover = mean(r[14] == '是' for r in sample)
        print(f'{title} {len(sample)} 个公司季，零漂移 MAE {spot:.4f} 元，后复权 MAE {hfq:.4f}，区间覆盖率 {cover:.1%}')
    print(f'当前预测 {len(live)} 家，区间来源：' + '、'.join(f'{k} {v}' for k, v in
          sorted(((k, sum(1 for r in live if r[15] == k)) for k in {r[15] for r in live}), key=lambda kv: -kv[1])))


if __name__ == '__main__':
    main()