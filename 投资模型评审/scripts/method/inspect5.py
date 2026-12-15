# -*- coding: utf-8 -*-
import json, sys, io, os
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
p = r"D:\Files\06_财报\a_share_finance\投资模型\数据\同行扣非年报-2025.json"
d = json.load(open(p, encoding="utf-8"))
print(type(d), list(d.keys()) if isinstance(d, dict) else len(d))
if isinstance(d, dict):
    for k,v in d.items():
        print("==", k, type(v).__name__, (len(v) if hasattr(v,'__len__') else ''), str(v)[:300])
