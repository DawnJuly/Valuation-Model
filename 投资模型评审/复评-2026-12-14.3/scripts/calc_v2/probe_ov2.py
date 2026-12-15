
import json, statistics, sys, io
sys.stdout=io.TextIOWrapper(sys.stdout.buffer,encoding='utf-8')
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
ov=d['overlap']
bad=[r for r in ov if r[4] is None or r[7] is None or r[2] is None or r[3] is None or r[5] is None or r[6] is None]
print('rows with None fields:', len(bad))
for r in bad[:12]: print(r)
