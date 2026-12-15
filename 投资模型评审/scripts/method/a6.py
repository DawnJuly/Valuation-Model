# -*- coding: utf-8 -*-
import json, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
d = json.load(open(r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json", encoding="utf-8"))
s = [x for x in d["stocks"] if x["code"]=="300750.SZ"][0]
print("stock keys:", list(s.keys()))
for k in ["track","premium","leader_track","leader","fair_m","fair_f","fund","fair_p","history_applied","ytd_yoy","q_yoy","parent","adj","shares","roe","roe5"]:
    print(k, "=", s.get(k))
