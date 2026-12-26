"""Cross-statement checks, THS leader verification and the release audit.

The leader test compares the first and second companies in the complete THS
sub-industry (not a pool formed from the model's own stocks).  A verified true
leader receives a score bonus only; it does not inflate the valuation price.
Used by refresh_prices.py, industry_valuation.py and 模型/测试/test_model.py.
"""
import argparse
import json
import math
from copy import deepcopy
from datetime import date
from pathlib import Path
from statistics import covariance, mean, median, variance


LEADER_BONUS = 3.0
LEADER_MULTIPLE = 3.0


def leader_multiple(first_amount, second_amount):
    """Return first / second only for two positive, comparable profit amounts."""
    positive = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0
    return first_amount / second_amount if positive(first_amount) and positive(second_amount) else None


def leader_award(ratio, threshold=LEADER_MULTIPLE, bonus=LEADER_BONUS):
    """A true leader is strictly the ranking first whose profit is at least 3x second."""
    return float(bonus) if ratio is not None and ratio >= threshold else 0.0


def refresh_leaders(data):
    """Recompute leader verdicts from THS sub-industry first/second profit data."""
    leaders = data.get('leaders') or {}
    policy = data.get('leader_policy') or {}
    threshold = policy.get('multiple', LEADER_MULTIPLE)
    bonus = policy.get('bonus', LEADER_BONUS)
    if not leaders:
        raise ValueError('缺少同花顺细分方向龙头核验数据')
    for group, item in leaders.items():
        ratio = leader_multiple(item.get('first_amount'), item.get('second_amount'))
        true_leader = ratio is not None and ratio >= threshold
        item['ratio'] = ratio
        item['is_true_leader'] = true_leader
        item['leader_bonus'] = leader_award(ratio, threshold, bonus)
        item['status'] = ('真龙头：第一名为第二名的' + f'{ratio:.2f}倍（≥{threshold:g}倍）' if true_leader else
                          f'非真龙头：第一名仅为第二名的{ratio:.2f}倍（不足{threshold:g}倍）' if ratio is not None else
                          '不可比或缺少第二名正数扣非金额，不计加分')
    seen = set()
    for s in data['stocks']:
        group = s.get('leader_group')
        if group not in leaders:
            raise ValueError(f'{s["code"]} {s["name"]} 缺少同花顺细分方向归属：{group!r}')
        if s['code'] in seen:
            raise ValueError('同花顺细分方向归属重复：' + s['code'])
        seen.add(s['code'])
        item = leaders[group]
        rank = s.get('leader_rank') or item.get('ranks', {}).get(s['code'])
        if rank is not None:
            s['leader_rank'] = int(rank)
        is_first = s['code'] == item.get('first_code')
        if is_first and not rank:
            s['leader_rank'] = 1
        s['is_true_leader'] = bool(is_first and item['is_true_leader'])
        s['leader_bonus'] = item['leader_bonus'] if s['is_true_leader'] else 0.0
        s['leader_status'] = ('真龙头，加' + f'{bonus:g}分' if s['is_true_leader'] else
                              '同方向第一名，但不足3倍' if is_first and item['is_true_leader'] is False else
                              '非同方向第一名，不加分')
        # Legacy field kept zero for old snapshots and formulas: there is no
        # valuation uplift.  Recognition is a separate score bonus only.
        s['premium'] = 0.0


