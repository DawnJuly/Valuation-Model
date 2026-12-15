# -*- coding: utf-8 -*-
"""Structure analysis for 2026-12-14.3: corr, PCA, R2, VIF. Writes out/structure.json."""
import json, os, itertools, math
HERE = os.path.dirname(os.path.abspath(__file__)); OUT = os.path.join(HERE, 'out')
d = json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json', encoding='utf-8'))
st = d['stocks']
F = ['f0','f1','f2','f3','f4','f6','f7','f8','f9','f10','f11','f12']
W = {'f0':12,'f1':8,'f2':10,'f3':8,'f4':8,'f6':20,'f7':5,'f8':5,'f9':8,'f10':6,'f11':4,'f12':6}
NAME = {'f0':'长期资本回报','f1':'扣非盈利韧性','f2':'现金转化/财务缓冲','f3':'三年扣非增长','f4':'分红收益','f6':'模型估值余量','f7':'近期扣非景气','f8':'行业长波情景','f9':'无形资产','f10':'转换成本','f11':'网络效应','f12':'成本优势'}
X = {s['code']: {f: s.get('factor'+f[1:]) for f in F} for s in st}
codes = [s['code'] for s in st]
def vec(f, sub): return [X[c][f] for c in sub if X[c][f] is not None]
def pear(a,b):
    n=len(a); ma=sum(a)/n; mb=sum(b)/n
    sa=sum((x-ma)**2 for x in a)**.5; sb=sum((y-mb)**2 for y in b)**.5
    return sum((x-ma)*(y-mb) for x,y in zip(a,b))/(sa*sb) if sa>0 and sb>0 else 0.0
def rank(v):
    idx=sorted(range(len(v)), key=lambda i:(v[i],i)); r=[0.0]*len(v); i=0
    while i<len(idx):
        j=i
        while j+1<len(idx) and v[idx[j+1]]==v[idx[i]]: j+=1
        avg=(i+j)/2+1
        for k in range(i,j+1): r[idx[k]]=avg
        i=j+1
    return r
corr=[]
for a,b in itertools.combinations(F,2):
    sub=[c for c in codes if X[c][a] is not None and X[c][b] is not None]
    pa=vec(a,sub); pb=vec(b,sub)
    r=pear(pa,pb); rho=pear(rank(pa),rank(pb))
    corr.append({'pair':f'{a}~{b}','pearson':round(r,3),'spearman':round(rho,3),'n':len(sub)})
corr.sort(key=lambda x:-abs(x['pearson']))
# PCA on complete cases
comp=[c for c in codes if all(X[c][f] is not None for f in F)]
Z={f:[] for f in F}
for f in F:
    v=[X[c][f] for c in comp]; m=sum(v)/len(v); sd=(sum((x-m)**2 for x in v)/(len(v)-1))**.5
    Z[f]=[(x-m)/sd for x in v]
S=[[sum(Z[a][i]*Z[b][i] for i in range(len(comp)))/(len(comp)-1) for b in F] for a in F]
# jacobi eigen
import copy
A=copy.deepcopy(S); V=[[1.0 if i==j else 0.0 for j in range(len(F))] for i in range(len(F))]
for _ in range(500):
    p=q=0; mx=0
    for i in range(len(F)):
        for j in range(i+1,len(F)):
            if abs(A[i][j])>mx: mx=abs(A[i][j]); p,q=i,j
    if mx<1e-12: break
    if abs(A[p][p]-A[q][q])<1e-15: th=math.pi/4
    else: th=0.5*math.atan2(2*A[p][q], A[q][q]-A[p][p])
    c,s=math.cos(th),math.sin(th)
    for k in range(len(F)):
        akp=A[k][p]; akq=A[k][q]
        A[k][p]=c*akp-s*akq; A[k][q]=s*akp+c*akq
    for k in range(len(F)):
        apk=A[p][k]; aqk=A[q][k]
        A[p][k]=c*apk-s*aqk; A[q][k]=s*apk+c*aqk
    for k in range(len(F)):
        vkp=V[k][p]; vkq=V[k][q]
        V[k][p]=c*vkp-s*vkq; V[k][q]=s*vkp+c*vkq
eig=sorted([(A[i][i], i) for i in range(len(F))], reverse=True)
ev=[e[0] for e in eig]; tot=sum(ev)
pca={'n':len(comp),'eigen':[round(x,3) for x in ev],'explained':[round(100*x/tot,1) for x in ev],'cum':[round(100*sum(ev[:k+1])/tot,1) for k in range(len(ev))],'eff_n':round(tot*tot/sum(x*x for x in ev),2)}
for pi in range(3):
    idx=eig[pi][1]
    load=[(F[i], round(V[i][idx]*math.sqrt(ev[pi]),2)) for i in range(len(F))]
    load.sort(key=lambda x:-abs(x[1]))
    pca[f'pc{pi+1}']={'var':round(100*ev[pi]/tot,1),'load':load}
