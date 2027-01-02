#!/usr/bin/env python3
"""全样本审计：复核离群问题是否外溢，并量化风险参数与替代口径的影响。

读取正式快照 model.json 与本地财务缓存，复算：
1. 当前 47 家中性价对现价的分布与离群；
2. 资本成本与剩余收益政策敏感性（银行行业风险溢价、剩余收益衰减、旧覆盖层、无风险利率、β 异常值规则开关）；
3. 替代口径（食品饮料统一现金桥、煤炭/油气永续增长为零、终值留存扣减）；
4. 按当前模型反解部分公司的市场隐含股权成本。

运行：python -X utf8 -B 模型/研究/全样本审计.py [--json]
结果写入同目录 全样本审计_结果.json。脚本只读正式快照，不修改模型。
"""
from __future__ import annotations

import argparse
import copy
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for folder in (ROOT / '模型' / '代码', ROOT / '模型' / '代码' / 'shared'):
    sys.path.insert(0, str(folder))

import cost_of_capital as coc  # noqa: E402
import industry_valuation as iv  # noqa: E402
from diagnostics import _bisect
from audit import cash_quality  # noqa: E402

DATA = ROOT / '模型' / '数据'
CACHE = ROOT / '采集' / '数据' / '采集缓存' / 'finance' / 'ths'
MODEL = json.loads((DATA / 'model.json').read_text(encoding='utf-8'))
PROFILES = json.loads((DATA / '行业估值方法.json').read_text(encoding='utf-8'))
ASOF = MODEL['asof']


def gap_rows(out):
    rows = []
    for code, (stock, cases) in out.items():
        value = cases[1]
        rows.append({'code': code, 'name': stock['name'], 'sector': stock['sector'],
                     'price': stock['price'], 'central': value,
                     'gap': (value / stock['price'] - 1) if value is not None else None})
    rows.sort(key=lambda row: (row['gap'] is None, row['gap']))
    return rows


def summarize(rows):
    valid = [row for row in rows if row['gap'] is not None]
    gaps = [row['gap'] for row in valid]
    return {'count': len(valid), 'median': statistics.median(gaps), 'mean': statistics.mean(gaps),
            'min': valid[0], 'max': valid[-1], 'below_price': sum(g < 0 for g in gaps),
            'above_price': sum(g > 0 for g in gaps),
            'below_20pct': [row for row in valid if row['gap'] < -0.20],
            'above_50pct': [row for row in valid if row['gap'] > 0.50][::-1]}


def evaluate(mutate=None, *, rf=None, floor=None, sector_floors=None, outlier_rule=True, outlier=None,
             srp=None, fade=None):
    """在内存副本上重算全部公司；模块常量在 finally 中恢复，不污染后续情景。"""
    saved = (coc.RISK_FREE, coc.BETA_FLOOR, dict(coc.SECTOR_COST_OF_EQUITY_FLOOR),
             coc.BETA_OUTLIER_LOW, coc.BETA_OUTLIER_HIGH, dict(coc.SECTOR_RISK_PREMIUM),
             iv.RI_FADE_YEARS)
    try:
        data = copy.deepcopy(MODEL)
        if mutate is not None:
            mutate(data)
        if rf is not None:
            coc.RISK_FREE = rf
        if floor is not None:
            coc.BETA_FLOOR = floor
        if sector_floors is not None:
            coc.SECTOR_COST_OF_EQUITY_FLOOR = dict(sector_floors)
        if srp is not None:
            coc.SECTOR_RISK_PREMIUM = dict(srp)
        if fade is not None:
            iv.RI_FADE_YEARS = fade
        if not outlier_rule:
            coc.BETA_OUTLIER_LOW, coc.BETA_OUTLIER_HIGH = -1e9, 1e9
        elif outlier is not None:
            coc.BETA_OUTLIER_LOW, coc.BETA_OUTLIER_HIGH = outlier
        iv.prepare(data, CACHE)
        cash_quality(data, CACHE)
        out = {}
        for stock in data['stocks']:
            cases = iv.run_cases(copy.deepcopy(stock), PROFILES[stock['sector']],
                                 data['sectors'][stock['sector']], ASOF)
            out[stock['code']] = (stock, cases)
        return gap_rows(out)
    finally:
        (coc.RISK_FREE, coc.BETA_FLOOR, coc.SECTOR_COST_OF_EQUITY_FLOOR,
         coc.BETA_OUTLIER_LOW, coc.BETA_OUTLIER_HIGH, coc.SECTOR_RISK_PREMIUM,
         iv.RI_FADE_YEARS) = saved


