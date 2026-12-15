import json
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
st={s['code']:s for s in d['stocks']}
for c in ['601088.SH','600900.SH','600377.SH','601225.SH','601898.SH','600027.SH']:
    s=st[c];print(c,s['name'],'price',s['price'],'pe',round(s['pe'],2),'pb',round(s['pb'],2),'eps5',round(s['eps5'],2),'parentTTM',round(s['parent'],1),'f6',round(s['factor6'],1),'f5',round(s['factor5'],1),'fair',round(s['fair_plo'],2),round(s['fair_phi'],2),'prem',round(s['premium'],3),'score',round(s['score'],2),'rank',s.get('global_rank'))
