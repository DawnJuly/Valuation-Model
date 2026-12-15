# -*- coding: utf-8 -*-
import sys, json
sys.path.insert(0, r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\method_v2')
from common import *
m=load(); st=m['stocks']; sel=m['selection']
by={s['code']:s for s in st}
base_scores={s['code']:s['score_base'] for s in st}
cur={s['code']:s['score'] for s in st}
def show(title, scores, min_score=55, topn=12):
    r=select(st,scores,min_score)
    chosen=[s for s in st if r[s['code']]['selected']]
    chosen.sort(key=lambda s:(-scores[s['code']],s['code']))
    cur_sel=set(s['code'] for s in st if s['selected'])
    now=set(s['code'] for s in chosen)
    print('\n== '+title+f'  selected={len(now)} min={min(scores[c] for c in now):.2f}')
    print(' top: '+', '.join(f"{s['name']}{scores[s['code']]:.1f}" for s in chosen[:topn]))
    add=[by[c]['name'] for c in now-cur_sel]; drop=[by[c]['name'] for c in cur_sel-now]
    print(' in-not-before:',add or '-')
    print(' before-not-in:',drop or '-')
    return r,now

# current
r0,now0=show('current',cur)
show('no bonus (base-penalty)',{s['code']:s['score_base']-s['penalty'] for s in st})
show('no penalty (base+bonus)',{s['code']:s['score_base']+s['bonus'] for s in st})
show('no bonus no penalty (base)',base_scores)
show('penalty x0.5 (base+bonus-0.5pen)',{s['code']:s['score_base']+s['bonus']-0.5*s['penalty'] for s in st})
show('penalty x1.5 (base+bonus-1.5pen)',{s['code']:s['score_base']+s['bonus']-1.5*s['penalty'] for s in st})
# no f6 (redistribute 20 to others)
def no_f6(s):
    b=(s['score_base']*100 - (s['factor6'] or 0)*20)/80
    return b
show('no f6 (weight 0, others renormalized; bonus/pen kept)',{s['code']:no_f6(s)+s['bonus']-s['penalty'] for s in st})
# threshold sweep
print('\n== score threshold sweep (current score)')
for th in [48,50,52,53,54,55,56,57,58,59,60,62]:
    r=select(st,cur,th); ch=[s for s in st if r[s['code']]['selected']]
    print(f' th={th}: n={len(ch)}  min={min((cur[s["code"]] for s in ch),default=0):.2f}')
print('\n== base threshold sweep (bonus=0, penalty kept)')
for th in [48,50,51,52,53,54,55,56,58,60]:
    sc={s['code']:s['score_base']-s['penalty'] for s in st}
    r=select(st,sc,th); ch=[s for s in st if r[s['code']]['selected']]
    print(f' th={th}: n={len(ch)}  min={min((sc[s["code"]] for s in ch),default=0):.2f}')
# candidates near boundary
print('\n== all firms with score between 52 and 60, current selection status')
for s in sorted(st,key=lambda x:-x['score']):
    if 52<=s['score']<=60:
        print(f" {s['name']:6s} {s['sector']:6s} score={s['score']:.2f} base={s['score_base']:.2f} bonus={s['bonus']:.0f} pen={s['penalty']:.0f} selfull={r0[s['code']]['rank']}/{r0[s['code']]['quota']} sel={r0[s['code']]['selected']}")
