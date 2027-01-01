"""Convert comparable financial anchors into industry valuation scenarios."""

import argparse
import json
import sys
from datetime import date
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
SHARED = Path(__file__).resolve().parent
for _path in (SHARED, CODE):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from registry import apply_score_rules, for_sector, validate_profiles
from common import positive
from valuation_engines import cases_for, prepare
from diagnostics import attach_inputs as attach_diagnostic_inputs, build as build_diagnostics, company_notes as diagnostic_notes, load_inputs as load_diagnostic_inputs, replace_company_note


PROFILES = Path(__file__).resolve().parents[2] / '数据/行业估值方法.json'
YEARS = 5
MOAT_KEYS = ('intangible', 'switching', 'network', 'cost')


def attach_moat_inputs(data):
    """四维原始分与线索来自独立研究底稿，模型快照仅保存计算结果。"""
    source = json.loads(PROFILES.with_name('护城河评分底稿.json').read_bytes())
    rows = source['companies']
    weight = source['generic_moat_multiplier']
    if type(weight) not in (int,float) or not 0 <= weight <= 1:
        raise ValueError('护城河证据收缩比例无效')
    data['review_policy']['generic_moat_multiplier'] = weight
    data['company_evidence'] = {}
    for stock in data['stocks']:
        code = stock['code']
        row = rows.get(code, {})
        scores = row.get('scores', {})
        if (row.get('name') != stock['name'] or set(scores) != set(MOAT_KEYS)
                or any(type(x) not in (int,float) or not 0 <= x <= 100 for x in scores.values())):
            raise ValueError(f'{code} 护城河公司、维度或原始分不符')
        stock['moat_scores'] = [scores[key] for key in MOAT_KEYS]
        if row.get('clues'):
            data['company_evidence'][code] = [row['clues'].get(key, '') for key in MOAT_KEYS]


def apply_moat_factors(stock, entry, verified_codes, generic_multiplier):
    """按年报证据口径写入四维护城河因子，与工作簿的收缩规则一致。

    有公司分项证据时使用原始分；没有证据的维度先向 50 中性分收缩，避免
    把尚未核实的护城河直接计入高分。entry 为同一年报证据中的单家公司记录。
    """
    evidence = []
    clues = verified_codes.get(stock['code'], []) if isinstance(verified_codes, dict) else []
    for i, key in enumerate(MOAT_KEYS):
        detail = (entry or {}).get('dimensions', {}).get(key)
        if not detail and entry and entry.get('dimension') == i:
            detail = entry
        clue = clues[i] if len(clues) > i else ''
        linked = (detail and detail.get('url') and detail.get('fact') and detail.get('period')
                  and detail['period'] <= stock.get('period',''))
        if linked:
            grade = detail.get('grade', 'A' if detail.get('supported') else 'B')
            if grade not in ('A','B','C','D'):
                raise ValueError(f"{stock['code']} {key} 证据等级无效")
            if 'grade' in detail and (detail['period'] != entry.get('period') or not detail.get('locator')
                    or type(detail.get('page')) is not int or detail['page']<=0
                    or detail['url'] != f"{entry['url']}#page={detail['page']}"):
                raise ValueError(f"{stock['code']} {key} 证据页或来源错误")
        else:
            grade = 'C' if clue else 'D'
        weight = {'A':1.0,'B':generic_multiplier,'C':generic_multiplier/2,'D':0.0}[grade]
        value = stock['moat_scores'][i]
        adjusted = 50 + weight*(value-50)
        stock[f'factor{9+i}'] = adjusted
        evidence.append(dict(dimension=key, grade=grade, weight=weight, raw=value, score=adjusted,
            fact=detail['fact'] if linked else clue, url=detail.get('url') if linked else None,
            period=detail.get('period') if linked else None, page=detail.get('page') if linked else None,
            locator=detail.get('locator') if linked else None))
    stock['moat_dimensions'] = evidence


def attach_insurance_ev(data, ev=None):
    """Attach disclosed embedded value (亿元) and per-share EV for life insurers."""
    if ev is None:
        ev = json.loads(PROFILES.with_name('保险内含价值.json').read_text(encoding='utf-8'))
    for stock in data['stocks']:
        row = ev.get(stock['code'])
        if row and row['period'] <= stock['period'] and positive(stock['shares']):
            stock['ev_period'] = row['period']
            stock['ev_amount'] = row['amount']
            stock['ev_per_share'] = row['amount'] / stock['shares']
        else:
            stock.pop('ev_period', None)
            stock.pop('ev_amount', None)
            stock.pop('ev_per_share', None)
    return ev


