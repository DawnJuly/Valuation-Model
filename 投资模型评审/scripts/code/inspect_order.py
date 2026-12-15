import json
p=r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json"
d=json.load(open(p,encoding="utf-8"))
print("sectors keys:", list(d["sectors"].keys()))
print("stocks order:", [(s["sector"],s["code"]) for s in d["stocks"]])
print("unicode sorted:", [(s["sector"],s["code"]) for s in sorted(d["stocks"],key=lambda s:(s["sector"],s["rank"]))])
print("first-appearance:", list(dict.fromkeys(s["sector"] for s in d["stocks"])))
print("unicode sector order:", sorted(set(s["sector"] for s in d["stocks"])))
