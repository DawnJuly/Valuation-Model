"""Check the mathematical specification by refutation, then exhaust the published finite domains."""
import math
from z3 import And, Bool, If, Implies, Int, Ints, Not, Or, Real, RealVal, Reals, Solver, Sum, unsat, sat

from context import MODEL, STOCKS, read
from refresh_prices import industry_quota, model_ranks
from itertools import product
from dividend_quality import assess
from copy import deepcopy


proved=[]


def prove(name, premise, theorem):
    solver=Solver()
    solver.set(timeout=8000)
    solver.add(premise)
    assert solver.check()==sat, (name,'inconsistent assumptions')
    solver.add(Not(theorem))
    result=solver.check()
    if result!=unsat:
        raise AssertionError((name,result,solver.model() if result==sat else solver.reason_unknown()))
    proved.append(name)
    print('UNSAT',name)


def specs():
    fcf,interest,share,operating,cash,target,tv,growth,rate = Reals(
        'fcf interest share operating cash target terminal growth rate')
    prove('净借款为零且利息非负时付息后归母现金不增加', And(interest>=0,share>=0,share<=1),
          (fcf-interest)*share<=fcf*share)
    prove('亏损现金流不能因归母折算转正', And(fcf<0,interest>=0,share>0),
          (fcf-interest)*share<0)
    prove('固定单列现金后经营倍率回代市价', And(operating>0,target>cash),
          operating*((target-cash)/operating)+cash==target)
    prove('净调整为正时终值占股权比不超过占经营价值比', And(operating>0,cash>0,tv>=0),
          tv/(operating+cash)<=tv/operating)
    width=If(growth<=RealVal('0.01'),growth,RealVal('0.01'))
    prove('零边界收窄不改变永续增速中心', growth>=0,
          And(growth-width>=0,(growth-width+growth+width)/2==growth))
    prove('增长上限保留两点折现利差',rate>RealVal('0.02'),
          rate-If(growth<=rate-RealVal('0.02'),growth,rate-RealVal('0.02'))>=RealVal('0.02'))
    book,next_book,earnings,dividend,residual = Reals('book next_book earnings dividend residual')
    prove('清洁盈余下单期股利加期末账面折现等于期初账面加剩余收益现值',
          And(book>0,rate>0,next_book==book+earnings-dividend,residual==earnings-rate*book),
          (dividend+next_book)/(1+rate)==book+residual/(1+rate))
    debt,market,kd,tax = Reals('debt market kd tax')
    wacc=(market*rate+debt*kd*(1-tax))/(market+debt)
    prove('有效权重下加权资本成本在税后借款成本与股权成本之间',
          And(debt>=0,market>0,kd>=0,tax>=0,tax<=1,rate>=kd*(1-tax)),
          And(wacc>=kd*(1-tax),wacc<=rate))
    prove('经营价值扣净负债后终值占股权超过一的充要条件',
          And(operating>debt,debt>=0,tv>0), (tv/(operating-debt)>1)==(debt>operating-tv))
    ratio,power,subtotal=Reals('ratio power subtotal')
    prove('有限增长年金初项等于永续值减首年后的尾项',
          And(ratio>0,ratio<1),ratio==ratio/(1-ratio)*(1-ratio))
    prove('有限增长年金扣尾公式由任意期递推至下一期',
          And(ratio>0,ratio<1,power>0,power<1,subtotal*(1-ratio)==ratio*(1-power)),
          (subtotal+power*ratio)*(1-ratio)==ratio*(1-power*ratio))
    prove('资本开支和利息固定时扣股息合计会少计相同金额的可分配现金',
          And(interest>=0,dividend>0), (fcf-interest)-(fcf-(interest+dividend))==dividend)
    first,second,outside=Reals('first second outside')
    def points(one,two):
        return If(one>=7*two,3,If(one>=5*two,2,If(one>=3*two,1,0)))
    prove('补入可比同行不提高原第一名的加分',And(first>=second,second>0,outside>0),
          If(outside>first,0,points(first,If(outside>second,outside,second)))<=points(first,second))
    price,base,multiple=Reals('price base multiple')
    prove('固定分母下收盘比还原保持每元价格对应倍数',And(price>0,base>0,multiple>0),
          (multiple*price/base)/price==multiple/base)
    a,h,day,cut=Ints('close_a close_h chosen cutoff')
    prove('两市均已确认且不晚于截止日的收盘不得越界',And(day<=cut,day<=a,day<=h),
          day<=If(cut<=a,If(cut<=h,cut,h),If(a<=h,a,h)))
    # Scores are exact reals in these obligations. No assumption that omitted factors are zero.
    factors=MODEL['factors']
    x=[Real(f'x{i}') for i in range(len(factors))]
    valid=[Bool(f'available{i}') for i in range(len(factors))]
    weights=[If(ok,f[1],0) for ok,f in zip(valid,factors)]
    total=Sum(weights)
    raw=Sum([If(ok,v*f[1],0) for ok,v,f in zip(valid,x,factors)])
    prove('有效因子加权平均在 0–100',And(total>0, *[And(v>=0,v<=100) for v in x]),
          And(raw>=0,raw<=100*total))
    base,plus,risk,extra=Reals('base plus risk extra')
    def clip(v): return If(v<0,0,If(v>100,100,v))
    score=clip(base+plus-risk)
    prove('最终分封顶且增加非负扣分不会提高得分',extra>=0,
          And(score>=0,score<=100,clip(base+plus-risk-extra)<=score))
    x,y=Reals('x y')
    def income(v):return clip((v*100-3)*20)
    prove('分红映射单调并在两端饱和',x<=y,
          And(income(x)<=income(y),Implies(x*100<=3,income(x)==0),Implies(y*1000>=80,income(y)==100)))
    cap,mid,end,cash,rate=Reals('cap mid final cash rate')
    prove('分红线性段的斜率为每百分点20分', And(100*x>=3,x<=y,100*y<=8),
          income(y)-income(x)==2000*(y-x))
    prove('同财年各笔现金可加，百分之三门槛等价于交叉相乘',
          And(cap>0,mid>=0,end>=0),And((mid+end)/cap==mid/cap+end/cap,
          ((mid+end)/cap>=3/RealVal(100))==(100*(mid+end)>=3*cap)))
    bank,other_financial=Bool('bank'),Bool('other_financial')
    passes=If(bank,cap>2000,If(other_financial,cap>1000,cap>=500))
    prove('金融行业市值恰好等于门槛时不合格，普通行业等于门槛时合格',
          cap==If(bank,2000,If(other_financial,1000,500)), passes==Not(Or(bank,other_financial)))
    prove('无终值的整年现值递推对剩余非负现金流单调',And(cash>=0,rate>0,x>=0,y>=x),
          And((cash+y)/(1+rate)>=(cash+x)/(1+rate),(cash+x)/(1+rate)>=0))
    prove('历史分位越高，单项分越低',And(0<=x,x<=y,y<=1),
          And(100*(1-x)>=100*(1-y),100*(1-y)>=0,100*(1-x)<=100))
    n,k=Ints('n k')
    s=MODEL['selection']
    assert s==dict(small_threshold=6,small_limit=3,min_score=60,cap=5,ratio=.5)
    def quota(n):
        request=If(n<=6,3,(n+1)/2)
        return If(n<request,n,If(request>5,5,request))
    prove('当前行业名额不越界且随人数单调',n>=0,
          And(0<=quota(n),quota(n)<=n,quota(n)<=5,quota(n+1)>=quota(n)))
    complete,known=Bool('complete'),Bool('known')
    selected=And(complete,known,k<=quota(n),score>=60)
    prove('待核、未完整估值、低于最低分不能入选',And(n>=1,k>=1),
          Implies(Or(Not(known),Not(complete),score<60),Not(selected)))
    values=[Int(f'pay{i}') for i in range(5)]
    # Units of 0.01 percentage point. Exemption requires an otherwise valid five-year window.
    over=Sum([If(v>10000,1,0) for v in values])
    ok=And(over<=1,*[And(v>=0,v<10300) for v in values])
    prove('单次小幅超限可以豁免',And(over==1,*[And(v>=0,v<10300) for v in values]),ok)
    prove('重复、严重或负支付率不能豁免',Or(over>=2,*[Or(v>=10300,v<0) for v in values]),Not(ok))
    spread=Real('spread')
    below=Bool('below')
    b=If(below,If(spread*100<=-5,2,If(spread*100<=-3,1,0)),0)
    prove('默认 A/H 加分有双门槛且最多两分',True,And(0<=b,b<=2,(b>0)==And(below,spread*100<=-3)))
    count,eq=Ints('count eq')
    prove('追加当日观测与服务端含并列公式分子、分母相同',
          And(n>0,count>=0,eq>=0,count+eq<=n),
          And(count+eq+1-1==count+eq,n+1-1==n,0<=count+eq,count+eq<=n))
    lo,hi,p=Reals('lo hi price')
    c, g, g2, p2, scale = Reals('central gap gap2 price2 scale')
    defined = And(p>0,c>=0,(1+g)*p==c)
    prove('正收盘价下空间唯一且下界为负百分之百',And(defined,(1+g2)*p==c),And(g==g2,g>=-1))
    prove('中性价空间符号恰与中性价和收盘价之差一致',defined,
          And((g>0)==(c>p),(g==0)==(c==p),(g<0)==(c<p)))
    prove('价格等比例换算不改变空间',And(defined,scale>0,(1+g2)*(scale*p)==scale*c),g2==g)
    prove('正中性价下收盘价上升使空间严格下降',And(defined,c>0,p2>p,(1+g2)*p2==c),g2<g)
    prove('低于区间必有正中性价空间，高于区间必有负中性价空间',And(defined,lo>=0,lo<=c,c<=hi),
          And(Implies(p<lo,g>0),Implies(p>hi,g<0)))
    prove('情景端点变化不影响同一中性价的空间',And(defined,lo<=c,c<=hi,(1+g2)*p==c),g==g2)
    ordinary=If(risk>6,6,risk)
    prove('普通扣分封顶不截断额外风险',And(risk>=0,extra>=0),
          And(ordinary>=0,ordinary<=6,ordinary+extra>=extra))
    start, cut, end, event = Ints('start cut end event')
    left = And(start < event, event <= cut)
    right = And(cut < event, event <= end)
    prove('连续两个左开右闭的分红窗口无遗漏且不重复', And(start < cut, cut < end),
          And(Not(And(left,right)), Or(left,right) == And(start < event,event <= end)))
    # Induct on the prefix of a fixed set of filings. A zero ordinal denotes no eligible report.
    old, new, period, disclosed, asof, later = Ints('old new period disclosed asof later')
    def advance(best, day):
        return If(And(period > best, disclosed <= day), period, best)
    prove('固定披露记录下截止日后移，可用报告期上界不会倒退',
          And(old>=0, old<=new, period>0, disclosed>=period, asof<=later),
          advance(old,asof)<=advance(new,later))
    # The company codes and every competing score stay fixed.
    own, rival, delta = Reals('own rival delta')
    tie_first = Bool('tie_first')
    def outranks(v):
        return Or(v>rival, And(v==rival,tie_first))
    prove('同分按代码破局时单独提高本公司分数不会失去原有领先',
          And(delta>=0,outranks(own)), outranks(own+delta))
    shares, cash, scale, price = Reals('shares cash scale close')
    prove('股数与价格反方向等比例变动保持总市值',
          And(shares>0,scale>0,price>0),shares*scale*(price/scale)==shares*price)
    prove('股本变动不改变每股经营现金流乘总股本',
          And(shares>0,scale>0),(cash/(shares*scale))*(shares*scale)==cash)
    done, size, width, base = Ints('done size width base')
    def stage(i):
        return base+width*i/size
    prove('按实际数量映射的阶段进度不越界且非递减',
          And(done>=0,done<size,width>=0,base>=0,base+width<96),
          And(base<=stage(done),stage(done)<=stage(done+1),stage(done+1)<96))
    h, a, hn, an = Ints('hk mainland hk_next mainland_next')
    prove('两地并发的进度组合单调且不会提前进入发布',
          And(0<=h,h<=hn,hn<=35,0<=a,a<=an,an<=47),
          And(8+h+a<=8+hn+an,8+hn+an<96))
    # Induct over atomic create-if-absent attempts. 0 free, 1 cancelled, 2 publishing.
    owner,actor = Ints('owner actor')
    stopped,published = Bool('stopped'),Bool('published')
    def consistent(o,c,p):
        return And(o>=0,o<=2,c==(o==1),p==(o==2),Not(And(c,p)))
    claimed=If(owner==0,actor,owner)
    prove('同一路径的排他创建使终止和发布无法同时获准',
          And(consistent(owner,stopped,published),Or(actor==1,actor==2)),
          consistent(claimed,Or(stopped,And(owner==0,actor==1)),Or(published,And(owner==0,actor==2))))
    ratio=Real('leader_ratio')
    full=Bool('complete_group')
    award=If(full,If(ratio>=7,3,If(ratio>=5,2,If(ratio>=3,1,0))),0)
    prove('不完整样本不得计分，分档有界',True,And(award>=0,award<=3,Implies(Not(full),award==0),
          (award>0)==And(full,ratio>=3)))
    y,m,op,margin=Reals('yield market ocf margin')
    qualified=And(y>=.03,m>=500,op>=0,margin>=.25,complete,known,score>=60)
    prove('非金融硬门槛不可由高分抵消',Or(y<.03,m<500,op<0,margin<.25),Not(qualified))
    prove('总股本翻倍必定超出独立容差',shares>0,2*shares-shares>shares*.0005)
    # 终值的隐含假设为下一期正现金流与固定增长率。
    cash, rate, higher, growth, faster = Reals('cf rate higher growth faster')
    def terminal(r,g):
        return cash*(1+g)/(r-g)
    domain = And(cash>0, growth > -1, rate>growth)
    prove('正现金流永续终值为正且随折现率上调而下降', And(domain,higher>rate),
          And(terminal(rate,growth)>terminal(higher,growth),terminal(higher,growth)>0))
    prove('折现率大于永续增速时，提高增速提高终值', And(domain,rate>faster,faster>growth),
          terminal(rate,faster)>terminal(rate,growth))
    low, middle, high, f0, fm, f1 = Reals('left middle right f0 fm f1')
    bracket = And(low<high,middle==(low+high)/2,f0<0,f1>0)
    prove('二分保留异号或端点根并将区间长度减半',bracket,
          And(If(fm>=0,And(f0<0,fm>=0),And(fm<0,f1>0)),
              If(fm>=0,middle-low,high-middle)*2==high-low))
    valid, seen = Ints('valid seen')
    prove('经验分位追加一个同值观测不会下降',And(seen>=1,valid>=1,valid<=seen),
          And((valid+1)*seen>=valid*(seen+1),valid+1<=seen+1))
    old_end,new_end,origin=Ints('old_end new_end origin')
    prove('到期日有序时，首笔未到期及其后所有记录都必须排除',
          And(old_end>=origin,new_end>=old_end),Not(new_end<origin))
    width,mark1,mark2=Reals('span mark1 mark2')
    prove('收盘与中性在同一线性刻度上顺序不反转',
          And(width>0,mark1>=0,mark1<mark2,mark2<=width),
          And(2+96*mark1/width<2+96*mark2/width,2+96*mark2/width<=98))
    latest, goal, future = Ints('latest goal future')
    prove('截止日之后的观测不能替代目标日或改变既有截止日期',
          And(latest<=goal,goal<future),If(future<=goal,future,latest)==latest)
    equity, n0, n1, p0, p1 = Reals('common_equity n0 n1 p0 p1')
    conditions = And(equity>0, n0>0, n1>0, p0>0, p1>0)
    anchor = p0*n0/equity
    direct = p1*n1/equity
    price_only = anchor*p1/p0
    prove('普通股权益固定时，收盘比与股本比各用一次等价于直接重算 PB',
          conditions, price_only*n1/n0==direct)
    prove('增发后只按收盘续算必然低估 PB，股本比重复使用则必然高估',
          And(conditions,n1>n0), And(price_only<direct,price_only*n1*n1/(n0*n0)>direct))
    score_sum, w, value, added = Reals('score_sum weight value added')
    prove('补齐一项正权重因子时，基础分的变化方向只取决于该因子与原均分的关系',
          And(w>0,added>0,0<=score_sum,score_sum<=100*w,0<=value,value<=100),
          ((score_sum+added*value)/(w+added)>score_sum/w)==(value>score_sum/w))
    reward, cost, dividend = Reals('reward cost dividend')
    prove('把总扣分拆成红利与其余风险不改变封顶后的得分',
          And(cost>=dividend,dividend>=0,reward>=0),
          clip(base+reward-cost)==clip(base+reward-dividend-(cost-dividend)))
    a,b,c = Reals('a b c')
    def close(u,v):
        return And(100*(u-v)<=v,100*(v-u)<=v)
    prove('三方中两方各自通过与同一来源的百分之一核对，仍可能彼此不符',
          And(a==99,b==100,c==101), And(close(a,b),close(c,b),Not(close(a,c))))
    print(len(proved),'个取反不可满足的命题')


