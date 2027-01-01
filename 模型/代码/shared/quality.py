"""分行业财务缓冲、股利覆盖与估值证据。阈值为研究条件，不代表完整监管鉴定。"""
from datetime import date
from statistics import mean
from controls import DATA, FINANCIAL, finite
import json


def broker_score(values):
    floors = [1, .08, 1, 1]
    if not isinstance(values, list) or len(values) != 4 or not all(finite(v) and v>=0 for v in values):
        return None, None
    margins = [v/f for v, f in zip(values, floors)]
    return mean(min(100, max(0, 100*(m-1))) for m in margins), min(margins) >= 1


def buffers(s, day, records):
    sector = s['sector']
    if sector not in FINANCIAL:
        return
    s['financial_pass'] = None
    if sector == '证券':
        row = records.get(s['code'], {})
        s['broker_ratios'] = None
        s['factor2'] = None
        if row.get('period') == s.get('period') and row.get('period') and row['period'] <= row['notice'] <= day:
            s['broker_ratios'] = row['ratios']
            s['factor2'], s['financial_pass'] = broker_score(row['ratios'])
    elif sector == '银行':
        a,b,c = (s.get(k) for k in ('capital','npl','provision'))
        if all(map(finite, (a,b,c))):
            s['financial_pass'] = a >= .08 and 0 <= b <= .02 and c >= 1.5
    else:
        a,b = s.get('f2_solvency'),s.get('f2_group_solvency')
        stamp = s.get('f2_solvency_date')
        point = records.get(s['code'],{})
        core = point.get('core') if (point.get('period')==stamp==s.get('f2_group_date')
                and point.get('entity')==s.get('f2_solvency_entity') and point.get('available','9999')<=day) else None
        s['core_solvency'] = core
        if finite(core) and stamp and 0 <= (date.fromisoformat(day)-date.fromisoformat(stamp)).days <= 366 and all(map(finite,(a,b))):
            s['financial_pass'] = min(a,b) >= 1.5 and core>=1.0


def grade(s, day, latest):
    cash, profit, normal = (s.get(k) for k in ('div_cash','adj','adj3annual'))
    flags = []
    s['income_review'] = False
    s['div_comparable'] = s.get('div_year') is not None and s['div_year']==latest
    if finite(cash) and cash>0:
        if finite(profit) and profit < cash:
            flags.append('滚动扣非不足以覆盖派现')
        if finite(normal) and normal < cash:
            flags.append('三年平均扣非不足以覆盖派现')
        s['income_review'] = len(flags)==2
        if s['sector'] not in FINANCIAL and finite(s.get('fcf')) and s['fcf'] < cash:
            flags.append('自由现金流低于派现，复核资本开支与融资')
        if finite(s.get('div_cash_3y')) and cash > 1.5*s['div_cash_3y']:
            flags.append('超三年均额五成，核查特别派息')
        if finite(s.get('div_profit')) and finite(profit) and profit < .7*s['div_profit']:
            flags.append('滚动扣非较分红财年归母低三成以上')
    end = s.get('div_year')
    plans = s.get('div_proposals')
    for item in plans or []:
        flags.append(f"{item['period']}待实施 {item['plan']} 总额{item['amount']}")
    if not end:
        status = '证据待核'
    elif end < int(day[:4])-1:
        status = '上期沿用，末期分配或年报待核'
    else:
        status = '已结转'
    s['fiscal_status'] = status
    if status != '已结转':
        flags.append(status)
    if not s['div_comparable']:
        flags.append('分红财年不同步或待核')
    s['income_flags'] = flags
    lo,mid,hi = (s.get(k) for k in ('val_stress','val_central','val_recovery'))
    reasons = []
    if s.get('val_partial') or s.get('publication_hold') or not all(map(finite,(lo,mid,hi))) or mid<=0:
        reasons.append('情景不完整或中性价值非正')
    elif hi-lo > mid:
        reasons.append('情景跨度超过中性价')
    if s['sector']=='高速公路':
        reasons.append('路段成本与资产分摊含估计')
    if s.get('valuation_review_hold') or s.get('pe_fallback'):
        reasons.append('倍数替代或估值复核')
    if s.get('notice') and (date.fromisoformat(day)-date.fromisoformat(s['notice'])).days>185:
        reasons.append('披露超过半年')
    if s.get('financial_pass',True) is not True:
        reasons.append('金融缓冲未通过或待核')
    s['valuation_confidence'] = '有限' if reasons else '常规'
    s['confidence_reasons'] = reasons


def prepare(data):
    records = json.loads((DATA/'券商风险指标.json').read_text(encoding='utf8'))
    records.update(json.loads((DATA/'寿险核心偿付能力.json').read_text(encoding='utf8')))
    for stock in data['stocks']:
        buffers(stock,data['asof'],records)
    return max((s.get('div_year') or 0 for s in data['stocks']), default=0)
