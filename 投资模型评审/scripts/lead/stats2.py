import json, statistics as st
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
S=d['stocks']; F=d['factors']; SEL=d['selection']
sel=[x for x in S if x['selected']]
print('selected count',len(sel))
print('has global_rank selected:', all('global_rank' in x for x in sel), 'nonselected:', [x['name'] for x in S if 'global_rank' in x and not x['selected']][:5])
print('selected keys diff:', sorted(set(sel[0].keys())-set(S[0].keys())))
for x in sorted(sel,key=lambda x:x.get('global_rank',999))[:8]:
    print(x['global_rank'], x['name'], x['score'], x['rank'], x['sector'])
# top-level md check
md=open(r'D:\Files\06_财报\投资优先级汇总.md',encoding='utf-8').read().splitlines()
print('\nMD lines', len(md))
for i,l in enumerate(md[:40]):
    if l.startswith('|') and ('招商银行' in l or '宁德时代' in l or '中远海控' in l): print(i+1, l[:160])
