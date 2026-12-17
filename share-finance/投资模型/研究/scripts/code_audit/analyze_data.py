import csv, json, sys
from collections import Counter, defaultdict
from pathlib import Path
D=Path(r'D:/AI/DSH-File/_work/file_audit17/repo_copy/share-finance/投资模型/数据')
m=json.loads((D/'model.json').read_text('utf8'))
print('asof',m['asof'],'stocks',len(m['stocks']),'history',len(m['history']),'tracks',len({s['track'] for s in m['stocks']}))
codes={s['code'] for s in m['stocks']}
hist_codes={r[0] for r in m['history']}
print('hist_codes',len(hist_codes),'hist minus stocks',len(hist_codes-codes),'stocks minus hist',len(codes-hist_codes))
print('stock key sample:',sorted(m['stocks'][0].keys()))
print('track count per stock:',Counter(s['track'] for s in m['stocks']).most_common(5))
print('factors count',len(m['factors']),'factor_ids',m.get('factor_ids'))
print('keys',sorted(m.keys()))
# history dates per code
bycode=defaultdict(list)
for r in m['history']: bycode[r[0]].append(r[2])
for c in sorted(bycode)[:3]:
    ds=sorted(bycode[c]); print(c,len(ds),ds[0],ds[-1], 'dups', len(ds)-len(set(ds)))
print('date min/max',min(r[2] for r in m['history']),max(r[2] for r in m['history']))
print('notice missing',sum(1 for r in m['history'] if not r[9]),'notice>date',sum(1 for r in m['history'] if r[9] and r[9]>r[2]))
# predictions
with (D/'三年价格预测.csv').open(encoding='utf-8-sig') as f:
    pred=list(csv.DictReader(f))
print('pred rows',len(pred),'methods',Counter(r['采用方法'] for r in pred),'tracks',len({r['赛道'] for r in pred}))
print('pred start',Counter(r['起点'] for r in pred),'codes unique',len({r['代码'] for r in pred}),'missing vs model',len(codes-{r['代码'] for r in pred}))
# backtest
with (D/'三年价格回测.csv').open(encoding='utf-8-sig') as f:
    bt=list(csv.DictReader(f))
print('bt rows',len(bt),'tracks',len({r['赛道'] for r in bt}),'origins',len({r['起点'] for r in bt}),'codes',len({r['代码'] for r in bt}))
print('bt target years',Counter(r['终点'][:4] for r in bt))
print('bt origin months',Counter(r['起点'][5:7] for r in bt))
# quote file
with (D/'腾讯后复权月收盘.csv').open(encoding='utf-8-sig') as f:
    q=list(csv.DictReader(f))
print('quotes rows',len(q),'codes',len({r['代码'] for r in q}),'date minmax',min(r['日期'] for r in q),max(r['日期'] for r in q))
qmap=defaultdict(dict)
for r in q: qmap[r['代码']][r['日期']]=float(r['后复权收盘'])
print('quote dup keys', len(q)-sum(len(v) for v in qmap.values()))
# coverage of history dates (eligible rows)
eligible=[r for r in m['history'] if r[2]<=m['asof'] and r[9] and r[9]<=r[2]]
miss=Counter()
for r in eligible:
    if r[2] not in qmap.get(r[0],{}): miss[r[0]]+=1
print('eligible',len(eligible),'missing quote rows',sum(miss.values()),'codes with missing',dict(miss))
# dates with quote not history
extra=sum(1 for c,dd in qmap.items() for d in dd if d not in set(bycode[c]))
print('quote days not in history',extra)
# profiles
prof=json.loads((D/'三年预测赛道.json').read_text('utf8'))
print('profiles',len(prof),'keys',prof[0].keys())
ptracks={r['赛道'] for r in prof}; stracks={s['track'] for s in m['stocks']}
print('stocks tracks not in profiles',stracks-ptracks,'profiles not used',ptracks-stracks)
# cross CSV
with (D/'两地普通股同日行情.csv').open(encoding='utf-8-sig') as f:
    cr=list(csv.DictReader(f))
print('cross rows',len(cr),'pairs',len({(r['A代码'],r['港股代码']) for r in cr}),'acodes',len({r['A代码'] for r in cr}),'dates',len({r['日期'] for r in cr}),'minmax',min(r['日期'] for r in cr),max(r['日期'] for r in cr))
print('cross asof rows',sum(1 for r in cr if r['日期']==m['asof']),'dup keys',len(cr)-len({(r['A代码'],r['日期']) for r in cr}))
print('cross dates per A avg',len(cr)/len({r['A代码'] for r in cr}))
print('cross pairs A not in stock', {r['A代码'] for r in cr}-codes)
