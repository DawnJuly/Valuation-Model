"""Legacy 2026-12-14.2 scoring entry and shared helpers.

The apply path only accepts a 2026-12-14.2 snapshot. Current releases are
revalued by industry_valuation.py and repriced by refresh_prices.py; this
module remains because generate_reports.py imports scenarios() and
revise_model.py imports the helper functions.
"""

import argparse
import copy
import gzip
import json
import statistics
from datetime import date
from pathlib import Path

from industry_models import for_sector
from industry_models.common import insurance_factor2
from refresh_prices import ago, clip, update_prices_and_scores

PACKAGE = Path(__file__).resolve().parents[1]
MODEL_VERSION = '2026-12-14.2'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def number(value):
    if value in (None, '', '--', '-'):
        return None
    return float(value)


def median(series, minimum):
    valid = [x for x in series if x is not None]
    return statistics.median(valid) if len(valid) >= minimum else None


def growth(current, previous, years=1):
    if current is None or previous is None or previous <= 0:
        return None
    if years == 1:
        return current / previous - 1
    return (current / previous) ** (1 / years) - 1 if current > 0 else None


def earnings_inputs(stock, cache):
    path = cache / f'{stock["code"]}-benefit.json.gz'
    with gzip.open(path, 'rt', encoding='utf-8') as stream:
        raw = json.load(stream)
    period = date.fromisoformat(stock['period'])
    amounts = {
        row['REPORT_DATE'][:10]: number(row.get('THS_index_deduct_holder_net_profit'))
        for row in raw if row['REPORT_DATE'][:10] <= stock['period']
    }
    amounts = {day: value / 1e8 if value is not None else None for day, value in amounts.items()}
    last_full_year = period.year - (period.month != 12)
    annual = [amounts.get(f'{year}-12-31') for year in range(last_full_year, last_full_year-5, -1)]
    stock['adj3annual'] = median(annual[:3], 2)
    stock['annual_earnings_sample'] = annual
    anchors = [(stock['adj'], 2), (stock['adj3annual'], 1), (stock['adj5'], 1)]
    available = [(profit, w) for profit, w in anchors if profit is not None]
    stock['anchor_profit'] = sum(p*w for p,w in available) / sum(w for _,w in available) if available else None
    stock['earnings_ratio'] = stock['adj'] / stock['adj5'] if stock['adj'] is not None and stock['adj5'] and stock['adj5'] > 0 else None
    stock['earnings_status'] = ('历史基准不可比' if stock['earnings_ratio'] is None
                                else '盈利明显低于五年' if stock['earnings_ratio'] < .70
                                else '盈利达到五年基准的70%')
    latest = amounts.get(period.isoformat())
    base = amounts.get(ago(period, 2).isoformat())
    stock['ytd_cagr2'] = growth(latest, base, 2)
    signals = [max(-.25, min(.25, x)) for x in (stock['q_yoy'], stock['ytd_cagr2']) if x is not None]
    stock['factor7'] = clip(50 + 200 * statistics.mean(signals)) if signals else None
    stock['trend_inputs'] = len(signals)


def leader_guard(data, source):
    periods = sorted(source)
    assert len(periods) == 2, '需要最近两个同比期间的累计扣非'
    base, latest = periods
    assert latest == data['stocks'][0]['period'] and base == ago(date.fromisoformat(latest), 1).isoformat()

    def ttm(member):
        symbol, _, annual, *_ = member
        values = [source[period].get(symbol[:6], {}).get('DEDUCT_PARENT_NETPROFIT') for period in periods]
        if annual is None or any(value is None for value in values):
            return None
        return annual + (values[1] - values[0]) / 1e8

    for leader in data['leaders'].values():
        annual_ratio = leader['ratio']
        leader['annual_premium'] = min(.08, .02 + .02 * (annual_ratio - 2)) if annual_ratio and annual_ratio >= 2 else 0
        first, second = ttm(leader['first']), ttm(leader['second'])
        ratio = first / second if first is not None and second is not None and first > 0 and second > 0 else None
        leader.update(ttm_first=first, ttm_second=second, ttm_ratio=ratio, ttm_period=latest)
        if not leader['annual_premium']:
            status = '年报倍数未达标'
        elif leader['sample'] < 3:
            status = '同行样本少于3家'
        elif ratio is None:
            status = 'TTM数据不可比'
        elif ratio < 2:
            status = 'TTM倍数低于2'
        else:
            status = '通过双期核验'
        leader['premium_status'] = status
        leader['premium'] = leader['annual_premium'] if status == '通过双期核验' else 0
    for stock in data['stocks']:
        leader = data['leaders'][stock['track']]
        stock['premium'] = leader['premium'] if stock['code'] == leader['first'][0] else 0


