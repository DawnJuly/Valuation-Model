import json
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
st={s['code']:s for s in d['stocks']}
for c in ['601919.SH','600036.SH']:
    s=st[c]; print(c,s['name'],'shares',s['shares'],'eq',s['eq'],'bps',s['bps'],'implied tools',round(s['eq']-s['bps']*s['shares'],2),'price',s['price'],'market',s['market'])
