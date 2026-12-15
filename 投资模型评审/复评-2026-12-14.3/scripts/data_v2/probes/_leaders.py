
import json, sys, os, gzip
sys.stdout.reconfigure(encoding='utf-8')
snap=r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\data_v2\snapshot'
m=json.load(open(os.path.join(snap,'model.json'),encoding='utf-8'))
print('version', m.get('model_version'), 'asof', m['asof'], 'nstocks', len(m['stocks']))
print('--- leaders ---')
for k,L in m.get('leaders',{}).items():
    f,s=L['first'],L['second']
    print(f"{k}: first={f[0]} {f[1]} | second={s[0]} {s[1]} | annual_ratio={L.get('ratio')} sample={L.get('sample')} annual_premium={L.get('annual_premium')} ttm_first={L.get('ttm_first')} ttm_second={L.get('ttm_second')} ttm_ratio={L.get('ttm_ratio')} status={L.get('premium_status')} premium={L.get('premium')}")
print('--- stocks risk-related ---')
for s in m['stocks']:
    if s.get('worst_drop') is not None and s['worst_drop']<=-0.30:
        print(f"{s['code']} {s['name']} {s['sector']}: worst_drop={s['worst_drop']:.4f} period={s.get('worst_period')} correction={s.get('correction')} risk_note={s.get('risk_note')}")
print('--- 五粮液 full risk ---')
s=[x for x in m['stocks'] if x['code']=='000858.SZ'][0]
for k in ('rev','parent','adj','adj5','adj3annual','earnings_ratio','earnings_status','q_yoy','ytd_cagr2','factor7','anchor_profit','worst_drop','worst_period','correction','risk_note','factor0','factor1'): print(k, '=', s.get(k))
