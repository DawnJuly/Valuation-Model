# -*- coding: utf-8 -*-
import json, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
p = r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json"
d = json.load(open(p, encoding="utf-8"))
print("SECTORS: type, r_lo, r_hi, g_lo, g_hi")
for k,v in d["sectors"].items():
    print(k, "|", v[0], "|", v[1], v[2], "|", v[3], v[4])
print()
show = d["stocks"][0]
print("STOCK KEYS:", list(show.keys()))
print(json.dumps(show, ensure_ascii=False, indent=1)[:8000])
