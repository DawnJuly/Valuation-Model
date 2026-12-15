
import json, sys, os, gzip
sys.stdout.reconfigure(encoding='utf-8')
snap=r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\data_v2\snapshot'
m=json.load(open(os.path.join(snap,'model.json'),encoding='utf-8'))
ths=r'D:\Files\06_财报\a_share_finance\数据\采集缓存\finance\ths'
ann=json.load(open(os.path.join(snap,'同行扣非年报-2025.json'),encoding='utf-8'))
ttm=json.load(open(os.path.join(snap,'龙头TTM核验-2026Q3.json'),encoding='utf-8'))
def load(c):
    p=os.path.join(ths,f'{c}-benefit.json.gz')
    if not os.path.exists(p): return None
    return json.load(gzip.open(p,'rt',encoding='utf-8'))
def gv(rows,period,field):
    if rows is None: return None
    for r in rows:
        if r.get('REPORT_DATE','')[:10]==period:
            try: return float(r.get(field))
            except: return None
    return None
def f(x):
    try: return float(x)
    except: return None
def ann25(code):
    d=ann.get(code[:6]); 
    return d.get('DEDUCT_PARENT_NETPROFIT') if d else None
print('=== leaders TTM recompute (亿元) ===')
for sec,L in m['leaders'].items():
    a=L['first'][0]; b=L['second'][0]
    out=[]
    for c in (a,b):
        code=c[:6]
        q25=f(ttm['2025-09-30'].get(code,{}).get('DEDUCT_PARENT_NETPROFIT'))
        q26=f(ttm['2026-09-30'].get(code,{}).get('DEDUCT_PARENT_NETPROFIT'))
        a25=ann25(c)
        t=(a25+q26-q25) if None not in (a25,q26,q25) else None
        out.append((c, a25/1e8 if a25 else None, q25/1e8 if q25 else None, q26/1e8 if q26 else None, t/1e8 if t is not None else None))
    print(f"{sec}: first {out[0][0]} 2025A={out[0][1]:.3f} 25Q3={out[0][2]:.3f} 26Q3={out[0][3]:.3f} TTM={out[0][4]:.3f} | second {out[1][0]} 2025A={out[1][1]:.3f} 25Q3={out[1][2]:.3f} 26Q3={out[1][3]:.3f} TTM={out[1][4]:.3f} | model ttm {L['ttm_first']:.3f}/{L['ttm_second']:.3f} ratio={L['ttm_ratio']} status={L['premium_status']}")
print()
print('=== 国寿 / 平安 扣非 TTM 与基期 ===')
for c in ('601628.SH','601318.SH'):
    rows=load(c)
    g=lambda p: gv(rows,p,'THS_index_deduct_holder_net_profit')
    v={p:g(p) for p in ('2024-03-31','2024-09-30','2024-12-31','2025-09-30','2025-12-31','2026-09-30')}
    fmt=lambda x: f"{x/1e8:.2f}" if x is not None else 'None'
    ttm_cur=v['2025-12-31']+v['2026-09-30']-v['2025-09-30']
    ttm_prev=v['2024-12-31']+v['2025-09-30']-v['2024-09-30']
    print(c,'2024A',fmt(v['2024-12-31']),'2024Q3',fmt(v['2024-09-30']),'2025Q3',fmt(v['2025-09-30']),'2025A',fmt(v['2025-12-31']),'2026Q3',fmt(v['2026-09-30']))
    print('   curTTM',fmt(ttm_cur),'prevTTM',fmt(ttm_prev),'chg',f"{(ttm_cur/ttm_prev-1)*100:.2f}%")
print()
print('=== 五粮液 score & fields ===')
w=[x for x in m['stocks'] if x['code']=='000858.SZ'][0]
for k,v in w.items():
    if k in ('history','dividends','factors','factor_detail'): continue
    if isinstance(v,(int,float,str,bool)) or v is None: print(' ',k,'=',v)
print('factors:', w.get('factors'))
print('--- 白酒 scores ---')
for s in m['stocks']:
    if s.get('sector')=='白酒': print(s['code'],s['name'],'score=',s.get('score'),'total=',s.get('total_score'),'risk=',s.get('risk_penalty'),'base=',s.get('base_score'),'long=',s.get('long_score'))
print()
print('=== anchor_profit check ===')
bad=[]; n=0
for s in m['stocks']:
    adj=s.get('adj'); a3=s.get('adj3annual'); a5=s.get('adj5'); ap=s.get('anchor_profit')
    if None in (adj,a3,a5,ap): continue
    n+=1
    exp=(2*adj+a3+a5)/4
    if abs(exp-ap)>0.01: bad.append((s['code'],s['name'],round(adj,2),round(a3,2),round(a5,2),round(ap,3),round(exp,3)))
print('mismatch',len(bad),'of',n)
for b in bad[:30]: print(b)