def apply(data, cache, peer_data, solvency):
    if (data.get('model_version') != MODEL_VERSION or data.get('factor_ids')
            or data.get('risk_settings')):
        raise ValueError('旧版评审入口仅接受 2026-12-14.2 快照；当前快照请使用 industry_valuation.py 重算，或用 refresh_prices.py 刷新行情。')
    data['model_version'] = MODEL_VERSION
    data['factors'][5][1:3] = [0, '历史PE/PB相对位置，仅供观察，默认0%。恢复权重前应考虑与模型估值余量重叠。']
    data['factors'][6][1:3] = [20, '模型价格中值/收盘价减1，−50%至+50%线性映射；估值默认已含合格历史参考。']
    data['factors'][7][2] = '单季扣非同比和本期累计扣非较两年前同期的年复合增长各半，各自截断至±25%；缺一项用另一项。'
    for stock in data['stocks']:
        earnings_inputs(stock, cache)
        stock['moat_evidence_type'] = ('公司专属核验线索' if stock['code'] in data['company_evidence']
                                       else '行业通用核验线索')
        if stock['sector'] == '保险':
            point = solvency[stock['code']]
            stock.update(f2_solvency=point['ratio'], f2_solvency_date=point['period'],
                         f2_solvency_entity=point['entity'], f2_solvency_url=point['source'])
            stock['factor2'] = insurance_factor2(for_sector('保险'), point['ratio'])
    leader_guard(data, peer_data)
    return update_prices_and_scores(data, ago(date.fromisoformat(data['asof']), 5).isoformat())


def scenarios(data):
    """Rerank the current sample one assumption at a time."""
    cutoff = ago(date.fromisoformat(data['asof']), 5).isoformat()
    configs = [
        ('默认', (), None),
        ('护城河权重归零', (9, 10, 11, 12), None),
        ('周期权重归零', (8,), None),
        ('龙头溢价归零', (), 'premium'),
        ('PE仅用TTM扣非', (), 'earnings'),
        ('ROE评分统一22%上限', (), 'roe'),
        ('最低分改为60', (), 'threshold'),
    ]
    if data.get('review_policy'):
        configs=[item if item[0]!='护城河权重归零' else ('护城河中性化',(), 'moat_neutral') for item in configs]
        configs.extend([(f'估值权重 {w}%',(),('valuation',w)) for w in (10,20,24)])
        configs.extend([(f'行业要求回报 {shift*100:+.0f} 个百分点',(),('r_shift',shift))
                        for shift in (-.02,-.01,.01,.02)])
        configs.append(('关闭行业倍数校准',(), 'history'))
    if data.get('industry_valuation'):
        configs=[item for item in configs if item[2] not in ('earnings','history')]
        configs.append(('显式期现金流增长设为零',(), 'zero_forecast_growth'))
    for label, indices, adjustment in configs:
        scenario = copy.deepcopy(data)
        for index in indices:
            ids=scenario.get('factor_ids',list(range(len(scenario['factors']))))
            scenario['factors'][ids.index(index)][1] = 0
        if adjustment == 'premium':
            scenario['suppress_premium']=True
            for stock in scenario['stocks']:
                stock['premium'] = 0
        if adjustment == 'earnings':
            for stock in scenario['stocks']:
                if scenario['sectors'][stock['sector']][0] == 'PE':
                    stock['anchor_profit'] = stock['adj']
        if adjustment == 'threshold':
            scenario['selection']['min_score'] = 60
        if adjustment == 'roe':
            for stock in scenario['stocks']:
                roe=stock.get('roe_anchor',stock['roe5'])
                if roe is not None:
                    stock['factor0'] = clip(roe / .22 * 100)
        if adjustment == 'moat_neutral':
            for stock in scenario['stocks']:
                for index in (9,10,11,12):
                    stock[f'factor{index}']=50
        if adjustment == 'history':
            scenario['historical_weight']=0
        if adjustment == 'zero_forecast_growth':
            for profile in scenario['industry_valuation'].values():
                profile['growth']=0
        if isinstance(adjustment,tuple):
            method,value=adjustment
            if method=='valuation':
                focal=scenario['factor_ids'].index(6)
                total=sum(x[1] for x in scenario['factors'])
                multiplier=(100-value)/(total-scenario['factors'][focal][1])
                for index,factor in enumerate(scenario['factors']):
                    factor[1]=value if index==focal else factor[1]*multiplier
            else:
                for assumption in scenario['sectors'].values():
                    assumption[1]+=value
                    assumption[2]+=value
        selected = update_prices_and_scores(scenario, cutoff)
        yield label, selected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--cache', type=Path, default=PACKAGE.parent/'数据/采集缓存/finance/ths')
    parser.add_argument('--peers', type=Path, default=PACKAGE/'数据/龙头TTM核验-2026Q3.json')
    parser.add_argument('--solvency', type=Path, default=PACKAGE/'数据/保险偿付能力-2026H1.json')
    args = parser.parse_args()
    if args.snapshot.resolve() == args.output.resolve():
        parser.error('使用独立输出路径，保留修订前快照')
    data = read(args.snapshot)
    selected = apply(data, args.cache, read(args.peers), read(args.solvency))
    args.output.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    print(f'{MODEL_VERSION}，复算 {len(data["stocks"])} 家，研究池 {len(selected)} 家')


if __name__ == '__main__':
    main()
