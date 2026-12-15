# -*- coding: utf-8 -*-
import json, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
p = r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json"
d = json.load(open(p, encoding="utf-8"))
for k in ["创新药","中药","银行","保险","白酒"]:
    print("SECTOR", k, "=", d["sectors"][k])
print("innov_*:", d["innov_growth"], d["innov_margin"], d["innov_reinvestment"])
for s in d["stocks"]:
    if s["sector"] in ("创新药","中药"):
        print("="*10, s["name"], s["code"])
        for k in ["rev","shares","parent","adj","cfo","capex","fcf","fcf5","eps5","roe","roe5","price","ps","pe","pb","fair_mlo","fair_mhi","fair_plo","fair_phi","fund_lo","fund_hi","factor6","factor5","score","selected","weight_present","history_applied","premium"]:
            print("  ", k, "=", s.get(k))
