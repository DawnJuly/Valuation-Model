import sys, json, zipfile, copy
sys.dont_write_bytecode=True
sys.path.insert(0, r'D:\Files\06_财报\a_share_finance\投资模型\代码')
import apply_review as ar
MODEL=r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json'
data=json.load(open(MODEL,encoding='utf-8'))
base={s['code'] for s in data['stocks'] if s['selected']}
base_rank={s['code']:s['global_rank'] for s in data['stocks'] if s['selected']}
print('baseline',len(base))
for label, selected in ar.scenarios(data):
    codes=[s['code'] for s in selected]
    sel=set(codes)
    rem=[s for s in base-sel]; add=[s for s in sel-base]
    names={s['code']:s['name'] for s in data['stocks']}
    top3=[(s['name'],round(s['score'],2)) for s in selected[:3]]
    print(f'{label}: n={len(sel)} sym={len(rem)+len(add)} -{len(rem)} +{len(add)} removed={[names[c] for c in rem]} added={[names[c] for c in add]} top3={top3}')
