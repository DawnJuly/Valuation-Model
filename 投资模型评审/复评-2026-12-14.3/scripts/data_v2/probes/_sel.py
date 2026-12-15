
import json, sys, os, gzip, collections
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
for c in ('601857.SH','600941.SH','601898.SH'):
    b=load(c,'benefit')
    print(c,'THS 2025A扣非=',round((val(b,'2025-12-31','THS_index_deduct_holder_net_profit') or 0)/1e8,3),'2025Q3=',round((val(b,'2025-09-30','THS_index_deduct_holder_net_profit') or 0)/1e8,3),'2026Q3=',round((val(b,'2026-09-30','THS_index_deduct_holder_net_profit') or 0)/1e8,3))
    # model stock
    s=[x for x in m['stocks'] if x['code']==c]
for c in ('601857.SH','600941.SH','601898.SH'):
    s=[x for x in m['stocks'] if x['code']==c][0]
    print(c,s['name'],'model adj(TTM)=',round(s['adj'],3),'adj3annual=',round(s['adj3annual'],3),'adj5=',round(s['adj5'],3),'anchor=',round(s['anchor_profit'],3))
print()
print('--- selection: sector counts & non-selected high scores ---')
sel=collections.Counter(s.get('track') or s.get('sector') for s in m['stocks'] if s['selected'])
tot=collections.Counter(s.get('track') or s.get('sector') for s in m['stocks'])
for k in sorted(tot): print(k, f'{sel.get(k,0)}/{tot[k]}')
print('non-selected with score>56.0:')
for s in sorted([x for x in m['stocks'] if not x['selected'] and x['score']>56.0], key=lambda x:-x['score']):
    print(' ',s['code'],s['name'],s.get('track'),round(s['score'],2),'rank',s['rank'],'premium',s.get('premium'))
print('selected min:', sorted([(round(s['score'],2),s['name'],s.get('track')) for s in m['stocks'] if s['selected']])[:4])
