"""从原始口径重算资格与发布约束。金额为亿元，股本为亿股。"""
import json
import math
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / '数据'
FINANCIAL = {'银行','保险','证券'}
# 同花顺为主要估值来源；与东方财富或本地报表还原口径相差超过 1% 时暂停发布。
VALUATION_GAP_LIMIT = 0.01


def finite(value):
    return type(value) in (float, int) and math.isfinite(value)


def score_weights(data, *, sensitivity=False):
    """每个因子恰好出现一次，定义与编号可以同时调序。"""
    factors = data['factors']
    ids = data.get('factor_ids', range(len(factors)))
    if (len(ids) != len(factors) or any(type(i) is not int for i in ids)
            or set(ids) != set(range(len(factors)))):
        raise ValueError('因子编号重复、越界或与定义数不符')
    weights = [(f'factor{i}', definition[1]) for i, definition in zip(ids, factors)]
    if any(not finite(w) or w < 0 for _, w in weights) or not any(w > 0 for _, w in weights):
        raise ValueError('权重必须有限、非负且至少一项为正')
    if not sensitivity and (any(type(w) is not int for _, w in weights) or sum(w for _, w in weights) != 100):
        raise ValueError('因子权重必须为非负整数且合计为 100')
    return weights


def weighted_score(stock, weights):
    """只对有值的因子归一，错误输入不可用缺失值代替。"""
    total = present = 0
    for field, weight in weights:
        value = stock.get(field)
        if value is None:
            continue
        if not finite(value) or not 0 <= value <= 100:
            raise ValueError(f"{stock.get('code')} {field} 超出有效分数范围")
        total += value * weight
        present += weight
    if not present:
        raise ValueError(f"{stock.get('code')} 无有效评分权重")
    return total / present, present


def primary_missing(meta):
    """只有同花顺原始序列确实没有当日值且没有解析异常时，才允许用东财同日 PE 替代。"""
    return meta.get('value') is None and meta.get('missing') is True and not meta.get('error')


CAP_LIMITS = {'银行': 2000, '保险': 1000, '证券': 1000}


def screen(s, *, complete=False):
    from dividend_quality import YIELD_FLOOR
    failed = []
    missing = []
    limit = CAP_LIMITS.get(s['sector'], 500)
    strict = s['sector'] in CAP_LIMITS
    rules = [('div_yield', YIELD_FLOOR, '年度股息率低于3%', '年度股息率'),
             ('market', limit, f"总市值{'未超过' if strict else '低于'}{limit}亿元", '总市值')]
    if s['sector'] not in FINANCIAL:
        rules.append(('ocf_per_share',0,'TTM每股经营现金流为负','现金流'))
        rules.append(('gross',.25,'TTM毛利率低于25%','毛利率'))
    for field, cutoff, reason, label in rules:
        if not finite(s.get(field)):
            missing.append(label + '缺失')
        elif s[field] < cutoff or (field == 'market' and strict and s[field] == cutoff):
            failed.append(reason)
    if s['sector'] in FINANCIAL and (complete or 'financial_pass' in s):
        if s.get('financial_pass') is None:
            missing.append('金融风险指标待核')
        elif s['financial_pass'] is not True:
            failed.append('金融风险缓冲不足')
    if s.get('income_review'):
        failed.append('滚动及三年平均扣非均不足以覆盖年度派现')
    return failed, missing


def reasons(s, selection):
    failed, missing = screen(s,complete=True)
    if s.get('publication_hold'):
        failed.append(s['publication_hold'])
    if s.get('price_status') == '估值缺失' or s.get('val_partial'):
        failed.append('估值不完整')
    if not finite(s.get('factor13')) or s.get('dividend_quality_label') not in ('达标','未达标'):
        missing.append('红利质量证据不足')
    if not finite(s.get('score')) or s['score'] < selection['min_score']:
        failed.append(f"综合分低于{selection['min_score']}分")
    return failed + missing


