# -*- coding: utf-8 -*-
import json, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
d = json.load(open(r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json", encoding="utf-8"))
L=d["leaders"]
print("leaders keys:", list(L.keys())[:10])
k0=list(L.keys())[0]; print(k0, "=>", json.dumps(L[k0], ensure_ascii=False))
for k,v in L.items():
    print(k, "|", json.dumps(v, ensure_ascii=False)[:300])
print("\noutlook:", json.dumps(d["outlook"], ensure_ascii=False)[:1500])
print("\nevaluation_history:")
for k in ["银行","食品饮料","创新药","航运"]: print(k, d["valuation_history"].get(k))
print("\nsectors full:")
for k,v in d["sectors"].items(): print(k, v)
