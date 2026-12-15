import json,io,sys,os,zipfile
sys.stdout=io.TextIOWrapper(sys.stdout.buffer,encoding='utf-8')
base=r'D:\Files\06_财报\a_share_finance\投资模型'
d=json.load(open(os.path.join(base,'数据','model.json'),encoding='utf-8'))
S=d['stocks']
print('n=',len(S),'selected=',sum(s['selected'] for s in S))
order=sorted(S,key=lambda s:s['full_rank'])
print('full_rank order:')
for s in order:
    print(f"{s['full_rank']:>2} {s['code']} {s['name']:<6} {s['sector']:<6} rank={s['rank']} sel={str(s['selected'])[0]} base={s['score_base']:.4f} bonus={s['bonus']:.2f} pen={s['penalty']:.0f} score={s['score']:.4f} wp={s['weight_present']} cov={s['weight_coverage']:.2f} status={s['price_status']} gap={s['fair_gap']} prem={s['premium']} er={s['earnings_ratio']}")
