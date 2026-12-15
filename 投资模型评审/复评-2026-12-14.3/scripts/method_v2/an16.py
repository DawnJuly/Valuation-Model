# -*- coding: utf-8 -*-
import sys, json
sys.path.insert(0, r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2')
from common import *
m=load(); S={s['name']:s for s in m['stocks']}; sec=m['sectors']
# sector list: [type, r_lo, r_hi, g_lo, g_hi,...]
print('== g<=0.8ROE binding:')
bind=[]
for s in m['stocks']:
    d=sec[s['sector']]; g_hi=d[4]; cap=0.8*s['roe_anchor']
    if cap < g_hi: bind.append((s['name'],s['sector'],round(s['roe_anchor'],3),g_hi,round(cap,3),round(s['factor0'],1)))
print(' bind count',len(bind),bind)
print(' min r_lo',min(sec[s['sector']][1] for s in m['stocks']),'max g_hi',max(sec[s['sector']][4] for s in m['stocks']))
print('== payout implied vs actual')
for nm in ['招商银行','格力电器','宁德时代','五粮液','泸州老窖','贵州茅台','东鹏饮料','药明康德','恒瑞医药','中远海控','中国神华','中国平安','中国人寿','中国太保']:
    s=S[nm]; d=sec[s['sector']]; rlo,rhi,glo,ghi=d[1],d[2],d[3],d[4]; roe=s['roe_anchor']
    pay_act=s['div_yield']*s['pe']*100
    imp=[(1-g/roe)*100 for g in (glo,ghi)]
    print(' %-5s roeA %.1f%% g %.1f-%.1f%% implied payout %.0f-%.0f%% actual %.0f%% div %.2f%% PE %.1f'%(nm,100*roe,100*glo,100*ghi,imp[0],imp[1],pay_act,100*s['div_yield'],s['pe']))
print('== 云南白药 FCF/PFCF:')
s=S['云南白药']; print({k:s.get(k) for k in ('price','fcf','fcf5','fcfy','adj','ps','pe','rev','fair_plo','fair_phi','fair_mlo','fair_mhi','factor6')})
print(' fcf5/share',s['fcf5']/s['shares'],'TTM fcf/share',s['fcf']/s['shares'])
print('== 恒瑞:')
s=S['恒瑞医药']; print({k:round(s.get(k),4) if isinstance(s.get(k),float) else s.get(k) for k in ('price','rev','parent','adj','fcf','fcfy','ps','pe','net_margin','fair_plo','fair_phi','fair_mlo','fair_mhi','factor6','anchor_profit','eps_anchor')})
print(' FCF/rev=%.1f%%  TTM adj/rev=%.1f%%  parent/rev=%.1f%%'%(100*s['fcf']/s['rev'],100*s['adj']/s['rev'],100*s['parent']/s['rev']))
print('== anchor/TTM adj:')
for nm in ['宁德时代','东鹏饮料','药明康德','恒瑞医药','五粮液','泸州老窖','中远海控','中国神华','长江电力','海康威视','福耀玻璃','万华化学','中国海油','伊利股份','比亚迪']:
    s=S[nm]; print(' %-5s anchor/TTM=%.2f  f6=%.1f  fair %.2f-%.2f px %.2f'%(nm,s['anchor_profit']/s['adj'] if s['adj'] else 0,s['factor6'],s['fair_plo'],s['fair_phi'],s['price']))
