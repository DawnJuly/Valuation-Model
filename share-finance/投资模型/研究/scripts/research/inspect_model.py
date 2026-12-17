import json
from pathlib import Path
p=Path(r'D:/Files/02_Projects/Valuation-Model/share-finance/投资模型/数据/model.json')
d=json.loads(p.read_text('utf8'))
print(list(d.keys()))
for k,v in d.items():
    if isinstance(v,list): print(k,'list',len(v),'sample keys', list(v[0].keys()) if v and isinstance(v[0],dict) else type(v[0]).__name__ if v else None)
    elif isinstance(v,dict): print(k,'dict',list(v.keys())[:20])
    else: print(k,type(v).__name__,str(v)[:120])
