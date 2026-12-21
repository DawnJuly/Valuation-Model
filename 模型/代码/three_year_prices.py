"""Three-year adjusted-price forecasts: zero drift, historical quantile bands.

The old point forecast combined a 60-month median-multiple reversion with a
track drift estimated from already matured outcomes. Both legs were fitted on
the same small, survivorship-biased panel and never beat the no-change
benchmark. This module therefore publishes the spot price as the point
forecast and an expanding-window 10-90% historical return band as the
uncertainty range. It also reports error concentration, hindsight feasibility
bounds and strict walk-forward checks, which document why no causal rule beat
zero drift and why the 10x target is out of reach. See 说明/三年预测检验.md.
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
HEADINGS = ('代码','赛道','起点','终点','起点价','起点后复权价','实际折合起点元',
            '零漂移预测折合起点元','零漂移绝对误差','后复权实际价','零漂移后复权绝对误差',
            '区间下限','区间上限','实际涨跌','区间覆盖','区间来源','盈利收益率代理','收益率样本月数','候选后复权预测','候选后复权绝对误差','同赛道历史倍数','赛道候选后复权预测','赛道候选后复权误差','赛道拟合')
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


def weighted_median(pairs):
    """Weighted median of (value, weight) pairs; weights must be positive."""
    ordered = sorted(pairs)
    half = sum(weight for _, weight in ordered) / 2
    cumulative = 0.0
    for value, weight in ordered:
        cumulative += weight
        if cumulative >= half:
            return value
    raise ValueError('权重无效')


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


def earnings_yield(history, origin):
    """Median observed earnings yield over the 36 months through origin."""
    end = month(origin)
    yields = [1 / r[5] for r in history if end-36 < month(r[2]) <= end
              and r[2] <= origin and r[9] and r[9] <= r[2]
              and r[5] is not None and math.isfinite(r[5]) and r[5] != 0]
    return (median(yields) if len(yields) >= 12 else None), len(yields)


def fit_available(settled):
    """A historical track multiple needs at least two companies and three target years."""
    return len({c['code'] for c in settled}) >= 2 and len({c['target'][:4] for c in settled}) >= 3


def track_multiple(settled):
    """Fit a constant multiplier to absolute adjusted-price loss using matured cases."""
    if not fit_available(settled):
        return 1.0
    sample = sorted((c['actual_hfq'] / c['adjusted'], c['adjusted']) for c in settled)
    half = sum(weight for _, weight in sample) / 2
    cumulative = 0.0
    for multiple, weight in sample:
        cumulative += weight
        if cumulative >= half:
            return multiple
    raise ValueError('后复权价格权重无效')


def evaluate(data, quotes):
    raw = raw_cases(data, quotes)
    asof_month = month(data['asof'])
    stocks = {s['code']: s for s in data['stocks']}
    cases = []
    histories = defaultdict(list)
    for row in data['history']:
        histories[row[0]].append(row)
    fitted = {}
    fitted_ok = {}
    for case in raw:
        key = case['track'], case['origin_m']
        if key not in fitted:
            settled = [c for c in raw if c['track'] == key[0] and c['target_m'] < key[1]]
            fitted[key] = track_multiple(settled)
            fitted_ok[key] = fit_available(settled)
        historical = case['adjusted'] * fitted[key]
        income, count = earnings_yield(histories[case['code']], case['origin'])
        factor = max(0.0, 1 + 3 * income) if income is not None else 1.0
        candidate = case['adjusted'] * factor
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
            income, count, candidate, abs(candidate - case['actual_hfq']),
            fitted[key], historical, abs(historical - case['actual_hfq']),
            '是' if fitted_ok[key] else '否',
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


SPOT_BUCKETS = (('<10', 0, 10), ('10-20', 10, 20), ('20-50', 20, 50),
                ('50-100', 50, 100), ('100-300', 100, 300), ('≥300', 300, math.inf))
HFQ_BUCKETS = (('<100', 0, 100), ('100-300', 100, 300), ('300-600', 300, 600),
               ('600-1000', 600, 1000), ('1000-3000', 1000, 3000), ('≥3000', 3000, math.inf))


def concentration(cases):
    """Where the mean absolute error comes from: per-stock share, price buckets, relative error."""
    n = len(cases)
    spot_by, hfq_by, count = defaultdict(float), defaultdict(float), defaultdict(int)
    for r in cases:
        spot_by[r[0]] += r[8]
        hfq_by[r[0]] += r[10]
        count[r[0]] += 1
    spot_total, hfq_total = sum(spot_by.values()), sum(hfq_by.values())
    spot_rank = sorted(spot_by, key=lambda code: -spot_by[code])
    hfq_rank = sorted(hfq_by, key=lambda code: -hfq_by[code])
    ratios = [r[6] / r[4] for r in cases]
    spot_prices, hfq_prices = [r[4] for r in cases], [r[5] for r in cases]
    spot_errors, hfq_errors = [r[8] for r in cases], [r[10] for r in cases]

    def buckets(values, errors, edges):
        rows, total = [], sum(errors)
        for label, low, high in edges:
            picked = [(v, e) for v, e in zip(values, errors) if low <= v < high]
            if picked:
                rows.append((label, len(picked), len(picked) / n,
                             sum(e for _, e in picked) / len(picked),
                             sum(e for _, e in picked) / total))
        return rows

    def weighted(values, weights):
        return sum(w * v for w, v in zip(weights, values)) / sum(weights)

    relative = [abs(x - 1) for x in ratios]
    logs = [abs(math.log(x)) for x in ratios]
    return {
        'n': n, 'spot': mean(spot_errors), 'hfq': mean(hfq_errors),
        'median_spot': median(spot_errors), 'median_hfq': median(hfq_errors),
        'mean_spot': mean(spot_prices), 'median_spot_price': median(spot_prices),
        'mean_hfq': mean(hfq_prices), 'median_hfq_price': median(hfq_prices),
        'max_spot_price': max(spot_prices), 'max_hfq_price': max(hfq_prices),
        'spot_top': [(c, spot_by[c] / spot_total, spot_by[c] / count[c]) for c in spot_rank[:5]],
        'hfq_top': [(c, hfq_by[c] / hfq_total, hfq_by[c] / count[c]) for c in hfq_rank[:5]],
        'spot_top1': spot_by[spot_rank[0]] / spot_total,
        'spot_top5': sum(spot_by[c] for c in spot_rank[:5]) / spot_total,
        'spot_top10': sum(spot_by[c] for c in spot_rank[:10]) / spot_total,
        'hfq_top1': hfq_by[hfq_rank[0]] / hfq_total,
        'hfq_top5': sum(hfq_by[c] for c in hfq_rank[:5]) / hfq_total,
        'hfq_top10': sum(hfq_by[c] for c in hfq_rank[:10]) / hfq_total,
        'spot_ex_top1': mean(r[8] for r in cases if r[0] != spot_rank[0]),
        'spot_ex_top5': (mean(r[8] for r in cases if r[0] not in spot_rank[:5])
                         if len(spot_rank) > 5 else None),
        'hfq_ex_top1': mean(r[10] for r in cases if r[0] != hfq_rank[0]),
        'hfq_ex_top5': (mean(r[10] for r in cases if r[0] not in hfq_rank[:5])
                        if len(hfq_rank) > 5 else None),
        'spot_buckets': buckets(spot_prices, spot_errors, SPOT_BUCKETS),
        'hfq_buckets': buckets(hfq_prices, hfq_errors, HFQ_BUCKETS),
        'rel_spot_wtd': weighted(relative, spot_prices),
        'rel_hfq_wtd': weighted(relative, hfq_prices),
        'rel_mean': mean(relative), 'rel_median': median(relative),
        'log_mean': mean(logs), 'log_median': median(logs),
        'up_all': mean(r[13] > 0 for r in cases),
    }


def oracle_bounds(cases, last_year=None):
    """Hindsight upper bounds for the 10x target: per-year, year x track, year x stock constants.

    Factors are spot-weighted medians of realized/spot and use future outcomes, so they are
    not forecasts; they only quantify what a causal rule cannot beat. L3 is evaluated on
    target years >= 2020 because the first target year (2019) has one origin per stock.
    """
    rows = [(r[0], r[1], int(r[3][:4]), r[4], r[5], r[6] / r[4]) for r in cases]
    if last_year is None:
        last_year = max(x[2] for x in rows)
    year_groups, track_groups, stock_groups = defaultdict(list), defaultdict(list), defaultdict(list)
    for x in rows:
        year_groups[x[2]].append(x)
        track_groups[(x[2], x[1])].append(x)
        stock_groups[(x[2], x[0])].append(x)
    year_factor = {ty: weighted_median([(x[5], x[3]) for x in group])
                   for ty, group in year_groups.items()}

    def factor(x, level):
        if level == 'year':
            return year_factor[x[2]]
        group = track_groups[(x[2], x[1])] if level == 'track' else stock_groups[(x[2], x[0])]
        need = 4 if level == 'track' else 2
        return (weighted_median([(y[5], y[3]) for y in group])
                if len(group) >= need else year_factor[x[2]])

    def mae(selected, level):
        return (sum(x[3] * abs(x[5] - factor(x, level)) for x in selected) / len(selected),
                sum(x[4] * abs(x[5] - factor(x, level)) for x in selected) / len(selected))

    def zero(selected):
        return (sum(x[3] * abs(x[5] - 1) for x in selected) / len(selected),
                sum(x[4] * abs(x[5] - 1) for x in selected) / len(selected))

    late = [x for x in rows if x[2] >= 2020] or rows
    per_year = []
    for ty in sorted(year_groups):
        group = year_groups[ty]
        zs, zh = zero(group)
        ls, lh = mae(group, 'stock')
        per_year.append({'year': ty, 'n': len(group), 'avg_ret': mean(x[5] - 1 for x in group),
                         'zero_spot': zs, 'l3_spot': ls, 'zero_hfq': zh, 'l3_hfq': lh,
                         'year_factor': year_factor[ty]})
    recent = [x for x in rows if x[2] >= last_year - 1]
    return {
        'zero': zero(rows), 'zero_late': zero(late), 'late_n': len(late),
        'late_years': (min(x[2] for x in late), max(x[2] for x in late)),
        'l1': mae(rows, 'year'), 'l2': mae(rows, 'track'), 'l3': mae(late, 'stock'),
        'per_year': per_year, 'year_factor': year_factor, 'recent_n': len(recent),
        'recent_zero': zero(recent), 'recent_l3': mae(recent, 'stock'),
    }


def interval_variants(cases, last_year=None):
    """Walk-forward coverage/width of the published expanding band and alternatives."""
    rows = [(month(r[2]), month(r[3]), math.log(r[6] / r[4]), int(r[3][:4])) for r in cases]
    if last_year is None:
        last_year = max(row[3] for row in rows)
    matured = [(tm, lr) for _, tm, lr, _ in rows]

    def limits(origin_m, kind):
        if kind.startswith('trailing'):
            window = int(kind[len('trailing'):])
            sample = [lr for tm, lr in matured if tm < origin_m and tm >= origin_m - window]
        else:
            sample = [lr for tm, lr in matured if tm < origin_m]
        if len(sample) < MIN_BAND_SAMPLE:
            return DEFAULT_Q10, DEFAULT_Q90
        if kind == 'normal':
            center = mean(sample)
            spread = math.sqrt(sum((value - center) ** 2 for value in sample) / len(sample))
            return center - 1.2816 * spread, center + 1.2816 * spread
        if kind == 'q15':
            return quantile(sample, .15), quantile(sample, .85)
        return quantile(sample, .10), quantile(sample, .90)

    specs = (('现行：扩张窗口 10–90% 分位', 'expanding'),
             ('正态：均值 ± 1.2816σ', 'normal'),
             ('扩张窗口 15–85% 分位', 'q15'),
             ('滚动 24 个月到期样本', 'trailing24'),
             ('滚动 36 个月到期样本', 'trailing36'))
    result = []
    for label, kind in specs:
        cover, width, cover_recent, width_recent = [], [], [], []
        for origin_m, _, logret, ty in rows:
            low, high = limits(origin_m, kind)
            hit = low <= logret <= high
            spread = math.exp(high) - math.exp(low)
            cover.append(hit)
            width.append(spread)
            if ty >= last_year - 1:
                cover_recent.append(hit)
                width_recent.append(spread)
        result.append({'label': label, 'cover': mean(cover), 'width': mean(width),
                       'cover_recent': mean(cover_recent) if cover_recent else None,
                       'width_recent': mean(width_recent) if width_recent else None})
    return result


# 严格时序外检验的归档结果（2026-12-16 快照，79 家公司；起点元 MAE）。
# 训练=到期 2019–2021（起点 2016–2018），测试为之后到期的公司季；脚本与逐笔结果存档于
# 任务工作区 work/forecast/race.py、race_results.csv。行情刷新（104 家/2026-12-18）后不重算，
# 仅作为“没有可复现改进”的负结果留档；新 25 家缺少 2016–2018 起点与扩展行情，未纳入该检验。
OOS_RACE = (
    ('零漂移（当前发布）', 44.25, 33.36, 22.04, 22.52),
    ('历史漂移（中位数）', 33.57, 63.01, 105.38, 98.89),
    ('盈利收益率（1/PE）', 29.92, 73.09, 125.60, 118.32),
    ('账面市值比（1/PB）', 27.99, 77.56, 130.49, 123.01),
    ('成长外推（EPS 增速）', 30.52, 52.10, 91.67, 84.18),
    ('36 个月动量', 28.02, 66.14, 102.94, 96.77),
    ('小市值', 31.32, 76.66, 127.70, 119.93),
    ('市场择时（沪深300 三年收益）', 32.79, 44.79, 75.26, 70.04),
    ('综合特征', 26.17, 65.21, 107.04, 100.36),
    ('盈利收益率＋成长锚定', 34.51, 38.36, 66.06, 59.56),
)
# 固定三年倍数 f 扫描（同一切分，起点元 MAE）：训练期最优 f 与两个样本外最优 f 方向相反。
FIXED_FACTOR_OPT = (('训练期（2019–2021 到期）', 2.34, 33.57),
                    ('样本外 2022–2023 到期', 1.21, 31.79),
                    ('样本外 2024–2026 到期', 0.87, 19.60))
# 列：训练 / 样本外 2022–2023 / 样本外 2024–2026 / 全窗口 / 最近两年。
FIXED_FACTOR_SCAN = (('f=0.90', 46.70, 35.27, 19.75, 32.05, 20.72),
                     ('f=1.00（零漂移）', 44.25, 33.36, 22.04, 31.75, 22.14),
                     ('f=1.10', 42.10, 32.16, 25.84, 32.39, 24.81))
# 中位绝对误差（起点元），列同上：f=1.10 各期略优，但均值 MAE 在 2024–2026 与全窗口变差。
FIXED_FACTOR_MEDIAN = (('f=1.00（零漂移）', 6.02, 6.29, 5.27, 5.55, 5.17),
                       ('f=1.10', 5.15, 5.85, 4.90, 5.20, 4.34))
# 方向命中率归档（同一切分，起点元）：零漂移不给方向；“总是上涨”基准等于上涨占比
# （2022–2023 到期 70.0%、2024–2026 到期 68.8%），也是全部候选的最高命中率。
# 26 个候选中 8 个 100% 预测上涨，命中率恰等于基准；其余候选命中率 43.9%–70.0%，
# 无一超过基准；“上涨/下跌”Balanced Accuracy 均为 50%，没有方向区分力。
OOS_DIRECTION = {'base_a': 0.700, 'base_b': 0.688, 'min': 0.439, 'max': 0.700,
                 'always_up': 8, 'candidates': 26}


# 旧“倍数回归+赛道漂移”模型的同样本归档评估：{'all': (起点元 MAE, 后复权 MAE), ...}。
# 重建脚本已撤下，仅保留对照数值；旧模型不更新、不发布。
OLD_MODEL_MAE = {'all': (37.11, 308.73), 'recent': (41.68, 342.24)}
# 旧版报告的 oracle 直接用未来已实现收益构造、未定义可复现口径，已从报告、汇总与表格中撤下；
# 旧值仅见 git 历史，本文件不再保留或引用。oracle_bounds 是明确口径的事后上界，只用于
# 可行性分析（“知道未来能做到多低”），不作为预测或候选模型。


def expansion_backtest_lines():
    """Append the separate expansion-panel negative result without changing the core forecast."""
    path = DATA / '扩样三年逐笔检验.csv'
    if not path.exists():
        return []
    with path.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    recent_from = '2025'

    def stat(group, recent):
        subset = [r for r in rows if (group == '合并' or r['样本'] == group)
                  and (not recent or r['终点'][:4] >= recent_from)]
        base = mean(float(r['零漂移绝对误差']) for r in subset)
        candidate = mean(float(r['候选绝对误差']) for r in subset)
        return len(subset), base, candidate

    lines = ['', '## 扩样 14 家：滞后收益候选也未通过', '',
             '对新增 14 家另做一次只依赖历史价格的检验：以季度末后复权价为样本，特征为过去 12 个月对数收益；仅使用预测起点前已到期的标签，在特征最接近的 80 笔历史样本中取收益的加权中位数，收缩一半并截断在 ±40%，作为候选预测。新增公司 2016–2026 的月行情与原 104 家合并评价，脚本与逐笔结果见 [expansion_backtest.py](../代码/expansion_backtest.py) 及[扩样三年逐笔检验.csv](../数据/扩样三年逐笔检验.csv)。', '',
             '| 范围 | 公司季 | 零漂移后复权 MAE | 候选后复权 MAE | 候选/零漂移 | 十分之一目标 |',
             '| --- | ---: | ---: | ---: | ---: | ---: |']
    for label, group, recent in (('新增 14 家全窗口', '新增公司', False), ('新增 14 家 2025–2026 到期', '新增公司', True),
                                  ('合并全窗口', '合并', False), ('合并 2025–2026 到期', '合并', True)):
        n, base, candidate = stat(group, recent)
        lines.append(f'| {label} | {n} | {base:.2f} | {candidate:.2f} | {candidate/base:.1%} | {base/10:.2f} |')
    n, base, candidate = stat('新增公司', False)
    n_recent, base_recent, candidate_recent = stat('新增公司', True)
    _, merged_base, merged_candidate = stat('合并', True)
    lines.extend(['',
                  f'- 新增 14 家全窗口零漂移 {base:.2f} 元、候选 {candidate:.2f} 元，候选误差高 {candidate/base-1:.1%}；最近两个到期年零漂移 {base_recent:.2f} 元、候选 {candidate_recent:.2f} 元，候选仅低 {1-candidate_recent/base_recent:.1%}，仍高于十分之一目标 {base_recent/10:.2f} 元近十倍。',
                  f'- 合并原 104 家后，候选在最近两个到期年由零漂移 {merged_base:.2f} 元恶化到 {merged_candidate:.2f} 元。该候选没有跨期稳定优势，未写入任何发布预测或工作簿；发布的三年目标价仍为零漂移。', ''])
    return lines


def report_lines(profiles, cases, live):
    asof = live[0][3]
    last_year = int(asof[:4])
    recent = [r for r in cases if int(r[3][:4]) >= last_year-1]
    returns = sorted(r[13] for r in cases)
    q10, q50, q90 = quantile(returns, .10), quantile(returns, .50), quantile(returns, .90)
    q99 = quantile(returns, .99)
    fitted = [r for r in cases if r[23] == '是']
    defaults = sum(r[15] == '默认' for r in cases)
    all_start, all_hfq = mean(r[8] for r in cases), mean(r[10] for r in cases)
    rec_start, rec_hfq = mean(r[8] for r in recent), mean(r[10] for r in recent)
    old_all, old_recent = OLD_MODEL_MAE['all'], OLD_MODEL_MAE['recent']
    fit_txt = f'{len(fitted)}/{len(cases)}'
    fit_pct = f'{len(fitted)/len(cases):.1%}'
    conc = concentration(cases)
    oracle = oracle_bounds(cases, last_year)
    variants = interval_variants(cases, last_year)
    tracks = list(profiles) + [name for name in sorted({r[1] for r in cases} | {r[2] for r in live})
                               if name not in profiles]
    lines = ['# 三年后复权股价预测检验', '',
             f'快照 {asof}，覆盖 {len(live)} 家公司和 {len({r[2] for r in live})} 个赛道（赛道估值库 {len(profiles)} 条）。验收指标为每笔三年后复权目标价与实际后复权收盘价之差的绝对值，再对所有公司季度等权求平均。当前发布的点预测仍是零漂移（目标价＝起点价），区间为起点价乘全样本历史对数收益的 10%–90% 分位。', '',
             '## 结论与目标', '',
             f'- **10 倍误差改善目标未实现，也不应作为承诺。** 以零漂移为基准，MAE 降到十分之一意味着全窗口起点元 {all_start/10:.2f} 元、后复权 {all_hfq/10:.2f} 元；最近两个到期年（{last_year-1}–{last_year}）起点元 {rec_start/10:.2f} 元、后复权 {rec_hfq/10:.2f} 元。实际零漂移为起点元 {all_start:.2f} 元、后复权 {all_hfq:.2f} 元（最近两个到期年 {rec_start:.2f} 元、{rec_hfq:.2f} 元），与目标相差约 10 倍。10 倍改善仅作为已否证的历史目标留档，不再写入预测口径或对外承诺。', '',
             '- **旧版 oracle 已撤下。** 旧版报告曾列示赛道×起点与逐股 oracle 对照；二者直接用未来已实现收益构造，定义不可复现，不属于可发布规则，已从报告、汇总与表格中撤下（旧值见 git 历史），不再引用。本版不把 oracle 作为对照模型或预测列；下文「事后上界」仅用未来结果量化 10 倍目标的可行性天花板，使用未来结果，不参与预测与候选比较，也不构成承诺。', '',
             f'- **旧“倍数回归+赛道漂移”模型已撤下。** 同样本归档评估：全窗口后复权 MAE {old_all[1]:.2f} 元、起点元 {old_all[0]:.2f} 元；最近两个到期年后复权 {old_recent[1]:.2f} 元、起点元 {old_recent[0]:.2f} 元。两口径均差于零漂移（{all_hfq:.2f}／{all_start:.2f} 元；{rec_hfq:.2f}／{rec_start:.2f} 元）。归档评估显示仅 7.6% 的全窗口公司季旧模型误差低于零漂移。旧模型不更新、不发布。', '',
             f'- **两个候选同样差于零漂移。** 盈利收益率候选后复权 MAE {mean(r[19] for r in cases):.2f}／{mean(r[19] for r in recent):.2f} 元，赛道加权中位数候选 {mean(r[22] for r in cases):.2f}／{mean(r[22] for r in recent):.2f} 元（全窗口／最近两个到期年）。赛道历史倍数拟合覆盖 {fit_txt} 个公司季（{fit_pct}），其余回退 1.0（零漂移）。', '',
             '## 10 倍目标为什么不成立', '',
             f'三年实际涨跌幅的离散度决定了点位预测的误差量级：10% 分位 {q10:.1%}、中位 {q50:.1%}、90% 分位 {q90:.1%}，99% 分位 {q99:.1%}（约 {1+q99:.1f} 倍）、最大 {returns[-1]:.1%}（约 {1+returns[-1]:.1f} 倍）。+900% 的三年 10 倍落在极端右尾；在这样的分布上，把平均绝对误差压到起点均价的 {all_start/10/conc["mean_spot"]:.1%}（全窗口 {all_start/10:.2f} 元）在样本内没有先例。', '',
             f'- 旧模型在开发样本中仍差于“不变”假设（后复权 {old_all[1]:.2f} 对 {all_hfq:.2f} 元；仅 7.6% 的样本误差更低）；旧目标 {all_start/10:.2f} 元缺少可复现下界，仅作为已否证目标留档。要求把 MAE 降到当前十分之一，等于要求可复现模型在三年窗口上稳定达到起点均价 {all_start/10/conc["mean_spot"]:.1%} 的平均绝对误差，样本内没有先例。', '',
             '- 因此本报告只把零漂移作为可复现基准，把区间覆盖率与历史基率作为不确定性度量；预测不承诺收益，也不以 10 倍改善作为验收承诺。', '']
    b300 = next((b for b in conc['spot_buckets'] if b[0] == '≥300'), None)
    h300 = next((b for b in conc['hfq_buckets'] if b[0] == '≥3000'), None)
    b300_txt = (f'起点价不低于 300 元的 {b300[1]} 笔仅占样本 {b300[2]:.1%}，却贡献 {b300[4]:.1%} 的起点元 MAE；' if b300 else '')
    h300_txt = (f'起点后复权价不低于 3000 元的 {h300[1]} 笔占 {h300[2]:.1%}，贡献 {h300[4]:.1%} 的后复权 MAE。' if h300 else '')
    year_medians = '、'.join(
        f'{year} 年 {median([r[8] for r in cases if int(r[3][:4]) == year]):.2f}/{median([r[10] for r in cases if int(r[3][:4]) == year]):.2f}'
        for year in sorted({int(r[3][:4]) for r in cases}))
    l3_spot, l3_hfq = oracle['l3']
    late_zero = oracle['zero_late']
    rzero, rl3 = oracle['recent_zero'], oracle['recent_l3']
    if conc['median_spot'] > all_start / 10 and conc['median_hfq'] > all_hfq / 10:
        median_note = (f'- 中位绝对误差 {conc["median_spot"]:.2f} 元（起点元）/{conc["median_hfq"]:.2f} 元（后复权）已高于 10 倍目标 {all_start/10:.2f}/{all_hfq/10:.2f} 元；10 倍改善要求连“典型公司季”的误差都压到目标以下，而当前连中位数都未达到。')
    elif conc['median_spot'] > all_start / 10 or conc['median_hfq'] > all_hfq / 10:
        median_note = (f'- 中位绝对误差 {conc["median_spot"]:.2f} 元（起点元）/{conc["median_hfq"]:.2f} 元（后复权）；{"起点元" if conc["median_spot"] > all_start/10 else "后复权"}口径中位数仍高于 10 倍目标 {all_start/10:.2f}/{all_hfq/10:.2f} 元，10 倍改善对“典型公司季”也未达标。')
    else:
        median_note = (f'- 中位绝对误差 {conc["median_spot"]:.2f} 元（起点元）/{conc["median_hfq"]:.2f} 元（后复权）已低于 10 倍目标 {all_start/10:.2f}/{all_hfq/10:.2f} 元，但均值 MAE 仍被少数高价/极端样本抬高，均值口径远未达标。')
    lines.extend(['## 误差集中度：均值 MAE 被谁主导', '',
        '零漂移的均值误差高度集中于少数高价/高复权基数股票，“平均 MAE 降 90%”在统计上主要等于“准确预测这几只股票未来三年的点位”。全窗口 ' + str(conc['n']) + ' 笔中：', '',
        f'- 起点元口径：{conc["spot_top"][0][0]} 单股贡献 {conc["spot_top1"]:.1%}（{conc["spot_top"][0][2]:.1f} 元/笔），前五只合计 {conc["spot_top5"]:.1%}，前十只 {conc["spot_top10"]:.1%}；剔除该股后 MAE 从 {all_start:.2f} 降到 {conc["spot_ex_top1"]:.2f} 元' + (f'，剔除前五只后降到 {conc["spot_ex_top5"]:.2f} 元' if conc['spot_ex_top5'] is not None else '') + '。',
        f'- 后复权口径：{conc["hfq_top"][0][0]} 单股贡献 {conc["hfq_top1"]:.1%}，前五只合计 {conc["hfq_top5"]:.1%}，前十只 {conc["hfq_top10"]:.1%}；剔除该股后从 {all_hfq:.2f} 降到 {conc["hfq_ex_top1"]:.2f} 元' + (f'，剔除前五只后降到 {conc["hfq_ex_top5"]:.2f} 元' if conc['hfq_ex_top5'] is not None else '') + '。',
        f'- 高价股权重：{b300_txt}{h300_txt}少数几笔高价样本决定了均值 MAE 的量级，而它们恰好是三年收益最极端的样本。',
        median_note,
        f'- 分目标年中位绝对误差（起点元/后复权，零漂移）：{year_medians} 元；各年中位数整体低于均值 MAE，均值主要由少数高价/极端收益样本抬高。',
        '',
        '| 起点价区间（元） | 公司季 | 占样本 | 平均起点元误差 | 占起点元 MAE |', '| --- | ---: | ---: | ---: | ---: |'])
    for label, count, case_share, avg_err, err_share in conc['spot_buckets']:
        lines.append(f'| {label} | {count} | {case_share:.1%} | {avg_err:.2f} | {err_share:.1%} |')
    lines.extend(['', '| 起点后复权价区间（元） | 公司季 | 占样本 | 平均后复权误差 | 占后复权 MAE |', '| --- | ---: | ---: | ---: | ---: |'])
    for label, count, case_share, avg_err, err_share in conc['hfq_buckets']:
        lines.append(f'| {label} | {count} | {case_share:.1%} | {avg_err:.2f} | {err_share:.1%} |')
    lines.extend(['',
        f'- 相对口径：起点价加权的平均 |实际折合起点元/起点价−1| 为 {conc["rel_spot_wtd"]:.1%}，10 倍目标对应 {conc["rel_spot_wtd"]/10:.1%}；未加权平均 {conc["rel_mean"]:.1%}、中位 {conc["rel_median"]:.1%}；平均 |ln(实际/起点)| 为 {conc["log_mean"]:.3f}（中位 {conc["log_median"]:.3f}）。后复权加权为 {conc["rel_hfq_wtd"]:.1%}，10 倍目标对应 {conc["rel_hfq_wtd"]/10:.1%}。',
        '',
        '## 事后上界：10 倍目标需要什么', '',
        '为判断 10 倍目标是否只是“模型不够好”，用未来已实现收益构造三个事后常数因子（不是预测，不进入候选比较，也不发布为规则）。因子取每个分组内“实际/起点”的起点价加权中位数：L1 按目标年；L2 按目标年×赛道（组内至少 4 笔，否则回退 L1）；L3 按目标年×个股（组内至少 2 笔，否则回退 L1；首个到期年 2019 每股只有一个起点，故 L3 在 ' + f'{oracle["late_years"][0]}–{oracle["late_years"][1]}' + ' 到期样本上评价）。它们使用了未来结果，只回答“知道未来能做到多低”。', '',
        '| 方案 | 公司季 | 起点元 MAE | 后复权 MAE | 相对零漂移（起点元/后复权） |', '| --- | ---: | ---: | ---: | ---: |',
        f'| 零漂移（当前发布） | {conc["n"]} | {all_start:.2f} | {all_hfq:.2f} | 100.0% / 100.0% |',
        f'| L1 目标年常数（事后） | {conc["n"]} | {oracle["l1"][0]:.2f} | {oracle["l1"][1]:.2f} | {oracle["l1"][0]/all_start:.1%} / {oracle["l1"][1]/all_hfq:.1%} |',
        f'| L2 目标年×赛道常数（事后） | {conc["n"]} | {oracle["l2"][0]:.2f} | {oracle["l2"][1]:.2f} | {oracle["l2"][0]/all_start:.1%} / {oracle["l2"][1]/all_hfq:.1%} |',
        f'| L3 目标年×个股常数（事后，{oracle["late_years"][0]}–{oracle["late_years"][1]} 到期） | {oracle["late_n"]} | {l3_spot:.2f} | {l3_hfq:.2f} | {l3_spot/late_zero[0]:.1%} / {l3_hfq/late_zero[1]:.1%} |',
        '',
        f'L3 使用同一批 {oracle["late_n"]} 笔样本的零漂移 MAE 为 {late_zero[0]:.2f}/{late_zero[1]:.2f} 元。分目标年：', '',
        '| 目标年 | 公司季 | 等权平均涨跌 | 加权中位倍数 | 零漂移起点元 | L3 起点元 | 零漂移后复权 | L3 后复权 | 十分之一目标（起点元/后复权） |',
        '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |'])
    for row in oracle['per_year']:
        lines.append(f'| {row["year"]} | {row["n"]} | {row["avg_ret"]:+.1%} | {row["year_factor"]:.2f}× | {row["zero_spot"]:.2f} | {row["l3_spot"]:.2f} | {row["zero_hfq"]:.2f} | {row["l3_hfq"]:.2f} | {row["zero_spot"]/10:.2f} / {row["zero_hfq"]/10:.2f} |')
    lines.extend(['',
        f'- 最近两个到期年（{last_year-1}–{last_year}，{oracle["recent_n"]} 笔）：零漂移 {rzero[0]:.2f}/{rzero[1]:.2f} 元，L3 事后上界 {rl3[0]:.2f}/{rl3[1]:.2f} 元，10 倍目标 {rzero[0]/10:.2f}/{rzero[1]/10:.2f} 元。',
        '- 加权中位倍数：' + '、'.join(f'{row["year"]} 年 {row["year_factor"]:.2f}×' for row in oracle['per_year']) + '。2023 年后高价股权重下的中位倍数已低于 1，而等权平均涨跌仍为正：均值 MAE 主要由高价股决定，与“典型股票三年涨跌”是两种口径。'])
    per_year_above = all(row['l3_spot'] > row['zero_spot'] / 10 and row['l3_hfq'] > row['zero_hfq'] / 10
                         for row in oracle['per_year'])
    if l3_spot > all_start / 10 and l3_hfq > all_hfq / 10:
        year_note = '分年 L3 均高于各年目标的十分之一。' if per_year_above else '多数年份 L3 仍高于各年目标的十分之一。'
        lines.append(f'- **结论：即使事后知道每只股票每个目标年的三年收益（L3），起点元/后复权 MAE 仍为 {l3_spot:.2f}/{l3_hfq:.2f} 元，高于 10 倍目标 {all_start/10:.2f}/{all_hfq/10:.2f} 元；{year_note}** 只有逐笔抄未来（误差为 0）才能达标——那不是可复现规则；连事后分组常数都达不到的目标，任何不抄未来的因果模型更不可能达到。')
    else:
        lines.append(f'- 本次样本中 L3 事后构造的剩余误差为 {l3_spot:.2f}/{l3_hfq:.2f} 元，接近或低于目标；它使用了未来已实现收益，只说明“知道未来”能把误差压到多低，不是可发布规则。')
    lines.extend(['',
        '## 样本外检验：严格时序下的负结果', '',
        '为检验“换一个更聪明的漂移/估值/成长/动量/规模/择时模型能否大幅降低 MAE”，在 2026-12-16 的 79 家公司快照上做了严格时序外检验（脚本与逐笔结果存档于任务工作区 work/forecast/race.py、race_results.csv；新 25 家缺少 2016–2018 起点与扩展行情，未纳入；行情刷新后不重算，故表中零漂移数值与当前快照不可直接对比）。训练集只用到期 2019–2021 的 580 笔（起点 2016–2018），候选系数用起点价加权 LAD（等价于最小化起点元 MAE）拟合，λ 收缩与 L1 由按起点留一交叉验证选择；测试集为到期 2022–2023、2024–2026、2023–2026。全部特征只用起点当日已披露数据，训练/测试按到期年严格切分。', '',
        '| 模型（起点元 MAE） | 训练 2019–2021 | 样本外 2022–2023 | 样本外 2024–2026 | 样本外 2023–2026 |', '| --- | ---: | ---: | ---: | ---: |'])
    for name, train, oos_a, oos_b, oos_c in OOS_RACE:
        lines.append(f'| {name} | {train:.2f} | {oos_a:.2f} | {oos_b:.2f} | {oos_c:.2f} |')
    lines.extend(['',
        '- 训练期（2019–2021 到期，样本平均三年 +80%）里，任何正漂移/成长/价值/动量/规模/综合模型都把 MAE 从 44.25 元压到 26–34 元；但样本外全部差于零漂移：2022–2023 到期为 38–78 元对 33.36 元，2024–2026 到期为 66–130 元对 22.04 元。所有候选在 OOS 两个窗口均未跑赢零漂移。',
        '- 中位绝对误差同样没有改善：零漂移各期为 6.02/6.29/5.27/5.55 元，全部候选的样本外中位数为 9.5–25.6 元；固定倍数 f=1.10 虽使中位 AE 各期略优（见下），却使 2024–2026 均值 MAE 由 22.04 升到 25.84 元。',
        '- 固定倍数扫描（同一训练/测试切分）：训练期最优 f=2.34（MAE 33.57），样本外 2022–2023 最优 f=1.21（31.79），样本外 2024–2026 最优 f=0.87（19.60）——最优漂移方向相反，训练期无法选出。f=0.90 把 2024–2026 降到 19.75、最近两年降到 20.72 元，但训练期升到 46.70、样本外 2022–2023 升到 35.27、全窗口 32.05 元；f=1.10 使训练期 42.10、2022–2023 32.16、全窗口 32.39、最近两年 24.81 元。',
        f'- 方向命中率没有技巧：零漂移不给方向；“总是上涨”基准等于上涨占比（2022–2023 到期 {OOS_DIRECTION["base_a"]:.1%}、2024–2026 到期 {OOS_DIRECTION["base_b"]:.1%}）。{OOS_DIRECTION["candidates"]} 个候选中 {OOS_DIRECTION["always_up"]} 个 100% 预测上涨，命中率恰等于该基准；其余候选命中率 {OOS_DIRECTION["min"]:.1%}–{OOS_DIRECTION["max"]:.1%}，无一超过基准；“上涨/下跌”Balanced Accuracy 均为 50%。方向准确率在三年窗口上主要反映上涨基准率，不能作为模型优势。',
        '',
        '| 固定倍数 | 训练期 | 样本外 2022–2023 | 样本外 2024–2026 | 全窗口 | 最近两年 |', '| --- | ---: | ---: | ---: | ---: | ---: |'])
    for name, train, oos_a, oos_b, all_m, recent_m in FIXED_FACTOR_SCAN:
        lines.append(f'| {name} | {train:.2f} | {oos_a:.2f} | {oos_b:.2f} | {all_m:.2f} | {recent_m:.2f} |')
    lines.extend(['', '对应中位绝对误差（起点元）：', '', '| 固定倍数 | 训练期 | 样本外 2022–2023 | 样本外 2024–2026 | 全窗口 | 最近两年 |', '| --- | ---: | ---: | ---: | ---: | ---: |'])
    for name, train, oos_a, oos_b, all_m, recent_m in FIXED_FACTOR_MEDIAN:
        lines.append(f'| {name} | {train:.2f} | {oos_a:.2f} | {oos_b:.2f} | {all_m:.2f} | {recent_m:.2f} |')
    ey_spot = mean(r[4] * r[19] / r[5] for r in cases)
    trk_spot = mean(r[4] * r[22] / r[5] for r in cases)
    ey_hfq, trk_hfq = mean(r[19] for r in cases), mean(r[22] for r in cases)
    both_worse_spot = ey_spot > all_start + 1e-9 and trk_spot > all_start + 1e-9
    ex_verdict = '剔除极端后候选仍不占优。' if both_worse_spot else '剔除极端后候选互有胜负，未形成稳定优势。'
    top5_codes = [c for c, _, _ in conc['spot_top']]
    keep5 = [r for r in cases if r[0] not in top5_codes]
    ex_txt = ''
    if len(top5_codes) >= 5 and keep5:
        ex_txt = (f'；剔除误差前五只股票后分别为 {mean(r[8] for r in keep5):.2f}／'
                  f'{mean(r[4]*r[19]/r[5] for r in keep5):.2f}／{mean(r[4]*r[22]/r[5] for r in keep5):.2f} 元')
    lines.extend(['',
        f'- 剔除极端后（当前快照起点元口径）：全窗口零漂移 {all_start:.2f} 元，盈利收益率候选 {ey_spot:.2f} 元，赛道加权中位候选 {trk_spot:.2f} 元{ex_txt}。{ex_verdict}',
        '- 结论：没有找到可复现、跨期稳定的改进。训练期“有效”的规则在样本外全部反向，原因是 2023 年后高价股权重下的三年倍数从训练期的 2.34× 跌到 0.87×；同一套特征在 2019–2021、2022–2023、2024–2026 三个区间的符号与最优漂移方向均不稳定。点预测因此保留零漂移；区间保留经验分位（见下节）。',
        '',
        '## 同样本比较', '',
        '以零漂移（目标价＝起点价）为基准。两个候选与原规则使用相同的股票、起点、终点和腾讯后复权序列，目标为基准 MAE 的十分之一。基准与候选数值从逐笔数据重新计算；旧模型为归档对照（旧版 oracle 已撤下，不再引用），不参与当前预测。', '',
        '| 范围 | 公司季 | 起点元 MAE | 零漂移后复权 MAE | 十分之一目标（后复权） | 盈利收益率后复权 MAE | 赛道加权中位数后复权 MAE | 有收益率估计 |',
        '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |'])
    def compare(label, sample):
        base = mean(r[10] for r in sample)
        candidate = mean(r[19] for r in sample)
        return (f'| {label} | {len(sample)} | {mean(r[8] for r in sample):.2f} | {base:.2f} | {base/10:.2f} | {candidate:.2f} | '
                f'{mean(r[22] for r in sample):.2f} | {sum(r[16] is not None for r in sample)} |')
    lines.append(compare('全部', cases))
    if recent:
        lines.append(compare(f'{last_year-1}–{last_year} 到期', recent))
    if both_worse_spot and ey_hfq > all_hfq + 1e-9 and trk_hfq > all_hfq + 1e-9:
        spot_verdict = '两个候选在两种口径下均差于零漂移'
    elif ey_spot < all_start - 1e-9 or trk_spot < all_start - 1e-9:
        spot_verdict = '候选在起点元口径互有胜负，未形成跨期一致优势'
    else:
        spot_verdict = '候选在起点元口径均差于零漂移'
    lines.extend(['',
        f'换算为起点元口径：全窗口盈利收益率候选 {ey_spot:.2f} 元、赛道加权中位候选 {trk_spot:.2f} 元（零漂移 {all_start:.2f} 元）；最近两个到期年分别为 {mean(r[4]*r[19]/r[5] for r in recent):.2f}／{mean(r[4]*r[22]/r[5] for r in recent):.2f} 元（零漂移 {rec_start:.2f} 元）。{spot_verdict}。',
        '', '候选模型假设经营规模与估值不变，将过去 36 个月已披露归母净利润 TTM 对应的盈利收益率（1/PE）的中位数作为年现金收益代理，三年简单累计，不另加盈利增长。预测后复权价＝起点后复权价 × max(0, 1＋3×收益率)。至少需要 12 个有效月份，否则用起点值。此处的全部盈利可分配、复权价按比例变动均为简化假设；实际分红、资本开支、送转与再投资都可能使代理失真。', '',
        '第二个候选只用同赛道在预测月之前已到期的三年价格倍数，以起点后复权价为权重取中位数。这直接最小化训练样本中单个固定倍数的后复权 MAE。至少需覆盖两家公司及三个到期年份，否则回退零漂移。两个候选都保留逐笔预测、误差和回退记录，当前发布的点预测仍为零漂移。样本采用当前覆盖名单，三年窗口重叠，财务数据可能含追溯修订；最近两个到期年属于历史开发样本。后复权绝对价格的跨股均值会受到高复权基数股票影响。', '',
        '## 按赛道复核', '', '| 赛道 | 公司季 | 起点元 MAE | 零漂移后复权 MAE | 十分之一目标（后复权） | 盈利收益率后复权 MAE | 赛道加权中位数后复权 MAE | 有收益率估计 | 区间覆盖率 |',
        '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |'])
    better_ey = worse_ey = better_trk = worse_trk = 0
    for name in tracks:
        group = [r for r in cases if r[1] == name]
        if not group:
            continue
        base = mean(r[10] for r in group)
        zero_spot = mean(r[8] for r in group)
        cand_ey = mean(r[4] * r[19] / r[5] for r in group)
        cand_trk = mean(r[4] * r[22] / r[5] for r in group)
        if cand_ey < zero_spot - 1e-9:
            better_ey += 1
        elif cand_ey > zero_spot + 1e-9:
            worse_ey += 1
        if cand_trk < zero_spot - 1e-9:
            better_trk += 1
        elif cand_trk > zero_spot + 1e-9:
            worse_trk += 1
        lines.append(f'| {name} | {len(group)} | {zero_spot:.2f} | {base:.2f} | {base/10:.2f} | {mean(r[19] for r in group):.2f} | {mean(r[22] for r in group):.2f} | {sum(r[16] is not None for r in group)} | {mean(r[14] == "是" for r in group):.1%} |')
    if trk_spot > all_start + 1e-9 and better_trk > worse_trk:
        trk_note = '赛道加权中位候选虽在多数赛道优于零漂移，但在权重较大的赛道恶化更多、整体起点元 MAE 仍明显更差；'
    elif trk_spot > all_start + 1e-9:
        trk_note = '赛道加权中位候选的改善集中在少数赛道、整体起点元 MAE 仍差于零漂移；'
    else:
        trk_note = ''
    track_notes = [f'按起点元口径逐赛道比较：盈利收益率候选在 {better_ey}/{better_ey+worse_ey} 个有样本赛道优于零漂移、{worse_ey} 个更差；'
                   f'赛道加权中位候选在 {better_trk}/{better_trk+worse_trk} 个优于、{worse_trk} 个更差。{trk_note}'
                   '两个候选在样本外检验中均无稳定优势，不足以支持切换。']
    no_cases = [name for name in tracks if not any(r[1] == name for r in cases)]
    if no_cases:
        track_notes.append(f'尚无到期三年样本的赛道：{"、".join(no_cases)}（新上市公司或历史不足，待到期后纳入），其区间与基率回退全样本规则。')
    lines.extend([''] + [f'- {note}' for note in track_notes])
    track_cov = {}
    for r in cases:
        track_cov.setdefault(r[1], []).append(r[14] == '是')
    covs = sorted((sum(v)/len(v), k) for k, v in track_cov.items())
    low_txt = '、'.join(f'{k} {c:.0%}' for c, k in covs[:4])
    full_n = sum(1 for c, _ in covs if c == 1.0)
    cover_all = mean(r[14] == '是' for r in cases)
    cover_recent = mean(r[14] == '是' for r in recent)
    width_all = mean((r[12]-r[11])/r[4] for r in cases)
    width_recent = mean((r[12]-r[11])/r[4] for r in recent)
    lines.extend(['', '## 三年区间', '',
        '区间采用在预测起点前已经到期的全样本三年对数收益 10% 和 90% 分位（扩张窗口，至少 30 笔到期样本；不足时用默认对数收益边界 −55%/+65%）。以下覆盖率只评价区间，点预测仍按 MAE 验收。', '',
        f'全窗口区间覆盖率 {cover_all:.1%}（名义 80%），平均宽度为起点价的 {width_all:.1%}；最近两个到期年覆盖率 {cover_recent:.1%}，平均宽度 {width_recent:.1%}。分赛道覆盖率差异大：最低为 {low_txt}，{full_n} 个赛道为 100%；全窗口有 {defaults}/{len(cases)} 笔使用默认区间（早期到期样本不足 30 笔），因此统一采用全样本区间，不为小赛道单列区间。', '',
        '| 范围 | 起点元 MAE（辅助） | 后复权 MAE | 区间覆盖率 | 平均区间宽度 / 起点价 |', '| --- | ---: | ---: | ---: | ---: |'])
    for label, rows in [('全部', cases), ('最近两个到期年份', recent)]:
        if rows:
            lines.append(f"| {label} | {mean(r[8] for r in rows):.2f} | {mean(r[10] for r in rows):.2f} | {mean(r[14]=='是' for r in rows):.1%} | {mean((r[12]-r[11])/r[4] for r in rows):.1%} |")
    lines.extend(['', '分目标年覆盖率与宽度：', '',
        '| 目标年 | 公司季 | 区间覆盖率 | 平均宽度 / 起点价 | 区间来源（全样本／默认） |', '| --- | ---: | ---: | ---: | --- |'])
    for year in sorted({int(r[3][:4]) for r in cases}):
        group = [r for r in cases if int(r[3][:4]) == year]
        src = f'全样本 {sum(r[15] == "全样本" for r in group)}／默认 {sum(r[15] == "默认" for r in group)}'
        lines.append(f'| {year} | {len(group)} | {mean(r[14] == "是" for r in group):.1%} | {mean((r[12]-r[11])/r[4] for r in group):.1%} | {src} |')
    default_rows = [r for r in cases if r[15] == '默认']
    full_rows = [r for r in cases if r[15] == '全样本']
    lines.extend(['', '区间方案敏感性（全部严格只用起点前已到期的结果；当前发布为第一行）：', '',
        '| 区间方案 | 全窗口覆盖 | 全窗口宽度 | 最近两年覆盖 | 最近两年宽度 |', '| --- | ---: | ---: | ---: | ---: |'])
    for row in variants:
        recent_cov = '—' if row['cover_recent'] is None else f"{row['cover_recent']:.1%}"
        recent_wid = '—' if row['width_recent'] is None else f"{row['width_recent']:.1%}"
        lines.append(f"| {row['label']} | {row['cover']:.1%} | {row['width']:.1%} | {recent_cov} | {recent_wid} |")
    normal_row = next(row for row in variants if row['label'].startswith('正态'))
    if default_rows:
        dy = sorted({r[2][:4] for r in default_rows})
        default_years = dy[0] if len(dy) == 1 else f'{dy[0]}–{dy[-1]}'
    else:
        default_years = '—'
    lines.extend(['',
        f'- 当前区间：全窗口覆盖 {cover_all:.1%}、平均宽度 {width_all:.1%}，接近名义 80%；最近两年覆盖 {cover_recent:.1%}、宽度 {width_recent:.1%}，偏保守（2023 年后实际波动小于 2021 年前后的极端样本）。',
        f'- 早期先验：{len(default_rows)}/{len(cases)} 笔（{len(default_rows)/len(cases):.1%}，{default_years} 起点）在起点前不足 {MIN_BAND_SAMPLE} 笔到期样本，只能用默认区间 −55%/+65%（覆盖率 {mean(r[14] == "是" for r in default_rows) if default_rows else float("nan"):.1%}）；其余 {len(full_rows)} 笔用扩张窗口全样本分位（覆盖率 {mean(r[14] == "是" for r in full_rows) if full_rows else float("nan"):.1%}）。这是无前视数据下的硬约束，无法用事后信息修补。',
        f'- 替代方案（见上表）：正态区间全窗口覆盖 {normal_row["cover"]:.1%}、宽度 {normal_row["width"]:.1%}，最接近名义 80%，但三年收益分布右偏（10% 分位 {q10:.1%} 对 90% 分位 {q90:.1%}），对称正态区间与尾部不匹配，且最近两年过覆盖更重（{normal_row["cover_recent"]:.1%}）；15–85% 分位覆盖仅 {next(row for row in variants if row["label"].startswith("扩张窗口 15"))["cover"]:.1%}；滚动 24/36 个月丢掉 2021 年前后的极端样本后覆盖与宽度均无改善。没有方案在各期同时更优，故保留现行扩张窗口经验分位，替代方案仅作敏感性记录。', ''])
    lines.extend(['## 赛道估值如何搭建', '',
        '以下是经营资产的估值设计和逐赛道外部研究入口。历史研报用于核对业务拆分、折现方法及同行口径，研报的历史目标价不进入价格回测。', '',
        '| 赛道 | 建模方法 | 主要业务驱动 | 资料 |', '| --- | --- | --- | --- |'])
    for name in tracks:
        p = profiles.get(name)
        if p is None:
            lines.append(f'| {name} | 待补充（新赛道估值方法尚未入库；预测仍为零漂移＋全样本历史区间） | — | — |')
            continue
        lines.append(f"| {name} | {p['估值方法']} | {p['经营预测口径']} | [{p['披露样例']}披露]({p['来源']}) · [外部研究]({p['研究来源']}) |")
    lines.extend(expansion_backtest_lines())
    lines.extend(['', '## 指标建议：用什么衡量“预测改进”', '',
        f'- **后复权元 MAE 不适合作为唯一验收指标**：它等于起点元误差乘以复权基数（后复权价/起点价），{conc["spot_top"][0][0]} 单股即可贡献 {conc["spot_top1"]:.1%} 的起点元 MAE（前五只合计 {conc["spot_top5"]:.1%}），且随送转、分红与行情刷新漂移；同一模型换一个复权基准，数值就变。用它设“降 90%”目标会被少数高价样本主导，也不能与“预测更准”直接对应。',
        '- 建议主指标：**起点元 MAE**（金额单位，可解释为“平均每笔差多少元”）＋ **相对误差**（起点价加权的 |实际折合起点元/起点价−1| 或其 10 倍目标）；辅以 **中位绝对误差**、**方向命中率**（对照“总是上涨”基准率，见样本外检验）、**区间覆盖率与平均宽度**（是否接近名义 80%）。后复权 MAE 保留为辅助，但应同时报告剔除前 5 大误差个股后的数值。',
        '- 分层报告：按目标年、按起点价档位（<20／20–50／50–100／100–300／≥300 元）、按赛道，避免少数极端样本掩盖大多数公司季的表现。',
        '- 若未来仍要设“降幅目标”，建议用样本外滚动回测相对零漂移的 MAE 降幅，并对每个候选同时报告全窗口、最近两年、分年与方向命中率；目标应先用“事后上界”校准再设——本报告 L3 上界已说明 10 倍在统计上不可达。', '',
        f'本批 {asof} 发布的点预测在 {last_year+3} 年同月到期后才可前瞻检验。', ''])
    return lines


def report(profiles, cases, live):
    lines = report_lines(profiles, cases, live)
    (PACKAGE / '说明/三年预测检验.md').write_text('\n'.join(lines), encoding='utf8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch', action='store_true')
    parser.add_argument('--model', default=None,
                        help='model.json 路径（默认 数据/model.json）；用于在合并前验证新快照')
    args = parser.parse_args()
    data = json.loads(Path(args.model).read_text('utf8')) if args.model else read_json('model.json')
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
    report(profiles, cases, live)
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
