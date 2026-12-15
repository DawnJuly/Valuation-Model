# -*- coding: utf-8 -*-
import sys, json
sys.path.insert(0, r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2')
from common import *
m=load(); S={s['name']:s for s in m['stocks']}
for nm in ['五粮液','泸州老窖','中国人寿','新华保险','中国人保','中国太保','中国平安','招商银行','宁德时代','东鹏饮料','药明康德','恒瑞医药']:
    s=S[nm]
    print('%-5s roe %.3f roe3 %.3f roe5 %.3f roeA %.3f f0 %.1f  div %.2f%%  pe %.1f pb %.2f  eps5 %.2f ttmEPS %.2f  adj5 %.1f TTMadj %.1f 2025adj %.1f'%(nm,s['roe'],s['roe3'],s['roe5'],s['roe_anchor'],s['factor0'],100*s['div_yield'],s['pe'],s['pb'],s['eps5'],s['parent']/s['shares'],s['adj5'],s.get('adj'),s['annual_finance'][0].get('adj') if isinstance(s['annual_finance'],list) and s['annual_finance'] else None))
print('annual_finance sample 五粮液:',json.dumps(S['五粮液']['annual_finance'],ensure_ascii=False)[:600])
print('annual_finance sample 人寿:',json.dumps(S['中国人寿']['annual_finance'],ensure_ascii=False)[:600])
print('risk fields 人寿:',{k:S['中国人寿'].get(k) for k in ('worst_drop','worst_period','correction','bonus','penalty','score_base','years10','profitable10')})
print('risk fields 五粮液:',{k:S['五粮液'].get(k) for k in ('worst_drop','worst_period','correction','correction_note','bonus','penalty','score_base','years10','profitable10')})
print('risk fields 泸州:',{k:S['泸州老窖'].get(k) for k in ('worst_drop','worst_period','correction','bonus','penalty','score_base')})
