# -*- coding: utf-8 -*-
import json,sys,io
sys.stdout=io.TextIOWrapper(sys.stdout.buffer,encoding='utf-8')
d=json.load(open(r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json",encoding='utf-8'))
S=d["stocks"]; S.sort(key=lambda s:(s["full_rank"]))
print("n=",len(S),"selected=",sum(s["selected"] for s in S))
print("price candidates(price_rank):",sum(s.get("price_rank") is not None for s in S))
for st in S:
    print("|".join(str(x) for x in [st["full_rank"],st["global_rank"] if st.get("global_rank") else "-",st["name"],st["sector"],st.get("rank"),"Y" if st["selected"] else "N",st.get("price_rank","-"),st.get("price_status"),round(st["score"],2),round(st.get("score_base",0),2),st.get("bonus"),st.get("penalty"),round(st.get("weight_present",0),1),st.get("weight_coverage"),"P" if st.get("premium") else "-",round(st.get("premium",0)*100,1)]))
