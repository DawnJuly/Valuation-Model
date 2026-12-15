import json,io,sys,os
from collections import defaultdict
sys.stdout=io.TextIOWrapper(sys.stdout.buffer,encoding='utf-8')
base=r'D:\Files\06_财报\a_share_finance\投资模型'
d=json.load(open(os.path.join(base,'数据','model.json'),encoding='utf-8'))
S=d['stocks']; sel=d['selection']
g=defaultdict(list)
for s in S: g[s['sector']].append(s)
for sec in sorted(g):
    ss=sorted(g[sec],key=lambda s:s['rank'])
    quota=min(len(ss),sel['cap'], sel['small_limit'] if len(ss)<=sel['small_threshold'] else -(-len(ss)*sel['ratio']//1))
    print('==',sec,'n=',len(ss),'quota=',quota,'selected=',sum(s['selected'] for s in ss))
    for s in ss:
        print('  ',s['code'],s['name'],'rank',s['rank'],'sel',s['selected'],'score',round(s['score'],4),'base',round(s['score_base'],4),'bonus',s['bonus'],'pen',s['penalty'],'global_rank',s.get('global_rank'),'price_rank',s.get('price_rank'))
