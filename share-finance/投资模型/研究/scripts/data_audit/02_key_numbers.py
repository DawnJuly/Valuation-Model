# -*- coding: utf-8 -*-
import csv, json, gzip, math
from pathlib import Path
from datetime import date, timedelta
from statistics import median, mean
from collections import defaultdict
P=Path(r'D:\Files\02_Projects\Valuation-Model'); D=P/'share-finance'/'投资模型'/'数据'
def L(n): return json.loads((D/n).read_text(encoding='utf-8'))
m=L('model.json'); ths=L('同花顺输入-2026-12-16.json'); em=L('东财核验-2026-12-16.json')
ttm=L('龙头TTM核验-2026Q3.json'); peers=L('同行扣非年报-2025.json')
S={s['code']:s for s in m['stocks']}
print('=== 1 leaders')
bad=[]; prem=[]
for tr,l in m['leaders'].items():
    for side,key in (('first','first'),('second','second')):
        row=l.get(side) or []
        if len(row)<2 or not row[0]: continue
        c6=row[0][:6]; a=row[2]
        pa=peers.get(c6,{}).get('DEDUCT_PARENT_NETPROFIT'); pa=pa/1e8 if pa is not None else None
        cur=ttm.get('2026-09-30',{}).get(c6,{}).get('DEDUCT_PARENT_NETPROFIT'); pri=ttm.get('2025-09-30',{}).get(c6,{}).get('DEDUCT_PARENT_NETPROFIT')
        t=(l['ttm_first'] if side=='first' else l['ttm_second'])
        exp=(pa+cur/1e8-pri/1e8) if None not in (pa,cur,pri) else None
        if exp is None or t is None or abs(exp-t)>1e-5: bad.append((tr,side,row[0],'annual',a,pa,'ttm',t,exp))
    prem.append((tr,l.get('ratio'),l.get('ttm_ratio'),l.get('annual_premium'),l.get('premium'),l.get('premium_status')))
print('leader mismatches',len(bad),bad[:5])
print('premium rows with ratio>=2:')
for x in prem:
    if x[1] and x[1]>=2: print('  ',x)
print('premium sum',sum(x[4] or 0 for x in prem),'annual_premium sum',sum(x[3] or 0 for x in prem))
# members
mb=[]
for tr,ms in m['leader_members'].items():
    for r in ms:
        c6=r['code'][:6]; a=r.get('annual'); cur=ttm.get('2026-09-30',{}).get(c6,{}).get('DEDUCT_PARENT_NETPROFIT'); pri=ttm.get('2025-09-30',{}).get(c6,{}).get('DEDUCT_PARENT_NETPROFIT')
        exp=(a+cur/1e8-pri/1e8) if None not in (a,cur,pri) else None
        if exp is None or r.get('ttm') is None or abs(exp-r['ttm'])>1e-5: mb.append((tr,r['code'],r.get('ttm'),exp))
print('member ttm mismatch',len(mb),mb[:4])
print('=== 2 dividends')
start=(date.fromisoformat(m['asof']).replace(year=date.fromisoformat(m['asof']).year-1)+timedelta(days=1)).isoformat(); end=m['asof']
ths_ev=[(c,e['date'],e['period'],e['cash_per_ten'],e['shares_per_ten']) for c,ev in ths['dividends'].items() for e in (ev or [])]
em_ev=[]
for e in em['dividends']:
    d=(e.get('EX_DIVIDEND_DATE') or '')[:10]
    if e['SECURITY_CODE'] in {c[:6] for c in S} and start<=d<=end and e.get('ASSIGN_PROGRESS')=='实施分配':
        em_ev.append((e['SECURITY_CODE'],d,(e.get('REPORT_DATE') or '')[:10],e.get('PRETAX_BONUS_RMB'),e.get('TOTAL_SHARES'),e.get('BONUS_IT_RATIO'),(e.get('NOTICE_DATE') or '')[:10]))
print('THS events',len(ths_ev),'EM in-window implemented',len(em_ev),'model rows',len(m['dividends']))
mrows=[(str(r[0]),str(r[1])[:10],str(r[2])[:10],round(float(r[3]),4) if r[3] is not None else None, round(float(r[4]),1) if r[4] is not None else None, r[5], str(r[6])[:10]) for r in m['dividends']]
mkey={(r[0],r[1],r[2],r[3]) for r in mrows}
miss_ths=[r for r in ths_ev if (r[0],r[1],r[2],round(r[3],4)) not in mkey]
miss_em=[r for r in em_ev if (r[0],r[1],r[2],round(float(r[3]),4)) not in mkey]
print('THS events missing in model.dividends:',len(miss_ths)); print(' ',miss_ths[:10])
print('EM events missing in model.dividends:',len(miss_em)); print(' ',miss_em[:10])
extra=[r for r in mrows if r[:4] not in {(x[0],x[1],x[2],round(x[3],4)) for x in ths_ev}]
print('model rows not in THS:',len(extra),extra[:6])
# em-only vs ths-only (same code/date/cash)
emk={(r[0],r[1],r[2],round(float(r[3]),4)) for r in em_ev}; thsk={(r[0],r[1],r[2],round(r[3],4)) for r in ths_ev}
print('EM-only',[r for r in em_ev if (r[0],r[1],r[2],round(float(r[3]),4)) not in thsk][:10])
print('THS-only',[(r[0],r[1],r[2],r[3]) for r in ths_ev if (r[0],r[1],r[2],round(r[3],4)) not in emk][:10])
# em div yield
bad=[]; diffs=[]
for c,s in S.items():
    recs=[r for r in em_ev if r[0]==c[:6]]
    dist=[r for r in recs if r[5] and r[5]>0]
    per=sum(float(r[3])/10/math.prod(1+float(d[5])/10 for d in dist if d[1]>=r[1]) for r in recs) if recs else 0
    exp=per/s['price'] if s.get('price') else None
    got=s.get('em_div_yield')
    if exp is not None and got is not None and abs(got-exp)>1e-5: bad.append((c,s['name'],got,exp))
