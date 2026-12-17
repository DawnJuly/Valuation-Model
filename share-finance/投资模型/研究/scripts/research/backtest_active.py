import csv, statistics as st
from pathlib import Path
D=Path(r'D:/Files/02_Projects/Valuation-Model/share-finance/投资模型/数据')
with open(D/'三年价格回测.csv',encoding='utf-8-sig',newline='') as f: back=list(csv.DictReader(f))
act=[r for r in back if abs(float(r['预测折合起点元'])-float(r['起点价']))>1e-9]
print('active rows',len(act),'of',len(back))
def m(rs,i): return st.mean(float(r[i]) for r in rs)
print('active model vs flat start-yuan',round(m(act,'模型绝对误差'),2),round(m(act,'平价基准绝对误差'),2),'ratio',round(m(act,'模型绝对误差')/m(act,'平价基准绝对误差'),3))
print('active hit rate',sum(float(r['模型绝对误差'])<float(r['平价基准绝对误差']) for r in act)/len(act))
print('active adj MAE',round(m(act,'模型后复权绝对误差'),2),round(m(act,'平价后复权绝对误差'),2))
# tie/win/loss all
win=sum(float(r['模型绝对误差'])<float(r['平价基准绝对误差'])-1e-9 for r in back)
tie=sum(abs(float(r['模型绝对误差'])-float(r['平价基准绝对误差']))<=1e-9 for r in back)
lose=len(back)-win-tie
print('all win/tie/lose',win,tie,lose)
# by year active
from collections import defaultdict
by=defaultdict(list)
for r in act: by[r['终点'][:4]].append(r)
for y in sorted(by):
    rs=by[y]; print(y,'active n',len(rs),'ratio',round(m(rs,'模型绝对误差')/m(rs,'平价基准绝对误差'),3),'hit',round(sum(float(r['模型绝对误差'])<float(r['平价基准绝对误差']) for r in rs)/len(rs),3))
# by track active
bt=defaultdict(list)
for r in act: bt[r['赛道']].append(r)
rows=[]
for t,rs in bt.items():
    rows.append((t,len(rs),round(m(rs,'模型绝对误差')/m(rs,'平价基准绝对误差'),3),round(sum(float(r['模型绝对误差'])<float(r['平价基准绝对误差']) for r in rs)/len(rs),3)))
print('tracks with active rows',len(rows))
for row in sorted(rows,key=lambda x:-x[1]): print(row)
# 2025 worst active examples
w=sorted([r for r in back if r['终点'][:4]=='2025'], key=lambda r: -float(r['模型绝对误差']))[:10]
for r in w: print('2025',r['代码'],r['赛道'],r['起点'],'model',r['预测折合起点元'],'actual',round(float(r['实际折合起点元']),2),'spot',r['起点价'],'err',round(float(r['模型绝对误差']),2))
