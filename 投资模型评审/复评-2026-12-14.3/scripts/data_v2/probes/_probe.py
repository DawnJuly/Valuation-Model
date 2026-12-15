
import json, os, gzip
base = r'D:\Files\06_财报\a_share_finance\投资模型\数据'
m = json.load(open(os.path.join(base,'model.json'),encoding='utf-8'))
st = {s['code']:s for s in m['stocks']}
th = json.load(open(os.path.join(base,'同花顺输入-2026-12-14.json'),encoding='utf-8'))
s = st['601919.SH']
sh = th['shares']['601919.SH']
print('model shares', s['shares'], 'bps', s['bps'], 'eq', s['eq'], 'price', s['price'], 'market', s['market'], 'pb', s['pb'], 'em_shares', s.get('em_shares'), 'em_close', s.get('em_close'), 'em_pb', s.get('em_pb'), 'em_pe', s.get('em_pe'))
print('shares last 6:', list(sh.items())[-6:])
print('shares at 2026-12-14:', sh.get('2026-12-14'), sh.get('2026-12-11'))
print('eq/bps', s['eq']/s['bps'], 'bps*shares', s['bps']*s['shares'])
with gzip.open(r'D:\Files\06_财报\a_share_finance\数据\采集缓存\finance\ths\601919.SH-debt.json.gz','rt',encoding='utf-8') as f: d=json.load(f)
for r in d:
    if r['REPORT_DATE'][:10] in ('2026-09-30','2025-12-31','2025-09-30'):
        print(r['REPORT_DATE'][:10], 'parent', r.get('THS_parent_holder_equity_total'), 'tools', r.get('THS_other_equity_tools'), 'instr', r.get('THS_other_equity_instruments'), 'equity', r.get('THS_equity'))
# check every stock eq/bps vs shares and bps*shares
print('--- 601919-like diffs: eq/bps vs shares')
for c,x in st.items():
    if x['bps'] and abs(x['eq']/x['bps'] - x['shares'])/x['shares']>0.0005:
        print(c, x['name'], 'eq/bps', round(x['eq']/x['bps'],4), 'shares', round(x['shares'],4), 'ratio', round(x['eq']/x['bps']/x['shares'],4), 'bps', x['bps'])
