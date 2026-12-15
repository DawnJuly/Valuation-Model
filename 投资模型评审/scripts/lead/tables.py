import json,csv
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
st={s['code']:s for s in d['stocks']}
typ={g:v[0] for g,v in d['sectors'].items()}
m={}
for r in csv.DictReader(open(r'D:\Files\06_财报\投资模型评审\scripts\method\master.tsv',encoding='utf-8-sig'),delimiter='\t'): m[r['code']]=r
def status(p,lo,hi): return '低于低端' if p<lo else ('高于高端' if p>hi else '区间内')
def ff(v,dec=1): return '—' if v in ('',None) else f"{float(v):.{dec}f}"
print('=== SELECTED 36 ===')
print('|名次|公司|行业|总分|有效权重|收盘|模型区间|f5|f6|中值/现价-1|估值状态|TTM/eps5|')
print('|---:|---|---|---:|---:|---:|---|---:|---:|---:|---|---:|')
sel=sorted([r for r in m.values() if r['sel']=='True'],key=lambda r:int(r['grank']))
for r in sel:
    t=typ.get(r['sector']); ratio=''
    if t=='PE' and float(r['eps5'] or 0) and float(r['ttm_eps'] or 0): ratio=f"{float(r['ttm_eps'])/float(r['eps5']):.2f}x"
    print(f"|{r['grank']}|{r['name']}|{r['sector']}|{float(r['score']):.2f}|{float(r['wap']):.0f}%|{float(r['price']):.2f}|{float(r['fair_lo']):.2f}–{float(r['fair_hi']):.2f}|{ff(r['f5'])}|{ff(r['f6'])}|{float(r['gap'])*100:+.1f}%|{status(float(r['price']),float(r['fair_lo']),float(r['fair_hi']))}|{ratio}|")
print()
print('=== UNSELECTED >55 ===')
un=sorted([r for r in m.values() if r['sel']=='False' and float(r['score'])>55],key=lambda r:-float(r['score']))
for r in un: print(f"|{r['name']}|{r['sector']}|{float(r['score']):.2f}|行业第{r['rank']}名|{float(r['price']):.2f}|{float(r['fair_lo']):.2f}–{float(r['fair_hi']):.2f}|{ff(r['f6'])}|")
print()
print('=== TOP 10 COMPARE ===')
def top10(order): return '、'.join(f"{r['name']}{float(r['score']):.1f}" for r in sorted(order,key=lambda r:-float(r['score']))[:10])
print('baseline:',top10([r for r in m.values() if r['sel']=='True']))
print('quality-only:',top10([r for r in m.values()]))
