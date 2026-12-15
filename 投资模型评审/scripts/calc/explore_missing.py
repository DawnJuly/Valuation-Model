# -*- coding: utf-8 -*-
import sys, io, json, os
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
d = json.load(open(r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json", encoding="utf-8"))
S = d["stocks"]
print("keys:", sorted(S[0].keys()))
for s in S:
    m=[i for i in range(13) if s.get(f"factor{i}") is None]
    if m:
        print("\n==", s["code"], s["name"], s["sector"], "missing", m, "weight_present", s["weight_present"], "score", round(s["score"],4))
        for k in ["first","histn","pe_n","pb_n","pe_pos","pb_pos","ytd_yoy","q_yoy","ytd_yoy_prior","growth3","growth3_raw","adjths","adj3y","adj3y_ago","q3ths","roe5","roe","cfo5pct","fcf5","solvency","pdf_solvency","life_solvency","capital","npl","history_applied","selected","rank","global_rank"]:
            if k in s: print("   ", k, "=", s.get(k))
print("\nfirst dates>2021-12-14:")
for s in S:
    if s["first"]>"2021-12-14": print("  ", s["code"], s["name"], s["sector"], s["first"], "histn", s["histn"], "f5", s["factor5"], "wp", s["weight_present"])
print("\nweights:", [(f[0], f[1]) for f in d["factors"]])