print('em_div_yield mismatch',len(bad),bad[:6])
for c,s in S.items():
    if s.get('div_yield') is not None and s.get('em_div_yield') is not None and abs(s['div_yield']-s['em_div_yield'])>0.003:
        diffs.append((c,s['name'],round(s['div_yield'],4),round(s['em_div_yield'],4)))
print('ths vs em yield diff>0.3pct',diffs)
# bonus and model bonus
print('model BONUS values',set(r[5] for r in mrows),'model total_shares sample',[(r[0],r[4]) for r in mrows][:3])
print('=== 3 backtest')
with open(D/'三年价格回测.csv',encoding='utf-8-sig') as f: bt=list(csv.DictReader(f))
print('rows',len(bt),'codes',len({r['代码'] for r in bt}),'origins',len({r['起点'] for r in bt}),'targets',len({r['终点'] for r in bt}),'tracks',len({r['赛道'] for r in bt}))
for col in ['模型绝对误差','平价基准绝对误差','持续采用估值修正的误差','模型后复权绝对误差','平价后复权绝对误差']:
    print(col,round(mean(float(r[col]) for r in bt),3))
print('model!=flat rows',sum(abs(float(r['模型绝对误差'])-float(r['平价基准绝对误差']))>1e-6 for r in bt),'candidate_used rows',sum(abs(float(r['持续采用估值修正的误差'])-float(r['平价基准绝对误差']))>1e-6 for r in bt))
yrs=sorted({r['终点'][:4] for r in bt}); print('by target year:')
for y in yrs:
    rows=[r for r in bt if r['终点'][:4]==y]; print(' ',y,len(rows),round(mean(float(r['模型绝对误差']) for r in rows),2),round(mean(float(r['平价基准绝对误差']) for r in rows),2),round(mean(float(r['模型后复权绝对误差']) for r in rows),2),round(mean(float(r['平价后复权绝对误差']) for r in rows),2))
# internal identity checks
badid=0
for r in bt:
    sp=float(r['起点价']); f=float(r['预测折合起点元']); re_=float(r['实际折合起点元'])
    if abs(abs(f-re_)-float(r['模型绝对误差']))>1e-6 or abs(abs(sp-re_)-float(r['平价基准绝对误差']))>1e-6: badid+=1
print('backtest identity mismatches',badid)
# oracle-like: perfect foresight? mean |actual - ???|. Print means of actual / start
print('mean actual/start',round(mean(float(r['实际折合起点元'])/float(r['起点价']) for r in bt),3))
with open(D/'三年价格预测.csv',encoding='utf-8-sig') as f: pr=list(csv.DictReader(f))
from collections import Counter
print('predictions',len(pr),Counter(r['采用方法'] for r in pr),'codes',len({r['代码'] for r in pr}))
print('非平价:',[(r['代码'],r['公司'],r['赛道'],r['起点收盘'],r['三年目标折合起点元'],r['采用方法']) for r in pr if r['采用方法']!='平价基准'])
print('=== 4 A/H')
with open(D/'两地普通股同日行情.csv',encoding='utf-8-sig') as f: ah=list(csv.DictReader(f))
print('rows',len(ah),'pairs',len({(r['A代码'],r['港股代码']) for r in ah}),'dates',ah[0]['日期'],ah[-1]['日期'],'asof rows',sum(r['日期']==m['asof'] for r in ah))
sp=[(r['A代码'],r['A简称'],r['日期'],float(r['A股元']),float(r['港股港元']),float(r['元每港元']),float(r['A股元'])/(float(r['港股港元'])*float(r['元每港元']))-1) for r in ah if r['日期']==m['asof']]
for x in sorted(sp,key=lambda x:x[-1]): print('  ',x[0],x[1],round(x[-1],4))
neg=[x for x in sp if x[-1]<0]
print('asof pairs',len(sp),'A discount',len(neg),'<=-3%',sum(x[-1]<=-0.03 for x in sp))
# history check
btk={(r['代码'],r['起点']):r for r in bt}
by=defaultdict(list)
for r in bt: by[(r['赛道'],r['起点'])].append((r['代码'],float(r['实际折合起点元'])/float(r['起点价'])-1))
grp=defaultdict(list); rel=[]
for r in ah:
    key=(r['A代码'],r['日期'])
    if key not in btk: continue
    o=btk[key]; ret=float(o['实际折合起点元'])/float(o['起点价'])-1
    others=[v for c,v in by[(o['赛道'],r['日期'])] if c!=key[0]]
    spread=float(r['A股元'])/(float(r['港股港元'])*float(r['元每港元']))-1
    grp[spread<0].append((key[0],ret,ret-mean(others) if others else None))
for disc,g in sorted(grp.items()):
    rr=[x[2] for x in g if x[2] is not None]
    print('discount' if disc else 'premium',len(g),'deals',len({x[0] for x in g}),'co',round(mean(x[1] for x in g),4),'rel n',len(rr),'rel mean',round(mean(rr),4) if rr else None,'win',round(mean(x>0 for x in rr),3) if rr else None)
