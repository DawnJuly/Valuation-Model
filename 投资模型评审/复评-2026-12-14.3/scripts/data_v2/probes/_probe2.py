
import json, os
base = r'D:\Files\06_财报\a_share_finance\投资模型\数据'
for name in ['保险偿付能力-2026H1.json','银行监管指标-2026Q3.json','已核实会计事项.json','现金分红增量-2026-12-14.json']:
    print('=====', name)
    print(open(os.path.join(base,name),encoding='utf-8').read()[:4000])
m = json.load(open(os.path.join(base,'model.json'),encoding='utf-8'))
print('===== model top keys'); print(list(m.keys()))
print('model_version', m.get('model_version'), 'asof', m.get('asof'))
for k in ['risk_settings','factor_ids']:
    print('---',k); print(json.dumps(m.get(k),ensure_ascii=False)[:1500])
print('selected count', len(m.get('selected',[])), m.get('selected')[:40])
leaders = m.get('leaders')
print('leaders type', type(leaders), 'len', len(leaders) if leaders else None)
if isinstance(leaders, dict):
    k0=list(leaders)[0]; print('leader sample', k0, json.dumps(leaders[k0],ensure_ascii=False)[:2500])
elif isinstance(leaders, list):
    print('leader[0]', json.dumps(leaders[0],ensure_ascii=False)[:2500])
th = json.load(open(os.path.join(base,'同花顺输入-2026-12-14.json'),encoding='utf-8'))
print('===== ths keys', list(th.keys()))
for k,v in th.items():
    if isinstance(v,dict): print(k, 'n=',len(v), 'sample keys', list(v)[:3])
    elif isinstance(v,list): print(k, 'list n=',len(v), 'sample', json.dumps(v[:2],ensure_ascii=False)[:400])
    else: print(k, v)
