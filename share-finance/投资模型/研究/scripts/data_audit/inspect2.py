# -*- coding: utf-8 -*-
import json,csv
from pathlib import Path
R=Path(r"D:\Files\02_Projects\Valuation-Model")
D=R/"share-finance"/"投资模型"/"数据"
t=json.loads((D/"同花顺输入-2026-12-16.json").read_text(encoding="utf-8"))
print("THS prices codes",len(t["prices"]),"dividends codes",len(t["dividends"]),"shares codes",len(t["shares"]),"peers",len(t["peers"]),"fallback",len(t["price_fallback"]))
print("fallback list:",list(t["price_fallback"].keys()))
print("tencent_confirmed",len(t["tencent_confirmed"]),"sina",len(t["sina_confirmed"]))
e=json.loads((D/"东财核验-2026-12-16.json").read_text(encoding="utf-8"))
print("EM market n",len(e["market"]),"sample",json.dumps(e["market"][0],ensure_ascii=False))
print("EM dividends n",len(e["dividends"]),"sample",json.dumps(e["dividends"][0],ensure_ascii=False))
print("EM income codes",len(e["income"]),"sample 000858",json.dumps(e["income"].get("000858.SZ"),ensure_ascii=False)[:500])
print("EM income keys of one:",list(e["income"]["000538.SZ"].keys()))
print("--- 历史财报版本索引")
with open(D/"历史财报版本索引.csv",encoding="utf-8-sig",newline="") as f:
    rd=csv.reader(f); hdr=next(rd); rows=list(rd)
print("header",hdr,"n",len(rows)); print("sample",rows[:2])
print("000858 rows:")
for r in rows:
    if r and r[0].startswith("000858"): print(r)
print("601318 2022/2021 rows:")
for r in rows:
    if r and r[0].startswith("601318") and ("2021" in r[2] or "2022" in r[2]): print(r)
print("--- 采集清单")
with open(R/"采集清单.csv",encoding="utf-8-sig",newline="") as f:
    rd=csv.reader(f); hdr=next(rd); rows=list(rd)
print("header",hdr,"n",len(rows)); print("sample",rows[:2])
print("000858 2025/2026:")
for r in rows:
    if r and r[1].startswith("000858") and ("2025" in r[3] or "2026" in r[3]): print(r)
print("601318 2021/2022:")
for r in rows:
    if r and r[1].startswith("601318") and ("2021" in r[3] or "2022" in r[3]): print(r)
print("codes in 采集清单",len({r[1] for r in rows}),"rows per code",len(rows)/len({r[1] for r in rows}))
