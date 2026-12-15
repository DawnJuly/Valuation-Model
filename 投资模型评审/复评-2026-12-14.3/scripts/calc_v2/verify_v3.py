# -*- coding: utf-8 -*-
"""Independent recomputation of model 2026-12-14.3 (task-7)."""
import json, gzip, math, statistics, os, sys, csv, zipfile
from collections import defaultdict, Counter
from datetime import date, timedelta
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')
BASE = Path(r'D:\Files\06_财报')
PACK = BASE/'a_share_finance'/'投资模型'
D = PACK/'数据'
THS = BASE/'a_share_finance'/'数据'/'采集缓存'/'finance'/'ths'

def read(p): return json.loads(Path(p).read_text(encoding='utf-8'))
def number(v):
    if v in (None,'','--','-'): return None
    return float(v)
def ago(stamp, years):
    try: return stamp.replace(year=stamp.year-years)
    except ValueError: return stamp.replace(year=stamp.year-years, day=28)
def pos(n): return isinstance(n,(int,float)) and not isinstance(n,bool) and n>0
def ratio(x,y): return x/y if isinstance(x,(int,float)) and not isinstance(x,bool) and pos(y) else None
def clip(x): return max(0,min(100,x))
def med(vals):
    vals=[x for x in vals if pos(x)]
    return statistics.median(vals) if vals else None
def pct(xs,c):
    vals=[x for x in xs if pos(x)]
    if not vals or not pos(c): return None
    return (sum(x<c for x in vals)+.5*sum(x==c for x in vals))/len(vals)
def q(xs,p):
    a=sorted(x for x in xs if pos(x))
    if not a: return None
    i=(len(a)-1)*p; l=int(i)
    return a[l]+(a[math.ceil(i)]-a[l])*(i-l)
def median(series, minimum=1):
    valid=[x for x in series if x is not None]
    return statistics.median(valid) if len(valid)>=minimum else None
def blend(*pairs):
    valid=[(v,w) for v,w in pairs if v is not None]
    return sum(v*w for v,w in valid)/sum(w for _,w in valid) if valid else None
def growth(cur, prev, years=1):
    if cur is None or prev is None or prev<=0: return None
    if years==1: return cur/prev-1
    return (cur/prev)**(1/years)-1 if cur>0 else None

model = read(D/'model.json')
ths = read(D/'同花顺输入-2026-12-14.json')
market_rows = read(D/'收盘估值-2026-12-14.json')
div_events = read(D/'现金分红增量-2026-12-14.json')
bank = read(D/'银行监管指标-2026Q3.json')
solv = read(D/'保险偿付能力-2026H1.json')
exceptions = read(D/'已核实会计事项.json')
peer = read(D/'同行扣非年报-2025.json')
ttmchk = read(D/'龙头TTM核验-2026Q3.json')
manifest = BASE/'采集清单.csv'
OLD = json.loads(zipfile.ZipFile(PACK/'历史归档'/'快照-2026-12-14.2.zip').read('model.json').decode('utf-8'))
ASOF = date.fromisoformat(model['asof'])
ELIG = ago(ASOF,5).isoformat()

# manifest notices
notices = defaultdict(dict)
with manifest.open(encoding='utf-8-sig', newline='') as f:
    for row in csv.DictReader(f):
        if row['披露日期'] and row['报告期']:
            notices[row['证券代码']][row['报告期']] = row['披露日期']

_tab = {}
def tbl(code, kind):
    k=(code,kind)
    if k not in _tab:
        with gzip.open(THS/f'{code}-{kind}.json.gz','rt',encoding='utf-8') as f:
            _tab[k]={r['REPORT_DATE'][:10]:r for r in json.load(f)}
    return _tab[k]
def fld(t,p,k): return number(t.get(p,{}).get('THS_'+k))
def ttm(t,p,k):
    st=date.fromisoformat(p); la=fld(t,p,k)
    if st.month==12: return la
    pr=fld(t,ago(st,1).isoformat(),k); an=fld(t,f'{st.year-1}-12-31',k)
    return an+la-pr if None not in (an,la,pr) else None
def common_equity(debt,p):
    row=debt.get(p,{}); eq=number(row.get('THS_parent_holder_equity_total'))
    other=next((number(row.get('THS_'+n)) for n in ('other_equity_tools','other_equity_instruments') if number(row.get('THS_'+n)) is not None),0)
    return eq-other if eq is not None else None
def share_count(shares, day):
    return next((v for l,v in reversed(shares) if l<=day), None)

