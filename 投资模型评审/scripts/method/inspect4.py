# -*- coding: utf-8 -*-
import json, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
p = r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json"
d = json.load(open(p, encoding="utf-8"))
keys = ["code","name","sector","price","market","shares","pb","pe","ps","div_yield","roe","roe5","adj5","eps5","parent","adj","cfo","fcf","bps","growth3","fair_mlo","fair_mhi","fair_plo","fair_phi","fund_lo","fund_hi","premium","track","pe_pos","pb_pos","pe25","pe75","pb25","pb75","factor0","factor1","factor2","factor3","factor4","factor5","factor6","factor7","factor8","factor9","factor10","factor11","factor12","weight_present","score","rank","selected","history_applied","histn"]
for code in ["300750.SZ","600276.SH","601919.SH","600036.SH","605499.SH","600309.SH","002415.SZ","603259.SH","600660.SH","600938.SH","600519.SH","000858.SZ","000651.SZ"]:
    s = next(x for x in d["stocks"] if x["code"]==code)
    print("="*20, s["name"], s["code"], s["sector"])
    for k in keys:
        print(" ", k, "=", s.get(k))
    print("  moat_scores:", s.get("moat_scores"), " cycle_parts:", s.get("cycle_parts"), " cycle_short/long:", s.get("cycle_short"), s.get("cycle_long"), " cycle_input:", s.get("cycle_input"))
