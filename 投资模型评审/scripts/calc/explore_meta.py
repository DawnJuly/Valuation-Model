# -*- coding: utf-8 -*-
import sys, io, json, os
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
base = r"D:\Files\06_财报\a_share_finance\投资模型"
d = json.load(open(os.path.join(base,"数据","model.json"), encoding="utf-8"))
S = d["stocks"]
print("data files:", os.listdir(os.path.join(base,"数据")))
print("outlook sample:", {k:d["outlook"][k] for k in list(d["outlook"])[:2]})
s = S[0]
for k in ["code","name","sector","track","cycle_input","cycle_short","cycle_long","cycle_parts","cycle_reason","moat_scores","factor8","factor9","factor10","factor11","factor12","coverage","weight_present","score","rank","selected","global_rank","history_applied","premium","fair_mlo","fair_mhi","fund_lo","fund_hi","fair_plo","fair_phi","factor5","factor6","factor1","factor2"]:
    print(" ", k, "=", s.get(k))
print("leaders sample:", list(d["leaders"].items())[:2])
print("moat of first 3:", [(x["code"], x["moat_scores"], [x["factor9"],x["factor10"],x["factor11"],x["factor12"]]) for x in S[:3]])
# missing factors & coverage
from collections import Counter
cnt = Counter(); miss = {}
for s in S:
    m=[i for i in range(13) if s.get(f"factor{i}") is None]
    miss[s["code"]] = m
    cnt[tuple(m)] += 1
print("missing pattern counts:", cnt)
for s in S:
    m=miss[s["code"]]
    if m: print(" ", s["code"], s["name"], s["sector"], "missing", m, "cov", s["coverage"], "score", round(s["score"],4))