diffs=defaultdict(list)
def cmp(field, *args, rtol=1e-9, atol=1e-9):
    if len(args)==2: code=''; snap,calc=args
    else: code,snap,calc=args
    if snap is None and calc is None: return
    if isinstance(snap,(int,float)) and not isinstance(snap,bool) and isinstance(calc,(int,float)) and not isinstance(calc,bool):
        if abs(snap-calc) <= atol + rtol*max(abs(snap),abs(calc)): return
    elif snap==calc: return
    diffs[field].append((code,snap,calc))
def cmp_exact(field, snap, calc, code=''):
    if snap!=calc: diffs[field].append((code,snap,calc))

out=[]
def P(*a): out.append(' '.join(str(x) for x in a))

R={}   # recomputed per code
# ---------- 1) financial & factors ----------
for s in model['stocks']:
    code=s['code']; name=s['name']; sector=s['sector']
    r={}
    pnl=tbl(code,'benefit'); debt=tbl(code,'debt'); cash=tbl(code,'cash')
    end=date.fromisoformat(s['period']); year=end.year-(end.month!=12)
    annual=[f'{year-i}-12-31' for i in range(10)]
    adjusted=[fld(pnl,d,'index_deduct_holder_net_profit') for d in annual]
    roe=[]; fcf=[]; conv=[]
    for d in annual[:5]:
        parent=fld(pnl,d,'parent_holder_net_profit')
        before=fld(debt,ago(date.fromisoformat(d),1).isoformat(),'parent_holder_equity_total')
        after=fld(debt,d,'parent_holder_equity_total')
        ocf=fld(cash,d,'act_cash_flow_net'); capex=fld(cash,d,'pay_fixed_assets_etc_cash')
        roe.append(ratio(parent,(before+after)/2) if None not in (before,after) else None)
        fcf.append((ocf-capex)/1e8 if None not in (ocf,capex) else None)
        conv.append(ratio(ocf,parent))
    adj3=median(adjusted[:3],2)
    r['roe3']=median(roe[:3],2); r['adj3annual']=None if adj3 is None else adj3/1e8
    r['fcf3']=median(fcf[:3],2) if sector not in ('银行','保险') else None
    r['cfo3pct']=median(conv[:3],2) if sector not in ('银行','保险') else None
    r['roe5']=median(roe[:5],2); r['adj5']=median(adjusted[:5],2)/1e8 if median(adjusted[:5],2) is not None else None
    r['fcf5']=median(fcf[:5],2) if sector not in ('银行','保险') else None
    r['cfo5pct']=median(conv[:5],2) if sector not in ('银行','保险') else None
    r['adj']=ttm(pnl,s['period'],'index_deduct_holder_net_profit')/1e8
    r['roe']=ratio(ttm(pnl,s['period'],'parent_holder_net_profit'),((fld(debt,'2025-09-30','parent_holder_equity_total') or 0)+(fld(debt,'2026-09-30','parent_holder_equity_total') or 0))/2) if fld(debt,'2025-09-30','parent_holder_equity_total') and fld(debt,'2026-09-30','parent_holder_equity_total') else None
    # ytd/yoy/growth
    amt={k:number(v) for k,v in []}
    rows=json.load(gzip.open(THS/f'{code}-benefit.json.gz','rt',encoding='utf-8'))
    am={row['REPORT_DATE'][:10]:number(row.get('THS_index_deduct_holder_net_profit')) for row in rows}
    def A(d): return None if am.get(d) is None else am[d]/1e8
    r['ytd_yoy']=growth(A('2026-09-30'),A('2025-09-30'))
    q3_26=None if A('2026-09-30') is None or A('2026-06-30') is None else A('2026-09-30')-A('2026-06-30')
    q3_25=None if A('2025-09-30') is None or A('2025-06-30') is None else A('2025-09-30')-A('2025-06-30')
    r['q_yoy']=growth(q3_26,q3_25)
    t26=ttm(pnl,'2026-09-30','index_deduct_holder_net_profit'); t23=ttm(pnl,'2023-09-30','index_deduct_holder_net_profit')
    r['growth3']=(t26/t23)**(1/3)-1 if t26 is not None and t23 is not None and t26>0 and t23>0 else None
    r['ytd_cagr2']=growth(A('2026-09-30'),A('2024-09-30'),2)
    r['roe_anchor']=blend((r['roe3'],7),(r['roe5'],3))
    r['fcf_anchor']=blend((r['fcf3'],7),(r['fcf5'],3))
    r['anchor_profit']=blend((r['adj'],3),(r['adj3annual'],5),(r['adj5'],2))
    r['earnings_ratio']=r['adj']/r['adj5'] if r['adj'] is not None and r['adj5'] and r['adj5']>0 else None
    r['earnings_status']=('历史基准不可比' if r['earnings_ratio'] is None else '盈利明显低于五年' if r['earnings_ratio']<.70 else '盈利达到五年基准的70%')
    # factors
    scale={'银行':.17,'保险':.20}.get(sector,.22)
    r['factor0']=clip(r['roe_anchor']/scale*100) if r['roe_anchor'] is not None else None
    observed=[x for x in adjusted[:3] if x is not None]
    r['factor1']=None
    if len(observed)>=2:
        ns=statistics.pstdev(observed)/adj3 if pos(adj3) else 1
        r['factor1']=60*statistics.mean(x>0 for x in observed)+.4*clip(100*(1-ns))
    if sector=='银行':
        d=bank[code]; r['capital']=d['capital']; r['npl']=d['npl']; r['provision']=d['provision']
        r['factor2']=(clip((d['capital']-.08)/.08*100)+clip((.025-d['npl'])/.021*100))/2
    elif sector=='保险':
        d=solv[code]; r['factor2']=clip((d['ratio']-1)/1.5*100); r['f2_solvency']=d['ratio']; r['f2_entity']=d['entity']; r['f2_date']=d['period']
    else:
        fcfs=[x for x in fcf[:3] if x is not None]
        cg=clip((r['cfo3pct']-.5)*100) if r['cfo3pct'] is not None else None
        fg=100*statistics.mean(x>0 for x in fcfs) if len(fcfs)>=2 else None
        r['factor2']=blend((cg,1),(fg,1))
    r['factor3']=clip(100*(r['growth3']+.15)/.35) if r['growth3'] is not None else None
    # factor4, factor6 etc computed later; factor6 placeholder
    sig=[max(-.25,min(.25,x)) for x in (r['q_yoy'],r['ytd_cagr2']) if x is not None]
    r['factor7']=clip(50+200*statistics.mean(sig)) if sig else None
    r['trend_inputs']=len(sig)
    # 10y
    avail=[x for x in adjusted if x is not None]
    r['years10']=len(avail); r['profitable10']=sum(x>0 for x in avail)
    # risk
    prev_ttm=ttm(pnl,'2025-09-30','index_deduct_holder_net_profit')
    changes=[(d,growth(a,b)) for d,a,b in zip(annual[:3],adjusted[:3],adjusted[1:4]) if pos(b) and b>=1e8]
    if pos(prev_ttm) and prev_ttm>=1e8: changes.append(('TTM '+end.isoformat(), growth(t26,prev_ttm)))
    declines=[(l,v) for l,v in changes if v is not None]
    worst=min(declines,key=lambda x:x[1],default=(None,None))
    r['worst_drop']=worst[1]; r['worst_period']=worst[0]
    case=exceptions.get(code)
    if case and not ago(ASOF,3).isoformat()<case['date']<=model['asof']: case=None
    r['correction']=bool(case)
    # cycles
    sd,ease,stress,ld=s['cycle_input'][:4]; md=round((sd+ld)/2)
    short,medium,long,*_=model['outlook'][sector]
    r['cycle_input']=[sd,ease,stress,ld,md]
    r['cycle_short']=clip(short+sd); r['cycle_medium']=clip(medium+md); r['cycle_long']=clip(long+ld)
    r['cycle_ease']=clip(short+sd+ease); r['cycle_stress']=clip(short+sd+stress)
    r['factor8']=(r['cycle_short']*30+r['cycle_medium']*40+r['cycle_long']*30)/100
    # moat
    ms=s.get('moat_scores') or []
    r['factor9']=ms[0] if len(ms)>0 else None; r['factor10']=ms[1] if len(ms)>1 else None
    r['factor11']=ms[2] if len(ms)>2 else None; r['factor12']=ms[3] if len(ms)>3 else None
    R[code]=r

