# -*- coding: utf-8 -*-
import sys, json, statistics, math
sys.path.insert(0, r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2')
from common import *
from collections import Counter
m=load(); stocks=m['stocks']; by={s['code']:s for s in stocks}
for s in stocks:
    s['moat_w']=(8*s['factor9']+6*s['factor10']+4*s['factor11']+6*s['factor12'])/24.0
sel=[s for s in stocks if s['selected']]
print('== moat composite check:',[(s['name'],round(s['moat_w'],1),s['moat_scores']) for s in stocks[:3]])
keys=['factor0','factor1','factor2','factor3','factor4','factor6','factor7','factor8','moat_w']
def corr(a,b):
    n=len(a); ma=sum(a)/n; mb=sum(b)/n
    va=sum((x-ma)**2 for x in a); vb=sum((x-mb)**2 for x in b)
    if va==0 or vb==0: return float('nan')
    return sum((x-ma)*(y-mb) for x,y in zip(a,b))/math.sqrt(va*vb)
sub=[s for s in stocks if s.get('weight_present',100)==100]
cols={k:[s[k] for s in sub] for k in keys}
print('== correlations n=%d'%len(sub))
print('     '+' '.join('%6s'%k[:4] for k in keys))
for a in keys:
    row=[corr(cols[a],cols[b]) for b in keys]
    print('%4s '%a[:4]+' '.join('%6.2f'%v for v in row))
print('\n== mean weighted contribution (score points)')
w={'factor0':12,'factor1':8,'factor2':10,'factor3':8,'factor4':8,'factor6':20,'factor7':5,'factor8':5,'factor9':8,'factor10':6,'factor11':4,'factor12':6}
for k,ww in w.items():
    mean=statistics.mean(cols[k]); print('  %-8s w=%2d mean=%5.1f contrib=%5.2f'%(k,ww,mean,mean*ww/100))
print('\n== global top37 vs selected')
selcodes=set(s['code'] for s in sel)
g=sorted(stocks,key=lambda s:(-s['score'],s['code']))[:37]
gset=set(s['code'] for s in g)
print('  global top37 not in selected:',[(s['name'],round(s['score'],2),s['sector']) for s in g if s['code'] not in selcodes])
print('  selected not in global top37:',[(s['name'],round(s['score'],2),s['sector']) for s in sel if s['code'] not in gset])
print('  selected sector counts:',dict(Counter(s['sector'] for s in sel)))
print('  global-top37 sector counts:',dict(Counter(s['sector'] for s in g)))
print('\n== penalty stocks: overlap')
for s in sorted([s for s in stocks if s['penalty']>0],key=lambda x:-x['penalty']):
    print('  %-5s pen=%2.0f worst=%6.1f%% f1=%5.1f f3=%5.1f f7=%5.1f base=%5.2f score=%5.2f sel=%d'%(s['name'],s['penalty'],s['worst_drop']*100,s['factor1'],s['factor3'] if s['factor3'] is not None else -1,s['factor7'] if s['factor7'] is not None else -1,s['score_base'],s['score'],int(s['selected'])))
print('\n== bonus: selected with base<55')
for s in sorted(sel,key=lambda x:x['score_base']):
    if s['score_base']<55: print('  %-5s base=%.2f bonus=%.0f score=%.2f needs %.2f'%(s['name'],s['score_base'],s['bonus'],s['score'],55-s['score_base']))
print('  bonus dist:',dict(Counter(s['bonus'] for s in stocks)))
print('  bonus=3: %d/%d'%(sum(1 for s in stocks if s['bonus']==3),len(stocks)))
print('  bonus=0:',[(s['name'],s['years10'],s['profitable10']) for s in stocks if s['bonus']==0])
print('\n== moat stats')
leaders=[L for L in m['leaders'].values() if L['first'][0] in by]
leadcodes=set(L['first'][0] for L in leaders)
prem=[s for s in stocks if s['premium']>0]
print('  leaders n=%d mean moat %.1f; non-leaders %.1f'%(len(leadcodes),statistics.mean(by[c]['moat_w'] for c in leadcodes),statistics.mean(s['moat_w'] for s in stocks if s['code'] not in leadcodes)))
print('  premium>0 n=%d mean moat %.1f; premium=0 n=%d mean %.1f'%(len(prem),statistics.mean(s['moat_w'] for s in prem),len(stocks)-len(prem),statistics.mean(s['moat_w'] for s in stocks if s['premium']==0)))
print('  moat>=80 n=%d; of which premium>0 %d'%(sum(1 for s in stocks if s['moat_w']>=80),sum(1 for s in prem if s['moat_w']>=80)))
print('  moat dist:',dict(Counter(int(s['moat_w']//10*10) for s in stocks)))
print('  moat mean selected %.1f vs unselected %.1f'%(statistics.mean(s['moat_w'] for s in sel),statistics.mean(s['moat_w'] for s in stocks if not s['selected'])))
print('  moat range',round(min(s['moat_w'] for s in stocks),1),round(max(s['moat_w'] for s in stocks),1))
print('  moat top10:',[(s['name'],round(s['moat_w'],1)) for s in sorted(stocks,key=lambda x:-x['moat_w'])[:10]])
print('  moat bottom10:',[(s['name'],round(s['moat_w'],1)) for s in sorted(stocks,key=lambda x:x['moat_w'])[:10]])
print('  moat_w vs score corr:',round(corr([s['moat_w'] for s in sub],[s['score'] for s in sub]),2))
print('  moat_w vs f6 corr:',round(corr([s['moat_w'] for s in sub],[s['factor6'] for s in sub]),2))
