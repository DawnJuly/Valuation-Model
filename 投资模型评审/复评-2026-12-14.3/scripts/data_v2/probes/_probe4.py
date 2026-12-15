
import json, sys, os, gzip
sys.stdout.reconfigure(encoding='utf-8')
snap=r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\data_v2\snapshot'
m=json.load(open(os.path.join(snap,'model.json'),encoding='utf-8'))
ths=r'D:\Files\06_财报\a_share_finance\数据\采集缓存\finance\ths'
def load(c,k): return json.load(gzip.open(os.path.join(ths,f'{c}-{k}.json.gz'),'rt',encoding='utf-8'))
def val(rows,p,f):
    for r in rows:
        if r.get('REPORT_DATE','')[:10]==p:
            try: return float(r.get(f))
            except: return None
    return None
q3=json.load(open(os.path.join(snap,'龙头TTM核验-2026Q3.json'),encoding='utf-8'))
print('q3 keys',list(q3.keys())[:5])
for c in ('003816.SZ','601985.SH'):
    b=load(c,'benefit')
    print(c,'THS 2025A',round(val(b,'2025-12-31','THS_index_deduct_holder_net_profit')/1e8,3),'2025Q3',round(val(b,'2025-09-30','THS_index_deduct_holder_net_profit')/1e8,3),'2026Q3',round(val(b,'2026-09-30','THS_index_deduct_holder_net_profit')/1e8,3))
    for per in ('2025-09-30','2026-09-30'):
        d=q3[per].get(c)
        print('  q3',per,d)