# compare basic fields
for s in model['stocks']:
    c=s['code']; r=R[c]
    for f in ('adj','adj5','adj3annual','anchor_profit','earnings_ratio','earnings_status','roe','roe3','roe5','roe_anchor','fcf3','fcf5','fcf_anchor','cfo3pct','growth3','ytd_yoy','q_yoy','ytd_cagr2','years10','profitable10','worst_drop','worst_period','correction','cycle_input','cycle_short','cycle_medium','cycle_long','cycle_ease','cycle_stress','factor8','trend_inputs','factor0','factor1','factor2','factor3','factor7','factor9','factor10','factor11','factor12'):
        cmp(f,c,s.get(f),r.get(f))
    for f in ('capital','npl','provision'):
        if f in r: cmp(f,c,s.get(f),r[f])
    if 'f2_solvency' in r:
        cmp('f2_solvency',c,s.get('f2_solvency'),r['f2_solvency'])
    cmp_exact('f2_solvency_entity',s.get('f2_solvency_entity'),r.get('f2_entity'),c)
    cmp_exact('f2_solvency_date',s.get('f2_solvency_date'),r.get('f2_date'),c)

# ---------- 2) history row-level & aggregates ----------
hist=model['history']
bycode=defaultdict(list)
for row in hist: bycode[row[0]].append(row)
hstat={}
for code, rows in bycode.items():
    pnl=tbl(code,'benefit'); debt=tbl(code,'debt'); shares=list(ths['shares'][code].items()); days=ths['prices'][code]
    discl=sorted((p,st) for p,st in notices[code].items())
    bad=[]
    for row in rows:
        day=row[2]
        price=days.get(day.replace('-',''))
        period,notice=next(((p,n) for p,n in reversed(discl) if n<=day),(None,None))
        share=share_count(shares,day)
        profit=ttm(pnl,period,'parent_holder_net_profit'); eq=common_equity(debt,period)
        calc=[row[0],row[1],day,price,price*share if price and share else None,ratio(price*share,profit) if price and share else None,ratio(price*share,eq) if price and share else None]
        for idx,label in ((3,'price'),(4,'capital'),(5,'pe'),(6,'pb')):
            a=row[idx]; b=calc[idx]
            if a is None and b is None: continue
            if isinstance(a,(int,float)) and isinstance(b,(int,float)) and abs(a-b)<=1e-7+1e-9*max(abs(a),abs(b)): continue
            bad.append((day,label,a,b))
        if row[8]!=period or row[9]!=notice: bad.append((day,'period/notice',(row[8],row[9]),(period,notice)))
        if row[7]!='同花顺回算': bad.append((day,'source',row[7],'同花顺回算'))
    # aggregates
    pe=[row[5] for row in rows]; pb=[row[6] for row in rows]
    st={'first':rows[0][2],'histn':len(rows),'early_n':sum(x[2]<'2018-01-01' for x in rows),
        'pe_n':sum(pos(x) for x in pe),'pb_n':sum(pos(x) for x in pb),
        'pe25':q(pe,.25),'pe75':q(pe,.75),'pb25':q(pb,.25),'pb75':q(pb,.75),
        'pe_pos':pct(pe,None),'pb_pos':pct(pb,None)}
    # current pe/pb for pos
    s=[x for x in model['stocks'] if x['code']==code][0]
    st['pe_pos']=pct(pe,s['pe']); st['pb_pos']=pct(pb,s['pb'])
    orows=[r for r in OLD['history'] if r[0]==code]
    ref_pe=[row[5] for row in orows if row[7]=='东方财富']; ref_pb=[row[6] for row in orows if row[7]=='东方财富']
    st['pe_em_pct']=pct(ref_pe,s['em_pe']) if ref_pe else None
    st['pb_em_pct']=pct(ref_pb,s['em_pb']) if ref_pb else None
    st['bad']=bad
    hstat[code]=st

