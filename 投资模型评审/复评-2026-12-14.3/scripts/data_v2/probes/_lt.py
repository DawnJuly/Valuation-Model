
import json, sys, os
sys.stdout.reconfigure(encoding='utf-8')
snap=r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\data_v2\snapshot'
m=json.load(open(os.path.join(snap,'model.json'),encoding='utf-8'))
lt=json.load(open(os.path.join(snap,'龙头TTM核验-2026Q3.json'),encoding='utf-8'))
print('龙头TTM type', type(lt), 'len', len(lt))
if isinstance(lt,list):
    print(json.dumps(lt[0],ensure_ascii=False)[:900])
    for x in lt:
        print(x.get('code'), x.get('name'), x.get('sector'), '|2025A:', x.get('rev_2025') or x.get('revenue_2025'), '| status:', x.get('status'), '| keys:', list(x.keys())[:14])
else:
    print(json.dumps(lt,ensure_ascii=False)[:1500])
