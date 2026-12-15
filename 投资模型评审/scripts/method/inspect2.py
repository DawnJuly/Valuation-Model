# -*- coding: utf-8 -*-
import json, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
p = r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json"
d = json.load(open(p, encoding="utf-8"))
def show(x, name, n=2000):
    s = json.dumps(x, ensure_ascii=False, indent=1)
    print("=====", name, "=====")
    print(s[:n])
show(d["factors"], "factors", 6000)
show(d["selection"], "selection")
show(d["cycle_weights"], "cycle_weights")
show(d["horizon_weights"], "horizon_weights")
show(d["historical_weight"], "historical_weight")
show(d["innov_growth"], "innov_growth"); show(d["innov_margin"], "innov_margin"); show(d["innov_reinvestment"], "innov_reinvestment")
print("sectors keys:", list(d["sectors"].keys()))
show(d["sectors"]["银行"], "sector 银行", 5000)
show(d["sectors"]["动力电池"], "sector 动力电池", 5000)
