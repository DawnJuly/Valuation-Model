# -*- coding: utf-8 -*-
import zipfile,os,json,sys,io
sys.stdout=io.TextIOWrapper(sys.stdout.buffer,encoding='utf-8')
z=r"D:\Files\06_财报\a_share_finance\投资模型\历史归档\快照-2026-12-14.2.zip"
out=r"D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2\archive"
os.makedirs(out,exist_ok=True)
with zipfile.ZipFile(z) as f:
    print(f.namelist())
    f.extractall(out)
d2=json.load(open(os.path.join(out,"model.json"),encoding='utf-8'))
d3=json.load(open(r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json",encoding='utf-8'))
print("v2",d2.get("model_version"),d2.get("asof"),"v3",d3.get("model_version"),d3.get("asof"))
print("factor_ids v2",d2.get("factor_ids"),"v3",d3.get("factor_ids"))
print("v2 factors:",[(x[0],x[1]) for x in d2["factors"]])
print("v3 factors:",[(x[0],x[1]) for x in d3["factors"]])
print("v2 selection",d2.get("selection"),"risk",d2.get("risk_settings"))
print("v2 n",len(d2["stocks"]),"sel",sum(s["selected"] for s in d2["stocks"]),"v3 sel",sum(s["selected"] for s in d3["stocks"]))
for nm in ["恒瑞医药","云南白药","五粮液","宁德时代","东鹏饮料","中远海控","招商银行"]:
    a=[x for x in d2["stocks"] if x["name"]==nm][0]; b=[x for x in d3["stocks"] if x["name"]==nm][0]
    print("\n==",nm)
    for k in ["factor0","factor1","factor2","factor3","factor4","factor5","factor6","factor7","factor8","fair_mlo","fair_mhi","fair_plo","fair_phi","fund_lo","fund_hi","anchor_profit","eps_anchor","eps5","score","premium","fcf_anchor","fcf3","fcf5","roe_anchor","roe3","roe5","history_applied"]:
        print(" ",k,":",a.get(k)," -> ",b.get(k))