def cash_quality(data, cache, *, book_only=False):
    from history import field, table_cache, ttm
    from refresh_prices import ratio, clip
    for s in data['stocks']:
        if s['sector'] in ('银行','保险','证券'):
            s['cover']=s['cfo3pct']=s['cfo5pct']=None
            if s['sector']=='证券':
                # 券商经营现金流受客户资金、回购与自营交易影响，不能当现金质量；
                # 财务缓冲按中性 50 计（与银行资本/保险偿付率不同，无同口径监管指标）。
                s['factor2']=50
                s['cash_parent_share']=None
                s['cash_share_basis']=''
            continue
        pnl, debt, cash=(table_cache(cache,s['code'],k) for k in ('benefit','debt','cash'))
        periods=[str(row['year'])+'-12-31' for row in s['annual_finance']]
        conversion, fractions=[], []
        for i,day in enumerate(periods):
            income=field(pnl,day,'net_profit')
            conversion.append(ratio(field(cash,day,'act_cash_flow_net'),income))
            portion=ratio(field(pnl,day,'parent_holder_net_profit'),income)
            if i<3 and portion is not None and 0<portion<=1:
                fractions.append(portion)
        day=s['period']
        book=ratio(field(debt,day,'parent_holder_equity_total'),field(debt,day,'holder_equity_total'))
        use_income=len(fractions)>=2 and not book_only
        share=median(fractions) if use_income else book
        if share is None or share<=0:
            raise ValueError(s['code']+' 缺少现金归属依据')
        share=min(1.,share)
        for n in (3,5):
            values=[v for v in conversion[:n] if v is not None]
            s[f'cfo{n}pct']=median(values) if len(values)>=2 else None
        s['cash_net_ttm']=ttm(pnl,day,'net_profit')
        if s['cash_net_ttm'] is not None:
            s['cash_net_ttm']/=1e8
        s['cover']=ratio(s['cfo'],s['cash_net_ttm'])
        positive=[r['fcf']>0 for r in s['annual_finance'][:3] if r['fcf'] is not None]
        components=[]
        if s['cfo3pct'] is not None:
            components.append(clip(100*(s['cfo3pct']-.5)))
        if len(positive)>=2:
            components.append(100*mean(positive))
        s['factor2']=mean(components) if components else None
        # Only the consolidated CFO-capex term needs attribution. Already attributable
        # earnings, FCFF / net debt bridges, NAV, SOTP and pipeline cases stay untouched.
        method=s.get('forecast_inputs',{}).get('method')
        applies=(method in ('owner_cycle','revenue') and s['sector']!='创新药' or
                 method is None and data['industry_valuation'][s['sector']]['family']!='toll'
                 and s['code']!='600674.SH')
        s.update(cash_parent_share=share if applies else None,
                 cash_share_basis=('三年利润占比中位' if use_income else '期末权益占比') if applies else '',
                 cash_parent_book=book, cash_share_samples=fractions, cash_conversion_series=conversion)
        if applies and method:
            f=s['forecast_inputs']
            if f.get('begin') is not None and f.pop('observed_cash',False):
                f['begin']*=share
            if method=='revenue' and f.get('cash_median') is not None:
                observed=f['cash_median']*share
                expected=f.get('expected_margin')
                f['anchor']=(.45*expected+.55*max(.35*expected,min(1.25*expected,observed))
                             if expected is not None and expected>0 else observed)


def dividend_check(s):
    dps,earnings=s.get('dps'),s.get('parent')
    s['payout_proxy']=None
    if dps is None:
        state='分红待核'
    elif dps==0:
        state='无现金分红'
    elif earnings is None:
        state='盈利待核'
    elif earnings<=0:
        state='亏损期分红'
    else:
        s['payout_proxy']=dps*s['shares']/earnings
        state='股息超过盈利' if s['payout_proxy']>1 else '盈利覆盖'
    s['payout_flag']=state