def run_cases(stock, profile, parameters, asof, conflict_review=False):
    stock.update(valuation_review_hold=False, valuation_disagreement=False,
                 terminal_share_lo=None, terminal_share_hi=None,
                 terminal_share_equity_lo=None, terminal_share_equity_hi=None)
    forecast = stock.get('forecast_inputs')
    if forecast:
        method=forecast['method']
        partial=bool(forecast.get('partial'))
        stock.update(val_start=forecast.get('begin'),val_normal=forecast.get('anchor'),val_term=None,
                     val_partial=partial, val_note=forecast.get('note','财务资料不足'),
                     valuation_review_url=forecast.get('source',stock.get('valuation_review_url')))
        if stock.get('cash_parent_share') is not None:
            stock['val_note']+='。合并现金项按归母占比估算'
        return review_flags(stock, cases_for(stock,profile,parameters))
    model = for_sector(stock['sector'])
    if model.sector == '高速公路':
        return review_flags(stock, model.scenarios(stock, profile, parameters, asof))
    start, normal, core_term, note = model.inputs(stock, profile, asof, conflict_review)
    # 控制显式期向中周期收敛速度，末年到达给定目标。不同于永久改变终值。
    path = None
    if stock['sector'] == '电力':
        path = {'核电':[.06,.18,.40,.70,1], '火电':[.40,.67,.84,.94,1],
                '水电':[.50,.75,.88,.96,1]}.get(stock['track'])
    elif stock['sector'] == '有色金属':
        path = [.35,.60,.80,.92,1] if stock['track'] in ('锂','钴','稀土') else [.25,.48,.69,.86,1]
    stock['cycle_progress'] = path
    if path:
        note += '。前五年向中枢收敛的进度为' + '/'.join(f'{v:.0%}' for v in path)
    if stock.get('cash_parent_share') is not None:
        note+='。合并现金项按归母占比估算'
    stock.update(val_start=start, val_normal=normal, val_term=core_term, val_note=note,val_partial=False)
    family = profile['family']
    _, low_rate, high_rate, low_growth, high_growth, *_ = parameters
    flat = profile.get("zero_growth", False)
    if flat:
        low_growth = high_growth = 0
    cases = []
    terminal_shares = []
    terminal_equity_shares = []
    if start is None or not positive(normal) or not positive(stock['shares']) or not (
            0 <= low_growth <= high_growth < low_rate <= high_rate):
        return [None] * 3
    ri_cases = []
    for position in (-1, 0, 1):
        rate = (high_rate, (low_rate + high_rate) / 2, low_rate)[position + 1]
        terminal_growth = (low_growth, (low_growth + high_growth) / 2, high_growth)[position + 1]
        adjustment = (-profile['down'], 0, profile['up'])[position + 1]
        if family == 'roy':
            book = stock['bps']
            if not positive(book):
                return [None] * 3
            target = start if flat else max(0, normal + adjustment)
            # 银行主模型用完整年度现金派息/年度归母；TTM字段保留作展示与复核。
            payout = stock.get('payout_fy') if model.sector == '银行' else stock.get('payout_proxy')
            retention = 0 if flat or payout is None else max(0, min(1, 1 - payout))
            # 标准剩余收益终值：book_end 是第五年末、也是第六年期初账面值，
            # RI6=(target-rate)*book_end，故除以 (rate-g) 后不再乘 (1+g)。
            # 永续增长对应派息率 1-g/target，并非把显式期留存率一直沿用。
            # 若出现 g<0、g>=r 或 r-g<=1 个百分点，不输出近奇点的伪精确值。
            if terminal_growth < 0 or rate - terminal_growth <= 0.01 + 1e-12:
                ri_cases.append(None)
                cases.append(None)
                continue
            book_end = book
            explicit = 0.0
            for year in range(1, YEARS + 1):
                roe = start + (target - start) * year / YEARS
                explicit += (roe - rate) * book_end / (1 + rate) ** year
                book_end *= 1 + roe * retention
            terminal = (target - rate) * book_end / (rate - terminal_growth) / (1 + rate) ** YEARS
            value = book + explicit + terminal
            ri_cases.append(max(0, value))
        else:
            scenario_growth = profile['growth'] * (.5, 1, 1.5)[position + 1]
            target = start if flat else normal * (1 + adjustment) * (1 + scenario_growth) ** YEARS
            explicit = sum((start + (target - start) * (path[year-1] if path else year/YEARS)) / (1 + rate) ** year
                           for year in range(1, YEARS + 1))
            terminal = target * (1 + terminal_growth) / (rate - terminal_growth) / (1 + rate) ** YEARS
            value = (explicit + terminal) / stock['shares']
            terminal_shares.append(terminal / (explicit + terminal) if explicit + terminal > 0 else None)
            # 通用DCF没有净债务桥或非经营资产，EV与股权口径相同。
            terminal_equity_shares.append(terminal / (explicit + terminal) if explicit + terminal > 0 else None)
        cases.append(max(0, value))
    if family == 'roy' and model.sector == '保险' and stock.get('ev_amount') and positive(stock.get('ev_per_share')):
        ev_date = stock.get('ev_period',stock['period'])
        ev_ps = stock['ev_per_share']
        layer = stock.get('nbv_layer') or {}
        if layer:
            # 质量分层只改P/EV目标倍数。增速、NBVM为同日同口径的H1评分；目标倍数的上下沿为规则带，不是统计置信区间。
            target_lo, target_mid, target_hi = (float(layer[k]) for k in ('target_pev_low', 'target_pev_mid', 'target_pev_high'))
        else:
            target_lo, target_hi = profile.get('target_pev', (.55, .95))
            target_mid = (target_lo + target_hi) / 2
        cases = [max(0, ev_ps * target_lo), max(0, ev_ps * target_mid), max(0, ev_ps * target_hi)]
        if ri_cases[0] is None or ri_cases[2] is None:
            stock['val_ri_lo'] = stock['val_ri_hi'] = None
            stock['val_note'] = (f'P/EV 法：目标 P/EV {target_lo:.2f}–{target_hi:.2f} 倍 × {ev_date} 内含价值；'
                                 '剩余收益在给定长期增长假设下无有限交叉值，不参与计分')
        else:
            stock['val_ri_lo'], stock['val_ri_hi'] = ri_cases[0], ri_cases[2]
            # val_start/val_normal 保留 ROE 与 ROE 锚，作为剩余收益交叉与 Excel 公式输入；
            # P/EV 三情景由本函数返回，写入 val_stress/val_central/val_recovery 与 fair 区间。
            if layer:
                stock['val_note'] = (f"P/EV 法：NBV增速×NBVM两因子评分{layer.get('tier')}（{layer.get('score')}/4），目标P/EV {target_lo:.2f}/{target_mid:.2f}/{target_hi:.2f}倍 × {ev_date} EV；"
                                     f"NBVM口径：{layer.get('nbvm_basis','')} 评分带为目标中值±0.05倍，是透明规则不是统计置信区间；"
                                     f"EV以披露期为准，未加计至{asof}的时间价值。"
                                     f"剩余收益 {ri_cases[0]:.2f}–{ri_cases[2]:.2f} 元仅为交叉，不参与计分")
            else:
                stock['val_note'] = (f'P/EV 法：目标 P/EV {target_lo:.2f}–{target_hi:.2f} 倍 × {ev_date} 内含价值；'
                                     f'未加载质量分层，采用统一区间；不对披露日与估值日之间的时间价值作推算；'
                                     f'剩余收益 {ri_cases[0]:.2f}–{ri_cases[2]:.2f} 元为交叉，不参与计分')
    if family == 'roy' and None in cases:
        return [None] * 3
    if family == 'roy' and model.sector == '银行':
        stock['val_note'] += '。银行主模型留存增长采用完整年度分红／年度归母的payout；年度股息率按同一报告年度派现总额除以当前总市值'
    if forecast and forecast['method']=='owner_cycle':
        stock['val_note'] += '。提示：显式期按三年审慎收敛到中周期，非券商一致预测；应补5至8年路径、海外及产品组合敏感性，不得把单点中心值当作目标价。'
    if terminal_shares:
        # 仅作诊断：lo 为中性情景、hi 为修复情景的终值占比（字段名沿用历史命名）。
        stock['terminal_share_lo'], stock['terminal_share_hi'] = terminal_shares[1:]
        stock['terminal_share_equity_lo'], stock['terminal_share_equity_hi'] = terminal_equity_shares[1:]
    return review_flags(stock, cases)