for s in model['stocks']:
    c=s['code']; st=hstat[c]
    for f in ('first','histn','early_n','pe_n','pb_n','pe25','pe75','pb25','pb75','pe_pos','pb_pos','pe_em_pct','pb_em_pct'):
        cmp('H.'+f,c,s.get(f),st[f])
    if st['bad']:
        diffs['H.row'].append((c,len(st['bad']),st['bad'][:3]))

# valuation_history
groups=defaultdict(list)
for s in model['stocks']: groups[s['sector']].append(s)
for g,ss in groups.items():
    mature=[s for s in ss if s['first']<=ELIG]
    h=[len(mature),*(med(s[k] for s in mature) for k in ('pe25','pe75','pb25','pb75')),
       *(sum(pos(s[k+'25']) and pos(s[k+'75']) for s in mature) for k in ('pe','pb'))]
    cmp('VH.'+g,'valhist',model['valuation_history'].get(g),h)

# ---------- 3) fair / valuation ----------
for s in model['stocks']:
    c=s['code']; r=R[c]; sector=s['sector']; typ=model['sectors'][sector][0]
    r['eps_anchor']=ratio(r['anchor_profit'],s['shares'])
    anchor={'PB':s['bps'],'PE':r['eps_anchor'],'PS':ratio(s['rev'],s['shares']),'FCF':ratio(r['fcf_anchor'],s['shares'])}[typ]
    r['anchor']=anchor
    pb=typ=='PB'
    _,rlo,rhi,glo,ghi,*_=model['sectors'][sector]
    roe=r['roe_anchor']; scenarios=[]
    if 0<rlo<=rhi and glo<=ghi:
        if typ=='PS':
            m0,m1=model['innov_margin']; h0,h1=model['innov_growth']; reinv=model['innov_reinvestment']
            if rlo>ghi and reinv>ghi and m0>0 and m0<=m1 and pos(s['rev']) and pos(s['shares']) and h0<=h1:
                for rr in (rlo,rhi):
                    for g in (glo,ghi):
                        for m in (m0,m1):
                            for h in (h0,h1):
                                cm=m*(1-g/reinv); ds=(1+h)/(1+rr)
                                phase=sum((t/5)*ds**t for t in range(1,6))
                                terminal=ds**5*(1+g)/(rr-g)
                                scenarios.append(cm*(phase+terminal))
        elif typ=='FCF':
            if rlo>ghi and pos(r['fcf_anchor']) and pos(s['shares']):
                for rr in (rlo,rhi):
                    for g in (glo,ghi):
                        scenarios.append((1+g)/(rr-g))
        else:
            if pos(roe) and pos(anchor) and rlo>min(ghi,.8*roe):
                for rr in (rlo,rhi):
                    for raw_g in (glo,ghi):
                        g=min(raw_g,.8*roe)
                        scenarios.append((roe-g)/(rr-g) if pb else (1-g/roe)*(1+g)/(rr-g))
    r['fair_mlo']=min(scenarios,default=None); r['fair_mhi']=max(scenarios,default=None)
    h=model['valuation_history'][sector]
    multiples=h[3:5] if pb else h[1:3]
    current=s['pb'] if pb else s['pe']
    active=typ in ('PB','PE') and s['first']<=ELIG and h[6 if pb else 5]>=2 and pos(current) and all(pos(x) for x in multiples)
    r['history_applied']=bool(active)
    for j,k in enumerate(('lo','hi')):
        fund=r['fair_m'+k]*anchor if pos(anchor) and r['fair_m'+k] is not None else None
        r['fund_'+k]=fund
        if fund is None: r['fair_p'+k]=None
        else:
            ref=s['price']*multiples[j]/current if active else None
            if ref is not None:
                w=model['historical_weight']; fund=(1-w)*fund+w*max(.6*fund,min(1.4*fund,ref))
            r['fair_p'+k]=fund*(1+s['premium'])
    if r['fair_plo'] is not None:
        r['fair_plo'],r['fair_phi']=sorted((r['fair_plo'],r['fair_phi']))
    base_factor=clip(100*((r['fair_plo']+r['fair_phi'])/(2*s['price'])-.5)) if r['fair_plo'] is not None else None
    r['factor6']=base_factor
    for f in ('eps_anchor','fair_mlo','fair_mhi','fund_lo','fund_hi','fair_plo','fair_phi','history_applied','factor6'):
        cmp(f,c,s.get(f),r.get(f))

