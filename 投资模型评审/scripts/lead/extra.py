import json,csv
m={}
for r in csv.DictReader(open(r'D:\Files\06_财报\投资模型评审\scripts\method\master.tsv',encoding='utf-8-sig'),delimiter='\t'):
    m[r['code']]=r
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
uns=sorted([(float(r['score']),r['name'],r['sector'],int(r['rank']),r['code']) for r in m.values() if r['sel']=='False'],reverse=True)
print('TOP unselected by score:')
for x in uns[:15]: print(f'{x[0]:.2f} {x[1]} {x[2]} rank{x[3]}')
print('unselected score>55 count',sum(1 for x in uns if x[0]>55))
sel=sorted([(float(r['score']),r['name'],r['sector'],int(r['grank'])) for r in m.values() if r['sel']=='True'])
print('selected score range',round(sel[-1][0],2),sel[-1][1],'..',round(sel[0][0],2),sel[0][1])
L=d['leaders']
print('leaders type',type(L).__name__, 'n',len(L))
print('sample',str(L[:2])[:300] if isinstance(L,list) else str(list(L.items())[:2])[:300])