def review_flags(stock, cases):
    """Warn on valuation disagreement without erasing a model price.

    All three cases are kept even when the market trades above the central or
    recovery value. A price above 1.5x central lowers the valuation factor
    naturally and is disclosed as disagreement. A zero/negative central case
    is retained as the minimum case (0) with a warning; it is no longer a
    reason to mark a listed company as unvalued or to neutralise its score.
    """
    stock['valuation_review_hold'] = False
    stock['valuation_disagreement'] = False
    if not cases or any(value is None for value in cases):
        return cases
    price = stock.get('price')
    central = cases[1]
    note = str(stock.get('val_note') or '').rstrip('。')
    if central <= 0:
        stock['valuation_disagreement'] = True
        stock['val_note'] = (note + '。' if note else '') + (
            '模型中性情景股权价值为0或负，按最低情景0元保留并提示估值分歧；'
            '低估值分反映正常化盈利不足以覆盖净债务的风险，不标为估值缺失。')
    elif positive(price) and positive(central) and price >= 1.5 * central:
        stock['valuation_disagreement'] = True
        stock['val_note'] = (note + '。' if note else '') + (
            f'提示：现价为中性估值的 {price / central:.1f} 倍，估值分歧较大；'
            '低估值分反映正常化盈利和资本回报假设的差异，请结合区间与情景判断。')
    return cases

