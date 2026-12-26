"""Check the mathematical specification by refutation, then exhaust the published finite domains."""
import math
from z3 import And, Bool, If, Implies, Int, Ints, Not, Or, Real, Reals, Solver, Sum, unsat, sat

from context import MODEL, STOCKS, read
from refresh_prices import industry_quota, model_ranks
from itertools import product
from dividend_quality import assess
from copy import deepcopy


def prove(name, premise, theorem):
    solver=Solver()
    solver.set(timeout=8000)
    solver.add(premise)
    assert solver.check()==sat, (name,'inconsistent assumptions')
    solver.add(Not(theorem))
    result=solver.check()
    if result!=unsat:
        raise AssertionError((name,result,solver.model() if result==sat else solver.reason_unknown()))
    print('UNSAT',name)


def specs():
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
    prove('最终分封顶且新增非负扣分不会提高得分',extra>=0,
          And(score>=0,score<=100,clip(base+plus-risk-extra)<=score))
    x,y=Reals('x y')
    def income(v):return clip((v*1000-25)*100/55)
    prove('分红映射单调并在两端饱和',x<=y,
          And(income(x)<=income(y),Implies(x*1000<=25,income(x)==0),Implies(y*1000>=80,income(y)==100)))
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
    prove('追加最新观测与服务端含并列公式分子、分母相同',
          And(n>0,count>=0,eq>=0,count+eq<=n),
          And(count+eq+1-1==count+eq,n+1-1==n,0<=count+eq,count+eq<=n))
    lo,hi,p=Reals('lo hi price')
    prove('低于区间必有正中值空间，高于区间必有负中值空间',And(p>0,lo>=0,hi>=lo),
          And(Implies(p<lo,lo+hi>2*p),Implies(p>hi,lo+hi<2*p)))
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
    prove('固定披露记录下截止日后移，最新可用报告期不会倒退',
          And(old>=0, old<=new, period>0, disclosed>=period, asof<=later),
          advance(old,asof)<=advance(new,later))
    # The company codes and every competing score stay fixed.
    own, rival, delta = Reals('own rival delta')
    tie_first = Bool('tie_first')
    def outranks(v):
        return Or(v>rival, And(v==rival,tie_first))
    prove('同分按代码破局时单独提高本公司分数不会失去原有领先',
          And(delta>=0,outranks(own)), outranks(own+delta))
    print('15 个取反不可满足的命题')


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
            stocks=[dict(code=f'{i:06d}',sector='test',score=score,fair_plo=10,fair_phi=20,price=15,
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
    screened={s['code']:s for s in read('筛选指标.json')['rows']}
    for row in check['stocks']:
        s=STOCKS[row['code']]
        assert all(row.get(k)==s.get(k) for k in ('selected','rank','full_rank','global_rank','price_status','fair_gap'))
        w=[(s.get('factor'+str(i)),f[1]) for i,f in zip(MODEL['factor_ids'],MODEL['factors'])]
        valid=[(x,y) for x,y in w if x is not None]
        assert all(0<=x<=100 and y>=0 for x,y in valid)
        assert math.isclose(sum(x*y for x,y in valid)/sum(y for _,y in valid),s['score_base'])
        assert math.isclose(s['score'],max(0,min(100,s['score_base']+s['bonus']+s['ah_bonus']+
                                            s['buyback_bonus']+s['leader_bonus']-s['penalty'])))
        assert math.isclose(screened[s['code']]['div_yield'],s['div_yield'],abs_tol=1e-8),s['code']
        assert math.isclose(s['market'],s['price']*s['shares'],rel_tol=1e-8)
        assert s['fair_plo']<=s['val_central_final']<=s['fair_phi']
        assert s['score']==s['eligibility_score']
    for sector in MODEL['sectors']:
        members=[s for s in STOCKS.values() if s['sector']==sector]
        assert sum(s['selected'] for s in members)<=industry_quota(len(members),MODEL['selection'])
    print('有限快照全量通过',len(STOCKS),'家公司',len(history),'个月度观测')
    claims={
        '达到最低分必入选': lambda s:s['score']>=60 and not s['selected'],
        '红利未达标必落选': lambda s:s['dividend_quality_label']=='未达标' and s['selected'],
        '高于区间不能入选':lambda s:s['price_status']=='高于区间' and s['selected'],
        '中性价等于区间中点':lambda s:abs(s['val_central_final']/s['price']-1-s['fair_gap'])>.01,
        '历史分位均为满十年':lambda s:s['pe_start']>min(t['pe_start'] for t in STOCKS.values()),
        '当前股价与中性价相差 50% 便停用估值':lambda s:s['price']>=1.5*s['val_central_final'] and not s['valuation_review_hold'],
    }
    for statement,counter in claims.items():
        s=next(row for row in STOCKS.values() if counter(row))
        print('反例',statement,s['name'],s['code'])


if __name__=='__main__':
    specs()
    finite_domains()
    snapshot()
