# -*- coding: utf-8 -*-
import json, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
d = json.load(open(r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json", encoding="utf-8"))
for name in ["格力电器","中国平安","新华保险","中国太保","五粮液","泸州老窖","中远海控","中国神华"]:
    s=[x for x in d["stocks"] if x["name"]==name][0]; sec=d["sectors"][s["sector"]]
    print("="*8,name,s["sector"],"typ",sec[0],"r",sec[1],sec[2],"g",sec[3],sec[4])
    for k in ["price","pe","pb","eps5","bps","roe5","roe","pe25","pe75","pb25","pb75","history_applied","premium","fair_mlo","fair_mhi","fair_plo","fair_phi","fund_lo","fund_hi","factor6"]:
        print("   ",k,"=",s.get(k))