def policy_scans():
    scenarios = [
        ('baseline', {}),
        ('no_bank_srp', {'srp': {}}),
        ('no_securities_floor', {'sector_floors': {}}),
        ('no_ri_fade', {'fade': 0}),
        ('no_bank_srp_no_ri_fade', {'srp': {}, 'fade': 0}),
        ('no_outlier_rule', {'outlier_rule': False}),
        ('beta_floor_080', {'floor': 0.80}),
        ('prior_policy_overlay', {'floor': 0.80, 'sector_floors': {'银行': 0.100, '证券': 0.085}, 'srp': {}, 'fade': 0}),
        ('rf156', {'rf': coc.RISK_FREE_SPOT}),
        ('beta_floor_080_rf156', {'floor': 0.80, 'rf': coc.RISK_FREE_SPOT}),
        ('no_outlier_rf156', {'outlier_rule': False, 'rf': coc.RISK_FREE_SPOT}),
    ]
    result = {}
    for name, kwargs in scenarios:
        rows = evaluate(**kwargs)
        summary = summarize(rows)
        result[name] = {
            'median': summary['median'], 'mean': summary['mean'],
            'min': summary['min'], 'max': summary['max'],
            'below_price': summary['below_price'], 'above_price': summary['above_price'],
            'rows': rows,
        }
    return result


def alternative_scans():
    result = {}

    def all_food_cash_bridge(data):
        revision = data['conflict_revision']
        for stock in data['stocks']:
            if stock['sector'] == '食品饮料':
                revision['cash_bridge'][stock['code']] = {
                    'reserve_ratio': 0.1, 'financial_asset_factor': 0.95,
                    'source': '全样本审计敏感性：按行业统一覆盖现金桥',
                }

    rows = evaluate(all_food_cash_bridge)
    result['food_beverage_cash_bridge_all'] = {'summary': summarize(rows), 'rows': rows}

    def resource_zero_growth(data):
        for sector in ('煤炭', '油气与石化'):
            data['sectors'][sector][3:5] = [0.0, 0.0]

    rows = evaluate(resource_zero_growth)
    result['resource_zero_terminal_growth'] = {'summary': summarize(rows), 'rows': rows}

    rows = evaluate(rf=coc.RISK_FREE_SPOT)
    result['risk_free_spot'] = {'summary': summarize(rows), 'rows': rows}
    return result


def terminal_retention_scan():
    """只在终值乘留存因子 (1-g/ROE)；所有者收益已扣资本开支，因此仅作上界敏感性。"""
    data = copy.deepcopy(MODEL)
    iv.prepare(data, CACHE)
    cash_quality(data, CACHE)
    rows = []
    for stock in data['stocks']:
        sector = stock['sector']
        profile = PROFILES[sector]
        if sector in ('银行', '证券', '保险', '高速公路'):
            continue
        forecast = stock.get('forecast_inputs') or {}
        method = forecast.get('method')
        if method not in (None, 'owner_cycle'):
            continue
        cases = iv.run_cases(stock, profile, data['sectors'][sector], ASOF)
        base = cases[1]
        if base is None:
            continue
        parts = stock.get('central_dcf')
        if not parts:
            continue
        growth = parts['growth']
        roe = stock.get('roe') or 0.10
        retention = max(0.0, min(1.0, 1 - growth / max(roe, 0.02)))
        value = base - parts['terminal'] * (1 - retention)
        rows.append({'code': stock['code'], 'name': stock['name'], 'sector': sector,
                     'base': base, 'price': stock['price'], 'base_gap': base / stock['price'] - 1,
                     'value': value, 'gap': value / stock['price'] - 1,
                     'retention': retention, 'roe': roe, 'growth': growth})
    rows.sort(key=lambda row: row['base_gap'])
    return {'summary': {
                'count': len(rows),
                'mean_base': statistics.mean(row['base_gap'] for row in rows),
                'mean_retention': statistics.mean(row['gap'] for row in rows),
                'median_base': statistics.median(row['base_gap'] for row in rows),
                'median_retention': statistics.median(row['gap'] for row in rows),
            }, 'rows': rows}


