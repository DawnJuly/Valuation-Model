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
    positive = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > 0
    return first_amount / second_amount if positive(first_amount) and positive(second_amount) else None


def leader_award(ratio, threshold=LEADER_MULTIPLE, bonus=LEADER_BONUS):
    """A true leader is strictly the ranking first whose profit is at least 3x second."""
    return min(float(bonus), 1.0 + (ratio >= 5) + (ratio >= 7)) if ratio is not None and math.isfinite(ratio) and ratio >= threshold else 0.0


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
        members = item.get('members', [])
        count = item.get('declared_count', 0)
        complete = (item.get('field_valid',True) and count >= 1 and len(members) == count == len({m['code'] for m in members})
                    and all(m.get('amount_yi') is not None and m.get('period',item['period']) == item['period'] for m in members))
        if complete and item.get('verified_count') is not None:
            ranked = sorted(members, key=lambda m:(-m['amount_yi'],m['code']))
            if item.get('field_valid') and (item['ranks']!={r['security']:i for i,r in enumerate(ranked,1)}
                    or any(item.get(k+'_name')!=r['name'] or item.get(k+'_code')!=r['security']
                           for k,r in zip(('first','second'),ranked))):
                raise ValueError(f'{group} 排名与同行身份不符')
            if any((item[k+'_code'] or '')[:6]!=m['code'] or item[k+'_amount']!=m['amount_yi']
                   for m,k in zip(ranked,('first','second'))):
                raise ValueError(f'{group} 排名与成员原始金额不符')
        item['coverage_complete'] = complete
        true_leader = complete and count >= 2 and ratio is not None and ratio >= threshold
        item['ratio'] = ratio
        item['is_true_leader'] = true_leader
        item['leader_bonus'] = leader_award(ratio, threshold, bonus) if complete and count >= 2 else 0.0
        if not complete or count < 2:
            item['status']='缺少同一比较期的行业对比数据，不计加分'
        elif ratio is None:
            item['status']='前两名扣非净利润须为正，不计加分'
        else:
            item['status']=f"第一名为第二名的 {ratio:.2f} 倍，"+(
                f"第一名加 {item['leader_bonus']:g} 分" if true_leader else f"不足 {threshold:g} 倍，不加分")
    seen = set()
    for s in data['stocks']:
        group = s.get('leader_group')
        if group not in leaders:
            raise ValueError(f'{s["code"]} {s["name"]} 缺少同花顺细分方向归属：{group!r}')
        if s['code'] in seen:
            raise ValueError('同花顺细分方向归属重复：' + s['code'])
        seen.add(s['code'])
        item = leaders[group]
        rank = item.get('ranks', {}).get(s['code']) if item['coverage_complete'] else None
        s['leader_rank'] = rank
        is_first = item['coverage_complete'] and s['code'] == item.get('first_code')
        if is_first and not rank:
            s['leader_rank'] = 1
        s['is_true_leader'] = bool(is_first and item['is_true_leader'])
        s['leader_bonus'] = item['leader_bonus'] if s['is_true_leader'] else 0.0
        names = ''
        if item.get('coverage_complete') and item.get('second_amount') is not None:
            names = (f"第一名 {item.get('first_name') or item.get('first_code')} {item['first_amount']:,.2f} 亿元，"
                     f"第二名 {item.get('second_name') or item.get('second_code')} {item['second_amount']:,.2f} 亿元。")
        position = f"本公司第 {rank} 名，" if rank else ''
        s['leader_status'] = (f"{group} · {item['period'] or '无可比期间'} · 扣非净利润。"
                              f"{names}{item['status']}。{position}本公司加 {s['leader_bonus']:g} 分。")
        # Legacy field kept zero for old snapshots and formulas: there is no
        # valuation uplift.  Recognition is a separate score bonus only.
        s['premium'] = 0.0


