# -*- coding: utf-8 -*-
import csv, json, gzip, math
from pathlib import Path
from datetime import date, timedelta
from statistics import median, mean
from collections import defaultdict
P=Path(r'D:\Files\02_Projects\Valuation-Model'); D=P/'share-finance'/'投资模型'/'数据'
def L(n): return json.loads((D/n).read_text(encoding='utf-8'))
m=L('model.json'); ths=L('同花顺输入-2026-12-16.json'); em=L('东财核验-2026-12-16.json'); S={s['code']:s for s in m['stocks']}
start='2025-12-17'; end=m['asof']
ths_ev=[(c,e['date'],e['report'] if 'report' in e else e['period'],round(e['cash_per_ten'],4)) for c,ev in ths['dividends'].items() for e in (ev or [])]
em_ev=[]
for e in em['dividends']:
    d=(e.get('EX_DIVIDEND_DATE') or '')[:10]
    if e['SECURITY_CODE'] in {c[:6] for c in S} and start<=d<=end and e.get('ASSIGN_PROGRESS')=='实施分配':
        em_ev.append((e['SECURITY_CODE'],d,round(float(e['PRETAX_BONUS_RMB']),4)))
model=[(str(r[0])[:6],str(r[1])[:10],round(float(r[3]),4)) for r in m['dividends']]
mk=set(model); thsk={(c,d,cash) for c,d,p,cash in ths_ev}; emk=set(em_ev)
print('model',len(model),'unique',len(mk),'THS unique (code,date,cash)',len(thsk),'EM',len(emk))
print('THS not in model:',len(thsk-mk), sorted(thsk-mk)[:8])
print('EM not in model:',sorted(emk-mk))
print('model not in THS:',len(mk-thsk), sorted(mk-thsk)[:8])
print('model not in EM:',len(mk-emk), sorted(mk-emk)[:8])
# A/H rest
with open(D/'两地普通股同日行情.csv',encoding='utf-8-sig') as f: ah=list(csv.DictReader(f))
sp=[(r['A代码'],r['A简称'],float(r['A股元'])/(float(r['港股港元'])*float(r['元每港元']))-1) for r in ah if r['日期']==m['asof']]
print('asof pairs',len(sp),'A discount',sum(x[-1]<0 for x in sp),'<=-3%',sum(x[-1]<=-0.03 for x in sp))
for x in sorted(sp,key=lambda x:x[-1]): print('  ',x[0],x[1],round(x[-1],4))
with open(D/'三年价格回测.csv',encoding='utf-8-sig') as f: bt=list(csv.DictReader(f))
btk={(r['代码'],r['起点']):r for r in bt}; by=defaultdict(list)
for r in bt: by[(r['赛道'],r['起点'])].append((r['代码'],float(r['实际折合起点元'])/float(r['起点价'])-1))
grp=defaultdict(list); allrel=[]
for r in ah:
    key=(r['A代码'],r['日期'])
    if key not in btk: continue
    o=btk[key]; ret=float(o['实际折合起点元'])/float(o['起点价'])-1
    others=[v for c,v in by[(o['赛道'],r['日期'])] if c!=key[0]]
    spread=float(r['A股元'])/(float(r['港股港元'])*float(r['元每港元']))-1
    rel=ret-mean(others) if others else None
    grp[spread<0].append((key[0],ret,rel)); 
for disc,g in sorted(grp.items()):
    rr=[x[2] for x in g if x[2] is not None]
    print('discount' if disc else 'premium',len(g),'deals',len({x[0] for x in g}),'co',round(mean(x[1] for x in g),4),'rel n',len(rr),'rel mean',round(mean(rr),4) if rr else None,'median',round(median(rr),4) if rr else None,'win',round(mean(x>0 for x in rr),3) if rr else None)
# 000858 PIT history
h=[r for r in m['history'] if r[0]=='000858.SZ']
print('000858 history rows',len(h))
for r in h:
    if '2025-06'<=r[2]<='2026-08': print('  ',r[2],'price',r[3],'PE',r[5],'PB',r[6],'period',r[8],'notice',r[9])
# insurance stale
for c in ['601318.SH','601319.SH','601336.SH','601601.SH','601628.SH']:
    x=S[c]; print(c,x['name'],'life_solv',x.get('life_solvency'),'solv',x.get('solvency'),'pdf',x.get('pdf_solvency'),'f2',round(x.get('factor2'),2),'val_note',(x.get('val_note') or '')[:30])
# cfo3pct count in previous output? recompute
C=P/'share-finance'/'数据'/'采集缓存'/'finance'/'ths'
def tbl(c,k):
    with gzip.open(C/f'{c}-{k}.json.gz','rt',encoding='utf-8') as f: return {r['REPORT_DATE'][:10]:r for r in json.load(f)}
mm=[];
for c,s in S.items():
    pnl=tbl(c,'benefit'); cash=tbl(c,'cash')
    for y in [2025,2024,2023,2022,2021]:
        pass
    conv=[]
    for y in [2025,2024,2023]:
        d=f'{y}-12-31'
        try: o=float(cash[d]['THS_act_cash_flow_net']); n=float(pnl[d]['THS_net_profit']); p=float(pnl[d]['THS_parent_holder_net_profit'])
        except Exception: o=n=p=None
        conv.append((o/n if o and n else None, o/p if o and p else None))
    exp=median([x[0] for x in conv if x[0] is not None]) if len([x for x in conv if x[0] is not None])>=3 else None
    if exp is not None and s.get('cfo3pct') is not None and abs(exp-s['cfo3pct'])>1e-4: mm.append((c,round(exp,4),round(s['cfo3pct'],4)))
print('cfo3pct netprofit-based mismatches',len(mm),mm[:5])
# eps5 basis count
epsbad=0; epsem=0
for c,s in S.items():
    if s.get('eps5') is None or s.get('adj5') is None: continue
    if s.get('shares') and abs(s['eps5']-s['adj5']/s['shares'])>1e-4:
        epsbad+=1
        if s.get('em_shares') and abs(s['eps5']-s['adj5']/s['em_shares'])<1e-4: epsem+=1
print('eps5 differs from adj5/THS shares:',epsbad,'of which match adj5/EM shares:',epsem)
# insurance display stale values search prior? print json values
print('regulator json:', {c: (v['ratio'],v['entity']) for c,v in L('保险偿付能力-2026H1.json').items()})
print('life json:', {c: (v['ratio'],v['entity']) for c,v in L('保险寿险口径-2026H1.json').items()})