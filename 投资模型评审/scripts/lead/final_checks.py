import json,csv
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
st={s['code']:s for s in d['stocks']}
for c in ['688235.SH','600276.SH','601919.SH','600036.SH','601318.SH','601601.SH','601319.SH','601628.SH']:
    s=st[c]; print(c,s['name'],'parent',round(s['parent'],1),'adj',round(s['adj'],1),'f2',s.get('factor2'),'w',s['weight_present'],'solv',s.get('solvency'),'pdf_sol',s.get('pdf_solvency'),'life',s.get('life_solvency'),'moat',s['moat_scores'],'score',round(s['score'],2))
# selected above high / below low
m={}
for r in csv.DictReader(open(r'D:\Files\06_财报\投资模型评审\scripts\method\master.tsv',encoding='utf-8-sig'),delimiter='\t'): m[r['code']]=r
above=[];below=[];inside=[]
for c,r in m.items():
    if r['sel']!='True': continue
    p=float(r['price']);lo=float(r['fair_lo']);hi=float(r['fair_hi'])
    (above if p>hi else below if p<lo else inside).append((r['name'],int(r['grank']),round(p,2),round(lo,2),round(hi,2),round(float(r['f6']),1)))
print('above high',len(above));print(above)
print('below low',len(below));print(below)
print('inside',len(inside));print(inside)
