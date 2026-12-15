# -*- coding: utf-8 -*-
"""TTM-only anchor: recompute fair range and price_status (anchor_only: ref kept from baseline)."""
import json, os, collections
HERE=os.path.dirname(os.path.abspath(__file__)); OUT=os.path.join(HERE,'out')
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
st=d['stocks']; secs=d['sectors']; vh=d['valuation_history']; W=0.25
def fair_side(s, m, E, mult):
    fund=m*E
    ref=s['price']*mult/s['pe'] if (s.get('history_applied') and s.get('pe')) else None
    if ref is not None:
        fund=(1-W)*fund+W*max(.6*fund,min(1.4*fund,ref))
    return fund*(1+s['premium'])
out=[]
for s in st:
    typ=secs[s['sector']][0]
    if typ!='PE': continue
    E=s['adj']/s['shares']
    h=vh[s['sector']]
    if E<=0:
        out.append((s['name'], s['price_status'], '高于区间', s['factor6'], 0.0)); continue
    lo=fair_side(s, s['fair_mlo'], E, h[1]); hi=fair_side(s, s['fair_mhi'], E, h[2])
    lo,hi=sorted((lo,hi))
    mid=(lo+hi)/2
    f6=max(0.0,min(100.0,100*(mid/s['price']-0.5)))
    stt='高于区间' if s['price']>hi else ('低于区间' if s['price']<lo else '区间内')
    out.append((s['name'], s['price_status'], stt, s['factor6'], round(f6,1)))
print('n PE', len(out))
print('base status', collections.Counter(x[1] for x in out))
print('ttm status', collections.Counter(x[2] for x in out))
print('changed:')
for x in out:
    if x[1]!=x[2]: print(' ', x[0], x[1], '->', x[2], '| f6', round(x[3],1), '->', x[4])
sel={'格力电器','中国太保','招商银行','新华保险','中国人保','宁德时代','宇通客车','兴业银行','建设银行','邮储银行','工商银行','中远海控','东鹏饮料','福耀玻璃','贵州茅台','双汇发展','海康威视','海尔智家','潍柴动力','中国海油','美的集团','山西汾酒','伊利股份','泸州老窖','药明康德','万华化学','中煤能源','国电南瑞','陕西煤业','中国石油','长江电力','迈瑞医疗','中国移动','恒瑞医药','宁沪高速','中国神华','国投电力','九安医疗'}
import collections as C
print('selected TTM status (approx, 九安 added 泸州 removed):', C.Counter(x[2] for x in out if x[0] in sel))
print('base high group:')
for x in out:
    if x[1]=='高于区间': print(' ', x[0], '->', x[2], '| f6', round(x[3],1),'->',x[4])
