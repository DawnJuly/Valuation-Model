# -*- coding: utf-8 -*-
"""probe_key.py — unique evidence for calc_v2 report."""
import json, zipfile, math, statistics, sys, io, collections
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
P = r'D:\Files\06_财报\a_share_finance\投资模型'
d = json.load(open(P+r'\数据\model.json', encoding='utf-8'))
old = json.loads(zipfile.ZipFile(P+r'\历史归档\快照-2026-12-14.2.zip').read('model.json').decode('utf-8'))
S = d['stocks']; by = {s['code']: s for s in S}
print('version', d['model_version'], '| factors:')
for i, f in enumerate(d['factors']):
    print('  f%d w=%s %s' % (i, f[1], f[0]))
print('factor_ids', d['factor_ids'])
print('selection', d['selection'], '| risk_settings', d['risk_settings'], '| hw', d['historical_weight'], '| innov', d['innov_margin'], d['innov_reinvestment'], d['innov_growth'])

print('\n== weight_present / missing ==')
c = collections.Counter()
miss = collections.defaultdict(list)
for s in S:
    c[s['weight_present']] += 1
    m = tuple(i for i in range(13) if i != 5 and s.get('factor%d' % i) is None)
    if m: miss[m].append((s['code'], s['name']))
print(dict(c))
for k, v in miss.items(): print('  missing', k, len(v), v)

print('\n== insurance (f2 solvency) ==')
solv = json.load(open(P+r'\数据\保险偿付能力-2026H1.json', encoding='utf-8'))
for s in S:
    if s['sector'] == '保险':
        print(s['code'], s['name'], 'ratio', s.get('f2_solvency'), 'entity', s.get('f2_solvency_entity'), 'date', s.get('f2_solvency_date'), 'f2', s.get('factor2'), '| solv file:', solv.get(s['code']))
for s in S:
    if s['sector'] == '银行':
        print('BANK', s['code'], s['name'], 'cap', s.get('capital'), 'npl', s.get('npl'), 'prov', s.get('provision'), 'f2', s.get('factor2'), 'wp', s['weight_present'], 'score', round(s['score'], 4))
bank = json.load(open(P+r'\数据\银行监管指标-2026Q3.json', encoding='utf-8'))
print('bank file 600919:', bank.get('600919'))

print('\n== leaders ==')
L = d['leaders']
ap = [k for k, v in L.items() if v.get('annual_premium', 0) > 0]
print('annual_premium>0:', len(ap), ap)
for k, v in L.items():
    if v.get('annual_premium', 0) > 0 and v['premium'] == 0:
        print('  blocked:', k, 'annual_prem', v['annual_premium'], 'status', v['premium_status'], 'ttm_ratio', v['ttm_ratio'], 'first', v['first'][1], 'second', v['second'][1])
sel = [s for s in S if s['selected']]
print('premium>0 total:', sum(1 for s in S if s['premium'] > 0), '| selected premium>0:', [(s['code'], s['name'], s['premium']) for s in S if s['premium'] > 0 and s['selected']])
print('premium>0 not selected:', [(s['code'], s['name'], s['premium']) for s in S if s['premium'] > 0 and not s['selected']])

print('\n== history .2 vs .3 ==')
h2 = old['history']; h3 = d['history']
print('.2 rows', len(h2), '| .3 rows', len(h3))
k2 = {(r[0], r[2]): r for r in h2}; k3 = {(r[0], r[2]): r for r in h3}
only2 = sorted(set(k2) - set(k3)); only3 = sorted(set(k3) - set(k2))
print('only in .2:', len(only2), '| only in .3:', len(only3))
print('sample only2:', [(k, k2[k][7], k2[k][5]) for k in only2[:8]])
print('only2 by code:', collections.Counter(k[0] for k in only2))
print('only2 date range:', (only2[0][1], only2[-1][1]) if only2 else None)
print('only2 source:', collections.Counter(k2[k][7] for k in only2))
print('only2 rows date<2018:', sum(1 for k in only2 if k[1] < '2018-01-01'))
print('.3 sources:', collections.Counter(r[7] for r in h3))
print('.3 date range:', h3[0][2], h3[-1][2], '| early<2018:', sum(1 for r in h3 if r[2] < '2018-01-01'))
# compare overlapping rows values
diffs = 0; samp = []
for k in set(k2) & set(k3):
    if k2[k][3:7] != k3[k][3:7] or k2[k][7] != k3[k][7]:
        diffs += 1
        if len(samp) < 5: samp.append((k, k2[k][3:8], k3[k][3:8]))
print('common rows with value diff:', diffs, samp)
# new rows in .3 have source name? which source
print('only3 sample:', [(k, k3[k][7]) for k in only3[:5]])
print('only2 sources by year:', collections.Counter((k[1][:4], k2[k][7]) for k in only2))

print('\n== anomalies ==')
def fmt(v, n=4):
    return 'None' if v is None else (f'{v:.{n}f}' if isinstance(v,(int,float)) else str(v))
