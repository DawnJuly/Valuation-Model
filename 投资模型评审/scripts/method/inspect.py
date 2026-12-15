# -*- coding: utf-8 -*-
import json, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
p = r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json"
d = json.load(open(p, encoding="utf-8"))
print(type(d), list(d.keys()) if isinstance(d, dict) else len(d))
for k,v in d.items():
    if isinstance(v, dict):
        print("==", k, "dict", len(v), list(v.keys())[:10])
    elif isinstance(v, list):
        print("==", k, "list", len(v), type(v[0]).__name__ if v else None, (list(v[0].keys())[:15] if v and isinstance(v[0],dict) else ""))
    else:
        print("==", k, type(v).__name__, str(v)[:100])