# ---------- 3b) dividends / factor4 ----------
for s in model['stocks']:
    c=s['code']; r=R[c]
    ev=ths['dividends'].get(c)
    if ev is None:
        dps=None; cnt=None; dy=None
    else:
        dps=sum(e['cash_per_ten']/10/math.prod(1+q['shares_per_ten']/10 for q in ev if q['date']>=e['date']) for e in ev)
        cnt=sum(e['cash_per_ten']>0 for e in ev); dy=dps/s['price']
    r['dps']=dps; r['div_count']=cnt; r['div_yield']=dy
    r['factor4']=clip(100*dy/.08) if dy is not None else None
    for f in ('dps','div_count','div_yield','factor4'):
        cmp(f,c,s.get(f),r.get(f))

# ---------- 4) score / ranks ----------
FIDS=model['factor_ids']; FACT=model['factors']
for s in model['stocks']:
    c=s['code']; r=R[c]
    valid=[(r.get(f'factor{i}'),w) for i,w in zip(FIDS,[f[1] for f in FACT]) if r.get(f'factor{i}') is not None]
    wp=sum(w for _,w in valid); base=sum(a*w for a,w in valid)/wp
    r['weight_present']=wp; r['score_base']=base
    obs,posi=r['years10'],r['profitable10']
    r['bonus']=model['risk_settings']['long_bonus']*(3 if posi==obs==10 else 2 if obs>=8 and posi/obs>=.9 else 1 if obs>=8 and posi/obs>=.8 else 0)/3
    r['penalty']=(model['risk_settings']['correction_penalty'] if r['correction'] else 0)+(model['risk_settings']['earnings_penalty'] if r['worst_drop'] is not None and r['worst_drop']<=model['risk_settings']['earnings_cutoff'] else 0)
    r['score']=clip(base+r['bonus']-r['penalty']); r['weight_coverage']=wp/sum(f[1] for f in FACT)
    for f in ('weight_present','score_base','bonus','penalty','score','weight_coverage'):
        cmp(f,c,s.get(f),r.get(f))

