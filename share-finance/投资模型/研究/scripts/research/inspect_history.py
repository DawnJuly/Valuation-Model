import json
from pathlib import Path
d=json.loads(Path(r'D:/Files/02_Projects/Valuation-Model/share-finance/投资模型/数据/model.json').read_text('utf8'))
for r in d['history'][:4]: print(r)
print('len rows',len(d['history']))
# find history entry for a stock
for r in d['history']:
    if r[0]=='600519.SH':
        print('maotai',r)
        break
