# -*- coding: utf-8 -*-
"""task-15 AH 折价-A股收益实证分析（独立复算；不修改仓库）"""
import sys, io, json
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
import numpy as np, pandas as pd
from pathlib import Path
OUT = Path('D:/AI/DSH-File/_work/scripts/ah/out')
DATA = Path('D:/Files/02_Projects/Valuation-Model/share-finance/投资模型/数据')
q = pd.read_csv(OUT/'panel_quarterly.csv', encoding='utf-8-sig')
snap = pd.read_csv(OUT/'snapshot.csv', encoding='utf-8-sig')

def stats(g, col, winsor=False):
    v = g[col].dropna().astype(float)
    if len(v)==0: return (0, np.nan, np.nan, np.nan)
    w = v.clip(v.quantile(.01), v.quantile(.99)) if winsor and len(v)>=20 else v
    return (len(v), w.mean(), w.median(), (w>0).mean())

def _mask(d, name):
    return {'<=-3%': d.s0<=-0.03, '<=-5%': d.s0<=-0.05, '<0': d.s0<0, '>=0': d.s0>=0, '|s|<3%': d.s0.abs()<0.03}[name]
def group_table(df, col, spec):
    out=[]
    for name, _m in spec:
        g = df[_mask(df, name)]
        n, mean, med, win = stats(g, col)
        out.append(dict(grp=name, n=len(g), firms=g['code'].nunique(), nv=n, mean=mean, median=med, win=win))
    return pd.DataFrame(out)

def fmt(df, cols):
    d=df.copy()
    for c in cols: d[c]=d[c].map(lambda x: f'{x:.4f}' if isinstance(x,(int,float,np.floating)) and not pd.isna(x) else str(x))
    return d.to_string(index=False)

QS = [('<=-5%', q.s0<=-0.05), ('-5%~-3%', (q.s0>-0.05)&(q.s0<=-0.03)), ('-3%~0', (q.s0>-0.03)&(q.s0<0)), ('0~+3%', (q.s0>=0)&(q.s0<=0.03)), ('>+3%', q.s0>0.03)]
QS3 = [('<=-3%', q.s0<=-0.03), ('<=-5%', q.s0<=-0.05), ('<0', q.s0<0), ('>=0', q.s0>=0), ('|s|<3%', q.s0.abs()<0.03)]
print('='*100); print('A. 季度面板（710 样本 = 40 对 AH × 季度末；3 年远期；rA_total=腾讯后复权口径，peer=同赛道同起点其他 A 股）')
for col,label in [('rA_total','A绝对收益 rA_total'),('peer_excess','同业超额 peer_excess'),('rA_price','A价格收益 rA_price'),('rH_price','H价格收益(人民币) rH_price'),('ds','A-H相对收敛 ds=s1-s0'),('excess','A相对H超额 excess')]:
    t = group_table(q, col, QS3)
    print('--', label); print(fmt(t, ['n','firms','nv','mean','median','win']))
print()
print('--- 剔除 2016-12/2017-03（潍柴10转10=2017-06、福耀? 早期窗口）后的 <=-3% 组')
q2 = q[~q.start.isin(['2016-12-30','2017-03-31'])]
for col in ['rA_total','peer_excess','ds','excess']:
    t = group_table(q2, col, [('<=-3%', q2.s0<=-0.03), ('<=-5%', q2.s0<=-0.05), ('<0', q2.s0<0), ('>=0', q2.s0>=0)])
    print('--', col); print(fmt(t, ['n','firms','nv','mean','median','win']))

print(); print('='*100); print('B. 月度面板（1/2/3 年；A绝对=腾讯后复权比值 hfq1/hfq0-1；rA_price 未复权仅参考）')
h = pd.read_csv(DATA/'腾讯后复权月收盘.csv', encoding='utf-8-sig')
h['ym'] = h['日期'].str[:7]
hv = {(r['代码'], r['日期']): r['后复权收盘'] for _,r in h.iterrows()}
def add_total(df):
    df = df.copy()
    df['rA_total'] = [hv.get((c,e), np.nan)/hv.get((c,s), np.nan) - 1 if (c,s) in hv and (c,e) in hv else np.nan
                      for c,s,e in zip(df['code'], df['start'], df['end'])]
    return df
