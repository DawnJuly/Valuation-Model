# -*- coding: utf-8 -*-
import sys, json
sys.path.insert(0, r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2')
m2=json.load(open(r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2\archive\model.json',encoding='utf-8'))
print('keys',list(m2.keys()))
print('factors type',type(m2.get('factors')), json.dumps(m2.get('factors'),ensure_ascii=False)[:800])
print('stocks0 keys',list(m2['stocks'][0].keys()))
for nm in ['五粮液','宁德时代','招商银行']:
    a=[s for s in m2['stocks'] if s['name']==nm][0]
    print(nm, {k:a.get(k) for k in ('score','score_base','base_score','bonus','penalty','factor6','fair_plo','fair_phi','anchor_profit','fund_lo','fund_hi','premium','weight_present')})
print('leader sample', json.dumps(list(m2['leaders'].items())[0],ensure_ascii=False)[:600])
