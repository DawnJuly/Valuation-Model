# -*- coding: utf-8 -*-
"""Reproduce method report evidence: 3y backtest vs flat, target-vs-fair conflicts.
Read-only inputs under D:/Files/02_Projects/Valuation-Model/share-finance/投资模型/数据.
Run: python forecast_metrics.py
"""
import csv, json, math, os, statistics as st
BASE = r'D:/Files/02_Projects/Valuation-Model/share-finance/投资模型/数据'
def read_csv(name):
    with open(os.path.join(BASE, name), encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))
def f(x):
    try: return float(x)
    except: return None
rows = read_csv('三年价格回测.csv')
for r in rows:
    r['_m'] = f(r['模型绝对误差']); r['_b'] = f(r['平价基准绝对误差'])
    r['_ma'] = f(r['模型后复权绝对误差']); r['_ba'] = f(r['平价后复权绝对误差'])
    r['_year'] = r['起点'][:4]
    r['_adj'] = abs(r['_m'] - r['_b']) > 1e-9
def mae(rs, k): return sum(r[k] for r in rs) / len(rs)
def stat(rs, label):
    if not rs: return {}
    ma, ba = mae(rs, '_m'), mae(rs, '_b')
    maa, baa = mae(rs, '_ma'), mae(rs, '_ba')
    better = sum(1 for r in rs if r['_m'] < r['_b'] - 1e-9)
    return {'label': label, 'n': len(rs), 'mae_start': round(ma, 2), 'flat_start': round(ba, 2),
            'ratio_start': round(ma / ba, 3), 'mae_adj': round(maa, 2), 'flat_adj': round(baa, 2),
            'ratio_adj': round(maa / baa, 3), 'better_pct': round(100 * better / len(rs), 1)}
out = {'backtest': {}, 'target_vs_fair': {}}
out['backtest']['all'] = stat(rows, 'all')
adj = [r for r in rows if r['_adj']]
out['backtest']['adjusted'] = stat(adj, 'adjusted')
# 2025-26 maturity subset: 终点 2025/2026
mat = [r for r in rows if r['终点'][:4] in ('2025', '2026')]
out['backtest']['maturity_2025_26'] = stat(mat, 'maturity_2025_26')
out['backtest']['adjusted_by_year'] = {y: stat([r for r in adj if r['_year'] == y], y) for y in sorted(set(r['_year'] for r in adj))}
# actual returns on flat rows / all: actual / start price - 1 (start-yuan actual is split-adjusted? use 实际折合起点元/起点价)
rets = []
for r in rows:
    s, a = f(r['起点价']), f(r['实际折合起点元'])
    if s and a and s > 0: rets.append(a / s - 1)
rets.sort()
def q(p):
    i = min(len(rets) - 1, max(0, int(round((len(rets) - 1) * p))))
    return rets[i]
out['actual_3y_return'] = {'n': len(rets), 'mean': round(100 * st.mean(rets), 1), 'median': round(100 * st.median(rets), 1),
    'p10': round(100 * q(.10), 1), 'p25': round(100 * q(.25), 1), 'p75': round(100 * q(.75), 1), 'p90': round(100 * q(.90), 1), 'p99': round(100 * q(.99), 1)}
# current target vs fair
model = json.load(open(os.path.join(BASE, 'model.json'), encoding='utf-8'))
by = {s['name']: s for s in model['stocks']}
cur = read_csv('三年价格预测.csv')
def g(r, k):
    try: return float(r[k])
    except: return None
conf = []
for r in cur:
    name = r.get('公司') or r.get('名称')
    s = by.get(name)
    if not s: continue
    tgt = g(r, '三年目标折合起点元')
    if tgt is None: continue
    lo, hi, c = s.get('fair_plo'), s.get('fair_phi'), s.get('val_central_final')
    if lo is None or hi is None: continue
    conf.append({'name': name, 'method': r.get('采用方法'), 'target': tgt, 'ret': round(100 * (tgt / s['price'] - 1), 1),
                 'fair_lo': round(lo, 2), 'fair_hi': round(hi, 2), 'central': round(c, 2) if c else None,
                 'above_hi': tgt > hi, 'above_central': (c is not None and tgt > c), 'below_lo': tgt < lo,
                 'f6': round(s.get('factor6') or 0, 1)})
ca = [x for x in conf if x['method'] != '平价基准']
out['target_vs_fair'] = {'n': len(conf), 'adjusted_n': len(ca), 'adjusted_above_hi': sum(x['above_hi'] for x in ca),
    'adjusted_above_central': sum(x['above_central'] for x in ca), 'adjusted_below_lo': sum(x['below_lo'] for x in ca),
    'conflicts': ca}
os.makedirs(r'D:/AI/DSH-File/_work/scripts/research', exist_ok=True)
json.dump(out, open(r'D:/AI/DSH-File/_work/scripts/research/forecast_metrics.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in out.items() if k != 'target_vs_fair'}, ensure_ascii=False, indent=1))
print({k: v for k, v in out['target_vs_fair'].items() if k != 'conflicts'})
