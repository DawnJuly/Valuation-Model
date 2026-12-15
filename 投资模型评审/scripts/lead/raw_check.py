import gzip,json,os
THS=r'D:\Files\06_财报\a_share_finance\数据\采集缓存\finance\ths'
def load(code,table):
    p=os.path.join(THS,code+'-'+table+'.json.gz')
    if not os.path.exists(p): return {}
    with gzip.open(p,'rt',encoding='utf-8') as f: d=json.load(f)
    return {r['REPORT_DATE'][:10]:r for r in d}
for code,name in [('000858.SZ','五粮液'),('000568.SZ','泸州老窖'),('600519.SH','贵州茅台')]:
    b=load(code,'benefit')
    print('====',name,code,'dates',len(b))
    for dt in ['2024-12-31','2025-09-30','2025-12-31','2026-09-30']:
        r=b.get(dt)
        if not r: print(dt,'MISSING'); continue
        def g(k):
            v=r.get(k)
            return None if v in (None,'') else float(v)/1e8
        print(dt,'rev',g('THS_operating_income_total') or g('THS_operating_income'),'parent',g('THS_parent_holder_net_profit'),'adj',g('THS_index_deduct_holder_net_profit'))
