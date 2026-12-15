import json,csv
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
F=d['factors']
print('factors sample:',F[0], 'len',len(F))
W={i:float(F[i][1]) for i in range(len(F))}
print('weights',W)
rows=[]
for r in csv.DictReader(open(r'D:\Files\06_财报\投资模型评审\scripts\method\master.tsv',encoding='utf-8-sig'),delimiter='\t'):
    vals={}
    for i in range(13):
        v=r.get('f%d'%i,'')
        vals[i]=float(v) if v not in ('',None) else None
    rows.append((r,vals))
def score(vals,drop=()):
    num=0;den=0
    for i,v in vals.items():
        if i in drop or v is None: continue
        num+=v*W[i]; den+=W[i]
    return num/den if den else 0
# verify
bad=0
for r,vals in rows:
    s=score(vals)
    if abs(s-float(r['score']))>0.02: bad+=1
print('verify bad',bad)
def top(drop,n=10):
    rs=sorted([(score(vals,drop),r['name'],float(r['score'])) for r,vals in rows],key=lambda x:-x[0])[:n]
    return '、'.join(f"{nm}{sc:.1f}" for sc,nm,_ in rs)
print('drop f4-6:',top((4,5,6)))
print('drop f5  :',top((5,)))
print('drop f6  :',top((6,)))
print('drop moat(f9-12):',top((9,10,11,12)))
print('drop cycle(f8):',top((8,)))
print('drop quality(f0-3,f7):',top((0,1,2,3,7)))
print()
for nm in ['宁德时代','海康威视','东鹏饮料','药明康德','恒瑞医药','五粮液','招商银行','中远海控']:
    r,vals=next((r,v) for r,v in rows if r['name']==nm)
    print(nm, 'score',r['score'], 'f:',[('f%d'%i, round(vals[i],1) if vals[i] is not None else None) for i in range(13)])
    # per-factor points
    print('  pts:', [('f%d'%i, round(vals[i]*W[i]/100,2) if vals[i] is not None else None) for i in range(13)])
