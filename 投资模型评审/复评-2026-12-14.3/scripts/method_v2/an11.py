# -*- coding: utf-8 -*-
import sys, json
sys.path.insert(0, r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2')
from common import *
m=load()
s=[x for x in m['stocks'] if x['name']=='五粮液'][0]
print('stock keys:',list(s.keys()))
for k in ['score','base_score','long_bonus','risk_penalty','risk','risk_flags','bonus','penalty','long_record','earn_years','profitable_years','annual_earnings_sample','worst_drop','correction','factor3','growth3','factor0','roe_anchor','factor5','factor6']:
    if k in s: print(' ',k,'=',s[k])
print('top keys:',list(m.keys()))
print('== 已核实会计事项'); print(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\已核实会计事项.json',encoding='utf-8').read())
print('== 保险偿付 f2 relevance; 银行监管 keys'); d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\银行监管指标-2026Q3.json',encoding='utf-8')); print(list(d.items())[:2])
print('== outlook'); 
for k,v in m['outlook'].items(): print(' ',k,v)
print('== sectors keys fields',list(m['sectors'][0].keys()) if isinstance(m['sectors'],list) else list(m['sectors'].keys())[:5])
print('== valuation_history selected:')
for k in ['银行','保险','白酒','煤炭','电力','食品饮料','航运','动力电池','创新药','中药','医疗器械','计算机设备']:
    print(' ',k,m['valuation_history'].get(k))
print('== growth3/factor3 check:')
for nm in ['五粮液','宁德时代','东鹏饮料','药明康德','招商银行','中国神华','恒瑞医药']:
    x=[q for q in m['stocks'] if q['name']==nm][0]
    print('  %-5s growth3=%s factor3=%s'%(nm,x.get('growth3'),x.get('factor3')))
