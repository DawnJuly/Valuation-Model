# -*- coding: utf-8 -*-
import json, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
d = json.load(open(r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json", encoding="utf-8"))
peer = json.load(open(r"D:\Files\06_财报\a_share_finance\投资模型\数据\同行扣非年报-2025.json", encoding="utf-8"))
print("peer type", type(peer), "len", len(peer))
if isinstance(peer, dict):
    k=list(peer.keys())[:3]; print("sample keys", k)
    for kk in k: print(kk, json.dumps(peer[kk], ensure_ascii=False)[:500])
else:
    print(json.dumps(peer[:2], ensure_ascii=False)[:1000])
