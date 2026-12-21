"""Walk-forward test of a lagged-return analogue forecast against zero drift."""
import math
from collections import defaultdict
from statistics import mean

from expansion import DATA, read_rows
from three_year_prices import month, weighted_median, save_rows


def run():
    markets = defaultdict(dict)
    for name in ('腾讯后复权月收盘.csv', '新增公司复权行情.csv'):
        for r in read_rows(DATA / name):
            markets[r['代码']][month(r['日期'])] = (r['日期'], float(r['后复权收盘']))
    episodes = [(r['代码'], r['起点'], r['终点'], float(r['起点后复权价']), float(r['后复权实际价']), '原104家')
                for r in read_rows(DATA / '三年价格回测.csv')]
    for code in {r['代码'] for r in read_rows(DATA / '新增公司基准日股本.csv')}:
        quotes = markets[code]
        for m, (day, price) in quotes.items():
            if m % 3 == 2 and m + 36 in quotes and m + 36 < month('2026-12-18'):
                end, actual = quotes[m + 36]
                episodes.append((code, day, end, price, actual, '新增公司'))
    samples = []
    for code, start, end, initial, actual, group in sorted(episodes, key=lambda r: (r[1],r[0])):
        lag = markets[code].get(month(start)-12)
        feature = math.log(initial / lag[1]) if lag else None
        samples.append((start, end, code, group, initial, actual, feature))

    errors = []
    for start, end, code, group, initial, actual, feature in samples:
        # Use only labels which had fully matured before the forecast month.
        prior = [(abs(x-feature), math.log(y/p), p) for _, settled, _, _, p, y, x in samples
                 if settled[:7] < start[:7] and x is not None and feature is not None]
        growth = 0
        if len(prior) >= 80:
            nearest = sorted(prior, key=lambda r:r[0])[:80]
            growth = .5 * max(-.4, min(.4, weighted_median([(r,w) for _,r,w in nearest])))
        target = initial * math.exp(growth)
        errors.append((code,group,start,end,initial,actual,target,abs(initial-actual),abs(target-actual)))
    save_rows(DATA / '扩样三年逐笔检验.csv',
              ('代码','样本','起点','终点','起点后复权','实际后复权','候选预测','零漂移绝对误差','候选绝对误差'),errors)
    for group in ('原104家','新增公司','合并'):
        for cutoff in ('2016','2025'):
            subset = [r for r in errors if (group=='合并' or group==r[1]) and r[3]>=cutoff]
            baseline, candidate = (mean(r[i] for r in subset) for i in (-2,-1))
            print(group, cutoff, len(subset), '%.2f %.2f %.2f %.3f' %
                  (baseline, candidate, baseline / 10, baseline / candidate))


if __name__ == '__main__':
    run()