print('negative/zero PE stocks:', [(s['code'], s['name'], s['pe'], s['factor6'], s['history_applied']) for s in S if s['pe'] is not None and s['pe'] <= 0])
print('earnings_ratio extreme (<0.7 or >1.5):')
for s in sorted(S, key=lambda x: (x.get('earnings_ratio') if x.get('earnings_ratio') is not None else 99)):
    er = s.get('earnings_ratio')
    if er is not None and (er < 0.7 or er > 1.5):
        print('  ', s['code'], s['name'], 'ratio', round(er, 4), 'status', s.get('earnings_status'), 'adjTTM', round(s['adj'], 2), 'adj5', round(s['adj5'], 2), 'f6', round(s['factor6'], 2) if s['factor6'] is not None else None, 'sel', s['selected'])
print('ROE5 vs roe divergence (|roe5-roe|>0.08 or sign diff):')
for s in S:
    if s['roe5'] is not None and s['roe'] is not None and (abs(s['roe5']-s['roe']) > 0.08 or s['roe5'] * s['roe'] < 0):
        print('  ', s['code'], s['name'], 'roe5', round(s['roe5'], 4), 'roe', round(s['roe'], 4), 'roe3', round(s['roe3'], 4) if s.get('roe3') is not None else None, 'anchor', round(s['roe_anchor'], 4), 'f0', round(s['factor0'], 2))
print('factor6 near 0 or 100:')
for s in S:
    f6 = s.get('factor6')
    if f6 is not None and (f6 < 0.5 or f6 > 99.5):
        print('  ', s['code'], s['name'], 'f6', repr(f6), 'gap', s.get('fair_gap'), 'price', s['price'], 'fair', round(s['fair_plo'], 4), round(s['fair_phi'], 4))
print('checks: bps*shares vs eq, price*shares vs market, eps5 vs adj5/shares, adj/shares vs eps, adj5 vs TTM?')
for s in S:
    bps_eq = s['bps'] * s['shares']
    mkt = s['price'] * s['shares']
    if s['eq'] is not None and abs(bps_eq - s['eq']) > 0.02:
        print('  BPS*shares!=eq', s['code'], s['name'], round(bps_eq, 3), round(s['eq'], 3), 'diff', round(bps_eq - s['eq'], 4))
    if s['market'] is not None and abs(mkt - s['market']) > max(0.02, 0.001 * s['market']):
        print('  price*shares!=market', s['code'], s['name'], round(mkt, 4), round(s['market'], 4), 'diff', round(mkt - s['market'], 4))
    if s['adj5'] is not None and s['shares']:
        eps5 = s['adj5'] / s['shares']
        if abs(eps5 - s['eps5']) > 1e-6:
            print('  eps5!=adj5/shares', s['code'], s['name'], eps5, s['eps5'])
print('adj5 vs TTM adj deviations:')
vals = []
for s in S:
    if s['adj5'] and s['adj'] is not None:
        vals.append((s['adj'] / s['adj5'], s['code'], s['name'], s['adj'], s['adj5']))
vals.sort()
print('  lowest:', [(round(v[0], 3), v[1], v[2], round(v[3], 2), round(v[4], 2)) for v in vals[:6]])
print('  highest:', [(round(v[0], 3), v[1], v[2], round(v[3], 2), round(v[4], 2)) for v in vals[-6:]])
print('dividend yield extremes:', [(s['code'], s['name'], round(s['div_yield'] * 100, 2), round(s['dps'], 3), s['div_count']) for s in sorted(S, key=lambda x: -(x['div_yield'] or 0))[:8]])
print('zero dividend:', [(s['code'], s['name'], s['dps'], s['div_count'], s['factor4']) for s in S if not s['dps']])
print('shares diff model vs em >1%:', [(s['code'], s['name'], round(s['shares'], 4), round(s['em_shares'], 4), round(s['shares'] / s['em_shares'] - 1, 4)) for s in S if s.get('em_shares') and abs(s['shares'] / s['em_shares'] - 1) > 0.01])
print('selected non-monotonic / tie check: scores equal?', len(S) - len({s['score'] for s in S}))
print('quota per sector + selected:')
secs = [x for x in d['sectors']]
g = collections.defaultdict(list)
for s in S: g[s['sector']].append(s)
for sec in secs:
    ss = sorted(g[sec], key=lambda x: (-x['score'], x['code']))
    n = len(ss); req = 3 if n <= 6 else math.ceil(n * 0.5); q = min(n, 5, req)
    picked = [x['code'] for x in ss if x['selected']]
    expect = [x['code'] for i, x in enumerate(ss) if i < q and x['score'] >= 55]
    print(' ', sec, 'n', n, 'quota', q, 'sel', len(picked), 'OK' if picked == expect else 'MISMATCH', [(x['name'], round(x['score'], 2), x['selected'], round(x['factor6'], 1) if x['factor6'] is not None else None) for x in ss])
