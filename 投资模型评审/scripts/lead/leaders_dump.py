import json
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
L=d['leaders']
print(type(L),len(L))
k=list(L)[0]; print(k, L[k])
print('---all---')
for sec,v in L.items():
    print(f"{sec}|{v.get('first')}|{v.get('second')}|{v.get('ratio')}|{v.get('premium')}")
