"""Convert comparable financial anchors into industry valuation scenarios."""

import argparse
import json
from datetime import date
from pathlib import Path

from industry_models import apply_score_rules, for_sector, validate_profiles
from industry_models.common import annuity, positive
from valuation_engines import cases_for, prepare


VERSION = '2026-12-18.1'
PROFILES = Path(__file__).resolve().parent.parent / '数据/行业估值方法.json'
YEARS = 5


def attach_insurance_ev(data, ev=None):
    """Attach 2026H1 embedded value (亿元) and per-share EV for life insurers."""
    if ev is None:
        ev = json.loads(PROFILES.with_name('保险内含价值-2026H1.json').read_text(encoding='utf-8'))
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
    forecast = stock.get('forecast_inputs')
    if forecast:
        method=forecast['method']
        product_breakdown=method=='pharma_segments'
        partial=(product_breakdown and not forecast.get('pipeline_peak')) or bool(forecast.get('partial'))
        stock.update(val_start=forecast.get('innov_sales') if product_breakdown else forecast.get('begin'),
                     val_normal=forecast.get('generic_sales') if product_breakdown else forecast.get('anchor'),val_term=None,
                     val_partial=partial,
                     val_note=('已上市产品及授权之外，加入单独披露参数的未上市项目组合 rNPV' if product_breakdown and not partial
                               else '已上市产品、可确认授权和现金的部分估值；尚未量化未上市管线' if product_breakdown
                               else forecast.get('note','管线、持续盈利或财务资料待核对')),
                     valuation_review_url=forecast.get('source',stock.get('valuation_review_url')))
        if stock.get('cash_parent_share') is not None:
            stock['val_note']+='。合并现金项按归母占比估算'
        return review_flags(stock, cases_for(stock,profile,parameters))
    model = for_sector(stock['sector'])
    start, normal, core_term, note = model.inputs(stock, profile, asof, conflict_review)
    if stock.get('cash_parent_share') is not None:
        note+='。合并现金项按归母占比估算'
    stock.update(val_start=start, val_normal=normal, val_term=core_term, val_note=note,val_partial=False)
    family = profile['family']
    _, low_rate, high_rate, low_growth, high_growth, *_ = parameters
    cases = []
    terminal_shares = []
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
            # 账面价值按可持续留存增长，而非外生永续增长率：B_t = B_0*(1+b)^t。
            # 银行/保险 ROE 高于 r 且派息率约三成时，若只按 g=2% 增长账面，
            # 会系统性低估留存复利（剩余收益的价值驱动被漏掉）。
            payout = stock.get('payout_proxy')
            retention = 0 if payout is None else max(0, min(1, 1 - payout))
            book_growth = max(terminal_growth, min(.20, target * retention))
            explicit = sum((start + (target - start) * year / YEARS - rate) * book
                           * (1 + book_growth) ** (year - 1) / (1 + rate) ** year
                           for year in range(1, YEARS + 1))
            book_end = book * (1 + book_growth) ** YEARS
            terminal = (target - rate) * book_end / (rate - terminal_growth) / (1 + rate) ** YEARS
            value = book + explicit + terminal
            ri_cases.append(max(0, value))
        elif family == 'toll':
            core_share = profile.get('core_share', model.core_share if model.core_share is not None else .45)
            value = normal * (1 + adjustment) / stock['shares'] * (
                core_share * annuity(rate, terminal_growth, core_term) +
                (1 - core_share) * annuity(rate, terminal_growth, profile['horizon']))
        else:
            expansion = profile['growth'] * (.5, 1, 1.5)[position + 1]
            target = normal * (1 + adjustment) * (1 + expansion) ** YEARS
            explicit = sum((start + (target - start) * year / YEARS) / (1 + rate) ** year
                           for year in range(1, YEARS + 1))
            terminal = target * (1 + terminal_growth) / (rate - terminal_growth) / (1 + rate) ** YEARS
            value = (explicit + terminal) / stock['shares']
            terminal_shares.append(terminal / (explicit + terminal) if explicit + terminal > 0 else None)
        cases.append(max(0, value))
    if family == 'roy' and model.sector == '保险' and stock.get('ev_amount') and positive(stock.get('ev_per_share')):
        target_lo, target_hi = profile.get('target_pev', (.55, .95))
        target_mid = (target_lo + target_hi) / 2
        ev_ps = stock['ev_per_share']
        cases = [max(0, ev_ps * target_lo), max(0, ev_ps * target_mid), max(0, ev_ps * target_hi)]
        stock['val_ri_lo'], stock['val_ri_hi'] = ri_cases[0], ri_cases[2]
        # val_start/val_normal 保留 ROE 与 ROE 锚，作为剩余收益交叉与 Excel 公式输入；
        # P/EV 三情景由本函数返回，写入 val_stress/val_central/val_recovery 与 fair 区间。
        stock['val_note'] = (f'P/EV 法：目标 P/EV {target_lo:.2f}–{target_hi:.2f} 倍 × 2026H1 内含价值；'
                             f'剩余收益 {ri_cases[0]:.2f}–{ri_cases[2]:.2f} 元为交叉，不参与计分')
    if terminal_shares:
        stock['terminal_share_lo'], stock['terminal_share_hi'] = terminal_shares[1:]
    return review_flags(stock, cases)


