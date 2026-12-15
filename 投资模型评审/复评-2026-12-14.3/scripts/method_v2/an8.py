# -*- coding: utf-8 -*-
import sys, json, math
sys.path.insert(0, r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2')
from common import *
m=load(); stocks=m['stocks']; by={s['code']:s for s in stocks}
def ps_dcf(r,g,mg,h,roi=0.22,correct=False,phase_on=True):
    # current formula: cashMargin uses g; phase ramp t/5; terminal
    if correct:
        # high-growth years FCF margin = m*(1-h/roi), ramp t/5
        cm=mg*(1-h/roi)
    else:
        cm=mg*(1-g/roi)
    ph=0.0
    for t in range(1,6):
        ramp=(t/5.0) if phase_on else 1.0
        ph+=ramp*(1+h)**t/(1+r)**t
    term=(1+h)**5/(1+r)**5*(1+g)/(r-g)
    return cm*(ph+term), cm, ph, term
print('== PS-DCF 4 scenarios, current formula')
sc=[('low',0.18,0.02,0.12,0.08),('high',0.12,0.045,0.24,0.20)]
for nm,r,g,mg,h in sc:
    ps,cm,ph,term=ps_dcf(r,g,mg,h)
    print('  %-4s r=%.0f%% g=%.1f%% m=%.0f%% h=%.0f%%: PS=%.4f cashMargin=%.2f%% phase=%.3f terminal=%.3f termShare=%.1f%%'%(nm,r*100,g*100,mg*100,h*100,ps,cm*100,ph,term,term/(ph+term)*100))
    ps2,cm2,ph2,term2=ps_dcf(r,g,mg,h,correct=True)
    print('       corrected FCF margin (m*(1-h/roi)): PS=%.4f cashMargin=%.2f%% termShare=%.1f%%'%(ps2,cm2*100,term2/(ph2+term2)*100))
print('  fair range 恒瑞 = 0.6828*4.95=%.2f .. 4.496*4.95=%.2f'%(0.6828176118545947*4.95,4.496034322820036*4.95))
print('  fair range 百济 = 0.6828*rev/share .. 4.496*rev/share; rev/share=%.2f'%(456.23083/15.42))
print('  百济 low=%.1f high=%.1f'%(0.6828176118545947*456.23083/15.42,4.496034322820036*456.23083/15.42))

def solve_r(ps_target,mg,h,g=0.045,roi=0.22,correct=False):
    lo,hi=0.02,0.40
    for _ in range(80):
        mid=(lo+hi)/2
        ps,_,_,_=ps_dcf(mid,g,mg,h,roi,correct)
        if ps>ps_target: lo=mid
        else: hi=mid
    return (lo+hi)/2
print('\n== 恒瑞 reverse: PS=9.88 (price48.90, rev/share 4.95)')
for tag,mg,h,correct in [('m=27% current, h=20%, current formula',0.27,0.20,False),('m=24% cap, h=20%, current formula',0.24,0.20,False),('m=27%, h=20%, corrected FCF margin',0.27,0.20,True),('m=24%, h=20%, corrected FCF margin',0.24,0.20,True)]:
    r=solve_r(9.88,mg,h,correct=correct)
    print('  %-50s -> implied r=%.2f%%'%(tag,r*100))
# implied m at r=12%: PS linear in m
for tag,h,correct in [('h=20%, current formula',0.20,False),('h=20%, corrected',0.20,True),('h=8%, current formula',0.08,False)]:
    ps1,cm,ph,term=ps_dcf(0.12,0.045,1.0,h,correct=correct)
    print('  at r=12%%, %-28s: PS per 100%% margin=%.2f -> margin needed for 9.88 = %.1f%%'%(tag,ps1,9.88/ps1*100))
# fair if corrected margin, 4 scenarios
print('\n== 恒瑞 fair under corrected FCF margin:')
for nm,r,g,mg,h in sc:
    ps,_,_,_=ps_dcf(r,g,mg,h,correct=True)
    print('  %-4s PS=%.4f -> per share %.2f'%(nm,ps,ps*4.95))
print('\n== 恒瑞 TTM: net margin %.1f%%, FCF %.1f, FCF margin %.1f%%, PS %.2f, PE %.1f'%(by['600276']['net_margin']*100 if '600276' in by else 0,0,0,0,0))
s=[x for x in stocks if x['name']=='恒瑞医药'][0]
print('  rev=%.2f adj=%.2f parent=%.2f fcf=%.2f fcfy=%.4f ps=%.2f pe=%.2f price=%.2f'%(s['rev'],s['adj'],s['parent'],s['fcf'],s['fcfy'],s['ps'],s['pe'],s['price']))
print('  百济 TTM: net_margin %.1f%%, FCF %.1f, rev %.1f, PS %.2f'%(s2['net_margin']*100 if (s2:=[x for x in stocks if x['name']=='百济神州'][0]) else 0, s2['fcf'], s2['rev'], s2['ps']))
