# -*- coding: utf-8 -*-
import sys, json, statistics
sys.path.insert(0, r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2')
from common import *
m=load(); stocks=m['stocks']; by={s['code']:s for s in stocks}
print('== leaders .3')
print(f"{'track':16s} {'first':6s} {'second':6s} {'annRatio':>8s} {'ttmRatio':>8s} {'annualPrem':>9s} {'prem':>6s}  status")
for tr,L in sorted(m['leaders'].items(), key=lambda kv:-(kv[1]['premium'])):
    trr=L.get('ttm_ratio')
    print(f"{tr:16s} {L['first'][1]:6s} {L['second'][1]:6s} {L['ratio']:8.2f} {('%.2f'%trr) if trr is not None else 'None':>8s} {L['annual_premium']*100:8.2f}% {L['premium']*100:5.2f}%  {L.get('premium_status')}")
print('\n== annual_premium>0 but premium==0 (revoked):')
for tr,L in m['leaders'].items():
    if L['annual_premium']>0 and L['premium']==0:
        print(' ',tr,L['first'][1],'annual',round(L['ratio'],2),'ttm',round(L['ttm_ratio'],2) if L.get('ttm_ratio') else None)
print('== annual_premium==0 but ttm_ratio>=2 (would qualify on TTM, not granted):')
for tr,L in m['leaders'].items():
    if L['annual_premium']==0 and L.get('ttm_ratio') and L['ttm_ratio']>=2:
        print(' ',tr,L['first'][1],'annual',round(L['ratio'],2),'ttm',round(L['ttm_ratio'],2))
print('== premium>0 firms: effect on fair/f6/score')
for s in sorted([s for s in stocks if s['premium']>0], key=lambda x:-x['premium']):
    fl=s['fair_plo']/(1+s['premium']); fh=s['fair_phi']/(1+s['premium'])
    mid0=(fl+fh)/2; mid1=(s['fair_plo']+s['fair_phi'])/2
    f6_0=cl(100*(mid0/s['price']-.5)); f6_1=cl(100*(mid1/s['price']-.5))
    ds=(f6_1-f6_0)*20/s['weight_present']
    print(f"  {s['name']:6s} {s['sector']:6s} prem={s['premium']*100:5.2f}% fairNo={fl:.2f}-{fh:.2f} fair={s['fair_plo']:.2f}-{s['fair_phi']:.2f} f6 {f6_0:.1f}->{f6_1:.1f} score {-ds:+.2f} sel={int(s['selected'])}")
# moat comparison leaders vs others
lead=[L['first'][0] for L in m['leaders'].values() if L['first'][0] in by]
print('\n== moat: leaders n=',len(lead),'mean',round(statistics.mean(by[c]['moat'] for c in lead),1),' non-leader mean',round(statistics.mean(s['moat'] for s in stocks if s['code'] not in lead),1))
prem=[s['code'] for s in stocks if s['premium']>0]
print('   premium>0 n=',len(prem),'mean moat',round(statistics.mean(by[c]['moat'] for c in prem),1),' moat>=80 among prem:',sum(1 for c in prem if by[c]['moat']>=80),'/',len(prem))
print('   premium>0 among top moat>=80:',sum(1 for c in prem if by[c]['moat']>=80),'of',sum(1 for s in stocks if s['moat']>=80))
