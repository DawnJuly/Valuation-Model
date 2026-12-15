
import json, statistics
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
S=d['stocks']; ov=d['overlap']
from collections import defaultdict
g=defaultdict(list)
for r in ov: g[r[0]].append(r)
for code in ['000538.SZ','600036.SH','601318.SH']:
    s=[x for x in S if x['code']==code][0]
    rows=sorted(g[code], key=lambda r:r[1])
    print(code, 'overlap_n', s['overlap_n'], 'pe', s['overlap_pe'], 'pb', s['overlap_pb'])
    for r in rows: print('  ', r)
    if rows:
        print('  med_abs pe', statistics.median([abs(r[4]) for r in rows]), 'med_signed', statistics.median([r[4] for r in rows]))
        print('  med_abs pb', statistics.median([abs(r[7]) for r in rows]), 'med_signed', statistics.median([r[7] for r in rows]))
