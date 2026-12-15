
import json, statistics
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
S=d['stocks']
for s in S:
    if s.get('q3diff') not in (None,0) or s.get('adjdiff') not in (None,0) or s.get('assets_diff') not in (None,0):
        print(s['code'], s['name'], 'q3', s['q3ths'], s['q3em'], s['q3diff'], '| adj', s['adjths'], s['adjem'], s['adjdiff'], '| asset', s['asset'], s['assets_em'], s['assets_diff'], '| chk', s.get('check'))
print('--- keys sample audit')
k=[x for x in S[0].keys() if x in ('q3ths','q3em','q3diff','adjths','adjem','adjdiff','assets_em','assets_diff','check','pdf','div_source','share_source','bps_eq','fcf_check','close_gap','div_gap','bps_gap','fcf_gap')]
print(k)
print(S[0].get('check'), S[0].get('bps'), S[0].get('bps_eq'), S[0].get('eq'), S[0].get('shares'))
print('annual_finance', S[0].get('annual_finance'))
