import json,csv,statistics
m={}
for r in csv.DictReader(open(r'D:\Files\06_财报\投资模型评审\scripts\method\master.tsv',encoding='utf-8-sig'),delimiter='\t'):
    m[r['code']]=r
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
L=d['leaders']; st={s['code']:s for s in d['stocks']}
lead_codes={v['first'][0] for v in L.values()}
lm=[statistics.mean(st[c]['moat_scores']) for c in lead_codes if c in st]
nm=[statistics.mean(st[c]['moat_scores']) for c in st if c not in lead_codes]
print('leader avg moat',round(statistics.mean(lm),1),'non',round(statistics.mean(nm),1))
typ={g:v[0] for g,v in d['sectors'].items()}
rows=[]
for c,r in m.items():
    s=st[c]; t=typ.get(s['sector'])
    if t=='PE' and r['eps5'] and r['ttm_eps']:
        ratio=float(r['ttm_eps'])/float(r['eps5'])
        rows.append((ratio,s['sector'],r['name'],float(r['f6']),round(float(r['score']),1),int(r['grank']) if r['grank'] else 0))
rows.sort(reverse=True)
print('=== TTM EPS / eps5 (PE industries), top 12 ===')
for x in rows[:12]: print(f'{x[0]:.2f}x {x[1]} {x[2]} f6={x[3]:.1f} score={x[4]} rank={x[5]}')
print('=== bottom 5 ===')
for x in rows[-5:]: print(f'{x[0]:.2f}x {x[1]} {x[2]} f6={x[3]:.1f} score={x[4]} rank={x[5]}')
for c,nm in [('601318.SH','中国平安'),('601601.SH','中国太保'),('601319.SH','中国人保')]:
    s=st[c]; sc=s['score']; f2=s.get('factor2'); w=s['weight_present']
    for fill in (60,63.18):
        ns=(sc*w+fill*10)/(w+10)
        print(nm,'f2',f2,'w',w,'score',round(sc,2),'if f2=',fill,'->',round(ns,2))
