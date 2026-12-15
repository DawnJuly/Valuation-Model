# -*- coding: utf-8 -*-
import json,sys,io
sys.stdout=io.TextIOWrapper(sys.stdout.buffer,encoding='utf-8')
d=json.load(open(r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json",encoding='utf-8'))
S=d["stocks"]
print("factor_ids:",d.get("factor_ids"))
print("sectors type:",type(d["sectors"]).__name__, list(d["sectors"])[:5] if isinstance(d["sectors"],dict) else "list")
sec=d["sectors"]
if isinstance(sec,dict):
    k=list(sec)[0]; print("sector sample:",k,json.dumps(sec[k],ensure_ascii=False)[:1500])
else:
    print(json.dumps(sec[0],ensure_ascii=False)[:1500])
print("leaders type:",type(d["leaders"]).__name__, list(d["leaders"])[:3] if isinstance(d["leaders"],dict) else d["leaders"][:2])
print("valuation_history keys:",list(d["valuation_history"])[:5] if isinstance(d["valuation_history"],dict) else d["valuation_history"][:2])
print("history sample:",json.dumps(d["history"][:2] if isinstance(d["history"],list) else list(d["history"].items())[:1],ensure_ascii=False)[:600])
for nm in ["格力电器","招商银行","五粮液","宁德时代","恒瑞医药","东鹏饮料","中远海控","中国神华","牧原股份"]:
    st=[x for x in S if x["name"]==nm][0]
    print("\n=== ",nm,"===")
    for k in ["score","score_base","bonus","penalty","weight_present","weight_coverage","premium","track","price","fair_lo","fair_hi","fair_gap","price_status","fair_mlo","fair_mhi","fund_lo","fund_hi","history_applied","eps_anchor","anchor_profit","eps5","adj","adj3annual","adj5","roe","roe3","roe5","roe_anchor","growth3","factor0","factor1","factor2","factor3","factor4","factor6","factor7","factor8","factor9","factor10","factor11","factor12","q_yoy","ytd_cagr2","worst_drop","worst_period","correction","penalty","bonus","profitable10","years10","early_n","annual_earnings_sample","annual_finance","div_yield","pe","pb","fcf3","fcf5","fcf_anchor","rev","net_margin","cfo3pct","capital","npl","solvency","combined","life_solvency"]:
        if k in st:
            v=st[k]; sv=json.dumps(v,ensure_ascii=False)
            if len(sv)>700: sv=sv[:700]+"..."
            print(k,"=",sv)
