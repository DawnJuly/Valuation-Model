import json
p=r'D:\Files\06_财报\a_share_finance\投资模型\数据\同行扣非年报-2025.json'
d=json.load(open(p,encoding='utf-8'))
print(type(d).__name__, len(d) if hasattr(d,'__len__') else '')
if isinstance(d,dict):
    for k in list(d)[:3]: print(k,str(d[k])[:300])
    # find 五粮液
    for k,v in d.items():
        if '五粮液' in str(v) or '000858' in str(v): print('FOUND',k,str(v)[:300])
elif isinstance(d,list):
    print(str(d[:2])[:500])
    for x in d:
        if '五粮液' in str(x): print('FOUND',str(x)[:300])
