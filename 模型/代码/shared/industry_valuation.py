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
from common import annuity, positive
from valuation_engines import cases_for, prepare
from diagnostics import attach_inputs as attach_diagnostic_inputs, build as build_diagnostics, company_notes as diagnostic_notes, load_inputs as load_diagnostic_inputs, replace_company_note


PROFILES = Path(__file__).resolve().parents[2] / '数据/行业估值方法.json'
YEARS = 5
MOAT_KEYS = ('intangible', 'switching', 'network', 'cost')


def apply_moat_factors(stock, entry, verified_codes, generic_multiplier):
    """按年报证据口径写入四维护城河因子，与工作簿的收缩规则一致。

    有公司分项证据时使用原始分；没有证据的维度先向 50 中性分收缩，避免
    把尚未核实的护城河直接计入高分。entry 为同一年报证据中的单家公司记录。
    """
    supported = bool(entry and entry.get('supported'))
    dimension = entry.get('dimension') if supported else None
    raw = stock['moat_scores']
    for index, _key in enumerate(MOAT_KEYS):
        value = raw[index]
        company_evidence = stock['code'] in verified_codes
        dimension_evidence = supported and dimension == index
        if generic_multiplier is not None and not (company_evidence or dimension_evidence):
            value = 50 + generic_multiplier * (value - 50)
        stock[f'factor{9 + index}'] = value


def attach_insurance_ev(data, ev=None):
    """Attach 2026H1 embedded value (亿元) and per-share EV for life insurers."""
    if ev is None:
        ev = json.loads(PROFILES.with_name('保险内含价值.json').read_text(encoding='utf-8'))
    for stock in data['stocks']:
        row = ev.get(stock['code'])
        if row and positive(stock['shares']):
            stock['ev_amount'] = row['amount']
            stock['ev_per_share'] = row['amount'] / stock['shares']
        else:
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
        product_breakdown=method=='pharma_segments'
        partial=(product_breakdown and not forecast.get('pipeline_peak')) or bool(forecast.get('partial'))
        stock.update(val_start=forecast.get('innov_sales') if product_breakdown else forecast.get('begin'),
                     val_normal=forecast.get('generic_sales') if product_breakdown else forecast.get('anchor'),val_term=None,
                     val_partial=partial,
                     val_note=('已上市产品及授权之外，加入单独披露参数的未上市项目组合 rNPV。'+forecast.get('note','') if product_breakdown and not partial
                               else '已上市产品、可确认授权和现金的部分估值；尚未量化未上市管线' if product_breakdown
                               else forecast.get('note','管线、持续盈利或财务资料待核对')),
                     valuation_review_url=forecast.get('source',stock.get('valuation_review_url')))
        if stock.get('cash_parent_share') is not None:
            stock['val_note']+='。合并现金项按归母占比估算'
        return review_flags(stock, cases_for(stock,profile,parameters))
    model = for_sector(stock['sector'])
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
            target = max(0, normal + adjustment)
            # 银行主模型用完整年度现金派息/年度归母；TTM字段保留作展示与复核。
            payout = stock.get('payout_fy2025') if model.sector == '银行' else stock.get('payout_proxy')
            retention = 0 if payout is None else max(0, min(1, 1 - payout))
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
        elif family == 'toll':
            core_share = profile.get('core_share', model.core_share if model.core_share is not None else .45)
            value = normal * (1 + adjustment) / stock['shares'] * (
                core_share * annuity(rate, terminal_growth, core_term) +
                (1 - core_share) * annuity(rate, terminal_growth, profile['horizon']))
        else:
            scenario_growth = profile['growth'] * (.5, 1, 1.5)[position + 1]
            target = normal * (1 + adjustment) * (1 + scenario_growth) ** YEARS
            explicit = sum((start + (target - start) * (path[year-1] if path else year/YEARS)) / (1 + rate) ** year
                           for year in range(1, YEARS + 1))
            terminal = target * (1 + terminal_growth) / (rate - terminal_growth) / (1 + rate) ** YEARS
            value = (explicit + terminal) / stock['shares']
            terminal_shares.append(terminal / (explicit + terminal) if explicit + terminal > 0 else None)
            # 通用DCF没有净债务桥或非经营资产，EV与股权口径相同。
            terminal_equity_shares.append(terminal / (explicit + terminal) if explicit + terminal > 0 else None)
        cases.append(max(0, value))
    if family == 'roy' and model.sector == '保险' and stock.get('ev_amount') and positive(stock.get('ev_per_share')):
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
            stock['val_note'] = (f'P/EV 法：目标 P/EV {target_lo:.2f}–{target_hi:.2f} 倍 × 2026H1 内含价值；'
                                 '剩余收益在给定长期增长假设下无有限交叉值，不参与计分')
        else:
            stock['val_ri_lo'], stock['val_ri_hi'] = ri_cases[0], ri_cases[2]
            # val_start/val_normal 保留 ROE 与 ROE 锚，作为剩余收益交叉与 Excel 公式输入；
            # P/EV 三情景由本函数返回，写入 val_stress/val_central/val_recovery 与 fair 区间。
            if layer:
                stock['val_note'] = (f"P/EV 法：NBV增速×NBVM两因子评分{layer.get('tier')}（{layer.get('score')}/4），目标P/EV {target_lo:.2f}/{target_mid:.2f}/{target_hi:.2f}倍 × 2026H1 EV；"
                                     f"NBVM口径：{layer.get('nbvm_basis','')} 评分带为目标中值±0.05倍，是透明规则不是统计置信区间；"
                                     f"EV停在6月30日，未加至{date.fromisoformat(asof).month}月{date.fromisoformat(asof).day}日的时间价值；Q3最新NBV减速/分化见专项复核；"
                                     f"剩余收益 {ri_cases[0]:.2f}–{ri_cases[2]:.2f} 元仅为交叉，不参与计分")
            else:
                stock['val_note'] = (f'P/EV 法：目标 P/EV {target_lo:.2f}–{target_hi:.2f} 倍 × 2026H1 内含价值；'
                                     f'未加载质量分层，采用统一区间；H1至年末的时间价值偏保守；'
                                     f'剩余收益 {ri_cases[0]:.2f}–{ri_cases[2]:.2f} 元为交叉，不参与计分')
    if family == 'roy' and None in cases:
        return [None] * 3
    if family == 'roy' and model.sector == '银行':
        stock['val_note'] += '。银行主模型留存增长采用2025年度现金DPS／年度归母的payout；TTM股息率仍是近12月已除息展示口径'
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