# recompute rankings from recomputed scores/fairs
order=lambda s:(-R[s['code']]['score'], s['code'])
g2=defaultdict(list)
for s in sorted(model['stocks'],key=order): g2[s['sector']].append(s)
quota={}
for g,ss in g2.items():
    cnt=len(ss); req=(model['selection']['small_limit'] if cnt<=model['selection']['small_threshold'] else math.ceil(cnt*model['selection']['ratio']))
    quota[g]=min(cnt,model['selection']['cap'],req)
for g,ss in g2.items():
    for rank,s in enumerate(ss,1):
        c=s['code']; r=R[c]
        r['rank']=rank; r['selected']=rank<=quota[g] and r['score']>=model['selection']['min_score']
        lo,hi,price=r['fair_plo'],r['fair_phi'],s['price']
        r['price_status']=('估值缺失' if lo is None or hi is None or not pos(price) else '低于区间' if price<lo else '高于区间' if price>hi else '区间内')
        r['fair_gap']=ratio((lo+hi)/2,price)-1 if lo is not None and hi is not None and pos(price) else None
ordered=sorted(model['stocks'],key=order)
for i,s in enumerate(ordered,1): R[s['code']]['full_rank']=i
chosen=[s for s in ordered if R[s['code']]['selected']]
for i,s in enumerate(chosen,1): R[s['code']]['global_rank']=i
cand=[s for s in chosen if R[s['code']]['price_status'] in ('低于区间','区间内')]
for i,s in enumerate(cand,1): R[s['code']]['price_rank']=i
for s in model['stocks']:
    c=s['code']; r=R[c]
    for f in ('rank','selected','full_rank','price_status','fair_gap'):
        cmp('R.'+f,c,s.get(f),r.get(f))
    if 'global_rank' in s: cmp('R.global_rank',c,s.get('global_rank'),r.get('global_rank'))
    if 'price_rank' in s: cmp('R.price_rank',c,s.get('price_rank'),r.get('price_rank'))

# ---------- 5) leaders / premium ----------
def member_annual_ttm(member, period):
    sym=member[0]
    if sym in {s['code'] for s in model['stocks']}:
        th={p:fld(tbl(sym,'benefit'),p,'index_deduct_holder_net_profit') for p in ['2025-12-31','2025-09-30','2026-09-30']}
    else:
        th=ths['peers'].get(sym,{})
    return th
for track,leader in model['leaders'].items():
    for side in ('first','second'):
        m=leader[side]; sym=m[0]
        th=member_annual_ttm(m,None)
        amt=th.get('2025-12-31'); amt_old=th.get('2025-12-31')
    # annual amounts
    f_ann=None; s_ann=None
    # compute all three values
    def vals(m):
        sym=m[0]; th=member_annual_ttm(m,None)
        return th.get('2025-12-31'), th.get('2025-09-30'), th.get('2026-09-30')
    fa,fb,fc=vals(leader['first']); sa,sb,sc=vals(leader['second'])
    fA=None if fa is None else fa/1e8; sA=None if sa is None else sa/1e8
    fT=None if None in (fa,fb,fc) else fa/1e8+(fc-fb)/1e8
    sT=None if None in (sa,sb,sc) else sa/1e8+(sc-sb)/1e8
    ar=ratio(fA,sA); tr=ratio(fT,sT)
    ann_prem=min(.08,.02+.02*(ar-2)) if ar and ar>=2 else 0
    st='年报倍数未达标' if not ann_prem else '同行样本少于3家' if leader['sample']<3 else 'TTM数据不可比' if tr is None else 'TTM倍数低于2' if tr<2 else '通过双期核验'
    prem=ann_prem if st=='通过双期核验' else 0
    cmp('L.'+track+'.first_annual','leader',leader['first'][2],fA)
    cmp('L.'+track+'.second_annual','leader',leader['second'][2],sA)
    cmp('L.'+track+'.ratio','leader',leader['ratio'],ar)
    cmp('L.'+track+'.annual_premium','leader',leader['annual_premium'],ann_prem)
    cmp('L.'+track+'.ttm_first','leader',leader['ttm_first'],fT)
    cmp('L.'+track+'.ttm_second','leader',leader['ttm_second'],sT)
    cmp('L.'+track+'.ttm_ratio','leader',leader['ttm_ratio'],tr)
    cmp_exact('L.'+track+'.status',leader['premium_status'],st)
    cmp('L.'+track+'.premium',leader['premium'],prem)
    R.setdefault('_leaders',{})[track]={'first':leader['first'][0],'premium':prem,'status':st}
