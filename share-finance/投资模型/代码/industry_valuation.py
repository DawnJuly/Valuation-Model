"""Convert comparable financial anchors into industry valuation scenarios."""

import argparse
import json
from datetime import date
from pathlib import Path
from statistics import median
from valuation_engines import cases_for, prepare


VERSION = '2026-12-15.6'
PROFILES = Path(__file__).resolve().parent.parent / '数据/行业估值方法.json'
YEARS = 5


def positive(value):
    return value is not None and value > 0


def mix(*pairs):
    observed = [(value, weight) for value, weight in pairs if value is not None]
    return sum(value * weight for value, weight in observed) / sum(weight for _, weight in observed) if observed else None


def annual_years(stock, key):
    years = [row[key] for row in stock['annual_finance'] if row.get(key) is not None]
    return median(years) if len(years) >= 3 else None


def inputs_for(stock, profile, asof, conflict_review=False):
    family = profile['family']
    start, normal, limitation = None, None, ''
    core_term = None
    if stock['code'] == '002432.SZ':
        return None, None, None, '待复核金融资产、递延税和有息债务，经营与资产分部估值'
    if family == 'roy':
        start = stock['roe']
        if stock['sector'] == '银行':
            normal = mix((start, 65), (stock['roe3'], 35))
            limitation = '普通股净资产；同花顺归母 ROE 为代理，核对优先分派与信用成本'
            recent=[record['roe'] for record in stock['annual_finance'][:3]]
            if (conflict_review and len(recent)==3 and all(value is not None for value in recent)
                    and start is not None and recent[0]<recent[1]<recent[2] and start<recent[1]):
                normal=mix((start,85),(recent[0],15))
                limitation='三份年报 ROE 逐年走低且滚动 ROE 仍低于前两年，用滚动 ROE 和最近年报加权'
        else:
            normal = stock['roe_anchor']
            limitation = '剩余收益代理；寿险 P/EV 与 NBV 同口径后交叉核验'
    else:
        earnings = stock['adj']
        recent, midcycle = stock.get('adj3annual'), annual_years(stock, 'adj')
        cash_midcycle = annual_years(stock, 'fcf')
        fcf = stock.get('fcf')
        if stock.get('cash_parent_share') is not None:
            attribution=stock['cash_parent_share']
            if fcf is not None:
                fcf*=attribution
            if cash_midcycle is not None:
                cash_midcycle*=attribution
        conversion = profile['conversion']
        if family == 'pharma' and not positive(earnings):
            return None, None, None, '商业化仍未稳定盈利，等待项目级 rNPV 与现金跑道'
        if family == 'cycle':
            anchor = mix((midcycle, 70), (recent, 30))
            if stock['track'] in ('商用车','汽车零部件') and positive(recent) and positive(earnings):
                anchor = mix((anchor, 65), (min(earnings, recent * 1.5), 35))
            if positive(anchor):
                normal = anchor * conversion
                start = earnings * conversion if earnings is not None else None
                if positive(fcf) and positive(start):
                    start = min(start, fcf)
                elif fcf is not None and fcf < 0:
                    start = min(start, fcf) if start is not None else fcf
                if start is not None:
                    start = max(-2 * normal, min(1.5 * normal, start))
            limitation = '年报扣非正常化为现金代理；用产品价差、产能及实际现金流更新'
        elif family == 'cash':
            normalized_earnings = mix((earnings, 45), (recent, 55))
            normal = mix((cash_midcycle, 70), (
                normalized_earnings * conversion if normalized_earnings is not None else None, 30))
            start = fcf
            limitation = '经营现金流减资本开支，融资和维持性投资待验证'
            if stock['sector'] == '电力' and positive(normalized_earnings):
                earnings_proxy = normalized_earnings * conversion
                if stock['track'] == '核电运营':
                    normal = mix((cash_midcycle if positive(cash_midcycle) else None, 45), (earnings_proxy, 55))
                    start = max(fcf, -2 * normal) if fcf is not None else None
                    limitation = '核电建设期实际现金流承压；运营利润提供正常化代理，须核对投产与偿债'
                elif stock['track'] == '火电及综合发电':
                    normal = mix((cash_midcycle if positive(cash_midcycle) else None, 40), (earnings_proxy, 60))
                    start = max(fcf, -2 * normal) if fcf is not None else None
                    limitation = '火电用扣非与可用现金流估计；查煤电价差、利用小时以及环保支出'
                elif stock['code'] == '600674.SH':
                    normal = earnings_proxy
                    start = earnings_proxy * .65
                    limitation = '参股电站投资收益代理；实际可分配现金由收到股利及债务决定'
        else:
            current_cash = earnings * conversion if earnings is not None else None
            reference_cash = recent * conversion if recent is not None else None
            normal = mix((current_cash, 65), (reference_cash, 35))
            start = current_cash
            if positive(current_cash) and fcf is not None:
                start = mix((current_cash, 60), (max(-current_cash, min(1.25 * current_cash, fcf)), 40))
            if positive(earnings) and positive(midcycle) and earnings < .7 * midcycle:
                normal = min(normal, 1.3 * current_cash)
            limitation = '持续扣非及现金验证；分部现金流尚未逐项估计'
            if family == 'pharma':
                normal = mix((normal, 65), (cash_midcycle, 35))
                limitation = '已商业化价值代理；待拆授权收入及未上市管线 rNPV'
            if family == 'toll':
                expiry = date(2032, 6, 30)
                core_term = max(0, (expiry - date.fromisoformat(asof)).days / 365.25)
                limitation = '核心路产公告期限；现金占比45%代理，其他路产期限为情景输入'
        if not positive(normal):
            limitation = '当前财务不足以确定持续现金流，待复核资产及负债'
    return start, normal, core_term, limitation


