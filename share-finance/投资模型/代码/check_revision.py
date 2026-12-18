"""Independent cross-checks for the current release. Does not publish any files."""
import argparse
import json
import math
from copy import deepcopy
from datetime import date
from pathlib import Path
from statistics import covariance,variance
from audit_policy import cash_quality,leader_premium
from industry_models import for_sector
from industry_models.base import AuditContext
from refresh_prices import ago, update_prices_and_scores
from valuation_engines import prepare


def audit(data,cache):
    stocks=data['stocks']
    assert len(stocks)==len({s['code'] for s in stocks})
    assert sum(x[1] for x in data['factors'])==100
    assert all(isinstance(x[1],int) and x[1]>=0 for x in data['factors'])
    assert len(data['history'])==len({(r[0],r[2][:7]) for r in data['history']})
    assert all(r[9] and r[9]<=r[2]<=data['asof'] for r in data['history'])
    assert all(math.isclose(leader_premium(r),expected) for r,expected in zip((None,1.99,2,2.99,3,4,5,10),(0,0,.02,.0398,.04,.06,.08,.08)))
    for s in stocks:
        assert s['date']==data['asof']
        assert s['period']==data['periods']['ttm']
        if s.get('val_partial'):
            assert s['val_central_final'] is None and not s['selected']
        else:
            assert s['fair_plo']<=s['val_central_final']<=s['fair_phi']
        assert not s['history_applied']
        assert not s['selected'] or s['eligibility_score']>=data['selection']['min_score']
        dist=data['dividends_ths'][s['code']]
        if dist is not None:
            per_share=sum(event['cash_per_ten']*.1/math.prod(1+split['shares_per_ten']*.1 for split in dist
                         if split['date']>=event['date']) for event in dist)
            assert math.isclose(s['factor4'],min(100,1250*per_share/s['price']),abs_tol=1e-7)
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
                for k in ('score','premium','factor2','val_central_final','selected','rank','price_status'):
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
    root=Path(__file__).resolve().parents[1]
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot',type=Path,default=root/'数据/model.json')
    parser.add_argument('--cache',type=Path,default=root.parent/'数据/采集缓存/finance/ths')
    args=parser.parse_args()
    audit(json.loads(args.snapshot.read_text(encoding='utf8')),args.cache)
