# -*- coding: utf-8 -*-
import json, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
base = r"D:\Files\06_财报\a_share_finance\投资模型\数据"
d = json.load(open(base + r"\model.json", encoding="utf-8"))
mkt = json.load(open(base + r"\收盘估值-2026-12-14.json", encoding="utf-8"))
div = json.load(open(base + r"\现金分红增量-2026-12-14.json", encoding="utf-8"))
print("keys union:", sorted(set().union(*[set(s.keys()) for s in d["stocks"]])))
print("n keys per stock:", len(set(d["stocks"][0].keys())))
print("\nSECTORS:")
for k,v in d["sectors"].items():
    print(k, v[:5], "count=", sum(1 for s in d["stocks"] if s["sector"]==k))
print("\nvaluation_history:")
for k,v in d["valuation_history"].items(): print(" ", k, v)
print("\nhistory sample rows:")
for r in d["history"][:5]: print(" ", r)
print("history sources:", {})
from collections import Counter
print("sources:", Counter(r[7] for r in d["history"]))
print("first/last dates:", min(r[2] for r in d["history"]), max(r[2] for r in d["history"]))
print("\noverlap samples:")
for r in d["overlap"][:4]: print(" ", r)
print("dividends samples:")
for r in d["dividends"][:5]: print(" ", r)
print("dividends count", len(d["dividends"]))
print("\nmarket type:", type(mkt), len(mkt) if hasattr(mkt,'__len__') else '')
if isinstance(mkt, dict):
    print("mkt keys:", list(mkt.keys())[:10])
    v0 = mkt[list(mkt.keys())[0]]
    print("mkt first:", json.dumps(v0, ensure_ascii=False)[:1500])
else:
    print("mkt first:", json.dumps(mkt[0], ensure_ascii=False)[:1500])
print("\ndiv type:", type(div), len(div) if hasattr(div,'__len__') else '')
print(json.dumps(div, ensure_ascii=False)[:2000])
print("\ninnov:", d["innov_margin"], d["innov_reinvestment"], d["innov_growth"], "histw", d["historical_weight"], "cyclew", d["cycle_weights"], "horizon", d["horizon_weights"])