def main():
    from refresh_prices import ago, update_prices_and_scores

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
    generic_multiplier=data.get('review_policy',{}).get('generic_moat_multiplier')
    verified_codes=data.get('company_evidence',{})
    for stock in data['stocks']:
        entry=evidence.get(stock['code'])
        if entry:
            stock['moat_report']=entry
            stock['moat_evidence_type']='公司年报分项证据'
        apply_moat_factors(stock, entry, verified_codes, generic_multiplier)
    prepare(data,args.cache)
    cash_quality(data,args.cache)
    refresh_leaders(data)
    for factor, factor_id in zip(data['factors'],data['factor_ids']):
        if factor_id==2:
            factor[2]='非金融看三年合并经营现金／合并净利及 FCF 正值率。银行看资本、不良及拨备，保险看寿险偿付率；证券经营现金流受客户资金与自营交易影响，按中性 50 计。'
        if factor_id==6:
            factor[2]='基本面中性估值与收盘对比。行业历史倍数仅供参考；真龙头核验只加计分，不改变中性估值。'
    chosen = update_prices_and_scores(data, ago(date.fromisoformat(data['asof']), 5).isoformat())
    diagnostics = build_diagnostics(data, profiles, diagnostic_inputs)
    data['diagnostics'] = diagnostics
    by_code = {s['code']: s for s in data['stocks']}
    for code, text in diagnostic_notes(diagnostics).items():
        s = by_code[code]
        s['val_note'] = replace_company_note(s.get('val_note'), text)
    args.output.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    print(f'Updated {len(data["stocks"])} companies and {len(profiles)} industries, selected {len(chosen)}.')


if __name__ == '__main__':
    main()