def finite_domains():
    # Exhaust a partition of every annual boundary, in every position, against real code.
    count=0
    for values in product((-.01, 0, .5, 1, 1.01, 1.03, 1.1),repeat=5):
        record=dict(payout=dict(zip(map(str,range(2021,2026)),values)),payout_avg=.6,
                    payout_cum=.6,dividend_5y=10,streak=3)
        expected=min(values)>=0 and sorted(values)[-2]<=1 and max(values)<1.03
        assert assess(record,100,'2026-12-24')['dividend_quality_ok']==expected
        count+=1
    print('实际红利判定边界组合',count)
    selection=MODEL['selection']
    count=0
    for size in range(1,51):
        quota=min(size,3 if size<=6 else min((size+1)//2,5))
        assert quota==industry_quota(size,selection)
        for score,pending,partial in product((59.9999,60,60.0001), (True,False),(True,False)):
            stocks=[dict(code=f'{i:06d}',sector='test',gross=.25,market=500,div_yield=.03,ocf_per_share=0,score=score,fair_plo=10,fair_phi=20,val_central_final=15,price=15,
                         val_partial=partial,dividend_quality_label='待核' if pending else '未达标',
                         factor13=None if pending else 25) for i in range(size)]
            chosen=model_ranks(dict(stocks=list(reversed(stocks)),selection=selection,review_policy=True))
            expected=stocks[:quota] if score>=60 and not pending and not partial else []
            assert chosen==expected
            count+=1
    print('实际行业名额、最低分与门槛组合',count)


def snapshot():
    assert len(STOCKS)==len(MODEL['stocks'])
    history=MODEL['history']
    assert len(history)==len({(r[0],r[2][:7]) for r in history})
    assert all(h[0] in STOCKS and h[9]<=h[2]<=MODEL['asof'] and h[3]>0 for h in history)
    check=deepcopy(MODEL)
    model_ranks(check)
    screen=read('筛选指标.json')
    screened={s['code']:s for s in screen['rows']}
    for row in check['stocks']:
        s=STOCKS[row['code']]
        assert all(row.get(k)==s.get(k) for k in ('selected','rank','full_rank','global_rank','price_status','central_gap'))
        w=[(s.get('factor'+str(i)),f[1]) for i,f in zip(MODEL['factor_ids'],MODEL['factors'])]
        valid=[(x,y) for x,y in w if x is not None]
        assert all(0<=x<=100 and y>=0 for x,y in valid)
        assert math.isclose(sum(x*y for x,y in valid)/sum(y for _,y in valid),s['score_base'])
        assert math.isclose(s['score'],max(0,min(100,s['score_base']+s['bonus']+s['ah_bonus']+
                                            s['buyback_bonus']+s['leader_bonus']-s['penalty'])))
        assert screen['asof']==MODEL['asof']==screened[s['code']]['asof']
        assert math.isclose(screened[s['code']]['div_yield'],s['div_yield'],abs_tol=1e-8),s['code']
        if s.get('dps') is not None:
            assert math.isclose(s['dps']/s['price'],s['div_yield'],abs_tol=1e-8),s['code']
        assert math.isclose(s['market'],s['price']*s['shares'],rel_tol=1e-8)
        if s.get('publication_hold') or s.get('val_partial'):
            assert s['central_gap'] is None and not s['selected']
        else:
            assert s['fair_plo']<=s['val_central_final']<=s['fair_phi']
            assert s['central_gap']==s['val_central_final']/s['price']-1
        assert s['score']==s['eligibility_score']
    for sector in MODEL['sectors']:
        members=[s for s in STOCKS.values() if s['sector']==sector]
        assert sum(s['selected'] for s in members)<=industry_quota(sum(s['eligible'] for s in members),MODEL['selection'])
    print('有限快照全量通过',len(STOCKS),'家公司',len(history),'个月度观测')
    claims={
        '达到最低分必入选': lambda s:s['score']>=60 and not s['selected'],
        '红利未达标必落选': lambda s:s['dividend_quality_label']=='未达标' and s['selected'],
        '高于区间不能入选':lambda s:s['price_status']=='高于区间' and s['selected'],
        '区间内必有正中性价空间':lambda s:s['price_status']=='区间内' and s['central_gap']<0,
        '历史分位均为满十年':lambda s:any(
            s.get(key) and s[key]>min(t[key] for t in STOCKS.values() if t.get(key))
            for key in ('pe_start','pb_start')),
        '压力和修复价格的均值保持中性空间方向':lambda s:s.get('central_gap') is not None and
            (s['val_stress']+s['val_recovery']-2*s['price'])*s['central_gap']<0,
        '当前股价与中性价相差 50% 便停用估值':lambda s:s.get('val_central_final') is not None and s['price']>=1.5*s['val_central_final'] and not s['valuation_review_hold'],
    }
    for statement,counter in claims.items():
        witness=next((row for row in STOCKS.values() if counter(row)),None)
        if witness:
            print('反例',statement,witness['name'],witness['code'])
        else:
            print('本批样本未证伪',statement)


if __name__=='__main__':
    specs()
    finite_domains()
    snapshot()
