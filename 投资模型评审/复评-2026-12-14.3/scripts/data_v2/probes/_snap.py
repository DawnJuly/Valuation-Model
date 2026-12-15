
import os,sys,json
sys.stdout.reconfigure(encoding='utf-8')
snap=r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\data_v2\snapshot'
for f in sorted(os.listdir(snap)): print(f, os.path.getsize(os.path.join(snap,f)))
for nm in ['同行扣非-2026-12-14.json','同行扣非年报-2025.json']:
    p=os.path.join(snap,nm)
    if os.path.exists(p):
        d=json.load(open(p,encoding='utf-8'))
        print('---',nm,type(d), (list(d.keys())[:8] if isinstance(d,dict) else len(d)))
        if isinstance(d,dict):
            k=list(d.keys())[0]; print('sample',k,str(d[k])[:700])