def price_model(data, profiles, cache):
    """从已组装的三表、行业配置和独立研究证据构造正式评分，诊断留在主流程。"""
    from refresh_prices import ago, update_prices_and_scores
    validate_profiles(profiles)
    ev = json.loads(PROFILES.with_name('保险内含价值.json').read_text(encoding='utf-8'))
    attach_insurance_ev(data, ev)
    diagnostic_inputs = load_diagnostic_inputs()
    attach_diagnostic_inputs(data, diagnostic_inputs)
    data.update(industry_valuation=profiles, insurance_ev=ev)
    apply_score_rules(data)
    data['special_valuation']=json.loads(PROFILES.with_name('专项估值假设.json').read_text(encoding='utf-8'))
    data['conflict_revision']=json.loads(PROFILES.with_name('估值冲突修正.json').read_text(encoding='utf-8'))
    from audit import cash_quality, refresh_leaders
    data['audit_revision']=True
    evidence=json.loads(PROFILES.with_name('公司护城河年报证据.json').read_text(encoding='utf8'))
    from assemble_model import manifest_rows, notices_by_code
    notices = notices_by_code(manifest_rows())
    attach_moat_inputs(data)
    generic_multiplier=data['review_policy']['generic_moat_multiplier']
    verified_codes=data.get('company_evidence',{})
    for stock in data['stocks']:
        entry=evidence.get(stock['code'])
        if entry:
            row = notices[stock['code']].get(entry.get('period'), {})
            if (not row or entry.get('notice') != row.get('披露日期') or entry['name'] != stock['name'] or entry['period'] > stock['period'] or not entry['period'] <= row['披露日期'] <= data['asof']
                    or row['来源'] != entry['url'].split('#')[0]):
                entry = None
        if entry:
            stock['moat_report']=dict(entry,path=row['文件'].replace('\\','/'))
            stock['moat_evidence_type']='公司年报分项证据'
        else:
            stock.pop('moat_report',None)
            stock['moat_evidence_type']='无截止日可用证据，取中性分'
        apply_moat_factors(stock, entry, verified_codes, generic_multiplier)
    prepare(data,cache)
    cash_quality(data,cache)
    from collect_leaders import from_model
    data['leaders'] = from_model(data,cache,notices)
    reference = next(iter(data['leaders'].values()))
    period = reference['period']
    data['periods']['leader_ttm']=period
    data['leader_policy'] = dict(multiple=3,bonus=3,metric='扣非净利润',unit='亿元',
        tiers=[[3,1],[5,2],[7,3]],period=period,anchor=reference['anchor'],
        period_label=(period or '无可比期间')+' 年初至期末累计，未年化',
        scope='按同花顺 F10 行业对比可见成员，取已披露年报或中报的上一期累计扣非净利润')
    refresh_leaders(data)
    for factor, factor_id in zip(data['factors'],data['factor_ids']):
        if factor_id==13:
            factor[2]=factor[2].replace('（2021–2025）','（按公司已披露与实施分配情况结转）')
        if factor_id==2:
            factor[2]='非金融看三年合并经营现金／合并净利及 FCF 正值率。银行看资本、不良及拨备，保险看寿险偿付率；证券按风险覆盖、资本杠杆、流动性覆盖、净稳定资金相对缓冲等权计分。'
        if factor_id==6:
            factor[2]='基本面中性估值与收盘对比。行业历史倍数仅供参考；真龙头核验只加计分，不改变中性估值。'
    chosen = update_prices_and_scores(data, ago(date.fromisoformat(data['asof']), 5).isoformat())
    return chosen, diagnostic_inputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--profiles', type=Path, default=PROFILES)
    parser.add_argument('--cache',type=Path,default=PROFILES.parents[2]/'采集/数据/采集缓存/finance/ths')
    args = parser.parse_args()
    if args.output.resolve()==args.snapshot.resolve():
        parser.error('保留输入快照，输出至新文件')
    data = json.loads(args.snapshot.read_text(encoding='utf-8'))
    assert data.get('review_policy'), '需要含 review_policy 的模型快照'
    profiles = json.loads(args.profiles.read_text(encoding='utf-8'))
    chosen, diagnostic_inputs = price_model(data,profiles,args.cache)
    diagnostics = build_diagnostics(data, profiles, diagnostic_inputs,cache=args.cache)
    data['diagnostics'] = diagnostics
    by_code = {s['code']: s for s in data['stocks']}
    for code, text in diagnostic_notes(diagnostics).items():
        s = by_code[code]
        s['val_note'] = replace_company_note(s.get('val_note'), text)
    args.output.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    print(f'Updated {len(data["stocks"])} companies and {len(profiles)} industries, selected {len(chosen)}.')


if __name__ == '__main__':
    main()