def cash_quality(data, cache, *, book_only=False):
    from history import field, table_cache, ttm
    from refresh_prices import ratio, clip
    from cash_reconciliation import distributed_cash
    from restricted_cash import restricted_cash
    restricted_cash(data)
    for s in data['stocks']:
        s.pop('cash_distributed', None)
        if s['sector'] in ('银行','保险','证券'):
            s['cover']=s['cfo3pct']=s['cfo5pct']=None
            s['excess_cash_ps']=s['excess_cash_amount']=s['excess_cash_before_distribution_yi']=None
            if s['sector']=='证券':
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
        method = (s.get('forecast_inputs') or {}).get('method')
        if s['sector']=='电力':
            income=ttm(pnl,s['period'],'associate_invest_income')
            parent=ttm(pnl,s['period'],'parent_holder_net_profit')
            s['associate_dominant']=bool(parent and parent>0 and income is not None and income>parent/2)
        from common import interest_cash_adjustment
        s.pop('interest_cash_credit', None)
        if s.get('associate_dominant'):
            s['owner_cash_path'] = False
        credit_applies = bool(s.get('owner_cash_path')) and not s.get('associate_dominant')
        if credit_applies:
            credit = interest_cash_adjustment(s, pnl, debt, share)
            if credit:
                s['interest_cash_credit'] = credit
        restricted=s.get('restricted_cash_deduct_yi')
        gross_cash=sum(field(debt,day,k) or 0 for k in ('cash','trade_financial_assets'))/1e8-restricted
        if gross_cash < 0:
            raise ValueError(s['code']+' 受限货币资金超过货币资金与交易性金融资产合计')
        interest_debt=sum(field(debt,day,k) or 0 for k in ('short_term_loans','year_non_current_debt','long_term_loan','bonds_payable','lease_debt'))/1e8
        excess=max(0.0,gross_cash-.04*(s.get('rev') or 0)-interest_debt)
        cash_dcf = method in ('enterprise','owner_cycle','revenue') or (
            method is None and s['sector'] != '高速公路')
        distributed = distributed_cash(data, s) if cash_dcf else 0.
        if distributed:
            s['cash_distributed'] = distributed
        # 股东分红全额归属母公司。期后派现先冲减可单列的超额现金，
        # 不足部分保留为负调整，由股权现金流引擎从股权桥全额扣除。
        s['excess_cash_before_distribution_yi'] = excess*share
        s['excess_cash_amount'] = excess*share - distributed
        s['excess_cash_ps'] = s['excess_cash_amount']/s['shares'] if s.get('shares') else 0.0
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
        applies=(method in ('owner_cycle','revenue') or
                 method is None and not s.get('associate_dominant'))
        s.update(cash_parent_share=share if applies else None,
                 cash_share_basis=('三年利润占比中位' if use_income else '期末权益占比') if applies else '',
                 cash_parent_book=book, cash_share_samples=fractions, cash_conversion_series=conversion)
        if applies and method:
            f=s['forecast_inputs']
            if f.get('owner_earnings'):
                from common import owner_earnings_detail
                detail = owner_earnings_detail(s)
                f['owner_earnings_components'] = detail
                f['begin'] = f['anchor'] = ratio(detail['owner'], f['revenue'])
            if f.get('begin') is not None and f.pop('observed_cash',False):
                f['begin']*=share
            if method=='revenue' and f.get('cash_median') is not None:
                observed=f['cash_median']*share
                expected=f.get('expected_margin')
                f['anchor']=(.45*expected+.55*max(.35*expected,min(1.25*expected,observed))
                             if expected is not None and expected>0 else observed)
        elif applies and method is None:
            from common import owner_earnings_detail
            current_only = bool((s.get('rev5_cagr') is not None and s['rev5_cagr'] < 0)
                                and (s.get('adj_yoy') is not None and s['adj_yoy'] < 0))
            s['owner_earnings_components']=owner_earnings_detail(s, current_only=current_only)
    from post_period import apply_post_period
    apply_post_period(data)
    from environmental_obligations import environmental_obligations
    environmental_obligations(data)


