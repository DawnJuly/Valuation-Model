import json
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
S=d['stocks']; F=d['factors']
sel=[x for x in S if x['selected']]
def avg(xs,i):
    v=[x[f'factor{i}'] for x in xs if x[f'factor{i}'] is not None]
    return sum(v)/len(v),len(v)
print('avg selected f5',avg(sel,5),'f6',avg(sel,6))
print('\nValuation contradiction (selected, f5>=80 & f6<=15):')
for x in sorted(sel,key=lambda x:x['global_rank']):
    if x['factor5'] is not None and x['factor5']>=80 and x['factor6']<=15:
        print(x['global_rank'],x['name'],'f5',round(x['factor5']),'f6',round(x['factor6'],1),'score',round(x['score'],2),'price',x['price'],'fair',round(x['fair_plo'],2),round(x['fair_phi'],2))
print('\nAll with f5>=80 & f6<=15:')
for x in S:
    if x['factor5'] is not None and x['factor5']>=80 and x['factor6']<=15:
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
base={x['code']:x['global_rank'] for x in sel}
q=sorted(sel,key=lambda x:-alt[x['code']])
qr={x['code']:i+1 for i,x in enumerate(q)}
chg=sorted(sel,key=lambda x:-(base[x['code']]-qr[x['code']]))
print('\nselected whose quality-only rank drops most:')
for x in chg[:8]: print(x['name'],'now',base[x['code']],'-> quality',qr[x['code']])
print('\nselected whose quality-only rank rises most:')
for x in chg[-8:]: print(x['name'],'now',base[x['code']],'-> quality',qr[x['code']])
print('\nValuation margin (mid/price-1) by selected top20:')
for x in sorted(sel,key=lambda x:x['global_rank'])[:20]:
    mid=(x['fair_plo']+x['fair_phi'])/2
    print(x['global_rank'],x['name'],'margin%',round((mid/x['price']-1)*100,1),'f6',round(x['factor6'],1),'f5',None if x['factor5'] is None else round(x['factor5']))
print('\nselected count by f6 band: 0, (0,20], (20,50], (50,80], >80:')
b=[0,0,0,0,0]
for x in sel:
    v=x['factor6']
    if v==0: b[0]+=1
    elif v<=20: b[1]+=1
    elif v<=50: b[2]+=1
    elif v<=80: b[3]+=1
    else: b[4]+=1
print(b)
# selection if require price <= fair_hi
keep=[x for x in sel if x['price']<=x['fair_phi']]
drop=[x for x in sel if x['price']>x['fair_phi']]
print('\nrequire price<=fair_hi: keep',len(keep),'drop',len(drop),'->',[x['name'] for x in sorted(drop,key=lambda x:x['global_rank'])])
keep2=[x for x in sel if x['factor6']>=20]
print('require f6>=20: keep',len(keep2),'drop',[x['name'] for x in sorted(sel,key=lambda x:x['global_rank']) if x['factor6']<20])