def audit(data,cache):
    from registry import for_sector
    from base import AuditContext
    from refresh_prices import ago, update_prices_and_scores
    from valuation_engines import prepare
    from valuation_percentiles import valuation_position
    stocks=data['stocks']
    assert len(stocks)==len({s['code'] for s in stocks})
    assert sum(x[1] for x in data['factors'])==100
    assert all(isinstance(x[1],int) and x[1]>=0 for x in data['factors'])
    assert len(data['history'])==len({(r[0],r[2][:7]) for r in data['history']})
    assert all(r[9] and r[9]<=r[2]<=data['asof'] for r in data['history'])
    assert all(math.isclose(leader_award(r),expected) for r,expected in
               zip((None,1.99,2,2.99,3,3.5,10),(0,0,0,0,3,3,3)))
    for s in stocks:
        assert s['date']==data['asof']
        assert s['period']==data['periods']['ttm']
        if s.get('val_partial'):
            assert s['val_central_final'] is None and not s['selected']
        else:
            assert s['fair_plo']<=s['val_central_final']<=s['fair_phi']
        assert not s['history_applied']
        assert valuation_position(s) == (s.get('factor5'), s.get('factor5_basis')), s['code']
        assert s['eligibility_score']==s['score']
        assert not s['selected'] or s['score']>=data['selection']['min_score']
        dividend_penalty=(data.get('risk_settings') or {}).get('dividend_penalty', 0)
        assert not s['selected'] or (s.get('factor13') is not None
                                     and s.get('dividend_quality_label') != '待核'), s['code']
        if s.get('dividend_quality_label')=='未达标':
            assert math.isclose(s.get('dividend_penalty', 0), dividend_penalty, abs_tol=1e-9), s['code']
            assert s['penalty'] >= dividend_penalty - 1e-9, s['code']
        else:
            assert not s.get('dividend_penalty'), s['code']
        assert s.get('factor13') is None or 0<=s['factor13']<=100, s['code']
        dist=data['dividends_ths'][s['code']]
        if dist is not None:
            start = ago(date.fromisoformat(data['asof']), 1).isoformat()
            assert all(start < e['date'] <= data['asof'] for e in dist), s['code']
            per_share=sum(event['cash_per_ten']*.1/math.prod(1+split['shares_per_ten']*.1 for split in dist
                         if split['date']>=event['date']) for event in dist)
            assert math.isclose(s['dps'], per_share, abs_tol=1e-9), s['code']
            assert math.isclose(s['div_yield'], per_share / s['price'], abs_tol=1e-9), s['code']
            assert math.isclose(s['factor4'],max(0,min(100,(per_share/s['price']-.025)/(.08-.025)*100)),abs_tol=1e-7)
        if s['fcf'] is not None:
            assert math.isclose(s['fcf'],s['cfo']-s['capex'],abs_tol=1e-5),s['code']
        if s.get('cash_parent_share') is not None:
            assert 0<s['cash_parent_share']<=1
            assert s.get('forecast_inputs',{}).get('method') not in ('assets','enterprise','cash_bridge','segments_pe')
    cutoff=ago(date.fromisoformat(data['asof']),5).isoformat()
    for use_book in (False,True):
        probe=deepcopy(data)
        prepare(probe,cache)
        cash_quality(probe,cache,book_only=use_book)
        update_prices_and_scores(probe,cutoff)
        if not use_book:
            for s,p in zip(stocks,probe['stocks']):
                for k in ('score','leader_bonus','is_true_leader','premium','factor2','val_central_final','selected','rank','price_status'):
                    # 重算会再走一遍正常化加权，浮点末位可能差 1 ulp；数值字段按容差比较，
                    # 入选、名次、状态保持严格相等。
                    if k in ('selected','rank','price_status'):
                        assert s[k]==p[k],(s['code'],k)
                    elif s[k] is None or p[k] is None:
                        assert s[k] is None and p[k] is None,(s['code'],k)
                    else:
                        assert math.isclose(s[k],p[k],rel_tol=1e-9,abs_tol=1e-7),(s['code'],k,s[k],p[k])
        else:
            changes=[(s['name'],round(s['val_central_final'],2),round(p['val_central_final'],2))
                     for s,p in zip(stocks,probe['stocks']) if s['selected']!=p['selected'] or
                     (s['val_central_final'] is not None and p['val_central_final'] is not None and
                      (abs(p['val_central_final']/s['val_central_final']-1)>.05 if s['val_central_final'] else
                       p['val_central_final']!=0))]
            print('权益占比替代，入选变化或中性价变化超过5%',changes)
            print('入选变化',[s['name'] for s,p in zip(stocks,probe['stocks']) if s['selected']!=p['selected']])
    for sample in (stocks,[s for s in stocks if s['selected']]):
        score=[s['score'] for s in sample]
        w=data['factors'][data['factor_ids'].index(6)][1]
        v=[s['factor6']*w/s['weight_present'] for s in sample]
        print(len(sample),'家，估值贡献与总分协方差／总分方差',round(covariance(score,v)/variance(score),5))
    context=AuditContext(data=data,stocks=stocks,cache=cache)
    for sector in data['sectors']:
        for_sector(sector).audit(context)
    print('行业模型复核通过')
    print('逐公司复核通过')


if __name__=='__main__':
    import sys
    root=Path(__file__).resolve().parents[2]
    for _path in (root/'代码'/'shared', root/'代码'):
        if str(_path) not in sys.path:
            sys.path.insert(0, str(_path))
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot',type=Path,default=root/'数据/model.json')
    parser.add_argument('--cache',type=Path,default=root.parent/'采集/数据/采集缓存/finance/ths')
    args=parser.parse_args()
    audit(json.loads(args.snapshot.read_text(encoding='utf8')),args.cache)
