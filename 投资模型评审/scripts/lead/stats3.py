import json, statistics as st
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
S=d['stocks']; F=d['factors']; SEL=d['selection']
sel=[x for x in S if x['selected']]
def quant(a,q):
    a=sorted(a); i=(len(a)-1)*q; lo=int(i); hi=min(lo+1,len(a)-1); return a[lo]+(a[hi]-a[lo])*(i-lo)
f6=[x['factor6'] for x in sel]
print('selected f6 quantiles (0,.1,.25,.5,.75,.9,1):', [round(quant(f6,q),1) for q in (0,.1,.25,.5,.75,.9,1)])
below=sum(x['price']<x['fair_plo'] for x in sel); within=sum(x['fair_plo']<=x['price']<=x['fair_phi'] for x in sel); above=sum(x['price']>x['fair_phi'] for x in sel)
print('selected below/within/above:', below, within, above)
print('all below/within/above:', sum(x['price']<x['fair_plo'] for x in S), sum(x['fair_plo']<=x['price']<=x['fair_phi'] for x in S), sum(x['price']>x['fair_phi'] for x in S))
print('selected f6==0:', sum(1 for x in f6 if x==0), '| f6<=10:', sum(1 for x in f6 if x<=10), '| f6>=99.9:', sum(1 for x in f6 if x>=99.9))
print('\nALL 36 selected: grank score f6 price fairlo fairhi PE_ttm PB ROE5% g3% ytd% w%')
for x in sorted(sel,key=lambda x:x['global_rank']):
    def r2(v,dg=1): return None if v is None else round(v,dg)
    print(x['global_rank'], x['name'], r2(x['score'],2), r2(x['factor6']), x['price'], r2(x['fair_plo'],2), r2(x['fair_phi'],2), r2(x['pe']), r2(x['pb'],2), r2(None if x['roe5'] is None else x['roe5']*100), r2(None if x['growth3'] is None else x['growth3']*100), r2(None if x['ytd_yoy'] is None else x['ytd_yoy']*100), x['weight_present'])
print('\nselected factor weighted contribution (score points avg), share')
contrib={i:[] for i in range(len(F))}
for x in sel:
    den=x['weight_present']
    for i,f in enumerate(F):
        v=x[f'factor{i}']
        if v is not None and f[1]>0: contrib[i].append(v*f[1]/den)
tot=sum(sum(v) for v in contrib.values())
for i,f in enumerate(F):
    cs=sum(contrib[i]); print(i,f[0],f[1],'avg',round(cs/len(sel),2),'share%',round(100*cs/tot,1))
print('\nsubjective f8-12 weight', sum(F[i][1] for i in range(8,13)), '| f6 weight', F[6][1], '| quant f0-5,7 weight', sum(F[i][1] for i in range(7) if i!=6))
print('\nmissing factor cases:')
for x in S:
    miss=[i for i in range(13) if x[f'factor{i}'] is None]
    if miss: print(x['name'], x['weight_present'], [(i,F[i][0]) for i in miss])
print('\nselected by sector:')
from collections import Counter
print(Counter(x['sector'] for x in sel))
# rank correlation score vs f6 among selected
def spearman(a,b):
    def rk(v):
        s=sorted(range(len(v)),key=lambda i:v[i]); r=[0]*len(v)
        for pos,i in enumerate(s): r[i]=pos
        return r
    ra,rb=rk(a),rk(b); n=len(a); ma=sum(ra)/n; mb=sum(rb)/n
    return sum((ra[i]-ma)*(rb[i]-mb) for i in range(n))/((sum((x-ma)**2 for x in ra)*sum((x-mb)**2 for x in rb))**0.5)
print('\nSpearman score vs f6 among selected:', round(spearman([x['score'] for x in sel],[x['factor6'] for x in sel]),3))
print('Spearman score vs f6 among all:', round(spearman([x['score'] for x in S],[x['factor6'] for x in S]),3))
# what top 10 look like by f6
print('\ntop 10 f6:', [(x['name'],round(x['factor6'])) for x in sorted(sel,key=lambda x:x['global_rank'])[:10]])
