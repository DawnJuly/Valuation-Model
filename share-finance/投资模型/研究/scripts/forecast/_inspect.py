import json,csv,sys
from pathlib import Path
sys.stdout.reconfigure(encoding='utf-8')
D=Path(r'D:/Files/02_Projects/Valuation-Model/share-finance/投资模型/数据')
m=json.loads((D/'model.json').read_text('utf8'))
print('keys',list(m.keys()))
print('asof',m['asof'],'stocks',len(m['stocks']),'history',len(m['history']))
print('hist last row',m['history'][-1])
print('hist first row',m['history'][0])
codes=set(r[0] for r in m['history'])
print('hist codes',len(codes))
s=next(s for s in m['stocks'] if s['code']=='600519.SH')
print('stock keys',list(s.keys()))
print('track/sector',s.get('track'),s.get('sector'),s.get('name'))
with (D/'腾讯后复权月收盘.csv').open(encoding='utf-8-sig') as f:
    rows=list(csv.reader(f))
print('quotes',len(rows)-1,'codes',len(set(r[0] for r in rows[1:])))
print('sample q',rows[1],rows[-1])
from collections import defaultdict
h=defaultdict(list)
for r in sorted(m['history'],key=lambda x:x[2]):
    h[r[0]].append(r)
for c in ['600519.SH','600406.SH','601318.SH','000002.SZ']:
    if c in h: print(c,len(h[c]),h[c][0][2],h[c][-1][2])