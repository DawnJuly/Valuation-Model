import json,csv
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
st={s['code']:s for s in d['stocks']}
sel=[s for s in d['stocks'] if s['selected']]
print('selected f7=100:',sum(1 for s in sel if s.get('factor7')==100),[s['name'] for s in sel if s.get('factor7')==100])
print('selected f0=100:',sum(1 for s in sel if s.get('factor0')==100))
print('selected f6=100:',sum(1 for s in sel if s.get('factor6')==100))
print('selected f5=100:',sum(1 for s in sel if s.get('factor5')==100))
# ytd and qyoy for f7=100
for s in sel:
    if s.get('factor7')==100:
        print(s['name'],'ytd',round(s['ytd_yoy']*100,1),'qyoy',round(s['q_yoy']*100,1))
print()
# count all with ytd>25, qyoy<0
low=[(s['name'],s['sector'],round(s['ytd_yoy']*100,1),round(s['q_yoy']*100,1),s.get('factor7')) for s in d['stocks'] if s['ytd_yoy'] and s['q_yoy'] and s['ytd_yoy']>0.25 and s['q_yoy']<0]
print('ytd>25% and q3 single<0:',len(low));print(low)
