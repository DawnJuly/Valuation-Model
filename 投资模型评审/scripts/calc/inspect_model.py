import json
p = r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json"
d = json.load(open(p, encoding="utf-8"))
print("top keys:", list(d.keys()))
for k,v in d.items():
    if isinstance(v, list): print(k, "list", len(v))
    elif isinstance(v, dict): print(k, "dict", len(v), list(v.keys())[:15])
    else: print(k, "=", v)
print("factors:", json.dumps(d["factors"], ensure_ascii=False)[:3000])
print("selection:", json.dumps(d["selection"], ensure_ascii=False))
print("sectors keys:", list(d["sectors"].keys()))
print("sector sample:", json.dumps(d["sectors"][list(d["sectors"].keys())[0]], ensure_ascii=False)[:1500])
print("stock keys:", list(d["stocks"][0].keys()))
print("stock0:", json.dumps(d["stocks"][0], ensure_ascii=False)[:4000])