for s in model['stocks']:
    lead=R['_leaders'][s['track']]
    prem=lead['premium'] if s['code']==lead['first'] else 0
    cmp('S.premium',s['code'],s['premium'],prem)

# ---------- 6) market data & dividends ----------
mkt={row['SECURITY_CODE']:row for row in market_rows}
events=defaultdict(list)
for e in div_events:
    events[e['SECURITY_CODE']].append(e)
# model.dividends
md=defaultdict(list)
for x in model['dividends']: md[x[0]].append(x)
for s in model['stocks']:
    c=s['code']; r=R[c]; sym=c[:6]; m=mkt[sym]; p=ths['prices'][c].get('20261214')
    cmp('M.price',c,s['price'],p)
    sh=share_count(list(ths['shares'][c].items()),model['asof'])
    cmp('M.shares',c,s['shares'],sh/1e8,atol=1e-9)
    cmp('M.market',c,s['market'],p*sh/1e8 if p and sh else None)
    cmp('M.em_close',c,s['em_close'],m['CLOSE_PRICE'])
    cmp('M.em_pe',c,s['em_pe'],m['PE_TTM'])
    cmp('M.em_pb',c,s['em_pb'],m['PB_MRQ'])
    cmp('M.em_shares',c,s['em_shares'],m['TOTAL_SHARES']/1e8)
    # em div yield from model dividends
    recs=md.get(sym,[])
    dists=[x for x in recs if pos(x[5])]
    per=sum(x[3]/10/math.prod(1+d[5]/10 for d in dists if d[1]>=x[1]) for x in recs)
    cmp('D.em_div_yield',c,s['em_div_yield'],per/m['CLOSE_PRICE'])
    # derived valuation fields
    pnl=tbl(c,'benefit'); debt=tbl(c,'debt')
    parent_ttm=ttm(pnl,s['period'],'parent_holder_net_profit'); cap=p*sh/1e8
    eq=common_equity(debt,s['period']); bps=ratio(eq,sh)
    cmp('M.bps',c,s['bps'],bps)
    cmp('M.pe',c,s['pe'],ratio(cap,parent_ttm/1e8))
    cmp('M.pb',c,s['pb'],ratio(p,bps))
    cmp('M.pe_static',c,s['pe_static'],ratio(cap,fld(pnl,'2025-12-31','parent_holder_net_profit')/1e8))
    cmp('M.pe_dyn',c,s['pe_dyn'],ratio(cap,(fld(pnl,s['period'],'parent_holder_net_profit') or 0)*12/9/1e8))
    cmp('M.ps',c,s['ps'],ratio(cap,s['rev']))
    cmp('M.pcfo',c,s['pcfo'],ratio(cap,s['cfo']))
    cmp('M.pe_calc',c,s['pe_calc'],ratio(cap,parent_ttm/1e8))
    cmp('M.pb_calc',c,s['pb_calc'],ratio(p,bps))
    cmp('M.fcfy',c,s['fcfy'],ratio(s['fcf'],s['market']))
    cmp('M.earn_yield',c,s['earn_yield'],ratio(s['parent'],s['market']))
    cmp('M.peg',c,s['peg'],ratio(s['pe'],100*s['growth3']) if pos(s['growth3']) else None)

# ---------- output ----------
P('== 字段核对 ==')
allf=sorted(diffs.keys())
for f in allf:
    d=diffs[f]
    if f=='H.row':
        P(f'{f}: {len(d)} 家有行级差异')
        for x in d[:5]: P('   ',x)
        continue
    worst=max((abs((a if isinstance(a,(int,float)) else 0)-(b if isinstance(b,(int,float)) else 0)) for _,a,b in d), default=0)
    P(f'{f}: {len(d)} 处不一致; 例: {d[:4]}')
P('')
P('== 不一致项明细（若多） ==')
for f in allf:
    if f=='H.row': continue
    if len(diffs[f])>4:
        for x in diffs[f][:12]: P('  ',f,x)

