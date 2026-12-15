# -*- coding: utf-8 -*-
import sys, json, csv
sys.path.insert(0, r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2')
from common import *
m=load(); m2=json.load(open(r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2\archive\model.json',encoding='utf-8'))
by2={s['name']:s for s in m2['stocks']}
S=m['stocks']
print('== selected 37: rank,score,base,bonus,pen,price,fairLo,fairHi,gap%,f6,f0,f1,f2,f3,f4,f7,f8,moat,prem,status')
for s in sorted([x for x in S if x['selected']], key=lambda x:x['score'], reverse=True):
    mw=(8*s['factor9']+6*s['factor10']+4*s['factor11']+6*s['factor12'])/24
    print('%2d %-5s sc%6.2f base%6.2f b%d p%-2d px%8.2f fair%7.2f-%7.2f gap%+6.1f%% f6%5.1f f0%5.1f f1%5.1f f2%5.1f f3%5.1f f4%5.1f f7%5.1f f8%5.1f moat%5.1f prem%5.2f %s'%(s['rank'],s['name'],s['score'],s['score_base'],s['bonus'],s['penalty'],s['price'],s['fair_plo'],s['fair_phi'],100*s['fair_gap'],s['factor6'],s['factor0'],s['factor1'],s['factor2'],s['factor3'],s['factor4'],s['factor7'],s['factor8'],mw,s['premium'],s['price_status']))
print('\n== 13 excluded score>=55:')
for s in sorted([x for x in S if not x['selected'] and x['score']>=55], key=lambda x:-x['score']):
    print(' %-5s %-4s sc%6.2f base%6.2f b%d p%-2d px%8.2f fair%7.2f-%7.2f gap%+6.1f%% %s prem%.2f'%(s['name'],s['sector'],s['score'],s['score_base'],s['bonus'],s['penalty'],s['price'],s['fair_plo'],s['fair_phi'],100*s['fair_gap'],s['price_status'],s['premium']))
print('\n== price watch 19 (selected & not above):')
for s in sorted([x for x in S if x['selected'] and x['price_status']!='高于区间'], key=lambda x:-x['fair_gap']):
    print(' %-5s sc%6.2f px%8.2f fair%7.2f-%7.2f mid%7.2f gap%+6.1f%% %s'%(s['name'],s['score'],s['price'],s['fair_plo'],s['fair_phi'],(s['fair_plo']+s['fair_phi'])/2,100*s['fair_gap'],s['price_status']))
print('\n== insurers: score,base,price,fair,f6,f0,f2,roe_anchor,roe3,roe5,solvency')
for s in [x for x in S if x['sector']=='保险']:
    print(' %-4s sc%6.2f base%6.2f px%7.2f fair%7.2f-%7.2f f6%5.1f f0%5.1f f2%5.1f roeA%5.2f roe3%5.2f roe5%5.2f solv%s'%(s['name'],s['score'],s['score_base'],s['price'],s['fair_plo'],s['fair_phi'],s['factor6'],s['factor0'],s['factor2'],s['roe_anchor'],s['roe3'],s['roe5'],s.get('solvency')))
print('\n== banks selected order: score,base,price,fair,f6,roe3,roe5,cap,npl')
for s in sorted([x for x in S if x['sector']=='银行'], key=lambda x:-x['score']):
    print(' %-4s sc%6.2f base%6.2f px%7.2f fair%7.2f-%7.2f f6%5.1f roe3%5.2f roe5%5.2f cap%s npl%s'%(s['name'],s['score'],s['score_base'],s['price'],s['fair_plo'],s['fair_phi'],s['factor6'],s['roe3'],s['roe5'],s.get('capital'),s.get('npl')))
print('\n== .2 vs .3 key: score, base, f6, anchor, roe_anchor, fair')
for nm in ['五粮液','泸州老窖','宁德时代','东鹏饮料','药明康德','恒瑞医药','招商银行','中国太保','中国人寿','中国平安','新华保险','中远海控','中国神华','贵州茅台','格力电器']:
    a=by2[nm]; b=[x for x in S if x['name']==nm][0]
    print(' %-5s sc %.2f->%.2f f6 %.1f->%.1f anchor %.1f->%.1f roeA %s->%.2f fair %.2f-%.2f->%.2f-%.2f'%(nm,a['score'],b['score'],a['factor6'],b['factor6'],a['anchor_profit'],b['anchor_profit'],round(a.get('roe_anchor') or 0,2),b['roe_anchor'],a['fair_plo'],a['fair_phi'],b['fair_plo'],b['fair_phi']))
print('\n== growth3 .2 vs .3:')
for nm in ['五粮液','宁德时代','东鹏饮料','招商银行','恒瑞医药']:
    print(' ',nm,by2[nm].get('growth3'),b['growth3'] if False else [x for x in S if x['name']==nm][0].get('growth3'))