def implied_cost_of_equity():
    """按现价反解使中性价等于股价的折现率。

    对以 Ke 折现的公司只改 Ke；对企业 FCFF 改 WACC（同时同步 Ke 字段以保持一致）。
    保险与分段收费权未纳入单利率反解。
    输出仍沿用 implied_ke 字段名，另记 discount_basis 说明反解的是 Ke 还是 WACC。
    """
    targets = []
    for stock in MODEL['stocks']:
        sector = stock['sector']
        if sector in ('保险', '高速公路'):
            continue
        targets.append(stock)
    rows = []
    for stock in targets:
        coc = stock['cost_of_capital']
        method = (stock.get('forecast_inputs') or {}).get('method')
        uses_wacc = method == 'enterprise'
        basis = 'wacc' if uses_wacc else 'ke'

        def central(rate):
            trial = copy.deepcopy(stock)
            trial['cost_of_capital']['cost_of_equity'] = rate
            if uses_wacc:
                trial['cost_of_capital']['wacc'] = rate
            cases = iv.run_cases(trial, PROFILES[stock['sector']], MODEL['sectors'][stock['sector']], ASOF)
            return cases[1]

        # 修复情景利率需严格大于 2%，中性比修复高 150bp。
        try:
            implied = _bisect(central, .03500001, 2., stock['price'])
        except ValueError:
            implied = None
        model_rate = coc.get('wacc') if uses_wacc else coc.get('cost_of_equity')
        rows.append({'code': stock['code'], 'name': stock['name'], 'sector': stock['sector'],
                     'price': stock['price'], 'central': central(model_rate),
                     'implied_ke': implied, 'model_ke': model_rate, 'discount_basis': basis})
    rows.sort(key=lambda row: (row['implied_ke'] is None, row['implied_ke']))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json', action='store_true', help='只向标准输出打印 JSON')
    args = parser.parse_args()

    baseline_rows = evaluate()
    published = {s['code']: s.get('val_central_final') for s in MODEL['stocks']
                 if not s.get('publication_hold') and not s.get('val_partial')}
    for row in baseline_rows:
        if row['code'] in published and row['central'] != published[row['code']]:
            raise ValueError(f"{row['name']} 审计基准与发布价不符")
    baseline = summarize(baseline_rows)
    policies = policy_scans()
    alternatives = alternative_scans()
    retention = terminal_retention_scan()
    implied = implied_cost_of_equity()
    result = {
        'asof': ASOF,
        'baseline': {'summary': baseline, 'rows': baseline_rows},
        'policy_scans': policies,
        'alternatives': {name: {'summary': value['summary'], 'rows': value['rows']} for name, value in alternatives.items()},
        'terminal_retention': retention,
        'implied_cost_of_equity': implied,
    }
    output = Path(__file__).with_name('全样本审计_结果.json')
    temporary = output.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    temporary.replace(output)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    print(f'asof={ASOF} 公司数={baseline["count"]} 中性/现价中位={baseline["median"]:+.1%} 均值={baseline["mean"]:+.1%}')
    print(f'低于市价 {baseline["below_price"]} 家，高于市价 {baseline["above_price"]} 家')
    print(f'最低 {baseline["min"]["name"]} {baseline["min"]["gap"]:+.1%}；最高 {baseline["max"]["name"]} {baseline["max"]["gap"]:+.1%}')
    print('政策情景（全样本中位/最高/最低）：')
    for name, scan in policies.items():
        print(f'  {name:28s} median={scan["median"]:+.1%} max={scan["max"]["name"]}{scan["max"]["gap"]:+.1%} min={scan["min"]["name"]}{scan["min"]["gap"]:+.1%}')
    print('替代口径（中位/均值）：')
    for name, scan in alternatives.items():
        summary = scan['summary']
        print(f'  {name:28s} median={summary["median"]:+.1%} mean={summary["mean"]:+.1%}')
    print(f'终值留存敏感性：{retention["summary"]["count"]} 家，均值 {retention["summary"]["mean_base"]:+.1%}→{retention["summary"]["mean_retention"]:+.1%}，中位 {retention["summary"]["median_base"]:+.1%}→{retention["summary"]["median_retention"]:+.1%}')
    for sector in ('银行', '证券'):
        values = [row['implied_ke'] for row in implied if row['sector'] == sector and row['implied_ke'] is not None]
        if values:
            print(f'市场隐含要求回报中位：{sector} {100 * statistics.median(values):.1f}%')
    print(f'结果已写入 {output}')


if __name__ == '__main__':
    main()