for H,fn in [(12,'panel_monthly12.csv'),(24,'panel_monthly24.csv'),(36,'panel_monthly36.csv')]:
    m = add_total(pd.read_csv(OUT/fn, encoding='utf-8-sig'))
    print('#'*20, f'{H} 个月持有期  n={len(m)} firms={m.code.nunique()}')
    for col,label in [('ds','A-H相对收敛 ds'),('excess','A相对H超额'),('rA_price','A价格收益'),('rA_total','A后复权总收益'),('rH_price','H人民币价收益')]:
        t = group_table(m, col, QS3)
        print('--', label); print(fmt(t, ['n','firms','nv','mean','median','win']))

print(); print('='*100); print('C. 收敛分解与机械性：s1 分布、ds 与 -s0 关系、年份/公司集中度')
for H,fn in [(12,'panel_monthly12.csv'),(24,'panel_monthly24.csv'),(36,'panel_monthly36.csv')]:
    m = add_total(pd.read_csv(OUT/fn, encoding='utf-8-sig'))
    g = m[m.s0<=-0.03]
    print(f'[{H}m <=-3%] n={len(g)} firms={g.code.nunique()}  s0 mean={g.s0.mean():.4f}  s1 mean={g.s1.mean():.4f} median={g.s1.median():.4f}  s1>0={ (g.s1>0).mean():.2f}  ds>0={(g.ds>0).mean():.2f}  excess>0={(g.excess>0).mean():.2f}  ds mean={g.ds.mean():.4f}  corr(ds,-s0)={np.corrcoef(g.ds,-g.s0)[0,1]:.3f}')
    print('   s1<=s0（折价未收敛）:', int((g.s1<=g.s0).sum()), '/', len(g))
    print('   按年份:', g.groupby(g.start.str[:4]).agg(n=('code','size'), firms=('code','nunique'), ds=('ds','mean'), rA=('rA_price','mean'), rAt=('rA_total','mean')).round(3).to_dict('index'))
    print('   按公司:', g.groupby('code').agg(n=('code','size'), ds=('ds','mean'), rA=('rA_price','mean'), rAt=('rA_total','mean')).round(3).to_dict('index'))
print()
g = q[q.s0<=-0.03]
print(f'[quarterly <=-3%] n={len(g)} firms={g.code.nunique()} s1 mean={g.s1.mean():.4f} median={g.s1.median():.4f} s1>0={(g.s1>0).mean():.2f} ds>0={(g.ds>0).mean():.2f} excess>0={(g.excess>0).mean():.2f} corr(ds,-s0)={np.corrcoef(g.ds,-g.s0)[0,1]:.3f}')
print('   按年份:', g.groupby(g.start.str[:4]).agg(n=('code','size'), firms=('code','nunique'), peer=('peer_excess','mean'), rAt=('rA_total','mean'), ds=('ds','mean')).round(3).to_dict('index'))
print('   按公司:', g.groupby('code').agg(n=('code','size'), peer=('peer_excess','mean'), rAt=('rA_total','mean'), ds=('ds','mean')).round(3).to_dict('index'))
print('   剔除 2016-12/2017-03:', g[~g.start.isin(['2016-12-30','2017-03-31'])].shape[0], 'obs; peer mean', round(g[~g.start.isin(['2016-12-30','2017-03-31'])].peer_excess.mean(),4), 'rAt mean', round(g[~g.start.isin(['2016-12-30','2017-03-31'])].rA_total.mean(),4))
print('   leave-one-firm-out (quarterly <=-3%):')
for c in g.code.unique():
    gg = g[g.code!=c]
    print(f'     drop {c}: peer mean={gg.peer_excess.mean():.4f} median={gg.peer_excess.median():.4f} ds={gg.ds.mean():.4f}')
