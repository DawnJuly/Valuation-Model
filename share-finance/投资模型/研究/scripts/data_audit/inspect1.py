# -*- coding: utf-8 -*-
import json
from pathlib import Path
D=Path(r"D:\Files\02_Projects\Valuation-Model\share-finance\投资模型\数据")
p=json.loads((D/"行业估值方法.json").read_text(encoding="utf-8"))
print("PROFILE keys:",list(p.keys()))
for k,v in p.items():
    print(k, v.get("method"), v.get("family"), "g",v.get("growth"),"down",v.get("down"),"up",v.get("up"),"conv",v.get("conversion"),"h",v.get("horizon"), {x:v[x] for x in ("target_pev","core_share","core_expiry","maintenance_capex") if x in v})
print("--- THS input")
t=json.loads((D/"同花顺输入-2026-12-16.json").read_text(encoding="utf-8"))
print(type(t), list(t.keys())[:20] if isinstance(t,dict) else len(t))
if isinstance(t,dict):
    for k,v in list(t.items())[:12]:
        print("key",k, type(v), (list(v.keys())[:15] if isinstance(v,dict) else (len(v) if isinstance(v,list) else str(v)[:100])))
        if isinstance(v,dict) and v:
            kk=list(v.keys())[0]; print("  sample",kk, json.dumps(v[kk],ensure_ascii=False)[:300])
print("--- EM verify")
e=json.loads((D/"东财核验-2026-12-16.json").read_text(encoding="utf-8"))
print(type(e), list(e.keys())[:15] if isinstance(e,dict) else len(e))
if isinstance(e,dict):
    for k,v in list(e.items())[:12]:
        print("key",k, type(v), (list(v.keys())[:25] if isinstance(v,dict) else (len(v) if isinstance(v,list) else str(v)[:100])))
        if isinstance(v,dict) and v:
            kk=list(v.keys())[0]; print("  sample",kk, json.dumps(v[kk],ensure_ascii=False)[:500])
print("--- 三年预测赛道")
q=json.loads((D/"三年预测赛道.json").read_text(encoding="utf-8"))
print(type(q), len(q)); print(json.dumps(q if isinstance(q,list) else list(q.items())[:2],ensure_ascii=False)[:1500])
print("--- leaders")
m=json.loads((D/"model.json").read_text(encoding="utf-8"))
print(json.dumps(m["leaders"],ensure_ascii=False)[:1800])
print("leader_members:",json.dumps(m.get("leader_members"),ensure_ascii=False)[:800])