def dividend_check(s):
    dps,earnings=s.get('dps'),s.get('div_profit')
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
        s['payout_proxy']=s['div_cash']/earnings
        state='股息超过盈利' if s['payout_proxy']>1 else '盈利覆盖'
    s['payout_flag']=state


def audit_basis(stock, pnl, debt, cash):
    """Check that daily pricing and the reviewed model use consistent financial statements."""
    from history import field, ttm, ratio, ago
    period = stock['period']
    prior = ago(date.fromisoformat(period),1).isoformat()
    profit = ttm(pnl,period,'parent_holder_net_profit')
    equity = field(debt,period,'parent_holder_equity_total')
    opening = field(debt,prior,'parent_holder_equity_total')
    def hundred_million(x):
        return x/1e8 if x is not None else None
    amounts = dict(parent=hundred_million(profit),eq=hundred_million(equity),
                   rev=hundred_million(ttm(pnl,period,'operating_income_total')),
                   cfo=hundred_million(ttm(cash,period,'act_cash_flow_net')))
    if stock.get('sector') not in ('银行','保险','证券') and 'gross' in stock:
        from history import gross_margin, quarter_basis
        amounts['gross'] = gross_margin(pnl,period)
        amounts['pe_denominator'] = (hundred_million(ttm(pnl,period,'parent_holder_net_profit',vendor=True))
                                     if quarter_basis(pnl,period) else None)
    amounts['roe'] = ratio(profit,(opening+equity)/2) if None not in (opening,equity) else None
    amounts['eps5'] = ratio(stock.get('adj5'),stock['shares'])
    amounts['ocf_per_share'] = amounts['cfo_per_share'] = ratio(amounts['cfo'],stock['shares'])
    for field_name, value in amounts.items():
        current = stock.get(field_name)
        if current is None and value is None:
            continue
        if (current is None or value is None or not math.isfinite(value)
                or not math.isclose(current,value,rel_tol=1e-9,abs_tol=1e-10)):
            raise ValueError(f"{stock['code']} {period} 的 {field_name} 与财务底稿不一致，请核对后重建模型")
    if 'book_value_ps' in stock:
        bps = stock.get('bps')
        expected = (None if bps is None else bps
                    - (stock.get('post_period_book_dividend_ps') or 0.0)
                    + (stock.get('post_period_capital_ps') or 0.0))
        current = stock.get('book_value_ps')
        if current is None and expected is None:
            pass
        elif (current is None or expected is None or not math.isfinite(expected)
              or not math.isclose(current, expected, rel_tol=1e-9, abs_tol=1e-10)):
            raise ValueError(f"{stock['code']} {period} 的 book_value_ps 与期后分派、资本底稿不一致")
    if stock.get('cash_distributed') is not None:
        if not math.isclose(stock['cash_distributed'], stock.get('post_period_dividend_yi', 0.0),
                            rel_tol=0, abs_tol=1e-5):
            raise ValueError(f"{stock['code']} {period} 的 cash_distributed 与期后分红底稿不一致")


def verify_dividend_history(data, source, cache):
    """离线按可见年报、实施公告和分派原始记录重算，避免派生年度指标相互自证。"""
    import sys
    scripts = str(Path(__file__).resolve().parents[3] / '采集/代码')
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    from collect_dividend_history import collect, DEFAULT_RAW
    if not DEFAULT_RAW.is_file():
        raise ValueError('缺少年度分派原始缓存，无法离线核对')
    from history import trailing_events
    history = collect(data, source, cache, DEFAULT_RAW, data['asof'], dry_run=True, verify_snapshot=True)
    stored = source.get('dividend_history') or {}
    rolling = data.get('dividends_ths') or {}
    if set(rolling) != set(history['companies']) or set(stored.get('companies') or {}) != set(rolling):
        raise ValueError('滚动分红或年度分红的公司范围不一致')
    for code, record in history['companies'].items():
        if rolling[code] != trailing_events(source['dividends'][code], data['asof']):
            raise ValueError(f'{code} 滚动分红与实施记录不一致')
        if record != stored.get('companies', {}).get(code):
            raise ValueError(f'{code} 年度分红与实施记录、年报或披露期不一致')
    if data.get('dividends') != source['dividend_verification']:
        raise ValueError('模型滚动分红核验明细与实施记录不一致')
    if any(history[k] != stored.get(k) for k in ('asof','window')):
        raise ValueError('年度分红汇总日期或窗口不一致')


