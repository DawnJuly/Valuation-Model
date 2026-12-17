# -*- coding: utf-8 -*-
import json,gzip
from pathlib import Path
D=Path(r"D:\Files\02_Projects\Valuation-Model\share-finance\投资模型\数据")
C=Path(r"D:\Files\02_Projects\Valuation-Model\share-finance\数据\采集缓存\finance\ths")
m=json.loads((D/"model.json").read_text(encoding="utf-8"))
st={s["code"]:s for s in m["stocks"]}
s=st["600036.SH"]
print("annual_finance type",type(s["annual_finance"]))
print(json.dumps(s["annual_finance"],ensure_ascii=False)[:1500])
print("--- annual_earnings_sample",s["annual_earnings_sample"])
print("--- 000858 ann",json.dumps(st["000858.SZ"]["annual_finance"],ensure_ascii=False)[:800])
keys=["value_high","roe5","adj5","fcf5","cfo5pct","cfo3pct","fcf3","roe3","adj3annual","roe_anchor","anchor_profit","anchor_uncapped","anchor_review","earnings_ratio","earnings_status","payout_proxy","payout_flag","cash_parent_share","cash_share_basis","cash_parent_book","cash_share_samples","cash_net_ttm","cash_conversion_series","val_start","val_normal","val_term","val_note","val_pipeline_central","valuation_review_hold","forecast_inputs","valuation_track","track","sector"]
for code in ["600036.SH","601318.SH","601319.SH","600276.SH","688235.SH","600309.SH","002432.SZ","000408.SZ","600377.SH","600674.SH","600519.SH","300750.SZ"]:
    x=st[code]; print("===",code,x["name"],x["sector"],x["track"])
    for k in keys:
        if k in x and x[k] not in (None,[],{},False,""):
            v=x[k]
            print("  ",k,"=",json.dumps(v,ensure_ascii=False)[:260])
# THS cache keys
for code in ["600309.SH","600276.SH","002432.SZ","601318.SH","600036.SH"]:
    d=json.loads(gzip.open(C/f"{code}-debt.json.gz","rt",encoding="utf-8").read())
    rows=d if isinstance(d,list) else d.get("data",d)
    print("===",code,"debt rows",len(rows) if isinstance(rows,list) else type(rows), "keys", list(rows[0].keys())[:30] if isinstance(rows,list) else "")
    b=json.loads(gzip.open(C/f"{code}-benefit.json.gz","rt",encoding="utf-8").read())
    brows=b if isinstance(b,list) else b.get("data",b)
    print("  benefit keys", list(brows[0].keys())[:40])
    print("  benefit dates", [r.get("REPORT_DATE") for r in brows[:4]])
