
import json, sys, os, gzip, re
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
print('== bps check all 71: model.bps vs (eq - other)/shares ==')
bad=[]
for s in m['stocks']:
    c=s['code']; d=load(c,'debt'); o=None
    for p in ('2026-09-30','2025-12-31'):
        for f in ('THS_other_equity_tools','THS_other_equity_instruments'):
            v=val(d,p,f)
            if v is not None and o is None: o=v
    other=(o or 0)/1e8
    exp=(s['eq']-other)/s['shares'] if s['shares'] else None
    diff=(s['bps']-exp) if exp is not None else None
    if diff is None or abs(diff)>0.01:
        bad.append((c,s['name'],round(s['bps'],4),round(exp,4) if exp else None,round(diff,4) if diff is not None else None,round(s['eq'],2),round(other,2),round(s['shares'],4)))
for b in bad: print(' ',b)
print('bad count',len(bad),'of',len(m['stocks']))
for c in ('601088.SH','601919.SH'):
    s=[x for x in m['stocks'] if x['code']==c][0]; d=load(c,'debt')
    print(c,s['name'],'bps',s['bps'],'eq',s['eq'],'shares',s['shares'],'other26Q3',val(d,'2026-09-30','THS_other_equity_tools'),'other25A',val(d,'2025-12-31','THS_other_equity_tools'),'equity_total26Q3',val(d,'2026-09-30','THS_equity'),'share_cap',val(d,'2026-09-30','THS_share_capital'))
print()
print('== leaders: 2025A THS vs 同行扣非 for 4 discrepancies ==')
for c in ('601857.SH','601985.SH','600941.SH','601898.SH'):
    b=load(c,'benefit'); print(c,'THS 2025A扣非',round(val(b,'2025-12-31','THS_index_deduct_holder_net_profit')/1e8,3),'2025Q3',round(val(b,'2025-09-30','THS_index_deduct_holder_net_profit')/1e8,3),'2026Q3',round(val(b,'2026-09-30','THS_index_deduct_holder_net_profit')/1e8,3))