def verify_replay(data, rebuilt):
    """核对重新计算的金额和名次。名次、资格和原因不能使用浮点容差。"""
    for key in ('asof','dividends_ths','factor_ids','factors','leaders','leader_policy','company_evidence','review_policy'):
        if data[key] != rebuilt[key]:
            raise ValueError(f'{key} 与正式输入重算结果不同')
    exact = ('code','period','notice','price_status','eligible','eligibility_reasons','selected',
             'full_rank','rank','global_rank','dividend_quality_label','dividend_window','is_true_leader',
             'cost_of_capital','equity_cash','cash_distributed','excess_cash_ps','central_dcf','moat_scores','moat_report','moat_dimensions','pe_fallback','multiple_issues','quote_hold','publication_hold','valuation_source','leader_group','leader_status')
    numeric = ('pe','pb','em_pe','em_pb','pe_pos','pb_pos','dps','div_yield','div_yield_3y','div_count','div_year','div_cash','div_profit','payout_avg','payout_cum','dividend_5y',
               'score','score_base','bonus','leader_bonus','ah_bonus','buyback_bonus','penalty','premium',
               'terminal_share_equity_lo','terminal_share_equity_hi','val_stress','val_central_final','val_recovery','fair_plo','fair_phi','central_gap',
               'post_period_dividend_yi','post_period_book_dividend_yi','post_period_capital_yi',
               'post_period_dividend_ps','post_period_book_dividend_ps','post_period_capital_ps','book_value_ps')
    numeric += tuple(f'factor{i}' for i in data['factor_ids'])
    for stock, other in zip(data['stocks'], rebuilt['stocks'], strict=True):
        for field in exact:
            a,b=stock.get(field),other.get(field)
            if type(a) is not type(b) or a!=b:
                raise ValueError(f"{stock['code']} 的 {field} 与重新计算的资格、排序或证据不一致")
        for field in numeric:
            a,b=stock.get(field),other.get(field)
            if a is None and b is None:
                continue
            if (type(a) not in (float,int) or type(b) not in (float,int)
                    or not math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-10)):
                raise ValueError(f"{stock['code']} 的 {field} 与底稿重算结果不一致")


def audit(data,cache):
    from history import evidence_batch
    with evidence_batch():
        return _audit(data,cache)


