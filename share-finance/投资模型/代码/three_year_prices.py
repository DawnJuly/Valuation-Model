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


# 旧“倍数回归+赛道漂移”模型的同样本归档评估：{'all': (起点元 MAE, 后复权 MAE), ...}。
# 重建脚本已撤下，仅保留对照数值；旧模型不更新、不发布。
OLD_MODEL_MAE = {'all': (37.11, 308.73), 'recent': (41.68, 342.24)}
# 旧版报告的 oracle 直接用未来已实现收益构造，定义不可复现，已从报告、汇总与表格中撤下；
# 旧值仅见 git 历史，本文件不再保留或引用。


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
    lines = ['# 三年后复权股价预测检验', '',
             f'快照 {asof}，覆盖 {len(live)} 家公司和 {len(profiles)} 个赛道。验收指标为每笔三年后复权目标价与实际后复权收盘价之差的绝对值，再对所有公司季度等权求平均。当前发布的点预测仍是零漂移（目标价＝起点价），区间为起点价乘全样本历史对数收益的 10%–90% 分位。', '',
             '## 结论与目标', '',
             f'- **10 倍误差改善目标未实现，也不应作为承诺。** 以零漂移为基准，MAE 降到十分之一意味着全窗口起点元 {all_start/10:.2f} 元、后复权 {all_hfq/10:.2f} 元；最近两个到期年（{last_year-1}–{last_year}）起点元 {rec_start/10:.2f} 元、后复权 {rec_hfq/10:.2f} 元。实际零漂移为起点元 {all_start:.2f} 元、后复权 {all_hfq:.2f} 元（最近两个到期年 {rec_start:.2f} 元、{rec_hfq:.2f} 元），与目标相差约 10 倍。10 倍改善仅作为已否证的历史目标留档，不再写入预测口径或对外承诺。', '',
             '- **旧版 oracle 已撤下。** 旧版报告曾列示赛道×起点与逐股 oracle 对照；二者直接用未来已实现收益构造，定义不可复现，不属于可发布规则，已从报告、汇总与表格中撤下（旧值见 git 历史），不再引用。本版不再输出 oracle 列或对照表。', '',
             f'- **旧“倍数回归+赛道漂移”模型已撤下。** 同样本归档评估：全窗口后复权 MAE {old_all[1]:.2f} 元、起点元 {old_all[0]:.2f} 元；最近两个到期年后复权 {old_recent[1]:.2f} 元、起点元 {old_recent[0]:.2f} 元。两口径均差于零漂移（{all_hfq:.2f}／{all_start:.2f} 元；{rec_hfq:.2f}／{rec_start:.2f} 元）。归档评估显示仅 7.6% 的全窗口公司季旧模型误差低于零漂移。旧模型不更新、不发布。', '',
             f'- **两个候选同样差于零漂移。** 盈利收益率候选后复权 MAE {mean(r[19] for r in cases):.2f}／{mean(r[19] for r in recent):.2f} 元，赛道加权中位数候选 {mean(r[22] for r in cases):.2f}／{mean(r[22] for r in recent):.2f} 元（全窗口／最近两个到期年）。赛道历史倍数拟合覆盖 {fit_txt} 个公司季（{fit_pct}），其余回退 1.0（零漂移）。', '',
             '## 10 倍目标为什么不成立', '',
             f'三年实际涨跌幅的离散度决定了点位预测的误差量级：10% 分位 {q10:.1%}、中位 {q50:.1%}、90% 分位 {q90:.1%}，99% 分位 {q99:.1%}（约 {1+q99:.1f} 倍）、最大 {returns[-1]:.1%}（约 {1+returns[-1]:.1f} 倍）。+900% 的三年 10 倍落在极端右尾；在这样的分布上，把平均绝对误差压到起点价的 4%–5%（全窗口 {all_start/10:.2f} 元）在样本内没有先例。', '',
             f'- 旧模型在开发样本中仍差于“不变”假设（后复权 {old_all[1]:.2f} 对 {all_hfq:.2f} 元；仅 7.6% 的样本误差更低）；旧目标 {all_start/10:.2f} 元缺少可复现下界，仅作为已否证目标留档。要求把 MAE 降到当前十分之一，等于要求可复现模型在三年窗口上稳定达到起点价 4%–5% 的平均绝对误差，样本内没有先例。', '',
             '- 因此本报告只把零漂移作为可复现基准，把区间覆盖率与历史基率作为不确定性度量；预测不承诺收益，也不以 10 倍改善作为验收承诺。', '',
             '## 同样本比较', '',
             '以零漂移（目标价＝起点价）为基准。两个候选与原规则使用相同的股票、起点、终点和腾讯后复权序列，目标为基准 MAE 的十分之一。基准与候选数值从逐笔数据重新计算；旧模型为归档对照（旧版 oracle 已撤下，不再引用），不参与当前预测。', '',
             '| 范围 | 公司季 | 起点元 MAE | 零漂移后复权 MAE | 十分之一目标（后复权） | 盈利收益率 MAE | 赛道加权中位数 MAE | 有收益率估计 |',
             '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |']
    def compare(label, sample):
        base = mean(r[10] for r in sample)
        candidate = mean(r[19] for r in sample)
        return (f'| {label} | {len(sample)} | {mean(r[8] for r in sample):.2f} | {base:.2f} | {base/10:.2f} | {candidate:.2f} | '
                f'{mean(r[22] for r in sample):.2f} | {sum(r[16] is not None for r in sample)} |')
    lines.append(compare('全部', cases))
    if recent:
        lines.append(compare(f'{last_year-1}–{last_year} 到期', recent))
    lines.extend(['', '候选模型假设经营规模与估值不变，将过去 36 个月已披露归母净利润 TTM 对应的盈利收益率（1/PE）的中位数作为年现金收益代理，三年简单累计，不另加盈利增长。预测后复权价＝起点后复权价 × max(0, 1＋3×收益率)。至少需要 12 个有效月份，否则用起点值。此处的全部盈利可分配、复权价按比例变动均为简化假设；实际分红、资本开支、送转与再投资都可能使代理失真。', '',
        '第二个候选只用同赛道在预测月之前已到期的三年价格倍数，以起点后复权价为权重取中位数。这直接最小化训练样本中单个固定倍数的后复权 MAE。至少需覆盖两家公司及三个到期年份，否则回退零漂移。两个候选都保留逐笔预测、误差和回退记录，当前发布的点预测仍为零漂移。样本采用当前覆盖名单，三年窗口重叠，财务数据可能含追溯修订；最近两个到期年属于历史开发样本。后复权绝对价格的跨股均值会受到高复权基数股票影响。', '',
        '## 按赛道复核', '', '| 赛道 | 公司季 | 起点元 MAE | 零漂移后复权 MAE | 十分之一目标（后复权） | 盈利收益率 MAE | 赛道加权中位数 MAE | 有收益率估计 | 区间覆盖率 |',
        '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |'])
    for name in profiles:
        group = [r for r in cases if r[1] == name]
        if group:
            base = mean(r[10] for r in group)
            lines.append(f'| {name} | {len(group)} | {mean(r[8] for r in group):.2f} | {base:.2f} | {base/10:.2f} | {mean(r[19] for r in group):.2f} | {mean(r[22] for r in group):.2f} | {sum(r[16] is not None for r in group)} | {mean(r[14] == "是" for r in group):.1%} |')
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
    lines.extend(['', '## 赛道估值如何搭建', '',
        '以下是经营资产的估值设计和逐赛道外部研究入口。历史研报用于核对业务拆分、折现方法及同行口径，研报的历史目标价不进入价格回测。', '',
        '| 赛道 | 建模方法 | 主要业务驱动 | 资料 |', '| --- | --- | --- | --- |'])
    for name, p in profiles.items():
        lines.append(f"| {name} | {p['估值方法']} | {p['经营预测口径']} | [{p['披露样例']}披露]({p['来源']}) · [外部研究]({p['研究来源']}) |")
    lines.extend(['', f'本批 {asof} 发布的点预测在 {last_year+3} 年同月到期后才可前瞻检验。', ''])
    return lines


def report(profiles, cases, live):
    lines = report_lines(profiles, cases, live)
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