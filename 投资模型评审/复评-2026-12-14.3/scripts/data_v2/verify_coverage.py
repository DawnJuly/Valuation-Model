
import csv, sys, collections, json, os
sys.stdout.reconfigure(encoding='utf-8')
p=r'D:\Files\06_财报\采集清单.csv'
rows=list(csv.DictReader(open(p,encoding='utf-8-sig')))
print('rows',len(rows))
ann=[r for r in rows if r['报告期'].endswith('12-31') and r['报告期'][:4] in ('2021','2022','2023','2024','2025')]
print('annual 2021-25 rows',len(ann))
print('PDF',collections.Counter(r['PDF状态'] for r in ann))
print('THS',collections.Counter(r['同花顺状态'] for r in ann))
for y in ('2021','2022'):
    bad=[(r['证券代码'],r['公司'],r['报告期']) for r in ann if r['报告期'].startswith(y) and r['PDF状态']!='已下载']
    print(y,'annual PDF not downloaded:',bad)
bad=[(r['证券代码'],r['公司'],r['报告期'],r['同花顺状态']) for r in ann if r['同花顺状态']!='三表齐全']
print('annual THS not complete:',bad)
q=[r for r in rows if r['报告期']=='2026-09-30']
print('2026Q3 rows',len(q),'PDF',collections.Counter(r['PDF状态'] for r in q),'THS',collections.Counter(r['同花顺状态'] for r in q))
snap=r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\data_v2\snapshot'
m=json.load(open(os.path.join(snap,'model.json'),encoding='utf-8'))
fcf5null=[s['name'] for s in m['stocks'] if s.get('fcf5') is None]
print('fcf5 null:',len(fcf5null),fcf5null)
