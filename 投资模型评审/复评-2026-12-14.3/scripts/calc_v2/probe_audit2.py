
import json
from collections import Counter
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
S=d['stocks']
keys=['q3diff','adjdiff','assets_diff','close_gap','div_gap','bps_gap','fcf_gap']
for k in keys:
    vals=[s.get(k) for s in S]
    print(k, Counter(vals).most_common(6))
for s in S:
    if s.get('q3diff') or s.get('adjdiff') or s.get('assets_diff') or s.get('bps_gap') or s.get('fcf_gap') or s.get('close_gap') or s.get('div_gap'):
        print(s['code'], s['name'], {k:s.get(k) for k in keys})
print('q3ths==?', [(s['code'], s['q3ths'], s['q3em']) for s in S[:3]])
print('fcf fields sample', [(s['code'], s['cfo'], s['capex'], s['fcf'], s['fcf_check'], s['fcf_gap']) for s in S[:3]])
print('bps fields', [(s['code'], s['bps'], s['bps_eq'], s['bps_gap'], s['eq'], s['shares']) for s in S[:3]])
print('close', [(s['code'], s['price'], s['em_close'], s['close_gap'], s['div_yield'], s['em_div_yield'], s['div_gap']) for s in S[:3]])