def reconcile(s, external, official, day):
    """独立总股本/总市值核对。以本地报表反推外部倍数的隐含分母来检查口径。"""
    code = s['code']
    e = external.get('rows', {}).get(code, {})
    notes, errors = {}, list(s.get('multiple_issues',[]))
    if code in external.get('quote_errors',{}):
        errors.append(external['quote_errors'][code])
    if s.get('quote_hold'):
        errors.append(s['quote_hold'])
    if not finite(s.get('parent')):
        errors.append('TTM归母净利润缺失')
    elif s['parent'] <= 0:
        errors.append('TTM归母净利润为负' if s['parent'] < 0 else 'TTM归母净利润为零')
    for k in ('pe','pb'):
        if finite(s.get(k)) and s[k] <= 0:
            errors.append(k.upper()+'非正')
    if (external.get('asof') != day or e.get('SECUCODE') != code or str(e.get('TRADE_DATE'))[:10] != day
            or official.get('asof') != day or not s['period'] <= s['notice'] <= day):
        return {}, '，'.join(errors+['独立行情缺失、报告披露或交易日错期'])
    def check(label, local, peer, tolerance, floor=0):
        valid = all(finite(v) and v > 0 for v in (local, peer))
        gap = (local-peer)/peer if valid else None
        notes[label] = dict(local=local, external=peer, gap=gap, tolerance=tolerance)
        if not valid or abs(local-peer) > max(floor, tolerance*peer):
            errors.append(label + (f'偏差{gap:+.3%}' if valid else '缺少可比值'))
    report = e.get('disclosure') or {}
    if (report.get('SECURITY_CODE') != code[:6] or str(report.get('REPORTDATE'))[:10] != s['period']
            or not s['period'] <= str(report.get('NOTICE_DATE'))[:10] <= day):
        errors.append('同日已披露财报期不一致，无法比较估值倍数')
    elif s.get('q3ths') is not None:
        amount = report.get('PARENT_NETPROFIT')
        if not finite(amount) or not math.isclose(s['q3ths']*1e8, amount, rel_tol=.001, abs_tol=1):
            errors.append('累计归母与外部财报口径不一致')
    ths = external.get('ths_shares',{}).get(code)
    if ths and ths['effective'] <= day:
        check('同花顺生效股本',s['shares']*1e8,ths['shares'],.0005,1)
    check('收盘价', s['price'], e.get('CLOSE_PRICE'), 0, .005)
    check('总股本', s['shares']*1e8, e.get('TOTAL_SHARES'), .0005, 1)
    check('总市值', s['price']*s['shares']*1e8, e.get('TOTAL_MARKET_CAP'), .0005)
    check('市值恒等式', s['market'], s['price']*s['shares'], 1e-10)
    if errors:
        return notes, '，'.join(errors)
    for k, name, column, base in [('pe','PE TTM','PE_TTM',s['pe_denominator'] if s.get('pe_denominator') is not None else s.get('parent')),
                                  ('pb','PB MRQ','PB_MRQ',(s.get('bps') or 0)*s['shares'])]:
        meta = (official['stocks'].get(code) or {}).get(k) or {}
        primary, peer = meta.get('value'), e.get(column)
        extension = meta.get('extension') or {}
        change = extension.get('share_change') if k == 'pb' else None
        if change is not None:
            # 调整只用于同花顺续算点。财报切换、股本证据过期或缺失时不能据此发布。
            if (not extension.get('extended') or not ths or not isinstance(change, dict)
                    or change.get('period') != s['period']
                    or not s['period'] < change.get('effective', '') <= ths['effective'] <= day
                    or change.get('after') != ths['shares']
                    or not all(finite(v) and v > 0 for v in (change.get('before'), change.get('after'),
                        extension.get('official_last_value'), extension.get('price_ratio'), primary))
                    or not math.isclose(primary, extension['official_last_value'] * extension['price_ratio']
                                        * change['after'] / change['before'], rel_tol=1e-10)):
                errors.append('PB MRQ股本续算证据不一致')
            else:
                notes['PB MRQ股本续算'] = dict(change, anchor=extension['official_last_date'],
                    original=extension['official_last_value'], value=primary)
        fallback = k == 'pe' and primary_missing(meta)
        if fallback:
            if not s.get('pe_fallback') or s.get('pe_pos') is not None:
                errors.append('PE来源或分位标记异常')
            primary = s.get('em_pe')
            notes['PE替代'] = dict(source='东方财富', date=day, reason='同花顺PE缺失',value=primary)
        else:
            if meta.get('sample_end') != day:
                errors.append(name+'同花顺错期')
            check(name+'同花顺/东财', primary, peer, VALUATION_GAP_LIMIT)
        if k=='pe' and fallback != bool(s.get('pe_fallback')):
            errors.append('PE采用来源与底稿不符')
        check(name+'辅助序列', s.get('em_'+k), peer, .0005)
        if finite(base) and base > 0:
            local = s['market']/base
            check(name+'报表还原', local, peer, VALUATION_GAP_LIMIT)
            check(name+'同花顺/报表还原', primary, local, VALUATION_GAP_LIMIT)
            notes[name+'报表还原'].update(period=s['period'], denominator=base,
                implied=(e['TOTAL_MARKET_CAP']/1e8/peer if finite(peer) and peer and e.get('TOTAL_MARKET_CAP') else None),
                basis=('同花顺滚动归母，经营分析另用原报单季' if s.get('pe_denominator') else '滚动归母净利润') if k=='pe' else '归母净资产扣其他权益工具')
            if not errors and (not finite(s.get(k)) or not math.isclose(s[k],primary,rel_tol=1e-10)):
                errors.append(name+'发布值偏离采用来源')
        elif k=='pb' or (finite(peer) and peer>0):
            errors.append(name+'分母不可比')
    return notes, '，'.join(errors)


def verify_market(data, *, attach=False):
    external = json.loads((DATA/'独立行情核对.json').read_bytes())
    official = json.loads((DATA/'同花顺估值分位.json').read_bytes())
    for s in data['stocks']:
        notes, reason = reconcile(s, external, official, data['asof'])
        if attach:
            s.update(market_checks=notes, publication_hold=reason)
            if reason and s.get('pe_fallback'):
                s['valuation_source'] = '同花顺PE缺失，东方财富同日PE仅供核对，该公司暂停估值'
        elif reason != s.get('publication_hold','') or notes != s.get('market_checks'):
            raise ValueError(f"{s['code']} 发布核对不一致 {reason or '核对底稿发生变化'}")
        elif reason and (s.get('selected') or s.get('val_central_final') is not None or s.get('rank') is not None):
            raise ValueError(f"{s['code']} 未暂停发布 {reason}")
