# -*- coding: utf-8 -*-
import json,sys
from pathlib import Path
D=Path(r"D:\Files\02_Projects\Valuation-Model\share-finance\投资模型\数据")
m=json.loads((D/"model.json").read_text(encoding="utf-8"))
print("model keys:",list(m.keys()))
print("sectors:",json.dumps(m["sectors"],ensure_ascii=False)[:1500])
print("factors:",json.dumps(m["factors"],ensure_ascii=False)[:800])
print("selection:",m["selection"])
print("periods:",m["periods"])
print("risk_settings:",json.dumps(m.get("risk_settings"),ensure_ascii=False)[:500])
print("horizon_weights:",m.get("horizon_weights"),"historical_weight:",m.get("historical_weight"))
print("n stocks",len(m["stocks"]),"history",len(m["history"]),"div",len(m["dividends"]),"overlap",len(m["overlap"]))
print("hist first",m["history"][0]); print("hist last",m["history"][-1])
print("dividend sample",m["dividends"][:2])
print("sector counts",{s:sum(1 for x in m["stocks"] if x["sector"]==s) for s in sorted({x["sector"] for x in m["stocks"]})})
print("track counts",{s:sum(1 for x in m["stocks"] if x.get("track")==s) for s in sorted({x.get("track") for x in m["stocks"]})})
st=m["stocks"][0]
print("stock0:",st["code"],st["name"],"keys:",list(st.keys()))
for k in ["code","name","sector","track","moat","price","market","shares","pe","pb","pe_calc","pb_calc","bps","roe","roe3","roe5","roe_anchor","eps_anchor","anchor_profit","adj5","fcf5","adj3annual","annual_earnings_sample","earnings_ratio","earnings_status","val_start","val_normal","val_term","val_stress","val_central","val_recovery","val_central_final","val_partial","val_note","fair_mlo","fair_mhi","fair_plo","fair_phi","premium","terminal_share_lo","terminal_share_hi","valuation_review_hold","val_ev_multiple","em_pe","em_pb","em_div_yield","em_close","em_shares","valuation_source","div_source","share_source","payout_proxy","payout_flag","cash_parent_share","cash_net_ttm","cash_share_basis","cash_share_samples","cash_parent_book"]:
    print(" ",k,"=",st.get(k))
print("--- THS input")
t=json.loads((D/"同花顺输入-2026-12-16.json").read_text(encoding="utf-8"))
print(type(t), list(t.keys())[:12] if isinstance(t,dict) else len(t))
if isinstance(t,dict):
    for k,v in list(t.items())[:6]:
        print("key",k, type(v), (list(v.keys())[:15] if isinstance(v,dict) else (len(v) if isinstance(v,list) else str(v)[:80])))
        if isinstance(v,dict) and v:
            kk=list(v.keys())[0]; print("  sample",kk, json.dumps(v[kk],ensure_ascii=False)[:400])
print("--- EM verify")
e=json.loads((D/"东财核验-2026-12-16.json").read_text(encoding="utf-8"))
print(type(e), list(e.keys())[:12] if isinstance(e,dict) else len(e))
if isinstance(e,dict):
    for k,v in list(e.items())[:8]:
        print("key",k, type(v), (list(v.keys())[:20] if isinstance(v,dict) else (len(v) if isinstance(v,list) else str(v)[:100])))
        if isinstance(v,dict) and v:
            kk=list(v.keys())[0]; print("  sample",kk, json.dumps(v[kk],ensure_ascii=False)[:400])
