# -*- coding: utf-8 -*-
import csv, json
from pathlib import Path
from statistics import mean, median
from collections import defaultdict
P=Path(r'D:\Files\02_Projects\Valuation-Model'); D=P/'share-finance'/'投资模型'/'数据'
def L(n): return json.loads((D/n).read_text(encoding='utf-8'))
m=L('model.json'); S={s['code']:s for s in m['stocks']}
x=S['000858.SZ']; print('000858 pe_pos',x.get('pe_pos'),'pb_pos',x.get('pb_pos'),'pe_n',x.get('pe_n'),'pb_n',x.get('pb_n'),'pe25',x.get('pe25'),'pe75',x.get('pe75'),'pb25',x.get('pb25'),'pb75',x.get('pb75'),'pe',x.get('pe'),'pb',x.get('pb'))
h=[r for r in m['history'] if r[0]=='000858.SZ']
aff=[r for r in h if '2025-10-31'<=r[2]<='2026-04-29']; print('000858 rows using 2024 annual:',len(aff),aff[0][2],aff[-1][2])
print('PE range 2025-11..2026-03:',[round(r[5],2) for r in h if '2025-11-01'<=r[2]<='2026-04-29'])
print('PE range 2026-05..2026-10:',[(r[2],round(r[5],2),r[8]) for r in h if '2026-05-01'<=r[2]<='2026-10-31'])
# A/H discount history
with open(D/'两地普通股同日行情.csv',encoding='utf-8-sig') as f: ah=list(csv.DictReader(f))
with open(D/'三年价格回测.csv',encoding='utf-8-sig') as f: bt=list(csv.DictReader(f))
btk={(r['代码'],r['起点']):r for r in bt}; by=defaultdict(list)
for r in bt: by[(r['赛道'],r['起点'])].append((r['代码'],float(r['实际折合起点元'])/float(r['起点价'])-1))
rows=[]
for r in ah:
    key=(r['A代码'],r['日期'])
    if key not in btk: continue
    sp=float(r['A股元'])/(float(r['港股港元'])*float(r['元每港元']))-1
    o=btk[key]; ret=float(o['实际折合起点元'])/float(o['起点价'])-1
    others=[v for c,v in by[(o['赛道'],r['日期'])] if c!=key[0]]
    rows.append((key[0],r['日期'],sp,ret,ret-mean(others) if others else None))
for th in [0,-0.03,-0.05,-0.10]:
    g=[r for r in rows if r[2]<=th]
    rr=[r[4] for r in g if r[4] is not None]
    print('spread<=',th,'n',len(g),'codes',len({r[0] for r in g}),'mean ret',round(mean(r[3] for r in g),4),'rel n',len(rr),'rel mean',round(mean(rr),4) if rr else None,'win',round(mean(x>0 for x in rr),3) if rr else None)
# count pairs with >=12 months history etc
bypair=defaultdict(list)
for r in ah: bypair[r['A代码']].append(r['日期'])
print('pairs',len(bypair),'min rows',min(len(v) for v in bypair.values()),'max',max(len(v) for v in bypair.values()))
print('pairs<24 rows:',[(k,len(v),v[0],v[-1]) for k,v in bypair.items() if len(v)<24])
# asof A discount<=-3
sp=[(r['A代码'],float(r['A股元'])/(float(r['港股港元'])*float(r['元每港元']))-1) for r in ah if r['日期']==m['asof']]
print('asof <=-3%:',[(c,round(s,4)) for c,s in sp if s<=-0.03])
# leaders coverage
ttm=L('龙头TTM核验-2026Q3.json')
n=0; miss=0
for tr,ms in m['leader_members'].items():
    for r in ms:
        c6=r['code'][:6]; cur=ttm.get('2026-09-30',{}).get(c6,{}).get('DEDUCT_PARENT_NETPROFIT'); pri=ttm.get('2025-09-30',{}).get(c6,{}).get('DEDUCT_PARENT_NETPROFIT')
        n+=1
        if cur is None or pri is None: miss+=1
print('leader members',n,'missing Q3 pair',miss)
print('ttm file 2026Q3 codes',len(ttm.get('2026-09-30',{})),'2025Q3',len(ttm.get('2025-09-30',{})))
# premium statuses
for tr,l in m['leaders'].items():
    if l.get('premium_status') not in ('通过双期核验','TTM倍数低于2','年报倍数未达标',None): print('status',tr,l.get('ratio'),l.get('ttm_ratio'),l.get('annual_premium'),l.get('premium'),l.get('premium_status'),l.get('quality_note'))
