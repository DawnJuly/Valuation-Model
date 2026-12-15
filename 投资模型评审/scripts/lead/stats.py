import json, statistics as st
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
S=d['stocks']; F=d['factors']; SEL=d['selection']
print('factors', [(i,f[0],f[1]) for i,f in enumerate(F)])
s=S[0]
print('\nKEYS:', sorted(s.keys()))
print('\nSTOCK SAMPLE:', {k:s[k] for k in ['code','name','sector','price','fair_mlo','fair_mhi','fair_plo','fair_phi','factor6','factor7','ytd_yoy','weight_present','score','rank','global_rank','selected','track','premium','pe','pb','roe5','growth3','roe','div_yield','market','shares','eps5','adj5','rev','adj','parent']})
sel=[x for x in S if x['selected']]
print('\nselected',len(sel),'all',len(S))
def quant(a,q):
    a=sorted(a); i=(len(a)-1)*q; lo=int(i); hi=min(lo+1,len(a)-1); return a[lo]+(a[hi]-a[lo])*(i-lo)
f6=[x['factor6'] for x in sel]
print('selected f6 quantiles', [round(quant(f6,q),1) for q in (0,.1,.25,.5,.75,.9,1)])
below=sum(x['price']<x['fair_plo'] for x in sel); within=sum(x['fair_plo']<=x['price']<=x['fair_phi'] for x in sel); above=sum(x['price']>x['fair_phi'] for x in sel)
print('selected below/within/above', below, within, above)
print('all below/within/above', sum(x['price']<x['fair_plo'] for x in S), sum(x['fair_plo']<=x['price']<=x['fair_phi'] for x in S), sum(x['price']>x['fair_phi'] for x in S))
print('selected f6==0', sum(1 for x in f6 if x==0), 'f6>=99.9', sum(1 for x in f6 if x>=99.9))
print('\nTOP 20 selected: rank score f6 price fairlo fairhi PE_ttm ROE5 g3 ytd weight')
for x in sorted(sel,key=lambda x:x['global_rank'])[:20]:
    print(x['global_rank'], x['name'], round(x['score'],2), round(x['factor6'],1), x['price'], round(x['fair_plo'],2), round(x['fair_phi'],2), round(x['pe'],1) if x['pe'] else None, round(x['roe5']*100,1) if x['roe5'] else None, round(x['growth3']*100,1) if x['growth3'] else None, round(x['ytd_yoy']*100,1) if x['ytd_yoy'] is not None else None, x['weight_present'])
# factor contributions
wsum=sum(f[1] for f in F)
contrib={i:[] for i in range(len(F))}
for x in sel:
    den=x['weight_present']
    for i,f in enumerate(F):
        v=x[f'factor{i}']
        if v is not None and f[1]>0:
            contrib[i].append(v*f[1]/den)
print('\nselected factor avg weighted contribution (score points), share of total')
tot=sum(sum(v) for v in contrib.values())
for i,f in enumerate(F):
    cs=sum(contrib[i]); print(i,f[0],f[1],'avg_pts',round(cs/len(sel),2),'share',round(100*cs/tot,1))
print('\nsubjective f8-12 weight', sum(F[i][1] for i in range(8,13)), 'f6 weight', F[6][1], 'f0-5,7 weight', sum(F[i][1] for i in range(7) if i!=6))
print('\nmissing factor cases:')
for x in S:
    miss=[i for i in range(13) if x[f'factor{i}'] is None]
    if miss: print(x['name'], x['weight_present'], [(i,F[i][0]) for i in miss])