def _audit(data,cache):
    if not __debug__:
        raise RuntimeError('发布审计禁止在关闭断言的 Python 模式下运行')
    from history import table_cache
    from registry import for_sector
    from base import AuditContext
    from refresh_prices import ago, update_prices_and_scores
    from valuation_engines import prepare
    from valuation_percentiles import valuation_position
    from controls import verify_market, reasons, score_weights, weighted_score
    from relative_valuation import METHOD_NAMES, load_specs
    verify_market(data)
    relative = load_specs()
    stocks=data['stocks']
    assert len(stocks)==len({s['code'] for s in stocks})
    weights = score_weights(data)
    assert len(data['history'])==len({(r[0],r[2][:7]) for r in data['history']})
    assert all(r[9] and r[9]<=r[2]<=data['asof'] for r in data['history'])
    assert all(math.isclose(leader_award(r),expected) for r,expected in
               zip((None,1.99,2,2.99,3,3.5,10),(0,0,0,0,1,1,3)))
    for s in stocks:
        assert s['date']==data['asof']
        base, present = weighted_score(s, weights)
        assert present == s['weight_present'] and s['weight_coverage'] == present / 100, s['code']
        assert math.isclose(base, s['score_base'], abs_tol=1e-10, rel_tol=0), s['code']
        if not s.get('publication_hold'):
            method = (s.get('forecast_inputs') or {}).get('method')
            expected = relative.get(s['sector'], {}).get('method')
            if (method in METHOD_NAMES or expected) and method != expected:
                raise ValueError(f"{s['code']} 估值方法与参数底稿不一致")
        assert s['period'] <= s['notice'] <= data['asof'] and s['period'] <= data['periods']['ttm']
        audit_basis(s, *(table_cache(cache,s['code'],kind) for kind in ('benefit','debt','cash')))
        if s.get('eligible') != (not reasons(s, data['selection'])) or (s.get('selected') and not s.get('eligible')):
            raise ValueError(f"{s['code']} 资格与底稿不一致")
        if s.get('val_partial'):
            assert s['val_central_final'] is None and not s['selected']
        else:
            assert s['fair_plo']<=s['val_central_final']<=s['fair_phi']
        expected_gap = None if s.get('val_partial') or s.get('publication_hold') else s['val_central_final']/s['price'] - 1
        if 'fair_gap' in s or s['central_gap'] != expected_gap:
            raise ValueError(f"{s['code']} 中性价空间与估值输入不一致")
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
        if s['div_yield'] is not None:
            value = s['div_cash'] / s['market']
            assert math.isclose(s['dps'], s['div_cash'] / s['shares'], abs_tol=1e-9), s['code']
            assert math.isclose(s['div_yield'], value, abs_tol=1e-12), s['code']
            assert math.isclose(s['factor4'], min(100, max(0, 2000 * value - 60)), abs_tol=1e-8)
        if s['fcf'] is not None:
            assert math.isclose(s['fcf'],s['cfo']-s['capex'],abs_tol=1e-5),s['code']
        if s.get('cash_parent_share') is not None:
            assert 0<s['cash_parent_share']<=1
            assert s.get('forecast_inputs',{}).get('method') not in ('assets','enterprise','cash_bridge','segments_pe')
    cutoff=ago(date.fromisoformat(data['asof']),5).isoformat()
    # 基准重算重新读取财报、分红、分位及同行证据，不能拿快照里的因子验证自身。
    from assemble_model import assemble, SOURCE
    from industry_valuation import price_model
    verify_dividend_history(data, json.loads(SOURCE.read_bytes()), cache)
    rebuilt, profiles = assemble(deepcopy(data), cache)
    price_model(rebuilt, profiles, cache)
    verify_replay(data, rebuilt)
    probe=deepcopy(data)
    prepare(probe,cache)
    cash_quality(probe,cache,book_only=True)
    update_prices_and_scores(probe,cutoff)
    changes=[(s['name'],round(s['val_central_final'] or 0,2),round(p['val_central_final'] or 0,2))
             for s,p in zip(stocks,probe['stocks']) if s['selected']!=p['selected'] or
             (s['val_central_final'] is not None and p['val_central_final'] is not None and
              (abs(p['val_central_final']/s['val_central_final']-1)>.05 if s['val_central_final'] else
               p['val_central_final']!=0))]
    print('权益占比替代，入选变化或中性价变化超过5%',changes)
    print('入选变化',[s['name'] for s,p in zip(stocks,probe['stocks']) if s['selected']!=p['selected']])
    for sample in (stocks,[s for s in stocks if s['selected']]):
        score=[s['score'] for s in sample]
        if len(score)<2 or variance(score)==0:
            print(len(score),'家，无可计算的方差比')
            continue
        w=data['factors'][data['factor_ids'].index(6)][1]
        v=[s['factor6']*w/s['weight_present'] for s in sample]
        print(len(sample),'家，估值贡献与总分协方差／总分方差',round(covariance(score,v)/variance(score),5))
    context=AuditContext(data=data,stocks=[s for s in stocks if not s.get('publication_hold')],cache=cache)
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