print('   leave-one-firm-out (monthly 36m <=-3%):')
m36 = add_total(pd.read_csv(OUT/'panel_monthly36.csv', encoding='utf-8-sig')); g36=m36[m36.s0<=-0.03]
for c in g36.code.unique():
    gg=g36[g36.code!=c]
    print(f'     drop {c}: ds mean={gg.ds.mean():.4f} ds>0={(gg.ds>0).mean():.2f} rAt mean={gg.rA_total.mean():.4f} rAt median={gg.rA_total.median():.4f}')

print(); print('='*100); print('D. 回归与 IC（日度/起点聚类；spread 每 10pp）')
import sys as _s; _s.path.insert(0,'D:/AI/DSH-File/_work/scripts/ah')
from common import ols_cluster, spearman
def reg(df, y, x='ds', ctrls=None):
    cols = list(dict.fromkeys([y]+[x]+(ctrls or [])+['start']))
    d = df[cols].dropna()
    X = np.column_stack([np.ones(len(d)), d[x].values]+[d[c].values for c in (ctrls or [])])
    XtXi = np.linalg.pinv(X.T@X)
    b = XtXi@X.T@d[y].values; e = d[y].values - X@b
    G = d['start'].nunique()
    # grouped meat
    meat = np.zeros((X.shape[1], X.shape[1]))
    for s in d['start'].unique():
        idx = (d['start']==s).values; Xs=X[idx]; es=e[idx]
        u = Xs.T@es; meat += np.outer(u,u)
    V = XtXi@meat@XtXi * (G/(G-1))
    se = np.sqrt(np.diag(V)); t=b/se
    from common import t_pvalue
    p = t_pvalue(abs(t[1]), G-1)
    return len(d), G, b[1], t[1], p
CT = ['log_pb','log_mcap','ey0','pe_pct','pb_pct']
print('quarterly:')
for y in ['rA_total','peer_excess','ds','excess']:
    print('  y=%-12s'%y, 'n=%d G=%d coef(10pp)=%+.4f t=%+.2f p=%.3f'%reg(q,y,ctrls=None), ' | +controls:', 'n=%d G=%d coef=%+.4f t=%+.2f p=%.3f'%reg(q,y,ctrls=CT))
for H,fn in [(12,'panel_monthly12.csv'),(24,'panel_monthly24.csv'),(36,'panel_monthly36.csv')]:
    m=add_total(pd.read_csv(OUT/fn,encoding='utf-8-sig'))
    print(f'monthly{H}:')
    for y in ['rA_price','rA_total','ds','excess']:
        if y=='rA_total': print('  y=%-12s'%y, 'n=%d G=%d coef(10pp)=%+.4f t=%+.2f p=%.3f'%reg(m,y))
        else: print('  y=%-12s'%y, 'n=%d G=%d coef(10pp)=%+.4f t=%+.2f p=%.3f'%reg(m,y))
print()
def ic_func(df, y):
    rows=[]
    for s,g in df.groupby('start'):
        v=g[[ 's0',y]].dropna()
        if len(v)>=5: rows.append(spearman(v['s0'].values, v[y].values))
    a=np.array(rows); return len(a), a.mean(), (a>0).mean(), a.std(ddof=1)/np.sqrt(len(a))
for nm,df in [('quarterly',q),('monthly36',m36)]:
    for y in ['rA_price','rA_total' if nm=='monthly36' else 'rA_total','ds','excess','peer_excess']:
        if y not in df.columns: continue
        print('IC',nm,y,'n_dates=%d mean=%+.3f pos=%.2f t=%+.2f'%(ic_func(df,y)[0], ic_func(df,y)[1], ic_func(df,y)[2], ic_func(df,y)[1]/ic_func(df,y)[3]))

