import json
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
st={s['code']:s for s in d['stocks']}
for c in ['000858.SZ','000568.SZ','600519.SH','600809.SH']:
    s=st[c]
    print(c,s['name'],'score',round(s['score'],2),'rank',s.get('global_rank'),'selected',s['selected'])
    print('  price',s['price'],'pe',s['pe'],'pb',s['pb'],'pe_pos',round(s['pe_pos'],3) if s.get('pe_pos') is not None else None,'f5',s['factor5'],'f6',round(s['factor6'],1))
    print('  parentTTM',round(s['parent'],1),'adjTTM',round(s['adj'],1),'eps5',round(s['eps5'],2),'roe5',round(s['roe5'],3),'roeTTM',round(s['roe'],3),'g3',round(s['growth3'],3),'qyoy',round(s['q_yoy'],3),'ytd',round(s['ytd_yoy'],3))
    print('  factors',[round(s['factor'+str(i)],1) if s.get('factor'+str(i)) is not None else None for i in range(13)],'w',s['weight_present'])
    print('  cycle',s['cycle_short'],s['cycle_long'],'moat',s['moat_scores'],'prem',s['premium'])
print()
print('白酒 outlook',d['outlook'].get('白酒'))
print('白酒 sector',d['sectors'].get('白酒'))