# R2 (OLS with intercept) on complete cases, dependent = base score = score - bonus + penalty
def r2(dep, feats):
    idx=[c for c in comp if all(X[c][f] is not None for f in feats)]
    y=[dep[c] for c in idx]; n=len(idx)
    k=len(feats)
    A=[[0.0]*(k+1) for _ in range(k+1)]; b=[0.0]*(k+1)
    def row(i):
        x=[1.0]+[X[idx[i]][f] for f in feats]
        return x
    for i in range(n):
        x=row(i)
        for r in range(k+1):
            b[r]+=x[r]*y[i]
            for cc in range(k+1): A[r][cc]+=x[r]*x[cc]
    for r in range(k+1):
        A[r][r]+=1e-9
    # gauss
    M=[A[r]+[b[r]] for r in range(k+1)]
    for r in range(k+1):
        piv=max(range(r,k+1), key=lambda i:abs(M[i][r])); M[r],M[piv]=M[piv],M[r]
        for i in range(r+1,k+1):
            f=M[i][r]/M[r][r]
            for cc in range(r,k+2): M[i][cc]-=f*M[r][cc]
    coef=[0.0]*(k+1)
    for r in range(k,-1,-1):
        coef[r]=(M[r][k+1]-sum(M[r][cc]*coef[cc] for cc in range(r+1,k+1)))/M[r][r]
    my=sum(y)/n; sst=sum((v-my)**2 for v in y); sse=0.0
    for i in range(n):
        x=row(i); yh=sum(coef[j]*x[j] for j in range(k+1)); sse+=(y[i]-yh)**2
    return round(1-sse/sst,3), n
base={s['code']: s['score']-s.get('bonus',0)+s.get('penalty',0) for s in st}
sets={'f0':['f0'],'f6':['f6'],'f0+f6':['f0','f6'],'f0+f4+f6':['f0','f4','f6'],'f0+f6+护城河(f9-f12)':['f0','f6','f9','f10','f11','f12'],'估值f4+f6':['f4','f6'],'护城河f9-f12':['f9','f10','f11','f12'],'周期f8':['f8'],'质量f0,f1,f2,f3,f7':['f0','f1','f2','f3','f7'],'主观f8-f12':['f8','f9','f10','f11','f12'],'客观f0-f4,f6,f7':['f0','f1','f2','f3','f4','f6','f7'],'全12因子':F}
R={k:r2(base,v) for k,v in sets.items()}
# VIF
def r2x(feats, target):
    y=[X[c][target] for c in comp]; n=len(comp); k=len(feats)
    A=[[0.0]*(k+1) for _ in range(k+1)]; b=[0.0]*(k+1); xs=[[1.0]+[X[c][f] for f in feats] for c in comp]
    for i in range(n):
        for r in range(k+1):
            b[r]+=xs[i][r]*y[i]
            for cc in range(k+1): A[r][cc]+=xs[i][r]*xs[i][cc]
    for r in range(k+1): A[r][r]+=1e-9
    M=[A[r]+[b[r]] for r in range(k+1)]
    for r in range(k+1):
        piv=max(range(r,k+1), key=lambda i:abs(M[i][r])); M[r],M[piv]=M[piv],M[r]
        for i in range(r+1,k+1):
            f=M[i][r]/M[r][r]
            for cc in range(r,k+2): M[i][cc]-=f*M[r][cc]
    coef=[0.0]*(k+1)
    for r in range(k,-1,-1): coef[r]=(M[r][k+1]-sum(M[r][cc]*coef[cc] for cc in range(r+1,k+1)))/M[r][r]
    my=sum(y)/n; sst=sum((v-my)**2 for v in y); sse=sum((y[i]-sum(coef[j]*xs[i][j] for j in range(k+1)))**2 for i in range(n))
    return 1-sse/sst
vif={}
for f in F:
    others=[g for g in F if g!=f]
    vif[f]=round(1/(1-r2x(others,f)),2)
res={'corr':corr,'pca':pca,'r2_base':R,'r2_score':{k:r2({s['code']:s['score'] for s in st},v) for k,v in sets.items()},'vif':vif,'n_complete':len(comp)}
json.dump(res, open(os.path.join(OUT,'structure.json'),'w',encoding='utf-8'), ensure_ascii=False, indent=1)
print('n_comp',len(comp),'eff_n',pca['eff_n'])
print('eig',pca['eigen']); print('expl',pca['explained']); print('cum',pca['cum'])
for i in range(1,4): print('PC%d'%i, pca['pc%d'%i]['var'], pca['pc%d'%i]['load'])
print('CORR>|0.3|'); [print(x) for x in corr if abs(x['pearson'])>=0.3]
print('R2 base', R); print('R2 score', res['r2_score'])
print('VIF', sorted(vif.items(), key=lambda x:-x[1]))