# factor matrix + ranking table
P('')
P('== 全样本排名表 ==')
P('full_rank\tcode\tname\tsector\trank\tselected\tbase\tbonus\tpen\tprem\tscore\twp\tstatus\tgap\tfactor-missing')
for s in sorted(model['stocks'],key=lambda x:R[x['code']]['full_rank']):
    c=s['code']; r=R[c]
    missing=[i for i in range(13) if i!=5 and s.get(f'factor{i}') is None]
    P(f"{r['full_rank']}\t{c}\t{s['name']}\t{s['sector']}\t{r['rank']}\t{r['selected']}\t{r['score_base']:.4f}\t{r['bonus']:.2f}\t{r['penalty']:.0f}\t{s['premium']:.4f}\t{r['score']:.4f}\t{r['weight_present']:.0f}\t{r['price_status']}\t{'' if r['fair_gap'] is None else f"{r['fair_gap']:.6f}"}\t{missing}")

# factor matrix
P('')
P('== 因子矩阵 ==')
P('code\tname\t'+"\t".join(f'f{i}' for i in range(13) if i!=5)+'\tweight_present')
for s in model['stocks']:
    cells=[]
    for i in range(13):
        if i==5: continue
        v=s.get(f'factor{i}')
        cells.append('' if v is None else f'{v:.4f}')
    P(s['code']+'\t'+s['name']+'\t'+'\t'.join(cells)+f"\t{s['weight_present']:.0f}")

# diagnostics: round vs half-up; quota; selected counts
P('')
P('== 诊断 ==')
_b=[s for s in model['stocks'] if s['code']=='688235.SH'][0]
_conv=[]; _pnl=tbl('688235.SH','benefit'); _cash=tbl('688235.SH','cash')
for d in ['2021-12-31','2022-12-31','2023-12-31','2024-12-31','2025-12-31']:
    _par=fld(_pnl,d,'parent_holder_net_profit'); _ocf=fld(_cash,d,'act_cash_flow_net')
    if _par and _par>0: _conv.append((d,round((_ocf or 0)/_par,6)))
P('cfo5pct 百济: 快照',_b['cfo5pct'],'有效正基数年份',_conv,'-> 仅1年（2025）即取该值；.2 旧口径 min1，.3 未重算 cfo5pct')
for c0 in ('688235.SH','600276.SH','000538.SZ'):
    s0=[x for x in model['stocks'] if x['code']==c0][0]; r0=R[c0]
    P(c0, s0['name'], 'snap factors:',[(i,s0.get(f'factor{i}')) for i in range(13) if i!=5])
    P('   calc factors:',[(i,None if r0.get(f'factor{i}') is None else round(r0[f'factor{i}'],4)) for i in range(13) if i!=5])
    P('   adj',r0['adj'],'adj5',r0['adj5'],'q_yoy',r0['q_yoy'],'ytd_cagr2',r0['ytd_cagr2'],'cfo3pct',r0['cfo3pct'],'div_yield',r0['div_yield'],'div_count',r0['div_count'],'fcf3',r0['fcf3'],'fcf5',r0['fcf5'],'roe_anchor',r0['roe_anchor'],'shares',s0['shares'],'rev',s0['rev'])
    P('   snapshot q_yoy/ytd_cagr2/cfo3pct/cfo5pct/div_yield:',s0.get('q_yoy'),s0.get('ytd_cagr2'),s0.get('cfo3pct'),s0.get('cfo5pct'),s0.get('div_yield'))
odd=[(s['code'],s['name'],s['cycle_input'],R[s['code']]['cycle_input']) for s in model['stocks'] if (s['cycle_input'][0]+s['cycle_input'][3])%2!=0]
P('cycle sd+ld 为奇数（round 银行家舍入 vs 四舍五入）:', odd)
P('quota:',quota)
P('selected count:',sum(R[s['code']]['selected'] for s in model['stocks']))
P('高于区间(全部):',sum(R[s['code']]['price_status']=='高于区间' for s in model['stocks']),'低于区间:',sum(R[s['code']]['price_status']=='低于区间' for s in model['stocks']),'区间内:',sum(R[s['code']]['price_status']=='区间内' for s in model['stocks']),'估值缺失:',sum(R[s['code']]['price_status']=='估值缺失' for s in model['stocks']))
ch=[s for s in model['stocks'] if R[s['code']]['selected']]
P('研究池 price_status:',Counter(R[s['code']]['price_status'] for s in ch))
P('研究池 低于区间:',[(s['code'],s['name'],s['price'],round(R[s['code']]['fair_plo'],2)) for s in ch if R[s['code']]['price_status']=='低于区间'])
P('研究池 price_rank 前5:',[(s['code'],s['name'],s['price_rank']) for s in sorted(ch,key=lambda x:x.get('price_rank') or 99)[:5]])

Path(r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\calc_v2\out_verify_v3.txt').write_text('\n'.join(out),encoding='utf-8')
print('\n'.join(out))
