# -*- coding: utf-8 -*-
import sys, io, json
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
d = json.load(open(r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json", encoding="utf-8"))
S = d["stocks"]
print("sectors:")
for k,v in d["sectors"].items(): print(" ", k, v)
print("selection:", d["selection"], "hw", d["historical_weight"], "hw2", d["horizon_weights"], "innov", d["innov_margin"], d["innov_reinvestment"], d["innov_growth"])
for code in ["600036.SH","601318.SH","601601.SH","601336.SH","600519.SH","000538.SZ","600276.SH","688235.SH","600938.SH","601088.SH","600900.SH","002714.SZ"]:
    s=next(x for x in S if x["code"]==code)
    print("\n==", code, s["name"], s["sector"], "track", s["track"])
    for k in ["price","bps","eps5","adj5","shares","rev","fcf5","roe5","roe","pe","pb","fair_mlo","fair_mhi","fund_lo","fund_hi","fair_plo","fair_phi","premium","history_applied","factor6","pe25","pe75","pb25","pb75","pe_pos","pb_pos"]:
        print("  ", k, "=", s.get(k))
