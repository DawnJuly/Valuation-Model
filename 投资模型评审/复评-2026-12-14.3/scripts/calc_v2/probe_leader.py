
import re, io, sys, json, statistics
sys.stdout=io.TextIOWrapper(sys.stdout.buffer,encoding='utf-8')
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
L=d['leaders']
k0=list(L)[0]
print('leader keys:', list(L[k0].keys()))
for k,v in L.items():
    print(k, '| keys' if k==k0 else '', {kk:v[kk] for kk in v if kk not in ('first','second','scope','sample','ratio','premium','ttm_first','ttm_second','ttm_ratio','premium_status')})
print('top keys:', [k for k in d.keys()])
