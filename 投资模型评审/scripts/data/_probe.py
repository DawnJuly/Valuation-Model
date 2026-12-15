
import json, os, gzip
base = r'D:\Files\06_财报\a_share_finance'
m = json.load(open(os.path.join(base,'投资模型','数据','model.json'),encoding='utf-8'))
st = {s['code']:s for s in m['stocks']}
for c in ['601919.SH','600036.SH','601318.SH','600519.SH','300750.SZ','600276.SH']:
    s=st[c]
    print(c, 'eq',s['eq'],'shares',s['shares'],'bps',s['bps'],'eq/shares',s['eq']/s['shares'],'bps*shares',s['bps']*s['shares'],'diff',s['eq']-s['bps']*s['shares'], 'capital',s.get('capital'),'overlap_pb',s.get('overlap_pb'))
# all: implied diff
print('--- all mismatches > 0.01亿')
for c,s in st.items():
    d = s['eq'] - s['bps']*s['shares']
    if abs(d)>0.01: print(c, s['name'], 'diff', round(d,4), 'bps', s['bps'], 'eq/shares', round(s['eq']/s['shares'],4))
# 601919 debt all numeric fields near 8.63亿
with gzip.open(os.path.join(base,'数据','采集缓存','finance','ths','601919.SH-debt.json.gz'),'rt',encoding='utf-8') as f: d=json.load(f)
r=[x for x in d if x['REPORT_DATE'][:10]=='2026-09-30'][0]
for k,v in r.items():
    if isinstance(v,str):
        try: fv=float(v)
        except: continue
        if abs(fv-863000000)<1.5e9: print('  near8.6e8:', k, fv)
