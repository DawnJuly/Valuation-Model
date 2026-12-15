# -*- coding: utf-8 -*-
import json, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
d = json.load(open(r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json", encoding="utf-8"))
for s in d["stocks"]:
    if not s.get("history_applied"): continue
    pb = d["sectors"][s["sector"]][0]=="PB"
    prem=1+s.get("premium",0)
    f_lo=s["fund_lo"]; f_hi=s["fund_hi"]
    low=s["fair_plo"]/prem; high=s["fair_phi"]/prem
    ih_lo=(low-0.75*f_lo)/0.25; ih_hi=(high-0.75*f_hi)/0.25
    if pb:
        hlo=s["pb25"]*s["price"]/s["pb"]; hhi=s["pb75"]*s["price"]/s["pb"]
    else:
        hlo=s["pe25"]*s["price"]/s["pe"]; hhi=s["pe75"]*s["price"]/s["pe"]
    # EPS implied for PE
    print(f"{s['name']:6s} {s['sector']:6s} {'PB' if pb else 'PE'} ih_lo={ih_lo:8.2f} hlo={hlo:8.2f} ratio={ih_lo/hlo:5.2f} | ih_hi={ih_hi:8.2f} hhi={hhi:8.2f} ratio={ih_hi/hhi:5.2f} | fair/fund lo={low/f_lo:5.3f} hi={high/f_hi:5.3f} prem={s.get('premium',0):.3f}")
