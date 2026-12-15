
import json, sys, os
sys.stdout.reconfigure(encoding='utf-8')
snap=r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\data_v2\snapshot'
q3=json.load(open(os.path.join(snap,'龙头TTM核验-2026Q3.json'),encoding='utf-8'))
for per in q3:
    ks=list(q3[per].keys())
    print(per,'n',len(ks),'sample',ks[:3], q3[per].get(ks[0]))
for c in ('003816','601985','601857','600941','601898'):
    print(c, '2025Q3', q3['2025-09-30'].get(c), '2026Q3', q3['2026-09-30'].get(c))
