
import json, sys, os, gzip, csv, statistics, collections
sys.stdout.reconfigure(encoding='utf-8')
snap=r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\data_v2\snapshot'
m=json.load(open(os.path.join(snap,'model.json'),encoding='utf-8'))
ths=r'D:\Files\06_财报\a_share_finance\数据\采集缓存\finance\ths'
base=r'D:\Files\06_财报'
def load(c,k):
    return json.load(gzip.open(os.path.join(ths,f'{c}-{k}.json.gz'),'rt',encoding='utf-8'))
def val(rows,p,f):
    for r in rows:
        if r.get('REPORT_DATE','')[:10]==p:
            try: return float(r.get(f))
            except: return None
    return None
print('=== 保险 5 家：THS 年报序列（归母/归母权益，亿元）与年度 ROE ===')
ins=['601318.SH','601601.SH','601628.SH','601336.SH','601319.SH']
for c in ins:
    b=load(c,'benefit'); d=load(c,'debt')
    row=[]
    for y in range(2020,2026):
        np=val(b,f'{y}-12-31','THS_parent_holder_net_profit')
        eq=val(d,f'{y}-12-31','THS_parent_holder_equity_total')
        row.append((y,np,eq))
    roes={}
    for i in range(1,len(row)):
        y,np,eq=row[i]; _,pnp,peq=row[i-1]
        if None not in (np,eq,peq) and peq>0: roes[y]=np/((eq+peq)/2)
    ys=sorted(roes)
    med=statistics.median([roes[y] for y in ys[-5:]])
    print(c, ' '.join(f'{y}:归母={(np/1e8 if np else 0):.2f}/ROE={roes.get(y,0)*100:.2f}%' for y,np,eq in row if y>=2021), '=> roe5(THS)=',f'{med*100:.3f}%')
    s=[x for x in m['stocks'] if x['code']==c][0]
    print('   model roe5=',round(s['roe5']*100,3),'%  score=',round(s['score'],2),'rank=',s['rank'],'selected=',s['selected'])
print()
print('=== selected / score 关注公司 ===')
for c in ('600276.SH','300760.SZ','600600.SH','002714.SZ','601628.SH','601318.SH','601601.SH','000858.SZ','000568.SZ'):
    s=[x for x in m['stocks'] if x['code']==c][0]
    print(c,s['name'],'score=',round(s['score'],2),'rank=',s['rank'],'selected=',s['selected'],'premium=',s.get('premium'),'penalty=',s.get('penalty'))
print('n selected', sum(1 for s in m['stocks'] if s['selected']))
print()
print('=== 采集清单：未查到报表 / 缺少报表 按年&公司 ===')
rows=list(csv.DictReader(open(os.path.join(base,'采集清单.csv'),encoding='utf-8-sig')))
c1=collections.Counter(r['同花顺状态'] for r in rows); print(c1)
for st in ('未查到报表','缺少报表'):
    sub=[r for r in rows if r['同花顺状态']==st]
    print('--',st,len(sub),'years:',dict(collections.Counter(r['报告期'][:4] for r in sub)))
    print('   companies:',dict(collections.Counter(r['公司'] for r in sub)))
    print('   2021-2026 rows:',[(r['证券代码'],r['公司'],r['报告期'],r['报告类型']) for r in sub if r['报告期'][:4]>='2021'][:40])
print()
print('=== PDF 未检索到A股公告 按年 ===')
sub=[r for r in rows if r['PDF状态']=='未检索到A股公告']
print(len(sub), dict(collections.Counter(r['报告期'][:4] for r in sub)))
print(' 2021+ :',[(r['公司'],r['报告期'],r['报告类型']) for r in sub if r['报告期'][:4]>='2021'][:30])
