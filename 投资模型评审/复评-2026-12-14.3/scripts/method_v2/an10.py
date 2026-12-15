# -*- coding: utf-8 -*-
import sys, json
from collections import Counter
sys.path.insert(0, r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2')
from common import *
m=load()
m2=json.load(open(r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2\archive\model.json',encoding='utf-8'))
def facs(x):
    out=[]
    for f in x:
        if isinstance(f,dict): out.append((f.get('name'),f.get('weight')))
        else: out.append((f[0],f[1]))
    return out
print('== factors .2',facs(m2['factors']))
print('== factors .3',facs(m['factors']))
print('factor_ids',m.get('factor_ids'),' | ',m2.get('factor_ids'))
print('risk .3',m.get('risk_settings'),' .2',m2.get('risk_settings'))
print('== history ratios')
rat=Counter(); detail={}
for s in m['stocks']:
    if s.get('history_applied') and s.get('fund_lo'):
        rl=round(s['fair_plo']/((1+s['premium'])*s['fund_lo']),3)
        rh=round(s['fair_phi']/((1+s['premium'])*s['fund_hi']),3)
        rat[(rl,rh)]+=1
        detail[s['name']]=(round(s.get('anchor_profit') or 0,1),rl,rh,s.get('eps_anchor'))
print(' distribution',dict(rat)); print(' n applied',sum(1 for s in m['stocks'] if s.get('history_applied')),'not',[(s['name']) for s in m['stocks'] if not s.get('history_applied')])
for nm in ['五粮液','泸州老窖','招商银行','宁德时代','东鹏饮料','药明康德','恒瑞医药','中远海控','中国神华','贵州茅台','长江电力','中国平安','新华保险','中国太保','万华化学','海康威视','福耀玻璃','比亚迪']:
    s=[x for x in m['stocks'] if x['name']==nm][0]
    print('  %-5s applied=%s'%(nm,s.get('history_applied')), detail.get(nm))
print('== leaders status counts .3')
print(Counter((v.get('premium_status')) for v in m['leaders'].values()).most_common(20))
print('== 保险 json')
import glob
for p in glob.glob(r'D:\Files\06_财报\a_share_finance\投资模型\数据\*偿付*'):
    print(p); d=json.load(open(p,encoding='utf-8')); print(json.dumps(d,ensure_ascii=False)[:1600])
