import csv, json, statistics as st, math
from pathlib import Path
D=Path(r'D:/Files/02_Projects/Valuation-Model/share-finance/投资模型/数据')
def rows(name):
    with open(D/name, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))
pred=rows('三年价格预测.csv'); back=rows('三年价格回测.csv')
print('pred rows',len(pred),'back rows',len(back))
from collections import Counter, defaultdict
print('pred methods',Counter(r['采用方法'] for r in pred))
print('pred tracks',len(set(r['赛道'] for r in pred)))
print('back tracks',len(set(r['赛道'] for r in back)))
def f(x): return float(x)
# prediction returns
rets=[]
for r in pred:
    p=f(r['起点收盘']); t=f(r['三年目标折合起点元']); rets.append(t/p-1)
print('pred 3y return: min %.3f p10 %.3f median %.3f mean %.3f p90 %.3f max %.3f'%(min(rets), sorted(rets)[int(.1*len(rets))], st.median(rets), st.mean(rets), sorted(rets)[int(.9*len(rets))], max(rets)))
print('pred return>0',sum(x>0 for x in rets),'=0',sum(abs(x)<1e-9 for x in rets),'<0',sum(x<0 for x in rets))
print('pred >50%',sum(x>0.5 for x in rets),'<-30%',sum(x<-0.3 for x in rets))
# by method
for m in sorted(set(r['采用方法'] for r in pred)):
    rr=[f(r['三年目标折合起点元'])/f(r['起点收盘'])-1 for r in pred if r['采用方法']==m]
    print(m,len(rr),'median',round(st.median(rr),3),'mean',round(st.mean(rr),3),'min',round(min(rr),3),'max',round(max(rr),3))
# backtest stats
mod=[f(r['模型绝对误差']) for r in back]; flat=[f(r['平价基准绝对误差']) for r in back]
moda=[f(r['模型后复权绝对误差']) for r in back]; flata=[f(r['平价后复权绝对误差']) for r in back]
print('back model MAE start-yuan %.4f flat %.4f ratio %.3f'%(st.mean(mod),st.mean(flat),st.mean(mod)/st.mean(flat)))
print('back model MAE adj %.2f flat %.2f ratio %.3f'%(st.mean(moda),st.mean(flata),st.mean(moda)/st.mean(flata)))
print('hit rate model closer than flat (start-yuan)',sum(m<f for m,f in zip(mod,flat))/len(mod))
# win/loss and ratio by target year
by=defaultdict(list)
for r in back: by[r['终点'][:4]].append(r)
for y in sorted(by):
    rs=by[y]; m=st.mean(f(r['模型绝对误差']) for r in rs); fl=st.mean(f(r['平价基准绝对误差']) for r in rs)
    print('year',y,'n',len(rs),'model %.2f flat %.2f ratio %.3f'%(m,fl,m/fl))
# target 1/10
print('1/10 of RW start-yuan MAE',st.mean(flat)/10,'model current',st.mean(mod))
print('1/10 of current model',st.mean(mod)/10)
# absolute returns distribution in backtest (start-yuan)
ar=[abs(f(r['实际折合起点元'])/f(r['起点价'])-1) for r in back]
print('realized 3y abs return: median %.3f mean %.3f p90 %.3f'%(st.median(ar),st.mean(ar),sorted(ar)[int(.9*len(ar))]))
print('actual up',sum(f(r['实际折合起点元'])>f(r['起点价']) for r in back)/len(back))
# median realized ratio by track? 
# per track current predictions counts
bt=Counter(r['赛道'] for r in pred)
print('tracks with n companies',sorted(bt.items(), key=lambda x:(-x[1],x[0])))
