# -*- coding: utf-8 -*-
import json, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
d = json.load(open(r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json", encoding="utf-8"))
print("top keys:", list(d.keys()))
print("factors:")
for f in d["factors"]: print(json.dumps(f, ensure_ascii=False))
print("selection:", json.dumps(d["selection"], ensure_ascii=False))
print("sectors sample:", json.dumps(d["sectors"]["银行"], ensure_ascii=False))
print("sectors keys:", list(d["sectors"]["银行"].keys()))
print("stock keys:", list(d["stocks"][0].keys()))
