
import json, sys, os
sys.stdout.reconfigure(encoding='utf-8')
snap=r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\data_v2\snapshot'
d=json.load(open(os.path.join(snap,'同花顺输入-2026-12-14.json'),encoding='utf-8'))
print('top keys:', list(d.keys())[:10])
for k in list(d.keys())[:6]:
    v=d[k]
    print(k, type(v), (list(v.keys())[:5] if isinstance(v,dict) else len(v)))
