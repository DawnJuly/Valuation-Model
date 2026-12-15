import json
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
S=d['stocks']; F=d['factors']
def spearman(a,b):
    pairs=[(x,y) for x,y in zip(a,b) if x is not None and y is not None]
    n=len(pairs)
    if n<3: return float('nan')
    a=[p[0] for p in pairs]; b=[p[1] for p in pairs]
    def rk(v):
        s=sorted(range(n),key=lambda i:v[i]); r=[0.0]*n
        for pos,i in enumerate(s): r[i]=pos
        return r
    ra,rb=rk(a),rk(b); ma=sum(ra)/n; mb=sum(rb)/n
    return sum((ra[i]-ma)*(rb[i]-mb) for i in range(n))/((sum((x-ma)**2 for x in ra)*sum((x-mb)**2 for x in rb))**0.5)
sel=[x for x in S if x['selected']]
def col(xs,i): return [x[f'factor{i}'] for x in xs]
ids=list(range(13))
print('corr matrix (all 71, pairwise):')
print('     '+' '.join(f'{i:>5}' for i in ids))
for i in ids:
    print(f'{i:>2} '+ ' '.join(f'{spearman(col(S,i),col(S,j)):5.2f}' for j in ids))
print('\nf5 vs f6 selected:',round(spearman(col(sel,5),col(sel,6)),3),'all:',round(spearman(col(S,5),col(S,6)),3))
print('f5 avg selected',round(sum(col(sel,5))/len(sel),1),'f6 avg',round(sum(col(sel,6))/len(sel),1))
print('\nValuation contradiction (selected, f5>=80 & f6<=15):')
for x in sorted(sel,key=lambda x:x['global_rank']):
    if x['factor5']>=80 and x['factor6']<=15:
        print(x['global_rank'],x['name'],'f5',round(x['factor5']),'f6',round(x['factor6'],1),'score',round(x['score'],2),'price',x['price'],'fair',round(x['fair_plo'],2),round(x['fair_phi'],2))
print('\nAll with f5>=80 & f6<=15:')
for x in S:
    if x['factor5']>=80 and x['factor6']<=15:
        print(x['name'],x['selected'],'f5',round(x['factor5']),'f6',round(x['factor6'],1),'score',round(x['score'],2))
def rescore(x, exclude):
    num=0; den=0
    for i,(nm,w) in enumerate(F):
        v=x[f'factor{i}']
        if v is None or w==0 or i in exclude: continue
        num+=v*w; den+=w
    return num/den
alt={x['code']:rescore(x,{4,5,6}) for x in S}
alt2={x['code']:rescore(x,{5}) for x in S}
for label,mp in (('no-val',alt),('no-hist',alt2)):
    order=sorted(sel,key=lambda x:-mp[x['code']])
    print(label,'top10:',[(x['name'],round(mp[x['code']],1)) for x in order[:10]])
print('\nselected names whose quality-only rank drops most:')
base={x['code']:x['global_rank'] for x in sel}
q=sorted(sel,key=lambda x:-alt[x['code']])
qr={x['code']:i+1 for i,x in enumerate(q)}
chg=sorted(sel,key=lambda x:-(base[x['code']]-qr[x['code']]))
for x in chg[:10]: print(x['name'],'now',base[x['code']],'-> quality',qr[x['code']])
print('\nselected names whose quality-only rank rises most:')
for x in chg[-10:]: print(x['name'],'now',base[x['code']],'-> quality',qr[x['code']])
print('\nValuation margin (mid/price-1) by selected top20:')
for x in sorted(sel,key=lambda x:x['global_rank'])[:20]:
    mid=(x['fair_plo']+x['fair_phi'])/2
    print(x['global_rank'],x['name'],'margin%',round((mid/x['price']-1)*100,1),'f6',round(x['factor6'],1))
