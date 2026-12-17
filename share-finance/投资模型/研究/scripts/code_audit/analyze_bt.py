import csv, json
from collections import Counter, defaultdict
from pathlib import Path
D=Path(r'D:/AI/DSH-File/_work/file_audit17/repo_copy/share-finance/投资模型/数据')
m=json.loads((D/'model.json').read_text('utf8'))
with (D/'三年价格回测.csv').open(encoding='utf-8-sig') as f: bt=list(csv.DictReader(f))
with (D/'腾讯后复权月收盘.csv').open(encoding='utf-8-sig') as f: q=list(csv.DictReader(f))
qmap=defaultdict(dict)
for r in q: qmap[r['代码']][r['日期']]=float(r['后复权收盘'])
# history date per code/month
bycode=defaultdict(dict)
for r in m['history']: bycode[r[0]][r[2]]=r
# backtest origins unique and day counts
oc=Counter(r['起点'] for r in bt)
print('unique origin dates',len(oc))
for d,n in sorted(oc.items()): print(d,n)
print('--- non month-end origin days: check if date is max quote date in month')
non=[]
for r in bt:
    d=r['起点']; qd=[x for x in qmap[r['代码']] if x[:7]==d[:7]]
    if qd and d!=max(qd): non.append((r['代码'],d,max(qd)))
print('non-last-quote origin rows',len(non),non[:10])
print('--- target days / month-end')
nt=[]
for r in bt:
    d=r['终点']; qd=[x for x in qmap[r['代码']] if x[:7]==d[:7]]
    if qd and d!=max(qd): nt.append((r['代码'],d,max(qd)))
print('target not last quote',len(nt),nt[:10])
# history non-month-end rows count by date
print('--- history dates not last quote day in month')
c=0; samples=[]
for r in m['history']:
    d=r[2]; qd=[x for x in qmap[r[0]] if x[:7]==d[:7]]
    if qd and d!=max(qd):
        c+=1
        if len(samples)<20: samples.append((r[0],d,max(qd),r[7]))
print(c,samples)
# distribution of 2016-12 backtest origins
print('2016-12 origins', Counter(r['起点'] for r in bt if r['起点'].startswith('2016-12')))
# first history day per code
for c in ['000001.SZ','000333.SZ','600519.SH','300750.SZ']:
    ds=sorted(bycode[c]); print(c,ds[:3],ds[-3:])
# cross history counts vs boundary
import datetime
asof=datetime.date.fromisoformat(m['asof']); b=asof.toordinal()-1095
with (D/'两地普通股同日行情.csv').open(encoding='utf-8-sig') as f: cr=list(csv.DictReader(f))
hist=defaultdict(list)
for r in cr:
    dd=datetime.date.fromisoformat(r['日期'])
    if b<=dd.toordinal() and r['日期']<m['asof']: hist[r['A代码']].append(r['日期'])
print('--- cross past counts per A code')
print(sorted((c,len(v),min(v),max(v)) for c,v in hist.items())[:50])
print('boundary',datetime.date.fromordinal(b))
# missing month-end dates
dates=sorted({r['起点'] for r in bt if r['起点'][5:7] in ('03','06','09','12')})
# from A history month ends
alld=sorted({r[2] for r in m['history'] if r[2][5:7] in ('03','06','09','12') and r[2]<m['asof']})
print('A q dates count',len(alld),'bt origins q',len(dates),'missing from bt',[d for d in alld if d not in oc][:20])
