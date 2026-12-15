# -*- coding: utf-8 -*-
import json,sys,io
sys.stdout=io.TextIOWrapper(sys.stdout.buffer,encoding='utf-8')
d=json.load(open(r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json",encoding='utf-8'))
print("keys:", list(d.keys()))
for k in ("model_version","asof","factors","selection","risk_settings","factor_ids","weights","historical_weight","innov_margin","innov_growth","innov_reinvestment","risk_penalty","bonus","score_rules"):
    if k in d: print("\n##",k,"=",json.dumps(d[k],ensure_ascii=False)[:3000])
S=d["stocks"]
print("\nstock keys:", list(S[0].keys()))
print("n stocks",len(S),"n sectors",len(d["sectors"]) if isinstance(d["sectors"],dict) else "?")
print("\nfirst stock:", json.dumps({k:v for k,v in S[0].items() if k not in ("history",)},ensure_ascii=False)[:2500])
