import gzip,json,os
THS=r'D:\Files\06_财报\a_share_finance\数据\采集缓存\finance\ths'
def load(code,table):
    with gzip.open(os.path.join(THS,code+'-'+table+'.json.gz'),'rt',encoding='utf-8') as f: d=json.load(f)
    return {r['REPORT_DATE'][:10]:r for r in d}
b=load('000858.SZ','benefit')
for dt in ['2024-09-30','2025-06-30','2025-09-30','2025-12-31','2026-06-30','2026-09-30']:
    r=b.get(dt)
    def g(k):
        v=r.get(k); return None if v in (None,'') else round(float(v)/1e8,2)
    print(dt,'parent',g('THS_parent_holder_net_profit'),'adj',g('THS_index_deduct_holder_net_profit'),'rev',g('THS_operating_income_total'))
