import json
p=r'D:\Files\06_财报\a_share_finance\数据\采集缓存\announcements.json'
d=json.load(open(p,encoding='utf-8'))
print(type(d).__name__, len(d))
def walk(x,depth=0):
    if isinstance(x,dict):
        return list(x)[:5]
    if isinstance(x,list):
        return x[:2]
    return x
print(str(walk(d))[:800])
# search for Wuliangye
import re
s=json.dumps(d,ensure_ascii=False)
for kw in ['000858','五粮液']:
    idx=[m.start() for m in re.finditer(kw,s)][:5]
    print(kw,len(idx))
    for i in idx[:3]: print(s[max(0,i-150):i+250])
