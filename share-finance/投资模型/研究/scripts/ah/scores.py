# -*- coding: utf-8 -*-
"""生成 ah_scores.csv + FX/股息/相对收益修正数字"""
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
import numpy as np, pandas as pd
OUT='D:/AI/DSH-File/_work/scripts/ah/out/'; DATA='D:/Files/02_Projects/Valuation-Model/share-finance/投资模型/数据/'
snap=pd.read_csv(OUT+'snapshot.csv',encoding='utf-8-sig')
ah=pd.read_csv(DATA+'两地普通股同日行情.csv',encoding='utf-8-sig')
ah['spread']=ah['A股元']/(ah['港股港元']*ah['元每港元'])-1
q=pd.read_csv(OUT+'panel_quarterly.csv',encoding='utf-8-sig')
# FX 3y
fxmap=ah.groupby('日期')['元每港元'].first().to_dict()
f0=q.start.map(fxmap); f1=q.end.map(fxmap); fxr=f1/f0-1
print('FX 3y windows: n=%d mean=%.4f median=%.4f min=%.4f max=%.4f'%(fxr.notna().sum(), fxr.mean(), fxr.median(), fxr.min(), fxr.max()))
g=q[q.s0<=-0.03]
print('FX 3y le3: mean=%.4f'%(g.end.map(fxmap)/g.start.map(fxmap)-1).mean())
# relative: price excess vs total excess; A total vs H price bias
g36=pd.read_csv(OUT+'panel_monthly36.csv',encoding='utf-8-sig')
h=pd.read_csv(DATA+'腾讯后复权月收盘.csv',encoding='utf-8-sig'); hv={(r['代码'],r['日期']):r['后复权收盘'] for _,r in h.iterrows()}
g36['rA_total']=[hv.get((c,e),np.nan)/hv.get((c,s),np.nan)-1 for c,s,e in zip(g36['code'],g36['start'],g36['end'])]
gg=g36[g36.s0<=-0.03]
print('36m le3: n=%d  A price mean %.4f  A total mean %.4f  H price(RMB) mean %.4f'%(len(gg), gg.rA_price.mean(), gg.rA_total.mean(), gg.rH_price.mean()))
print('  A total - H price (=lead approx) mean %.4f ; A price - H price mean %.4f ; A total - A price mean %.4f'%( (gg.rA_total-gg.rH_price).mean(), (gg.rA_price-gg.rH_price).mean(), (gg.rA_total-gg.rA_price).mean()))
print('  share A total>H price: %.2f ; A price>H price: %.2f'%((gg.rA_total>gg.rH_price).mean(), (gg.rA_price>gg.rH_price).mean()))
# 3y dividend proxy: 3*div_yield (current) ; H div = 3*div_yield*(1+s0)
dm=dict(zip(snap['code'],snap['div_yield']))
gg=gg.copy(); gg['divA3']=gg['code'].map(dm)*3
print('  proxy 3y A dividend yield: mean %.4f ; A relative div effect -s0*divA3 mean %.4f'%(gg.divA3.mean(), (-gg.s0*gg.divA3).mean()))
print('  dividend-adjusted relative (excess_price + (-s0)*divA3): mean %.4f'%((gg.excess + (-gg.s0*gg.divA3)).mean()))

# scores
rows=[]
for _,r in snap.iterrows():
    x=ah[ah['A代码']==r['code']]
    disc=x[x.spread<0]; le3=x[x.spread<=-0.03]
    spread=r['spread']; pct=r['pct_3y']
    lowpct = (not pd.isna(pct)) and pct<=0.25
    below_cf = r['price'] < r['center_final']
    below_c = r['price'] < r['center']
    c1 = spread<=-0.03; c2 = c1 and lowpct; c3 = c2 and below_cf
    if c3: flag='进一步复核'
    elif c2: flag='观察：折价处低位但A未低于含溢价中性价'
    elif c1: flag='观察：仅折价'
    else: flag='无'
    score = 0
    if c1: score=1
    if c2: score=2
    if c3: score=3
    if flag=='无': score=0
    note=''
    if r['code']=='603259.SH': note='反例：折价7.4%但A为含溢价中性价2.03倍（估值分11.6）；分位0.147；若机械按折价加分属误奖'
    if r['code']=='300750.SZ': note='H上市仅20个月且全程折价（均值-22.6%，最低-35.3%）；当前-19.1%处历史74%分位（不极端）；A高于不含溢价中性价6.7%'
    if r['code']=='600036.SH': note='A低于中性价21%；但2022-2023历史折价窗口A绝对+3.2%~+23%且跑输银行同业约-16~-20pp（rA_total口径，银行同业hfq低估更甚，实际更差）；分位0.50非极端'
    rows.append({'代码':r['code'],'名称':r['name'],'行业':r['sector'],'赛道':r['track'],'A股收盘':r['price'],'H股港元':x['港股港元'].iloc[-1],'汇率':x['元每港元'].iloc[-1],'current_spread':round(spread,4),'分位3年':(None if pd.isna(pct) else round(pct,4)),'AH历史月数':len(x),'折价月数':int((x.spread<0).sum()),'折价3%月数':int((x.spread<=-0.03).sum()),'折价窗均值':(None if len(disc)==0 else round(disc.spread.mean(),4)),'不含溢价中性价':round(r['center'],4),'含溢价中性价':round(r['center_final'],4),'估值分factor6':round(r['factor6'],2),'收盘相对含溢价中性价':round(r['price']/r['center_final']-1,4),'综合分':round(r['score'],4),'排名':int(r['rank']),'入选':('是' if r['selected'] else '否'),'A低于中性价':('是' if below_c else '否'),'A低于含溢价中性价':('是' if below_cf else '否'),'观察旗标':flag,'研究观察分0_5':score,'推荐综合分加分':0,'反例或备注':note})
df=pd.DataFrame(rows)
df.to_csv('D:/AI/DSH-File/_work/ah_scores.csv',index=False,encoding='utf-8-sig')
print(); print(df[['代码','名称','current_spread','分位3年','A低于中性价','A低于含溢价中性价','观察旗标','研究观察分0_5','推荐综合分加分']].to_string(index=False))
print('flag counts:', df['观察旗标'].value_counts().to_dict())
print('score dist:', df['研究观察分0_5'].value_counts().to_dict())