def annuity(rate, growth, years):
    return (1 - ((1 + growth) / (1 + rate)) ** years) / (rate - growth)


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
        return cases_for(stock,profile,parameters)
    start, normal, core_term, note = inputs_for(stock, profile, asof, conflict_review)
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
    for position in (-1, 0, 1):
        rate = (high_rate, (low_rate + high_rate) / 2, low_rate)[position + 1]
        terminal_growth = (low_growth, (low_growth + high_growth) / 2, high_growth)[position + 1]
        adjustment = (-profile['down'], 0, profile['up'])[position + 1]
        if family == 'roy':
            book = stock['bps']
            if not positive(book):
                return [None] * 3
            target = max(0, normal + adjustment)
            explicit = sum((start + (target - start) * year / YEARS - rate) * book
                           * (1 + terminal_growth) ** (year - 1) / (1 + rate) ** year
                           for year in range(1, YEARS + 1))
            terminal = (target - rate) * book * ((1 + terminal_growth) / (1 + rate)) ** YEARS / (rate - terminal_growth)
            value = book + explicit + terminal
        elif family == 'toll':
            core_share = .45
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
    if terminal_shares:
        stock['terminal_share_lo'], stock['terminal_share_hi'] = terminal_shares[1:]
    return cases


def main():
    from refresh_prices import ago, update_prices_and_scores

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--profiles', type=Path, default=PROFILES)
    parser.add_argument('--cache',type=Path,default=PROFILES.parents[2]/'数据/采集缓存/finance/ths')
    args = parser.parse_args()
    if args.output.resolve()==args.snapshot.resolve():
        parser.error('保留输入快照，输出至新文件')
    data = json.loads(args.snapshot.read_text(encoding='utf-8'))
    assert data.get('review_policy'), '需要 2026-12-14.4 或后续模型'
    profiles = json.loads(args.profiles.read_text(encoding='utf-8'))
    if set(profiles) != set(data['sectors']):
        raise ValueError('行业估值配置须与当前细分行业一一对应')
    if data.get('model_version') != VERSION:
        data['prior_audit']={s['code']:{k:s.get(k) for k in ('score','premium','factor2','global_rank','val_central_final','selected','price_status')} for s in data['stocks']}
        data['previous_valuation']={
            'asof':data['asof'],'version':data['model_version'],
            'companies':{s['code']:[s['fair_plo'],s['fair_phi'],s.get('val_central_final'),s['selected']]
                         for s in data['stocks']},
            'signals':{s['code']:s['price_status'] for s in data['stocks']}
        }
    ev = json.loads(PROFILES.with_name('保险内含价值-2026H1.json').read_text(encoding='utf-8'))
    data.update(model_version=VERSION, industry_valuation=profiles, insurance_ev=ev)
    data['special_valuation']=json.loads(PROFILES.with_name('专项估值假设.json').read_text(encoding='utf-8'))
    data['conflict_revision']=json.loads(PROFILES.with_name('估值冲突修正.json').read_text(encoding='utf-8'))
    from audit_policy import cash_quality, refresh_leaders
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
            factor[2]='非金融看三年合并经营现金／合并净利及 FCF 正值率。银行看资本、不良及拨备，保险看寿险偿付率。'
        if factor_id==6:
            factor[2]='含已核验溢价的中性估值与收盘对比。历史倍数单独展示。'
    chosen = update_prices_and_scores(data, ago(date.fromisoformat(data['asof']), 5).isoformat())
    args.output.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    print(f'Updated {len(data["stocks"])} companies and {len(profiles)} industries, selected {len(chosen)}.')


if __name__ == '__main__':
    main()
