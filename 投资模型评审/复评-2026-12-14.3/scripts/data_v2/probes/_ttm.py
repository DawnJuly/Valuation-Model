
import json,sys,os
sys.stdout.reconfigure(encoding='utf-8')
snap=r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\data_v2\snapshot'
d=json.load(open(os.path.join(snap,'龙头TTM核验-2026Q3.json'),encoding='utf-8'))
print(type(d), (list(d.keys())[:6] if isinstance(d,dict) else len(d)))
print(json.dumps(d, ensure_ascii=False)[:3500])
