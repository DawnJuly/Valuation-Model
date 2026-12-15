# -*- coding: utf-8 -*-
"""Generate aggregate tables for sens_v2.md from baseline_contrib.csv + core.json."""
import csv, json, os
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'out')
rows = list(csv.DictReader(open(os.path.join(OUT, 'baseline_contrib.csv'), encoding='utf-8-sig')))
for r in rows:
    for k in r:
        if k not in ('code','name','sector','selected','price_status'):
            try: r[k] = float(r[k])
            except Exception: r[k] = 0.0
core = json.load(open(os.path.join(OUT, 'core.json'), encoding='utf-8'))
F = ['f0','f1','f2','f3','f4','f6','f7','f8','f9','f10','f11','f12']
NAME = {'f0':'长期资本回报','f1':'扣非盈利韧性','f2':'现金转化/财务缓冲','f3':'三年扣非增长','f4':'分红收益','f6':'模型估值余量','f7':'近期扣非景气','f8':'行业长波情景','f9':'无形资产','f10':'转换成本','f11':'网络效应','f12':'成本优势'}
W = {'f0':12,'f1':8,'f2':10,'f3':8,'f4':8,'f6':20,'f7':5,'f8':5,'f9':8,'f10':6,'f11':4,'f12':6}
MOD = {'质量与增长':['f0','f1','f2','f3','f7'],'估值与分红':['f4','f6'],'护城河':['f9','f10','f11','f12'],'周期':['f8']}
sel = [r for r in rows if str(r['selected']) in ('1','1.0','True')]
top15 = sorted(sel, key=lambda r: r['global_rank'])[:15]
allr = rows

def agg(sub, denom='base'):
    tot_base = sum(r['score_base'] for r in sub)
    out = {}
    for f in F:
        pts = sum(r[f+'_pts'] for r in sub)
        out[f] = {'pts': round(pts,2), 'mean_score': round(sum(r[f+'_score'] for r in sub)/len(sub),1), 'share': round(100*pts/tot_base,1)}
    out['_base_sum'] = round(tot_base,2)
    out['_risk'] = round(sum(r['score']-r['score_base'] for r in sub),2)
    out['_risk_share'] = round(100*sum(r['score']-r['score_base'] for r in sub)/sum(r['score'] for r in sub),1)
    return out

res = {'factor':{}, 'module':{}, 'top15':[], 'selected':len(sel)}
for tag, sub in [('all',allr),('sel',sel),('top15',top15)]:
    a = agg(sub)
    res['factor'][tag] = {f:{'w':W[f],'name':NAME[f],'mean':a[f]['mean_score'],'pts':a[f]['pts'],'share':a[f]['share'],'var_base': round(core['var_base' if tag=='all' else 'var_base_sel'][f],1), 'var_score': round(core['var_score' if tag=='all' else 'var_score_sel'][f],1)} for f in F}
    m = {}
    for mn, fl in MOD.items():
        pts = sum(r[mn+'_pts'] for r in sub)
        m[mn] = {'pts': round(pts,2), 'share': round(100*pts/a['_base_sum'],1), 'nominal': sum(W[f] for f in fl)}
    res['module'][tag] = {'rows':m, 'base_sum':a['_base_sum'], 'score_sum': round(sum(r['score'] for r in sub),2), 'risk':a['_risk'], 'risk_share':a['_risk_share']}
    if tag == 'top15':
        for r in sub:
            base = r['score_base']
            item = {'rank': int(r['global_rank']), 'name': r['name'], 'score': round(r['score'],2), 'base': round(base,2), 'bonus': r['bonus'], 'penalty': r['penalty'], 'f6': round(r['f6_score'],1), 'nonval': round(100*(1-(r['f4_pts']+r['f6_pts'])/base),1),
                    'mod': {m: round(100*r[m+'_pts']/base,1) for m in MOD}}
            facs = sorted(F, key=lambda f: -r[f+'_pts'])[:4]
            item['top'] = [(NAME[f], round(100*r[f+'_pts']/base,1)) for f in facs]
            res['top15'].append(item)

# selected vs nonselected mean factor score
selq = sel; non = [r for r in rows if r not in sel]
res['diff'] = {f: {'sel': round(sum(r[f+'_score'] for r in selq)/len(selq),1), 'non': round(sum(r[f+'_score'] for r in non)/len(non),1)} for f in F}

# zero/100 counts
st = json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json', encoding='utf-8'))['stocks']
f6 = [s['factor6'] for s in st]; f6s = [s['factor6'] for s in st if s['selected']]
res['f6dist'] = {'all': {'n':len(f6),'zero':sum(1 for x in f6 if x<=0.5),'le5':sum(1 for x in f6 if x<=5),'le10':sum(1 for x in f6 if x<=10),'le20':sum(1 for x in f6 if x<=20),'ge75':sum(1 for x in f6 if x>=75),'ge90':sum(1 for x in f6 if x>=90),'ge95':sum(1 for x in f6 if x>=95),'hundred':sum(1 for x in f6 if x>=99.5)},
                'sel': {'n':len(f6s),'zero':sum(1 for x in f6s if x<=0.5),'le5':sum(1 for x in f6s if x<=5),'le10':sum(1 for x in f6s if x<=10),'le20':sum(1 for x in f6s if x<=20),'ge75':sum(1 for x in f6s if x>=75),'ge90':sum(1 for x in f6s if x>=90),'ge95':sum(1 for x in f6s if x>=95),'hundred':sum(1 for x in f6s if x>=99.5)},
                'zero_names':[s['name'] for s in st if s['factor6']<=0.5],'hundred_names':[s['name'] for s in st if s['factor6']>=99.5]}
json.dump(res, open(os.path.join(OUT,'report_tables.json'),'w',encoding='utf-8'), ensure_ascii=False, indent=1)
print(json.dumps(res['factor'], ensure_ascii=False)[:2600])
print('MOD', json.dumps(res['module'], ensure_ascii=False))
print('F6', json.dumps(res['f6dist'], ensure_ascii=False))
for it in res['top15']: print(it['rank'], it['name'], it['score'], it['f6'], it['nonval'], it['mod'], it['top'])
