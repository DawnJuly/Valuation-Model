# -*- coding: utf-8 -*-
import json, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
p = r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json"
d = json.load(open(p, encoding="utf-8"))
S = d["stocks"]
for s in S:
    if s["sector"]=="保险":
        print("="*10, s["name"], s["code"])
        for k in ["price","pb","pe","roe","roe5","bps","parent","adj","solvency","pdf_solvency","life_solvency","combined","insurance_return","nbv","nbv_rate","div_yield","fair_mlo","fair_mhi","fair_plo","fair_phi","fund_lo","fund_hi","premium","factor0","factor1","factor2","factor3","factor4","factor5","factor6","factor7","factor8","factor9","factor10","factor11","factor12","weight_present","score","rank","selected"]:
            print("  ", k, "=", s.get(k))
print()
for s in S:
    if s["sector"]=="银行":
        print(s["name"], s["code"], "ROE5=", round(s["roe5"],4), "ROE=", round(s["roe"],4), "PB=", s["pb"], "fairPB=", round(s["fair_mlo"],2), round(s["fair_mhi"],2), "fairP=", round(s["fair_plo"],2), round(s["fair_phi"],2), "cap=", s["capital"], "npl=", s["npl"], "f2=", round(s["factor2"],1), "f5=", round(s["factor5"],1) if s["factor5"] else None, "f6=", round(s["factor6"],1), "score=", round(s["score"],2), "sel=", s["selected"])
print()
for s in S:
    if s["sector"]=="养殖" or s["sector"]=="中药":
        print(s["name"], s["code"], "rev=", round(s["rev"],1), "parent=", round(s["parent"],2), "adj=", round(s["adj"],2), "adj5=", round(s["adj5"],2), "eps5=", round(s["eps5"],3), "TTM EPS=", round(s["parent"]/s["shares"],3), "price=", s["price"], "fair=", round(s["fair_plo"],2), round(s["fair_phi"],2), "f0=", round(s["factor0"],1), "f1=", round(s["factor1"],1), "f2=", round(s["factor2"],1), "f3=", s["factor3"], "f6=", s["factor6"], "score=", round(s["score"],2), "weight=", s["weight_present"])