print(); print('='*100); print('E. 汇率 / 股息 / 流动性')
fx = pd.read_csv(DATA/'两地普通股同日行情.csv', encoding='utf-8-sig').groupby('日期')['元每港元'].first()
print('fx 3y windows: mean %.4f median %.4f range %.4f..%.4f'%( (fx.reindex(q.end).values/fx.reindex(q.start).values-1).mean(), np.median(fx.reindex(q.end).values/fx.reindex(q.start).values-1), (fx.reindex(q.end).values/fx.reindex(q.start).values-1).min(), (fx.reindex(q.end).values/fx.reindex(q.start).values-1).max()))
print('div_contrib (A total vs A price): all mean %.4f median %.4f; <=-3%% mean %.4f; >=0 mean %.4f'%(q.div_contrib.mean(), q.div_contrib.median(), q[q.s0<=-0.03].div_contrib.mean(), q[q.s0>=0].div_contrib.mean()))
print('div_contrib 1y/2y/3y proxy: use current div_yield*H; 招行/宁德/药明 3y A股息≈', {r['code']:round(r['div_yield']*3,3) for _,r in snap[snap.spread<0].iterrows()})
# 结构性：A/H 相对股息差 ~ -s0 * 3 * A_yield
print('A relative dividend effect over 3y (≈ -s0*3*div_yield):', {r['code']: round(-r['spread']*3*r['div_yield'],4) for _,r in snap[snap.spread<0].iterrows()})
print('H 流动性: 数据无 H 成交量/成交额字段；仅能列示折价对 H 市值/流动性代理（H 股价×股本 不可得）→ 局限说明')
print('当前折价对: 宁德(2025-05 H上市? n_obs=19)、药明(n_obs=34)、招行(n_obs=34)')

print(); print('='*100); print('F. 除权/送转伪影扫描（rA_price 明显低于 rA_total 或单腿异常）')
a = q.copy(); a['divc'] = (1+a.rA_total)/(1+a.rA_price)-1
bad = a[a.divc.abs()>0.25].sort_values('divc')
print('|divc|>25% 的季度样本数:', len(bad)); print(bad[['code','start','s0','rA_price','rA_total','divc']].round(3).to_string(index=False))
print('divc<0 (hfq 总收益<价格收益, 暗示后复权低估):'); print(a[a.divc<-0.1].groupby('code').agg(n=('code','size'), divc=('divc','mean'), rAp=('rA_price','mean'), rAt=('rA_total','mean')).round(3).to_string())

print(); print('='*100); print('G. 当前快照：折价对与规则检查')
D = snap.copy()
D['A低于中性价'] = D['price'] < D['center']
D['A低于含溢价中性价'] = D['price'] < D['center_final']
D['A/含溢价中性价-1'] = D['price']/D['center_final']-1
print(D[D.spread<0][['code','name','spread','pct_3y','n_obs','center','center_final','price','factor6','score','rank','selected','A低于中性价','A低于含溢价中性价','A/含溢价中性价-1']].round(4).to_string(index=False))
print('全部 40 对: A<center 数', int(D['A低于中性价'].sum()), ' A<center_final 数', int(D['A低于含溢价中性价'].sum()))
print('spread<=-3% 且 pct<=0.25:', D[(D.spread<=-0.03)&(D.pct_3y<=0.25)][['code','name','spread','pct_3y','price','center_final']].to_dict('records'))
print('spread<=-3% 且 A<center_final:', D[(D.spread<=-0.03)&D['A低于含溢价中性价']][['code','name','spread','pct_3y','price','center_final','factor6']].to_dict('records'))
print('对称触发面: spread<=-3%%: %d 对; spread>=+3%%: %d 对; |s|<3%%: %d 对' % ((D.spread<=-0.03).sum(), (D.spread>=0.03).sum(), (D.spread.abs()<0.03).sum()))
print('折价历史月数（AH 历史全部日期 spread<0 的月数/均值）:')
ah = pd.read_csv(DATA/'两地普通股同日行情.csv', encoding='utf-8-sig'); ah['spread']=ah['A股元']/(ah['港股港元']*ah['元每港元'])-1
for c in D[D.spread<0]['code']:
    x=ah[ah['A代码']==c]
    print('  ',c,'月数',len(x),'折价月',int((x.spread<0).sum()),'<=-3%月',int((x.spread<=-0.03).sum()),'折价均值 %.4f'%x[x.spread<0].spread.mean() if (x.spread<0).any() else '', 'min %.4f'%x.spread.min())