def review_flags(stock, cases):
    """Flag valuation disagreement too large to treat a point estimate as usable.

    - equity value <= 0: the FCFF/RI bridge wipes out equity; this is not an
      intrinsic value of zero, it means the capital structure/forecast inputs
      make the model non-binding.
    - price >= 2x the most optimistic model case: even the recovery scenario is
      less than half the market price. That is a disagreement about the business
      or the model, not a "50% overvalued" signal; a 0-100 valuation factor would
      read it as "extremely overvalued" with false precision.
    In both cases mark the name as review-only (val_partial=True, so it is not
    priced or selected) and leave factor6 at neutral 50 via refresh_prices.
    Flags are reset first so re-running on an existing snapshot never carries
    over a stale hold/disagreement from the previous round.
    """
    stock['valuation_review_hold'] = False
    stock['valuation_disagreement'] = False
    if not cases or any(value is None for value in cases):
        return cases
    price = stock.get('price')
    top = max(cases)
    central = cases[1]
    if central <= 0 or (positive(price) and price >= 2 * top):
        stock['valuation_review_hold'] = True
        stock['val_partial'] = True
        ratio = price / top if positive(top) and positive(price) else None
        reason = ('模型股权价值≤0（高杠杆/资本开支或利润率假设使企业价值不足以覆盖净负债）'
                  if central <= 0 else f'市价为模型最乐观情景上限的 {ratio:.1f} 倍')
        stock['val_note'] = (stock.get('val_note', '').rstrip('。') + '。' if stock.get('val_note') else '') + (
            f'估值待复核：{reason}，估值分歧过大；按不可估值处理，估值因子中性计 50，不参与入选。')
    elif positive(price) and positive(central) and price >= 1.5 * central:
        # 未达到“不可估值”，但现价已明显高于中性估值：保留低估值分，
        # 同时提示这是估值分歧而非精确的“高估 x%”。
        stock['valuation_disagreement'] = True
        stock['val_note'] = (stock.get('val_note', '').rstrip('。') + '。' if stock.get('val_note') else '') + (
            f'提示：现价为中性估值的 {price / central:.1f} 倍，估值分歧较大；'
            '低估值分主要反映分歧，请结合正常化区间与情景假设判断。')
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
    ev = json.loads(PROFILES.with_name('保险内含价值-2026H1.json').read_text(encoding='utf-8'))
    attach_insurance_ev(data, ev)
    data.setdefault('model_version', VERSION)
    data.update(industry_valuation=profiles, insurance_ev=ev)
    apply_score_rules(data)
    data['special_valuation']=json.loads(PROFILES.with_name('专项估值假设.json').read_text(encoding='utf-8'))
    data['conflict_revision']=json.loads(PROFILES.with_name('估值冲突修正.json').read_text(encoding='utf-8'))
    from audit import cash_quality, refresh_leaders
    data['audit_revision']=True
    evidence=json.loads(PROFILES.with_name('公司护城河年报证据.json').read_text(encoding='utf8'))
    for stock in data['stocks']:
        entry=evidence.get(stock['code'])
        if not entry:
            continue
        stock['moat_report']=entry
        stock['moat_evidence_type']='公司年报分项证据'
        if entry['supported']:
            dimension=entry['dimension']
            stock[f'factor{9+dimension}']=stock['moat_scores'][dimension]
    prepare(data,args.cache)
    cash_quality(data,args.cache)
    refresh_leaders(data)
    for factor, factor_id in zip(data['factors'],data['factor_ids']):
        if factor_id==2:
            factor[2]='非金融看三年合并经营现金／合并净利及 FCF 正值率。银行看资本、不良及拨备，保险看寿险偿付率；证券经营现金流受客户资金与自营交易影响，按中性 50 计。'
        if factor_id==6:
            factor[2]='含已核验溢价的中性估值与收盘对比。历史倍数单独展示。'
    chosen = update_prices_and_scores(data, ago(date.fromisoformat(data['asof']), 5).isoformat())
    args.output.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    print(f'Updated {len(data["stocks"])} companies and {len(profiles)} industries, selected {len(chosen)}.')


if __name__ == '__main__':
    main()
