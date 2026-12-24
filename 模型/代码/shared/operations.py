"""以基期合格产出为1，估算订单需求与可交付量。各比率是研究情景。"""
import csv
from functools import lru_cache
from pathlib import Path

@lru_cache(maxsize=1)
def assumptions():
    with (Path(__file__).resolve().parents[2]/'数据/经营情景.csv').open(encoding='utf-8-sig') as f:
        return {row['代码']: row for row in csv.DictReader(f)}


def operating_case(code, shock=0):
    row = assumptions()[code]
    demand, expansion, ramp, mix, cut, utilisation = (
        float(row[k]) for k in ('需求增速','扩产增速','爬坡兑现','结构提价','单位降价','利用率'))
    if not (0 < utilisation <= 1 and 0 <= ramp <= 1 and shock in (-1,0,1)):
        raise ValueError(code)
    # 仅回收少量现有闲置。扩产增速指年投产规模，已排除未落地远期规划。
    cap = expansion * min(1, max(0, ramp + shock*.12))
    slack = max(0, .95/utilisation - 1) * .25
    volume = min(demand + shock*.06, cap + slack)
    asp = (1 + mix + shock*.012) * (1 - cut + shock*.012) - 1
    return dict(volume=volume, asp=asp, capacity=cap, growth=(1+volume)*(1+asp)-1)


def apply_growth(env, f):
    if not f:
        return
    if env.code in ('600276.SH','688235.SH') and f.get('pipeline_peak'):
        product = env.data['special_valuation'][env.code]['commercial_mix']
        # 现有产品收入权重固定在中报截面，不把未上市项目并入放量。
        if abs(sum(v['weight'] for v in product)-1)>1e-8:
            raise ValueError('商业化产品收入权重不闭合')
        growth = sum(v['weight']*((1+v['volume'])*(1+v['price'])-1) for v in product)
        f['note'] += f'。中报产品组合加权量价增速{growth:.1%}，未上市管线分情景考虑延迟、渗透与专利到期。'
        if env.code == '600276.SH':
            f['innovation_growth'] = growth
        else:
            f['extra'] = growth-env.data['industry_valuation'][env.sector]['growth']
        return
    if env.code not in ('300750.SZ','002594.SZ'):
        return
    case = operating_case(env.code)
    h = env.data['industry_valuation'][env.sector]['growth']
    f['operating_case'] = case
    # 收入模型中的行业增长是基线，经营路径替换该增速而非叠加。
    if env.code == '300750.SZ':
        # 按中报收入占比，储能增速高于动力，非电芯业务独立。
        power, storage = 1921.24890/2769.16580, 532.60967/2769.16580
        growth = power*(case['growth']-.02)+storage*(case['growth']+.06)+(1-power-storage)*.05
        f['extra'] = growth - h
    else:
        growth = case['growth']
        f['growth_offset'] = growth - h
    f['note'] += f"。销量增速{case['volume']:.1%}，结构及降价后单价{case['asp']:+.1%}，综合收入增速{growth:.1%}。"
