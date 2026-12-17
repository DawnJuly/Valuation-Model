"""Build the quarterly 3-year forecast panel and replicate the repository backtest exactly.

Data: model.json (history monthly price/multiple rows, stocks with track), 腾讯后复权月收盘.csv.
Replication target: 三年价格回测.csv (1994 rows; MAE hfq 308.73 vs flat 262.17).
"""
import csv, json, math, sys
from collections import defaultdict
from pathlib import Path
import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding='utf-8')
D = Path(r'D:/Files/02_Projects/Valuation-Model/share-finance/投资模型/数据')
OUT = Path(r'D:/AI/DSH-File/_work/scripts/forecast/out')
OUT.mkdir(parents=True, exist_ok=True)

def month(day):
    return int(day[:4]) * 12 + int(day[5:7]) - 1

def load():
    m = json.loads((D / 'model.json').read_text('utf8'))
    quotes = defaultdict(dict)
    with (D / '腾讯后复权月收盘.csv').open(encoding='utf-8-sig') as f:
        for code, day, close in list(csv.reader(f))[1:]:
            quotes[code][day] = float(close)
    return m, quotes

def histories(m):
    h = defaultdict(dict)
    for row in sorted(m['history'], key=lambda r: r[2]):
        if row[2] <= m['asof'] and row[9] and row[9] <= row[2]:
            h[row[0]][month(row[2])] = row
    return h

def repo_signals(hist, now, family):
    row = hist[now]
    index = {'净资产': 6, '周期': 6, '盈利': 5}.get(family)
    prior = [rec[index] for mo, rec in hist.items()
             if index and now - 60 <= mo < now and rec[index] and rec[index] > 0]
    ratio = 1.0
    if index and len(prior) >= 12 and row[index] and row[index] > 0:
        ratio = min(2.0, max(0.5, np.median(prior) / row[index]))
    return float(ratio)

def repo_evaluate(m, profiles, quotes):
    """Exact replica of three_year_prices.evaluate."""
    hs = histories(m)
    settled = defaultdict(list)
    backtest = []
    stocks = {s['code']: s for s in m['stocks']}
    months = sorted({mo for rows in hs.values() for mo in rows})
    asof_m = month(m['asof'])
    for origin in months:
        for code, hist in hs.items():
            if origin not in hist:
                continue
            row = hist[origin]
            day, spot = row[2], row[3]
            adjusted = quotes[code].get(day)
            if adjusted is None or spot <= 0:
                continue
            track = stocks[code]['track']
            ratio = repo_signals(hist, origin, profiles[track]['历史估值锚'])
            past = [r for r in settled[track] if r[0] < origin]
            drift = float(np.median([r[1] for r in past])) if len(past) >= 12 else 1.0
            candidate = max(0.5, min(2.0, drift)) * math.sqrt(ratio)
            use_candidate = (len({r[0] for r in past}) >= 8 and
                             sum(r[2] for r in past) < sum(r[3] for r in past))
            multiple = candidate if use_candidate else 1.0
            forecast = spot * multiple
            if day == m['asof']:
                continue
            if int(day[5:7]) % 3 or origin + 36 >= asof_m:
                continue
            target = next((d for d in quotes[code] if month(d) == origin + 36), None)
            if target is None:
                continue
            realized = spot * quotes[code][target] / adjusted
            candidate_error = abs(spot * candidate - realized)
            settled[track].append((origin + 36, realized / (spot * math.sqrt(ratio)),
                                   candidate_error, abs(spot - realized)))
            backtest.append(dict(code=code, track=track, origin=day, target=target, spot=spot,
                                 forecast=forecast, realized=realized,
                                 abs_err=abs(forecast - realized), flat_err=abs(spot - realized),
                                 candidate_err=candidate_error,
                                 ratio=ratio, drift=drift, candidate=candidate,
                                 use_candidate=use_candidate, multiple=multiple,
                                 adjusted=adjusted, target_hfq=quotes[code][target],
                                 hfq_err=abs(adjusted * multiple - quotes[code][target]),
                                 flat_hfq_err=abs(adjusted - quotes[code][target]),
                                 origin_m=origin, target_m=origin + 36))
    return backtest

def main():
    m, quotes = load()
    profiles = {r['赛道']: r for r in json.loads((D / '三年预测赛道.json').read_text('utf8'))}
    bt = repo_evaluate(m, profiles, quotes)
    pan = pd.DataFrame(bt).sort_values(['origin', 'code']).reset_index(drop=True)
    # validate against repo CSV
    ref = pd.read_csv(D / '三年价格回测.csv', encoding='utf-8-sig')
    print('replicated rows', len(pan), 'repo rows', len(ref))
    key = ['代码', '起点', '终点']
    merged = ref.merge(pan, left_on=['代码', '起点', '终点'], right_on=['code', 'origin', 'target'], how='outer', indicator=True)
    print('merge', merged['_merge'].value_counts().to_dict())
    both = merged[merged['_merge'] == 'both']
    for a, b in [('模型绝对误差', 'abs_err'), ('平价基准绝对误差', 'flat_err'), ('持续采用估值修正的误差', 'candidate_err'),
                 ('模型后复权绝对误差', 'hfq_err'), ('平价后复权绝对误差', 'flat_hfq_err')]:
        d = np.abs(both[a].astype(float) - both[b].astype(float))
        print(f'  {a}: max diff {d.max():.6g}, mean diff {d.mean():.6g}')
    print('repo MAE hfq %.4f flat %.4f ratio %.4f' % (pan.hfq_err.mean(), pan.flat_hfq_err.mean(), pan.hfq_err.mean()/pan.flat_hfq_err.mean()))
    print('repo MAE yuan %.4f flat %.4f ratio %.4f' % (pan.abs_err.mean(), pan.flat_err.mean(), pan.abs_err.mean()/pan.flat_err.mean()))
    print('use_candidate share %.3f, tracks candidate' % pan.use_candidate.mean(), pan.groupby('track')['use_candidate'].mean().round(2).to_dict())
    print('origin range', pan.origin.min(), pan.origin.max(), 'target range', pan.target.min(), pan.target.max())
    print('n codes', pan.code.nunique(), 'n by year', pan.origin.str[:4].value_counts().sort_index().to_dict())
    pan.to_pickle(OUT / 'panel_repo.pkl')
    pan.to_csv(OUT / 'panel_repo.csv', index=False, encoding='utf-8-sig')

if __name__ == '__main__':
    main()
