from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median
from urllib.parse import quote
import csv
import json
import math
from datetime import date, timedelta
import copy
from refresh_prices import ago, clip, update_prices_and_scores
from registry import for_sector
from base import ReportContext
from diagnostics import ddm_summary
import common


def apply_zero_growth(scenario):
    """仅修改独立的情景副本。公司增量、服务拆分和终值不能带回增长。"""
    for sector, profile in scenario["industry_valuation"].items():
        profile.update(growth=0, zero_growth=True)
        scenario["sectors"][sector][3:5] = [0, 0]
    for stock in scenario["stocks"]:
        forecast = stock.get("forecast_inputs") or {}
        for key in ("extra", "growth_offset"):
            if key in forecast:
                forecast[key] = 0
        if "service_growth" in forecast:
            forecast["service_growth"] = [0, 0, 0]


def scenarios(data):
    """Rerank the current sample one assumption at a time."""
    cutoff = ago(date.fromisoformat(data['asof']), 5).isoformat()
    configs = [
        ('默认', (), None),
        ('护城河权重归零', (9, 10, 11, 12), None),
        ('周期权重归零', (8,), None),
        ('真龙头加分归零', (), 'leader_bonus'),
        ('PE仅用TTM扣非', (), 'earnings'),
        ('ROE评分统一22%上限', (), 'roe'),
        ('最低分改为65', (), 'threshold'),
    ]
    if data.get('review_policy'):
        configs=[item if item[0]!='护城河权重归零' else ('护城河中性化',(), 'moat_neutral') for item in configs]
        configs.extend([(f'模型估值余量权重 {w}%',(),('valuation',w)) for w in (6,16,20)])
        configs.extend([(f'行业要求回报 {shift*100:+.0f} 个百分点',(),('r_shift',shift))
                        for shift in (-.02,-.01,.01,.02)])
        configs.append(('关闭行业倍数校准',(), 'history'))
    if data.get('industry_valuation'):
        configs=[item for item in configs if item[2] not in ('earnings','history')]
        configs.append(('显式期及终值零增长',(), 'zero_forecast_growth'))
    for label, indices, adjustment in configs:
        # 行情历史和审计底稿只读，情景隔离只复制会改写的状态。
        scenario = dict(data)
        for key in ('sectors','industry_valuation','selection','factors','valuation_history'):
            scenario[key] = copy.deepcopy(data[key])
        scenario['stocks'] = [dict(s) for s in data['stocks']]
        if adjustment == 'zero_forecast_growth':
            for s in scenario['stocks']:
                if s.get('forecast_inputs'):
                    s['forecast_inputs'] = dict(s['forecast_inputs'])
        for index in indices:
            ids=scenario.get('factor_ids',list(range(len(scenario['factors']))))
            scenario['factors'][ids.index(index)][1] = 0
        if adjustment == 'leader_bonus':
            scenario['suppress_leader_bonus']=True
            for stock in scenario['stocks']:
                stock['leader_bonus'] = 0
        if adjustment == 'earnings':
            for stock in scenario['stocks']:
                if scenario['sectors'][stock['sector']][0] == 'PE':
                    stock['anchor_profit'] = stock['adj']
        if adjustment == 'threshold':
            scenario['selection']['min_score'] = 65
        if adjustment == 'roe':
            for stock in scenario['stocks']:
                roe=stock.get('roe_anchor',stock['roe5'])
                if roe is not None:
                    stock['factor0'] = clip(roe / .22 * 100)
        if adjustment == 'moat_neutral':
            for stock in scenario['stocks']:
                for index in (9,10,11,12):
                    stock[f'factor{index}']=50
        if adjustment == 'history':
            scenario['historical_weight']=0
        if adjustment == 'zero_forecast_growth':
            apply_zero_growth(scenario)
        if isinstance(adjustment,tuple):
            method,value=adjustment
            if method=='valuation':
                focal=scenario['factor_ids'].index(6)
                total=sum(x[1] for x in scenario['factors'])
                multiplier=(100-value)/(total-scenario['factors'][focal][1])
                for index,factor in enumerate(scenario['factors']):
                    factor[1]=value if index==focal else factor[1]*multiplier
            else:
                # 资本成本覆盖行业利率带，两个入口必须同步，实际定价只采用其中之一。
                for stock in scenario['stocks']:
                    if coc := stock.get('cost_of_capital'):
                        stock['cost_of_capital'] = dict(coc, wacc=coc['wacc'] + value,
                                                       cost_of_equity=coc['cost_of_equity'] + value)
                for assumption in scenario['sectors'].values():
                    assumption[1]+=value
                    assumption[2]+=value
        selected = update_prices_and_scores(scenario, cutoff, sensitivity=True)
        yield label, selected


def industry_quota(count):
    requested=(SELECTION['small_limit'] if count<=SELECTION['small_threshold']
               else math.ceil(count*SELECTION['ratio']))
    return min(count,SELECTION['cap'],requested)
TITLE='护城河与估值分析.md'
SUB_INDUSTRIES = Path('财报')
EXCEL='投资优先级与估值模型.xlsx'
SUMMARY='投资优先级汇总.md'
SOURCES=(
 ('同花顺财务与行情入口','https://basic.10jqka.com.cn/'),
 ('同花顺股本（查询时替换为证券代码）','https://basic.10jqka.com.cn/600000/equity.html'),
 ('同花顺分红（查询时替换为证券代码）','https://basic.10jqka.com.cn/600000/bonus.html'),
 ('东方财富估值分析','https://data.eastmoney.com/gzfx/'),
 ('东方财富财报数据','https://data.eastmoney.com/bbsj/'),
)
MOAT=('伯克希尔 2007 年股东信','https://www.berkshirehathaway.com/letters/2007ltr.pdf#page=5')
PE=('Damodaran 股权估值讲义','https://pages.stern.nyu.edu/~adamodar/pdfiles/uValue/uValuebook.pdf#page=93')
PB=('Damodaran 银行估值讲义','https://pages.stern.nyu.edu/~adamodar/pdfiles/blog/BanksInvestments2023.pdf#page=12')
WAVE=('NBER 长周期研究','https://www.nber.org/system/files/chapters/c10377/c10377.pdf#page=15')

def n(x,places=2):
    return '—' if x is None else f'{x:,.{places}f}'

def p(x,places=1):
    return '—' if x is None else f'{x:.{places}%}'

def interval(a,b):
    return '—' if a is None or b is None else f'{n(a)}–{n(b)}'

def share_range(s):
    a,b=s.get('terminal_share_equity_lo'),s.get('terminal_share_equity_hi')
    if a is None or b is None:
        a,b=s.get('terminal_share_lo'),s.get('terminal_share_hi')
    parts=[]
    if a is not None:
        parts.append(f'中性 {a:.0%}')
    if b is not None:
        parts.append(f'修复 {b:.0%}')
    return '／'.join(parts) if parts else '—'

def web(label,target):
    return f'[{label}]({target})'

def local(label,target):
    return web(label,quote(target,safe='./#'))

def group(label):
    return sorted((x for x in STOCKS if x['sector']==label),key=lambda x:(x.get('rank') or 10**6,x['full_rank']))

def mid(items,key):
    a=[s[key] for s in items if s[key] is not None]
    return median(a) if a else None

def table(head,rows,lines):
    lines.extend(['','| '+' | '.join(head)+' |','| '+' | '.join('---' for _ in head)+' |'])
    for row in rows:
        lines.append('| '+' | '.join(str(x).replace('|',r'\|').replace('\n',' ') for x in row)+' |')
    lines.append('')

def sample_window(s):
    """两个序列分开核对，缺少 PE 时也可展示 PB 的起点。"""
    pe, pb = (s.get(k+'_start') or '—' for k in ('pe','pb'))
    return pe if pe == pb else f'{pe} / {pb}'


def sample_note(stocks):
    notes = []
    for k in ('pe','pb'):
        rows = [s for s in stocks if s.get(k+'_pos') is not None and s.get(k+'_start') and s.get(k+'_n')]
        if not rows:
            notes.append(f'{k.upper()} 无可用分位')
            continue
        starts = [s[k+'_start'] for s in rows]
        counts = [s[k+'_n'] for s in rows]
        first, last = min(starts), max(starts)
        notes.append(f'{k.upper()} 共 {len(rows)} 条，{starts.count(first)} 条从 {first} 起算，'
                     f'最晚起点 {last}，有效样本 {min(counts)} 至 {max(counts)} 日')
    return '。'.join(notes) + '。起点相同不保证每日都有有效观测，缺失历史不补值。'


def small(s):
    return s['name']+'（'+s['code'][:6]+'）'

def band(ind,ss):
    pb=SECTORS[ind][0]=='PB'
    h=DATA['valuation_history'][ind]
    return (interval(mid(ss,'fair_mlo'),mid(ss,'fair_mhi')),
            interval(*(h[3:5] if pb else h[1:3])),
            {'PB':'PB','PE':'PE（扣非）','PS':'PS','FCF':'P/FCF'}[SECTORS[ind][0]])

_SENSITIVITY=None

def sensitivity():
    """Rerun the full model with only the valuation-margin factor zeroed out.

    Reusing the live scoring path keeps every other factor, bonus and risk
    penalty (including bonuses added after the weighted factors) identical to
    the published ranking. The snapshot itself is never modified.
    """
    global _SENSITIVITY
    if _SENSITIVITY is None:
        scenario=copy.deepcopy(DATA)
        for index,factor in zip(scenario['factor_ids'],scenario['factors']):
            if index==6:
                factor[1]=0
        cutoff=ago(date.fromisoformat(scenario['asof']),5).isoformat()
        _SENSITIVITY={s['code'] for s in update_prices_and_scores(scenario, cutoff, sensitivity=True)}
    return _SENSITIVITY

def emit(target,lines):
    path=DEST/target
    path.parent.mkdir(parents=True,exist_ok=True)
    text='\n'.join(lines).rstrip()+'\n'
    stamp=date.fromisoformat(DATA['asof'])
    label=f'{stamp.year} 年 {stamp.month} 月 {stamp.day} 日'
    text=text.replace('2026 年 12 月 14 日收盘',label+'收盘')
    try:
        boundary=stamp.replace(year=stamp.year-10)
    except ValueError:
        boundary=stamp.replace(year=stamp.year-10,day=28)
    text=text.replace('2016-12-15 至 2026-12-14',(boundary+timedelta(days=1)).isoformat()+' 至 '+stamp.isoformat())
    path.write_text(text,encoding='utf8')

def sector_report(ind, ctx):
    sector_model = for_sector(ind)
    industry=DATA.get('industry_valuation')
    method=industry[ind] if industry else None
    items=group(ind)
    chosen=[s for s in items if s['selected']]
    typ,rlo,rhi,glo,ghi,moat,risk,focus=SECTORS[ind]
    alt=sensitivity()
    changed=[s['name'] for s in items if (s['code'] in alt)!=s['selected']]
    leaders='、'.join(small(s) for s in chosen) if chosen else '暂无'
    model,history,kind=band(ind,items)
    main='PB' if typ=='PB' else 'PE TTM'
    below=sum(s['price']<s['fair_plo'] for s in items if s['fair_plo'] is not None)
    within=sum(s['fair_plo']<=s['price']<=s['fair_phi'] for s in items if s['fair_plo'] is not None)
    above=sum(s['price']>s['fair_phi'] for s in items if s['fair_phi'] is not None)
    current=mid(items,'pb' if typ=='PB' else 'pe')
    sector_link=local('权重与估值 Excel',f'../{EXCEL}')
    root_link=local('各行业入选总榜',f'../{SUMMARY}')
    title=ind
    ratio_rule=(f"合格公司不超过 {SELECTION['small_threshold']} 家，名额最多三家"
                if sum(s['eligible'] for s in items)<=SELECTION['small_threshold']
                else "按前 50% 向上取整，最多取五家")
    if history=='—':
        history_line=(f'本行业暂无满足五年上市观察期的公司，历史 {main} 的 P25–P75 区间不列；'
                      f'本期市场 {main} 中位数为 **{n(current)} 倍**。'
                      f'对照各自的模型价格，{below} 家低于区间、{within} 家在区间内、{above} 家高于区间。')
    else:
        history_line=(f'满足上市观察期的公司历史 {main} 的 P25–P75 中枢为 **{history} 倍**，'
                      f'本期市场 {main} 中位数为 **{n(current)} 倍**。'
                      f'对照各自的模型价格，{below} 家低于区间、{within} 家在区间内、{above} 家高于区间。')
    lines=[f'# {title}行业护城河与估值分析','',
           f'未做历史收益回测。收盘 {DATA["asof"]}，TTM 财报截至 {DATA["periods"]["ttm"]}。金额为人民币亿元，股价为元。','',
           f'{sector_link} · {root_link}','',
           f'本组关注 **{len(items)} 家**，{ratio_rule}，得分至少 **{DATA["selection"]["min_score"]} 分**方可入选。入选名单为 **{leaders}**。','',
           '## 合理估值区间','',
           f'行业模型区间为 **{model} 倍 {kind}**，取公司区间上下端的中位数。名义要求回报率为 **{p(rlo)}–{p(rhi)}**，名义永续增长率为 **{p(glo)}–{p(ghi)}**。两项在「行业估值」表中列示，由模型参数生成。','',
           history_line,'',
           ('模型倍数由估值折算，仅用于行业尺度比较。历史 PE/PB 用于观察交易倍数。' if method else
            '历史 PE/PB 用于观察交易倍数。市场 PE TTM 使用归母利润，模型 PE 使用混合扣非，比较现价时以各公司的价格区间为准。')]
    if method:
        lines.extend(['',f'**{method["method"]}。** 主要检验{method["drivers"]}。 '+web(method['source_name'],method['source']),
                      '', '每家列出压力、中性与修复三种情景；基本面中性价用于估值评分。现价与中性估值出现差距时，估值因子按差距自然调整；双向偏离达到1.5倍均提示分歧，不以价格高低取消估值或入选资格。对现金流不适用的公司采用周期EV/EBITDA、正常化PE、账面NAV或分部价值，三情景在进入排名前给出；模型中性价≤0时按最低情景0元保留并提示风险。'])
        held=[s for s in items if s.get('val_partial') or s['price_status']=='估值缺失']
        table(['公司','压力价 元','中性价 元','修复价 元','计分中性价 元','终值占比（中性／修复）','主要范围与缺口'],
              ([small(s),n(s['val_stress']),n(s['val_central']),n(s['val_recovery']),'—' if (s.get('val_partial') or s['price_status']=='估值缺失') else n(s['val_central_final']),share_range(s),s['val_note']]
               for s in items),lines)
        if held:
            lines.extend(['', '数据不足未形成三情景区间：' + '、'.join(small(s) for s in held) + '；需补齐原始报表后再估值。'])
        disagree=[s for s in items if s.get('valuation_disagreement')]
        if disagree:
            lines.extend(['', f'估值分歧提示：{"、".join(small(s) for s in disagree)} 现价与原始中性价偏离达到 1.5 倍（现价偏高或偏低均同规则处理），估值因子反映差距，请结合正常化区间、情景与现价隐含条件判断；中性价不是目标价。'])
        if ind=='银行':
            lines.extend(['', '银行账面净资产按留存收益复利增长：B_t＝B_(t−1)×(1＋当年 ROE×留存率)，留存率＝1−派息率（派息率缺失时按零留存估算）。'])
        high_terminal=[s['name'] for s in items if s.get('terminal_share_equity_hi') is not None and s['terminal_share_equity_hi']>.75]
        if high_terminal:
            lines.extend(['', f'修复情景终值占股权价值超过 75% 的公司：{"、".join(high_terminal)}。终值对永续增长率与折现率高度敏感，应结合 r/g 敏感性复核；该比例不参与计分。',''])
        sector_model.after_valuation(ctx, lines, items)
    sector_model.group_note(ctx, lines, items)
    if not method:
        sector_model.legacy_method(ctx, lines, items)
    if len(items)==1:
        lines.extend(['','归档样本只有一家，行业模型区间等于该公司区间，通过资格检查后可获一个名额。'])
    if DATA.get('audit_revision'):
        affected=[s for s in items if s.get('cash_parent_share') is not None]
        if affected:
            lines.extend(['','合并经营现金流扣资本开支后，按近三年有效归母利润占比的中位数估算归母部分。有效年份少于两年时，使用期末权益占比。归母扣非部分保持原值。'])
            table(['公司','现金归母比例假设','依据','合并经营现金／合并净利 三年中位'],(
                [small(s),p(s['cash_parent_share'],2),s['cash_share_basis'],p(s['cfo3pct'])] for s in affected),lines)
        risky=[s for s in items if s['payout_flag'] in ('股息超过盈利','亏损期分红')]
        if risky:
            lines.extend(['','分红覆盖率使用同一报告年度全部税前现金分红与归母净利润。'])
            table(['公司','税前年度股息率','分红／盈利估计','提示'],(
                [small(s),p(s['div_yield'],2),p(s['payout_proxy']),s['payout_flag']] for s in risky),lines)
    lines.extend(['','## 行业内优先级'])
    table(['行业名次','全样本名次','公司','最终得分','入选','收盘','模型倍数','企业估值区间','估值状态','中性价空间'],
        ([s['rank'] or '—',s['full_rank'],small(s),n(s['score'],2),'是' if s['selected'] else '—',n(s['price']),
          interval(s['fair_mlo'],s['fair_mhi']),'—' if s.get('valuation_review_hold') else interval(s['fair_plo'],s['fair_phi']),
          '估值暂停发布' if (s.get('val_partial') or s['price_status']=='估值缺失') else s['price_status'],'—' if (s.get('val_partial') or s['price_status']=='估值缺失') else p(s['central_gap'])] for s in items),lines)
    held=[s for s in items if s.get('val_partial') or s['price_status']=='估值缺失']
    if held:
        lines.extend(['', '暂停发布或缺少估值的公司有' + '、'.join(small(s) for s in held) + '。'])
    for s in chosen:
        ordered=sorted((s[f'factor{i}'],i,f[0]) for i,f in zip(FACTOR_IDS,FACTORS) if s[f'factor{i}'] is not None and f[1]>0 and i!=8)
        drivers='、'.join(f'{x[2]} {n(x[0],0)} 分' for x in reversed(ordered[-2:]))
        challenge=f'{ordered[0][2]} {n(ordered[0][0],0)} 分'
        missing=[f[0] for i,f in zip(FACTOR_IDS,FACTORS) if s[f'factor{i}'] is None and f[1]>0]
        note=f'。缺失项为{"、".join(missing)}' if missing else ''
        lines.append(f'- **{s["name"]}**较高分项为{drivers}，主要低分项为{challenge}{note}。')
    lines.extend(['',('把模型估值余量因子的权重设为 0、其余因子与加减分不变后，入选状态变化的公司有 **'+'、'.join(changed)+'**。') if changed else
        '把模型估值余量因子的权重设为 0、其余因子与加减分不变后，本行业入选名单不变。','',
        '## 估值、分红与十年历史分位','',
        'PE TTM与PB分位采用同花顺F10近十年日度走势，末日同日取quantile，晚于估值日按截止日截取计算，早于估值日时 PE 分位留空，PB 按收盘比续算，核实末点仍用旧股本时从生效日起再乘股本比；原值0–100百分位点除以100转为项目0–1比例。表内分别统计官方有效日样本数，上市不足十年者从可得日期起算。官方分位同时计入历史估值位置因子（权重6%）：每项有效指标得100×(1−分位)，PE、PB均适用时等权平均。'])
    table(['公司','总市值','PE 动','PE TTM','PE 静','PB','PE 历史分位','PB 历史分位','年度股息率','历史 PEG','样本起点 PE/PB','有效日 PE/PB'],
        ([small(s),n(s['market'],1),n(s['pe_dyn']),n(s['pe']),n(s['pe_static']),n(s['pb']),p(s['pe_pos']),p(s['pb_pos']),
          p(s['div_yield']),n(s['peg']),sample_window(s),f"{s['pe_n']} / {s['pb_n']}"] for s in items),lines)
    for s in items:
        if s.get('pe_fallback') or s.get('publication_hold'):
            parts = [s['valuation_source'] if s.get('pe_fallback') else '', s.get('publication_hold', '')]
            lines.append(f"- {small(s)}　{' '.join(p for p in parts if p)}")
    gaps=[]
    for s in items:
        changes=[abs(s[a]-s[b]) if None not in (s[a],s[b]) else None for a,b in (('pe_pos','pe_em_pct'),('pb_pos','pb_em_pct'))]
        if any(x is not None and x>=.05 for x in changes):
            gaps.append([small(s),p(s['pe_pos']),p(s['pe_em_pct']),n(abs(s['em_primary_pe_gap_pp']),2) if s['em_primary_pe_gap_pp'] is not None else '—',
                         p(s['pb_pos']),p(s['pb_em_pct']),n(abs(s['em_primary_pb_gap_pp']),2) if s['em_primary_pb_gap_pp'] is not None else '—'])
    if gaps:
        lines.append('同花顺官方分位计入历史估值位置因子；东方财富日度估值分位只作独立辅助核验，不计入该因子，也不替换同花顺官方分位。下表列示两者绝对差至少5.00个百分点的公司；样本起点和可得区间不同，差异不等于官方数据错误。')
        table(['公司','同花顺 PE','东财 PE 辅助','PE 差（百分点）','同花顺 PB','东财 PB 辅助','PB 差（百分点）'],gaps,lines)
    else:
        lines.append('同花顺官方分位计入历史估值位置因子；东方财富日度估值分位仅作独立辅助核验，不计入该因子；本行业可比项目的差异均小于5.00个百分点，缺失项目不作比较。')
    earliest=(DATA.get('valuation_percentiles') or {}).get('official',{}).get('coverage',{}).get('earliest_sample_start','')
    short = [small(s) for s in items if earliest and any((s.get(k+'_start') or '') > earliest for k in ('pe','pb'))]
    if short:
        lines.extend(['', f'部分或全部分位样本晚于全池最早起点 {earliest} 的公司有'+'、'.join(short)+'。比较分位时需考虑样本长度。', ''])
    lines.extend(['## 盈利质量、现金与资产负债',''])
    table(['公司','营收 TTM','归母 TTM','扣非 TTM','ROE','ROA','毛利率','净利率','资产负债率','经营现金流','资本开支','自由现金流','FCF 收益率'],
        ([small(s),n(s['rev'],1),n(s['parent'],1),n(s['adj'],1),p(s['roe']),p(s['roa']),p(s['gross']),p(s['net_margin']),p(s['leverage']),
          n(s['cfo'],1),n(s['capex'],1),n(s['fcf'],1),p(s['fcfy'])] for s in items),lines)
    years=sorted({x['year'] for s in items for x in s['annual_finance'][:3]})
    table(['公司',*(f'{y}年扣非' for y in years),'三年 ROE 中位','三年 FCF 中位','五年 ROE 中位','五年扣非中位','累计扣非两年 CAGR'],
        ([small(s),*(n(next((x['adj'] for x in s['annual_finance'][:3] if x['year']==y),None),1) for y in years),p(s['roe3']),n(s['fcf3'],1),
          p(s['roe5']),n(s['adj5'],1),p(s['ytd_cagr2'])] for s in items),lines)
    flagged=[s for s in items if s['penalty'] or s.get('leader_bonus')]
    if flagged:
        table(['公司','最终得分','研究依据'],
              ([small(s),n(s['score'],2),(s['risk_note'] or (s.get('leader_status') or ''))+
                (' '+web('会计更正公告',s['correction_url']) if s['correction_url'] else '')] for s in flagged),lines)
    weak=[s for s in items if s['earnings_ratio'] is not None and s['earnings_ratio'] < .70]
    if weak:
        lines.extend(['TTM 扣非低于五年中位数 70% 的公司为 **'+'、'.join(small(s) for s in weak)+'**。使用混合盈利估值时仍有部分历史盈利权重，应同时对照 TTM 情景。',''])
    sector_model.quality_note(ctx, lines, items)
    lines.extend(['## 护城河判断与跟踪','',
                  f'{ind}的护城河线索包括{moat}。结合近三年资本回报、现金与金融资本缓冲验证。{risk} '+web(*MOAT),'',
                  f'周期层跟踪{focus}。近期财报景气结合单季扣非同比和累计扣非两年 CAGR。 '+web(*WAVE),''])
    table(['公司','线索范围','研究假设及需要核对的项目','归档财报'],
          ([small(s),s['moat_evidence_type'],s['moat'],web('财报公告', s['pdf']) if s.get('pdf') else local('查询采集清单', '../采集/数据/采集清单.csv')] for s in items),lines)
    labels = ('无形资产','转换成本','网络效应','成本优势')
    lines.extend(['各项的原始分为研究判断。以 50 分为中性值，A、B、C、D 分别保留原始偏差的 100%、50%、25%、0%。D 级材料用于解释为何不给额外分数。',''])
    table(['公司','维度','等级','原始分','计分','证据与适用边界','原文定位','出处'],
          ([small(s),labels[i],e['grade'],n(e['raw']),n(e['score']),e['fact'],e['locator'] or '—',
            web(f"{e['period'][:4]}年报 PDF 第{e['page']}页",e['url']) if e['url'] else '—']
           for s in items for i,e in enumerate(s['moat_dimensions'])),lines)
    sb,mb,lb,sy,my,ly,watch=DATA['outlook'][ind]
    lines.extend(['## 行业周期展望','',f'**半年 {sb} 分。** {sy}','',f'**3–5 年 {mb} 分。** {my}','',
                  f'**8–10 年 {lb} 分。** {ly}','',f'验证指标包括{watch}。'])
    table(['公司','无形资产','转换成本','网络效应','成本优势','半年','3–5 年','8–10 年','周期综合','主要敞口'],
          ([small(s),*[f"{s[f'factor{9+i}']:.1f}（{v['grade']}）" for i,v in enumerate(s['moat_dimensions'])],s['cycle_short'],s['cycle_medium'],s['cycle_long'],n(s['factor8'],1),s['cycle_reason']] for s in items),lines)
    sector_model.cycle_note(ctx, lines, items)
    lines.extend(['## 企业估值与同花顺细分方向龙头核验',''])
    table(['公司','同花顺细分方向','同行名次','基本面 元','历史参考' if method else '历史校准','第一／第二扣非净利润倍数','真龙头判定','企业估值 元'],
          ([small(s),s['leader_group'],s.get('leader_rank','—'),interval(s['fund_lo'],s['fund_hi']),
            ('可对照' if s['history_reference'] else '—') if method else ('采用' if s['history_applied'] else '—'),n(DATA['leaders'][s['leader_group']]['ratio']),
            s.get('leader_status','—'),interval(s['fair_plo'],s['fair_phi'])] for s in items),lines)
    lines.extend(['同花顺细分方向第一、第二名的扣非净利润与来源保存在模型快照 `leaders`，完整明细见《投资优先级汇总》的龙头核验表。方向内至少两家同行具备同期可比金额、前两名扣非净利润均为正时，第一名相对第二名达到3倍加1分、5倍加2分、7倍及以上加3分，最高3分；估值区间本身不含该加分。',''])
    if DATA.get('review_policy') and typ in ('PB','PE'):
        table(['公司','情景基本面 元' if method else '混合锚基本面 元','TTM 交叉核对 元' if method else 'TTM 基本面 元','盈利锚复核'],
              ([small(s),interval(s['fund_lo'],s['fund_hi']),interval(s['ttm_fund_lo'],s['ttm_fund_hi']),
                s['anchor_review']] for s in items),lines)
    published = [s for s in items if not s.get('publication_hold')]
    if published:
        sector_model.valuation_detail(ctx, lines, published)
    fallback = [s for s in items if s.get('close_url')]
    if fallback:
        lines.extend(['当日未复权收盘采用腾讯日线及新浪交叉核对值：'+'、'.join(web(s['name'],s['close_url']) for s in fallback)+'。',''])
    sector_model.closing_note(ctx, lines, items)
    lines.extend(['## 口径与来源','',
      '- 市盈率动以截至三季末累计归母利润年化，TTM 采用滚动四季利润，静态口径采用上一年度财报。历史 PEG 为正的 PE TTM 除以三年扣非 TTM 增速的百分点，要求两期扣非和增长均为正。',
      f'- 历史窗口为 {ago(date.fromisoformat(DATA["asof"]),10)+timedelta(days=1)} 至 {DATA["asof"]}。用未复权收盘、同花顺股本和交易日前已披露财报回算。历史财报可能含后续追溯修订。缺数据的月份留空。',
      '- 年度股息率采用最近完整财年全部已实施税前派现总额除以当前总市值，分红收益因子（权重 6%）按股息率 3%–8% 线性映射为 0–100 分（高于 8% 为 100）。红利质量因子（权重 2%）使用 各公司完整五年窗口内现金分红、归母净利润与 2015 年以来的连续分红年数：年度支付率允许一次小幅超限，五年内仅一年超过 100% 但低于 103% 的可容忍；五年内 2 次及以上超过 100%、任一年达到 103% 或以上、任一年为负，或五年平均、累计支付率不在 0–1，或连续分红不足 3 年，即未达标；未达标不直接排除，按最严一档扣 8 分后仍可入选，待核不进入研究池。支付率相邻年度变化衡量稳定性，累计股息率只作对照。FCF 为经营现金流减购建长期资产现金支出。同比的前期扣非为非正时留空。银行、保险及证券的毛利率不适用；金融企业的现金流需按行业口径单独解读。',
      '- 表内「—」表示无法计算、数据未披露或指标不适用。工作簿保留股息率、早期估值重叠核验及三季报原始公告链接。',
      '- 同花顺为财报、行情、股本和分红主源，东方财富作辅助核对。部分监管指标以公司公告为准。 '+' · '.join(web(*item) for item in SOURCES),
      '- 估值公式、模型权重和入选规则见'+root_link+'。本报告使用默认参数；如需调整参数或权重，请改模型输入并重建。'
    ])
    return [f'<a id="sector-{ind}"></a>', '', *lines]

RESEARCH = Path('模型/研究')

def ah_section():
    rows=DATA.get('cross_listing') or []
    if not rows:
        return []
    by_code={s['code']:s for s in STOCKS}
    tiers=Counter(row[14] for row in rows)
    order=[k for k in ('深度折价','折价','平价区间','A股溢价') if tiers[k]]+sorted(k for k in tiers if k not in ('深度折价','折价','平价区间','A股溢价'))
    counts='、'.join(f'{k} {tiers[k]} 对' for k in order)
    bonuses=[]
    for row in rows:
        if row[15]:
            stock=by_code.get(row[0])
            bonuses.append(f'{stock["name"] if stock else row[1]} +{row[15]:.0f}')
    shown=rows
    from cross_listing import history_statistics
    covered = sum(row[11] >= 12 for row in rows)
    lines=['## A/H 折价与相对价值加分','',
        'A/H 价差衡量同一发行人的两地收盘价格差异。当前持有期检验按起点同日价差≤−3% 与其他样本分组，使用已有三年后复权收益，不用 H 股纯价格推断 H 股总收益。','',
        f'当前 {len(rows)} 对：{counts}。其中 {covered} 对至少有12个近三年同日历史月样本。仅当折价≤−3% 且 A 股收盘低于基本面中性价时，按幅度加 1 分（−5%＜折价≤−3%）或 2 分（≤−5%），上限 2 分；计入最终得分，统一执行 {SELECTION["min_score"]} 分门槛。A 股已高于中性价时不加分。当前加分：'+('、'.join(bonuses) if bonuses else '无')+'。','']
    if shown:
        table(['公司','H股代码','A股收盘 元','H股收盘 港元','H股折合人民币 元','A/H 折溢价','近三年样本月数','三年分位','中性价 元','收盘低于中性价','档位'],
              ([small(by_code[row[0]]) if row[0] in by_code else row[1],row[2],n(row[5]),n(row[6],3),n(row[8]),p(row[9],2),row[11],
                p(row[12]) if row[12] is not None else '—',n(row[10]),
                '是' if row[10] is not None and row[5]<row[10] else '否',row[14]] for row in shown),lines)
    study=history_statistics()
    if study:
        lines.extend(['','已到期三年历史样本（以同日起点精确匹配）：',''])
        table(['分组','公司季','公司数','A股平均收益','A股中位收益','同业可比笔数','平均超额','中位超额','超额胜率'],
              (['折价（≤−3%）' if item['discount'] else '非折价',
                item['samples'],item['companies'],p(item['mean_return'],2),p(item['median_return'],2),
                item['relative_samples'],p(item['mean_relative'],2),p(item['median_relative'],2),
                p(item['relative_win'],1)] for item in study),lines)
    lines.extend(['样本受到当前样本池筛选、重叠持有期及可获取行情的影响。港股收盘与汇率晚于 A 股收盘，只用于收盘后研究。详见 '+local('A/H 折价研究',(RESEARCH/'A-H折价研究.md').as_posix())+'。',''])
    return lines

def diagnostic_report_lines(data):
    """Quantitative cross-check summary generated from the same frozen diagnostics snapshot."""
    diag = data.get('diagnostics') or {}
    if not diag:
        return []
    out = ['### 交叉诊断的量化结果','',
           '各项交叉诊断的处理边界不同：保险按NBV增速与利润率分层的P/EV用于主估值；反向DCF和银行DDM模型用于交叉核对，不回写参数、主估值或得分。报告与工作簿保留推导前提，诊断价不能当成目标价或券商一致预期。', '']
    for issue in diag.get('issues',[]):
        out.append(f"- {issue['name']} {issue['reason']}，不影响主模型。")
    for row in diag.get('reverse_dcf') or []:
        joint = f"同时把折现率降至模型下沿{row['inputs']['rlo']:.2%}并将期末归母现金率设为五年最高代理"
        out.append(f"- **{row['name']}反向DCF**：现价{row['price']:.2f}元、中性{row['central']:.2f}元、修复{row['recovery']:.2f}元。维持其他中心假设，单靠一个变量追平现价需r={row['r_only']['required']*100:.2f}%（与中性相差{-row['r_only']['required_drop_bp']:+.1f}个基点）、g={row['g_only']['required']*100:.2f}%、前四年收入增速h={row['h_only']['required']*100:.2f}%、期末归母现金率={row['end_only']['required']*100:.2f}%；五年最高归母现金率代理为{row['history_max']*100:.2f}%。{joint}，模型价为{row['value_rlo_with_history_max_margin']:.2f}元"+('，仍低于现价。' if not row['history_margin_reaches_price_at_rlo'] else '，虽可高于现价，但仍属联合参数边界，不等同于稳态现金率已经兑现。'))
    nbv = [x for x in (diag.get('insurance_nbv') or []) if x.get('eligible_for_group_target')]
    if nbv:
        detail = '；'.join(f"{x['name']}{x['tier']}档：NBV同比{x['nbv_yoy_pct']:.2f}%、NBVM {x['nbvm_pct']:.2f}%，目标P/EV {x['target_pev_low']:.2f}/{x['target_pev_mid']:.2f}/{x['target_pev_high']:.2f}倍，压力/中性/修复{ x['val_stress']:.2f}/{x['val_central']:.2f}/{x['val_recovery']:.2f}元" for x in nbv)
        out.append('- **保险NBV分层**：增速低/中/高分别<8%／8–20%／≥20%，NBV利润率低/中/高分别<18%／18–22%／≥22%，各给0/1/2分；目标P/EV中值＝0.55＋0.10×两项合计分，三档为中值±0.05倍。'+detail+'。这是透明的规则校准，不是统计置信区间；EV以披露值按10%年化滚至估值日并扣除期间已除息普通股现金，8%–12%敏感性见保险复核研究；集团与寿险口径均限制横比。')
    members = diag.get('insurance_nbv') or []
    outside = [x for x in members if not x.get('eligible_for_group_target')]
    if outside:
        items = []
        for x in outside:
            central = next((s.get('val_central_final') for s in data['stocks'] if s['code'] == x['code']), None)
            items.append(f"{x['name']}的NBV为{x['nbv_yi']:.2f}亿元、NBVM {x['nbvm_pct']:.2f}%均为派生代理，人身险口径P/EV备忘{ x['memo_human_life_target_price_low']:.2f}/{x['memo_human_life_target_price_mid']:.2f}/{x['memo_human_life_target_price_high']:.2f}元，主模型仍为剩余收益{central:.2f}元")
        out.append('- **非集团P/EV样本**：'+'；'.join(items)+'。不能把它与集团市值直接相除或纳入集团P/EV排名。')
    banks = diag.get('bank_ddm') or []
    if banks:
        detail = '；'.join(x["name"] + ddm_summary(x) for x in banks)
        comparable = [x for x in banks if x.get('ddm_vs_ri_pct') is not None]
        consistent = sum(bool(x.get('consistent_with_ri')) for x in comparable)
        zones = Counter(x["price_zone"] for x in banks)
        out.append(f'- **银行DDM交叉**：派息率取完整年度现金分红除以同年归母净利润；前五年ROE线性收敛，随后十年线性衰减至股权成本、期末按账面值计，与主模型剩余收益同一路径。'
                   f'{len(comparable)}家可比较，其中{consistent}家DDM中性值落在RI主值±10%内。'
                   f'现价低于压力值{zones["低于压力值"]}家，在区间内{zones["区间内"]}家，高于修复值{zones["高于修复值"]}家，区间不可用{zones["区间不可用"]}家。'
                   '两种模型共用净资产、ROE、派息与衰减假设，结果相近仍有同向偏差风险。RI用于主排名。')
        out.append('  - 逐家压力／中性／修复（元），超出模型约束的情景以“—”表示。'+detail+'。')
    anchors = diag.get("dividend_anchor", [])
    if anchors:
        usable = [x for x in anchors if x["value"] is not None]
        opposite = [x["name"] for x in usable if x.get("opposite_direction")]
        out.append(f'- **分红对照**：{len(usable)}家有可用对照，其中{sum(x["scope"]=="同行" for x in usable)}家使用同行样本。'
                   f'主值与分红对照分处现价两侧的有{len(opposite)}家' + ('（'+'、'.join(opposite)+'）' if opposite else '') +
                   '。分红对照不使用本公司股价、预测利润率、账面净资产、ROE或折现率估价。'
                   '反向DCF沿用原模型，只反推临界值。逐家公司见[估值复核](模型/研究/估值复核.md)。')
    out.extend(['', '上述方法与复算见[反向DCF量化复核](模型/研究/反向DCF量化复核.md)、[保险NBV分层与估值复核](模型/研究/保险NBV分层与估值复核.md)、[银行DDM交叉估值](模型/研究/银行DDM交叉估值.md)。', ''])
    return out


def pool_leaders(chosen):
    if not chosen:
        return '本期没有企业入选研究池。'
    prefix = '默认参数下的前三名' if len(chosen) >= 3 else '入选企业'
    return f"{prefix}为 **{'、'.join(small(s) for s in chosen[:3])}**。"


def coverage_note(stocks):
    eligible = sum(s['eligible'] for s in stocks)
    held = sum(bool(s.get('publication_hold')) for s in stocks)
    fallback = sum(bool(s.get('pe_fallback')) and not s.get('publication_hold') for s in stocks)
    pe, pb = (sum(s.get(k) is not None for s in stocks) for k in ('pe_pos','pb_pos'))
    return (f'全样本中 {eligible} 家符合研究池资格，{held} 家暂停估值。'
            f'同花顺 PE 分位可用 {pe} 家，PB 分位可用 {pb} 家。'
            f'发布估值中 {fallback} 家采用东方财富同日 PE，替代倍数不补算 PE 分位。')


def summary():
    industry=DATA.get('industry_valuation')
    chosen=sorted([s for s in STOCKS if s['selected']],key=lambda s:s['global_rank'])
    above=sum(s['price_status']=='高于区间' for s in chosen)
    hist=DATA['history']
    pe_gaps=[abs(s['em_primary_pe_gap_pp']) for s in STOCKS if s['em_primary_pe_gap_pp'] is not None]
    pb_gaps=[abs(s['em_primary_pb_gap_pp']) for s in STOCKS if s['em_primary_pb_gap_pp'] is not None]
    sources = [s[k+'_pos_source'] for s in STOCKS for k in ('pe','pb') if s.get(k+'_pos') is not None]
    def gap_note(name,gaps):
        return (f'{name} 可比 {len(gaps)} 家，平均绝对差 {sum(gaps)/len(gaps):.2f}、最大 {max(gaps):.2f} 个百分点'
                if gaps else f'{name} 无可比样本')
    bank_branch = [s['name'] for s in STOCKS if s['sector'] == '银行' and common.bank_uses_recent_branch(s)]
    bank_branch_note = '、'.join(bank_branch) if bank_branch else '本期无'
    insurance_tiers = common.insurance_tier_summary([s for s in STOCKS if s['sector'] == '保险']) or '无可用分层'
    lines=['# A 股行业均衡研究池（未回测）','',
           f'**{len(SECTORS)} 个行业 · {len(STOCKS)} 家公司 · {len(chosen)} 家入选**','',
           f'收盘 {DATA["asof"]}，TTM 财报截至 {DATA["periods"]["ttm"]}。按合格人数分配名额，7 家及以上取前半、向上取整且最多 5 家。6 家及以下最多 3 家。最终得分至少 {SELECTION["min_score"]} 分，含全部加减分。同分按代码。','',
           coverage_note(STOCKS),'',
           local('投资优先级与估值模型 Excel（静态快照）',EXCEL),'',
           '## 行业均衡研究池','',
           pool_leaders(chosen) + f'研究池中 **{above} 家高于各自估值上限**。行业配额和分数决定研究顺序，价格位置单列供定价判断。价格区间单位为元。']
    table(['研究池次序','公司','行业','行业名次','分数','收盘／模型价格区间','中性价空间','估值状态','PE／PB十年分位','年度股息率'],
          ([s['global_rank'],small(s),s['sector'],s['rank'],n(s['score'],2),n(s['price'])+' / '+interval(s['fair_plo'],s['fair_phi']),
            p(s['central_gap']),
            s['price_status'],f"{p(s['pe_pos'])} / {p(s['pb_pos'])}",p(s['div_yield'])] for s in chosen),lines)
    fallback = [s for s in STOCKS if s.get('pe_fallback')]
    holds = [s for s in STOCKS if s.get('publication_hold')]
    if fallback or holds:
        lines.extend(['## 倍数来源与个股隔离',''])
        if fallback:
            lines.extend([f'同花顺PE当日走势未更新，{len(fallback)}家采用东方财富同日PE并留空PE十年分位；PB仍以同花顺为主，官方走势滞后部分按收盘价延伸。', ''])
        if holds:
            table(['企业','PE 来源','发布状态'],([small(s),s['valuation_source'],
                s.get('publication_hold')] for s in holds),lines)
        else:
            lines.extend(['全部采用来源与本地报表还原、东方财富同日数据核对通过，无暂停发布公司。明细见模型快照的 valuation_source 与 market_checks。',''])
    lines.extend(['## 财报、红利窗口与入选依据','',
        '全样本保留综合分供研究。先应用股息率、毛利率、市值、经营现金流、红利完整性、发布检查与最低分，再以合格人数计算行业名额。'])
    table(['公司','报告期','披露日','使用情况','五年分红窗口','资格与入选情况'],
          ([small(s),s['period'],s['notice'],s['period_status'],
            '–'.join(map(str,s['dividend_window'][::4])) if s.get('dividend_window') else '无完整窗口',
            '、'.join(s['eligibility_reasons']) or ('入选' if s['selected'] else '超过行业名额')]
           for s in sorted(STOCKS,key=lambda s:s['code'])),lines)
    lines.extend(['## 投资前复核','',
        '本报告是单日快照。历史估值分位使用当下样本及可找回的行情和财报，不能据此推算策略收益。检验筛选规则时，应按历史披露口径和当期可交易证券滚动建池，覆盖退市样本，计入交易成本并验证样本外结果。 '+
        web('CFA Institute 回测方法', 'https://www.cfainstitute.org/insights/professional-learning/refresher-readings/2026/backtesting-and-simulation'),
        '',
        '行业现金流的折现率、正常化利润率、再投资和终值会同时影响估值。应用到个股时，优先核对分部贡献、净债务与联营资产的权益桥、扩产承诺及现金分红覆盖。下方敏感性检验列示当前快照在不同设定下的变化。',''])
    lines.extend(['## 当前快照敏感性检验','', '按单项情景重算。模型估值余量权重变动时其余因子权重按比例调整；护城河中性化时四项分数统一为 50，权重照常。名单变动按与默认入选名单（研究池）的对称差计数。',''])
    baseline={s['code'] for s in chosen}
    table(['情景','研究池家数','高于上限','研究池名单变动','研究池前三'],
          ([label,len(result),sum(x['price_status']=='高于区间' for x in result),
            len({s['code'] for s in result} ^ baseline),'、'.join(s['name'] for s in result[:3])]
           for label,result in scenarios(DATA)),lines)
    if industry:
        lines.extend(["零增长情景将显式期及永续期增长率设为零，经营现金流保持起点水平，"
                      "剩余收益法以起点ROE为正常化目标并将留存率设为零，随后按十年衰减至股权成本。净债务、投资资产、有限期矿山分红和直接倍数法（含P/EV）沿用原口径。", ""])
    lines.extend(ah_section())
    lines.extend([f'## {len(SECTORS)} 个行业估值与入选','',
      ('压力、中性、修复三种情景按行业估值。行业倍数由各公司估值区间折算后取中位数。历史汇总只纳入能验证上市满五年的公司。'
       if industry else '基本面估值按行业用 PB、归一化扣非 PE、两阶段商业化 PS 或 P/FCF。行业区间取公司倍数上下端的中位数。历史 PE TTM 和 PB 仅纳入能验证上市满 5 年的公司。星号表示只有一家合格公司，历史区间仅展示。'),''])
    rows=[]
    tracks=[]
    for k in SECTORS:
        members=group(k)
        typ={'PB':'PB','PE':'PE（扣非）','PS':'PS（两阶段商业化）','FCF':'P/FCF（混合）'}[SECTORS[k][0]]
        hist_count,pe_low,pe_high,pb_low,pb_high,*_=DATA['valuation_history'][k]
        leaders_here='、'.join(s["name"] for s in members if s.get('is_true_leader')) or '无'
        picked='、'.join(s['name'] for s in members if s['selected']) or '暂无'
        rows.append([local(k, (SUB_INDUSTRIES / TITLE).as_posix() + '#sector-' + k),f'{len(members)}／{hist_count}'+('*' if hist_count==1 else ''),
         *([industry[k]['method']] if industry else []),
         interval(mid(members,'fair_mlo'),mid(members,'fair_mhi'))+' '+(band(k,members)[2] if industry else typ),
         interval(pe_low,pe_high),interval(pb_low,pb_high),leaders_here,picked])
    table(['行业','公司数／历史合格',*(['估值方法'] if industry else []),'基本面倍数','历史 PE TTM P25–P75','历史 PB P25–P75','方向龙头','入选顺序'],rows,lines)
    for name, lead in DATA['leaders'].items():
        held='、'.join(s['name']+(f"（第{s['leader_rank']}名）" if s.get('leader_rank') else '（无可比名次）')
                       for s in STOCKS if s.get('leader_group')==name)
        members=lead['members']
        absent=[m['name'] for m in members if m.get('amount_yi') is None or m.get('period')!=lead['period']]
        missing=lead['declared_count']-len(members)
        coverage=f"{len(members)-len(absent)}/{len(members)}/{lead['declared_count']}"
        why=[]
        if missing:
            why.append(f'缺少 {missing} 家身份' if missing>0 else '成员数超过声明')
        if absent:
            why.append('缺少同口径利润的公司有'+'、'.join(absent))
        decision='。'.join([lead.get('status','—')]+why)
        source=web('同花顺来源',lead.get('evidence_url') or 'https://basic.10jqka.com.cn/') if lead.get('evidence_url') else '同花顺'
        tracks.append([name, coverage,held,f'{lead["first_name"]}（{lead["first_code"]}）' if lead.get('first_amount') is not None else '—',n(lead.get('first_amount')),
                       f'{lead["second_name"]}（{lead["second_code"]}）' if lead.get('second_amount') is not None else '—',n(lead.get('second_amount')),
                       n(lead.get('ratio')),
                       f'{lead.get("period", "—")} · {lead.get("metric", "扣非净利润")}',
                       decision,source])
    lines.extend([f'## {len(tracks)} 个同花顺细分方向龙头核验','',
       f"按同花顺 F10 行业对比可见成员排名，同行不占研究池名额。任一家披露年报或中报即切换，全池以 {DATA['leader_policy']['anchor']} 为基准，比较上一期 {DATA['leader_policy']['period']} 的累计扣非净利润，单位为亿元。季度报告不触发切换。覆盖列为可比数、识别数、行业对比可见成员数。"])
    lines.extend(['方向内至少两家同行具备同期可比金额、前两名扣非净利润均为正时，第一名相对第二名达到3倍加1分、5倍加2分、7倍及以上加3分，最高3分；第二名、其他名次或倍数不足者不加分。负值或缺失金额不判真龙头。真龙头加分计入总分，不进入估值区间，也不再把同一事实叠加成估值溢价。各方向具体报告期、口径与同花顺来源见下表。',''])
    table(['同花顺细分方向','可比/识别/同行','模型内公司（方向名次）','第一名','第一名扣非／亿元','第二名','第二名扣非／亿元','第一／第二倍数','报告期与口径','核验结论','来源'],tracks,lines)
    lines.extend([f'## {len(SECTORS)} 个行业未来周期定调',''])
    table(['行业','半年','3–5 年','8–10 年','验证指标'],
          ([sector,f"{sb} 分 · {sy}",f"{mb} 分 · {my}",f"{lb} 分 · {ly}",watch]
           for sector in SECTORS for sb,mb,lb,sy,my,ly,watch in [DATA['outlook'][sector]]),lines)
    lines.extend(['## 模型与可编辑参数','',
       '用巴菲特关于持久资本回报的思路，把财务结果作为护城河的可量化代理。行业报告还列出了需要用公告核验的品牌、渠道、成本、转换壁垒或特许经营假设。'+web(*MOAT),'',
       '最终得分范围为 0–100 分。各行业按未四舍五入的最终得分排名、筛选。详见[逐公司核查](模型/研究/公司治理与财务风险核查.md)。'])
    table(['因子','默认权重','计分规则'],([f[0],f'{f[1]}%',f[2]] for f in FACTORS),lines)
    method_labels = {'enterprise': '正常化企业FCFF', 'owner_cycle': '中周期股东现金流',
                     'revenue': '收入与现金利润率折现', 'cash_bridge': '经营现金流＋超额现金',
                     'sotp_core_investments': '核心经营PE＋股权投资NAV'}
    sector_methods = {}
    for stock in STOCKS:
        method = (stock.get('forecast_inputs') or {}).get('method')
        if method in method_labels:
            sector_methods.setdefault(method, set()).add(stock['sector'])
    special_text = '；'.join(f"{method_labels[method]}（{'、'.join(sorted(sector_methods[method]))}）"
                             for method in method_labels if method in sector_methods)
    lines.extend([
      '1. 权重、入选规则与风险参数保存在模型快照和代码中；Excel「权重」只是当前参数的静态说明，不是公式输入区。修改后须重跑组装、估值和重建。',
      '2. 扩展因子仅为预留位置，默认权重为 0、当前不参与计分；启用须改模型数据和评分代码并重建，Excel 中没有填写该因子的输入区。',
      '3. 行业要求回报率、永续增长率、专用经营假设、治理事实与扣分参数都由模型输入生成；调整公告、财务、参数或源码后，按模型说明依次重组装、估值并生成工作簿。',
      '4. 工作簿只保留七张可见表，不含隐藏行列、公式或动态数组；六张结果表冻结表头与关键列并启用表头筛选，默认显示全部记录。Markdown 行业报告、总榜与工作簿来自同一份快照，重建时逐表校验一致。',
      '',
      '## 估值方法与结果边界','',
      '每家公司同时给出压力、中性、修复三种情景。中性价用于估值因子；压力与修复只定义区间，不表示修复情景必然兑现。逐家实际方法、参数和结果见[模型说明](模型/说明/模型说明.md)与[估值复核](模型/研究/估值复核.md)。','',
      '- 银行与证券使用剩余收益（PB-ROE）。集团险企以报告期每股内含价值乘按NBV增速与NBV利润率分层的目标P/EV作为主估值；本期分层：' + insurance_tiers + '。剩余收益只作交叉。',
      '- 其余公司按行业特征使用正常化企业现金流、中周期股东现金流、收入与现金利润率折现、正常化EV/EBITDA、金融股权加回等方法。专用预测仅用于有相应经营数据的企业，不能把行业通用名称套到每家公司。',
      '- 剩余收益按五年显式计算，随后十年把目标ROE线性衰减至要求回报率r，衰减期后剩余收益为零、期末价值等于账面净资产；不再设永续超额ROE终值，g不控制剩余收益。银行股权成本在CAPM上统一加4个百分点行业特定风险溢价，其余行业不加。',
      '- 保险分层基于半年报NBV增速与利润率，EV按统一规则滚至估值日并扣除期间股息，属于透明规则而非统计校准；终值占比较高的企业依赖较强的经营假设。定量交叉诊断、折现率、利润率、期限与终值敏感性及逐家局限见估值复核，不能把模型误差当成确定高估或低估。',
      '- 现价与原始中性价双向偏离达到1.5倍仅提示估值分歧，仍可参与综合评分；入选表示规则下综合得分及行业内相对次序靠前，不等于充分安全边际或买卖建议。','',
      '## 估值复核、企业估值及真龙头加分','',
      '历史估值位置因子占6%，按同花顺官方分位计分：每项有效指标=100×(1−分位)，PE、PB均适用时各占一半；同花顺PE缺失且东方财富同日PE核对通过时，只用PB分位。滚动归母净利润、PE或PB非正，或存在重大差异时暂停该公司估值。东方财富分位只作辅助核验，不计入该因子。模型估值余量因子占10%，按中性情景股权价与收盘价计算；真龙头身份、护城河分和行业长波分均不直接改估值价。','',
      '行业历史倍数只作对照，当前主估值来自各行业的基本面模型、专用预测或行业专用方法；三档结果、计分中性价及敏感性见《逐公司估值复核》，个别高分歧或高终值依赖公司应优先复核经营假设。','',
      '龙头核验以同花顺细分方向为单位，在同行排名中比较第一名与第二名的同报告期扣非净利润。方向内至少两家同行具备同期可比金额、前两名扣非净利润均为正时，第一名相对第二名达到3倍加1分、5倍加2分、7倍及以上加3分，最高3分；第二名或其他名次均不加分。真龙头加分只影响综合得分，不抬升模型估值。','',
      '## 周期情景','',
      '周期占总分 5%。半年、3–5 年、8–10 年的默认权重为 30%、40%、30%。半年看利率、库存及回款，中期看产能与需求兑现，长期看技术扩散、人口结构及资本回报。康波末段与 AI 早期扩散作为情景假设。 '+web(*WAVE),'',
      '**AI、金属与化工。** 数据中心扩容优先影响供电、配网、电缆与散热。IEA 估算 2030 年数据中心自身耗铜约占全球铜需求的 1%–2%，更大的铜需求背景是电网与电气化。化工的机会集中在通过验证并获得真实订单的电子、冷却及绝缘材料。通用化工还要消化新房下行及供给扩张。铜价敏感性见有色金属行业的逐公司估值。'+' · '.join(web(*s) for s in (DATA['macro_sources'][5],DATA['macro_sources'][6],DATA['macro_sources'][10])),'',
      '**利率、地产和城建。** 美联储 12 月 9 日加息至 4.00%–4.25%，国内 11 月两档 LPR 为 3.00% 和 3.50%。2026 年 1–10 月房地产投资、新开工及竣工同比下降 21.6%、24.4% 和 26.6%。家电、建材、银行以较低的新房需求中枢建模。城市存量更新、换新和海外收入分别作为缓冲。'+' · '.join(web(*s) for s in DATA['macro_sources'][:4]),'',
      f'**美伊与原油。** 宏观资料截至 {DATA["periods"]["macro_asof"]}。油气半年情景关注装运、库存与炼化价差，详见行业报告。 '+' · '.join(web(*s) for s in DATA['macro_sources'][7:9]),'',
      '8–10 年的石油判断以交通电动化、石化原料替代与低成本储量为主。 '+web(*DATA['macro_sources'][9]),'',
      '## 四类护城河如何评分','',
      f"四项合计 24%。{sum(bool(s.get('moat_report')) for s in STOCKS)} 家有分维度的年报记录。A 为直接证据，B 为部分支持，C 为间接线索，D 未证明竞争优势。对相对中性值 50 的偏差依次保留 100%、50%、25%、0%。"+web(*DATA['macro_sources'][-1]),'',

      '## 估值历史、财报和分红核验','',
      f'- **主分位来源。** 同花顺 F10 十年日度走势（period=10）。有效序列中 {sum("截取" in label for label in sources)} 条按估值日截取，{sum("延伸" in label for label in sources)} 条按收盘比续算，其中 {sum("生效股本" in label for label in sources)} 条同时按股本比调整。其余采用接口 quantile。东方财富辅助分位不计分。',
      '- **样本覆盖。** ' + sample_note(STOCKS),
      f"- **辅助核验。** 东方财富分位不计分。同花顺 PE 缺失时可按同日东财倍数和归母口径核对，PE 分位留空。{gap_note('PE',pe_gaps)}。{gap_note('PB',pb_gaps)}。",
      f'- **本地回算的用途。** 按同花顺及腾讯收盘、同花顺股本及披露后可用财报只回算本地月线 **{len(hist):,} 个公司月**，用于相对估值的历史倍数锚P25/P75及交叉核验；这些回算值不作为主分位。历史回算可能使用后来追溯修订的财报口径，缺数据月份不补值。',
      '- 同花顺三表与分季度指标为主。合并口径追溯调整时，经营分析分段合计原报单季和当期累计，非合并后全年备考数。PE 核验保留供应商比较期。ROE 和 ROA 用两期平均权益与资产，毛利率按营业收入加权，偏差采用同口径三表。年度股息率按最近完整财年派现总额除以当期总市值，送转不计现金。',
      '- 同花顺提供财报、未复权收盘、股本、分红及官方估值分位。东方财富只作独立辅助核验：财报、行情、股息率及另一套日度估值分位，不替代主数据，也不计入历史估值位置因子。 '+' · '.join(web(*item) for item in SOURCES),'',
      '工作簿只保留七张可见表（投资优先级、行业估值、企业估值、红利质量、两地定价、权重、说明），不含隐藏行列与公式；结果表冻结表头与关键列并启用表头筛选，默认显示全部记录。逐公司因子细项、治理事件、历史分位、本地回算月线与东财对照保存在模型快照和 `模型/研究` 文档中，不另设工作表；主分位采用同花顺 F10 官方值，东方财富只作辅助核验；红利质量五年明细单列在「红利质量」表。扩展因子默认权重为 0、当前不参与计分，如需启用须改模型数据与评分代码后重建。'
    ])
    hold=[s for s in STOCKS if s.get('val_partial') or s['price_status']=='估值缺失']
    disagree=[s for s in STOCKS if s.get('valuation_disagreement')]
    review_notes=[]
    if hold:
        review_notes += ['数据不足未形成三情景区间：'+'、'.join(small(s) for s in hold)+'；需补齐原始报表后再估值。','']
    if disagree:
        review_notes += ['本期估值分歧提示：'+'、'.join(small(s) for s in disagree)+'（现价与原始中性价偏离达到 1.5 倍，现价偏高或偏低均同规则提示；请结合正常化区间、情景与现价隐含条件判断，中性价不是目标价）。','']
    if industry:
        first=lines.index('## 估值方法与结果边界')
        last=lines.index('## 周期情景')
        lines[first:last]=[
            '## 估值情景与评分','',
            '每家公司同时给出压力、中性、修复三种情景。r为要求回报率，企业现金流与股东现金流使用各自口径；g为永续增长率。中性档用于计分，压力档提高r、降低g并弱化经营假设，修复档反向调整；剩余收益模型不使用g，压力与修复通过要求回报率及正常化ROE调整体现。三种情景都不是收益预测。逐家公司实际方法、计分结果与参数单位见下表及「行业估值」「企业估值」表。','',
            '- 银行与证券：股权价值＝当前普通股净资产＋五年显式剩余收益现值＋十年衰减期剩余收益现值。期初净资产乘ROE得出盈利，超过要求回报的部分按r折现；留存收益按ROE和留存率复利增加净资产。第六年起目标ROE线性衰减至要求回报率r，衰减期后剩余收益为零、期末价值等于账面净资产；不再设永续超额ROE终值，g不控制剩余收益。银行股权成本在CAPM上统一加4个百分点行业特定风险溢价（判断参数，来源与敏感性见模型说明）；证券综合券商的目标ROE受9.5%上限约束，属于保守假设。'+web(*PB),
            '- 银行的质量分支：按年报数据自动判定，满足近三年年报ROE逐年下降且TTM ROE低于上一年年报的银行，把常态ROE改为85%TTM＋15%最近年报（本期：' + bank_branch_note + '）；其余情形保持65%TTM＋35%三年均值。年报趋势及影响见公司治理与财务风险核查和估值复核；条件由数据计算，不设公司名单。',
            '- 保险：以报告期每股集团内含价值乘分层目标P/EV作为压力／中性／修复价。报告期NBV同比与NBV利润率各按0/1/2分，合计分越高目标倍数越高（0.55＋0.10×合计分，三档±0.05倍）；本期分层：' + insurance_tiers + '。目标倍数是透明规则而非统计置信区间；EV按10%年化从披露日滚至估值日并扣除期间已除息普通股现金，集团/寿险范围等口径限制仍须横比，8%–12%滚动敏感性见保险复核研究；剩余收益只作交叉，不反向调整主值。',
            '- 实业公司：没有专用预测时按行业通用引擎估计可分配现金流或正常化盈利，折现r、长期增长率g由行业参数与公司质量驱动。专用预测按经营数据与行业特征分派，本期覆盖：' + (special_text or '无') + '；其余公司按行业通用方法；估值复核表的“实际方法”列为逐家结果。',
            '- 高敏感公司：汽车、煤炭、有色等依赖正常化利润率或高终值，必须连同专项压力情景阅读；敏感性检验与交叉诊断都不消除参数不确定性。',
            *diagnostic_report_lines(DATA),
            '- 计分：模型估值余量因子（权重10%）＝50＋50×tanh〔ln（中性价／收盘价）÷0.7〕，现价越高该因子越低；现价与中性价偏离达到1.5倍仅标记分歧，不禁止入选。历史估值位置因子（权重6%）使用同花顺官方PE、PB分位，越低得分越高；同花顺缺少PE且东财同日PE核验通过时只用PB分位。非正倍数或滚动亏损暂停估值。分红收益因子（权重6%）按年度股息率3%至8%映射，低于3%不入选；红利质量因子（权重2%）考察各公司完整五年窗口内各年、五年平均与五年累计支付率、连续分红和支付率稳定性。单年支付率超过100%但低于103%且五年仅1次的可容忍；五年内2次及以上超过100%、任一年达到103%或以上、任一年为负、五年平均或累计支付率越界、连续分红不足3年即未达标；未达标不直接排除，按最严一档扣8分后仍可入选，待核不进入研究池，未达标保留已得因子分。最终得分已计入治理和经营风险。入选还受红利质量非待核、行业内名次、评分阈值与不满足估值条件的限制，详见「权重」、模型快照 `leaders` 与[公司治理与财务风险核查](模型/研究/公司治理与财务风险核查.md)。','',
            *review_notes,
            f'行业通用引擎按{len(DATA.get("sectors", {}))}个行业的经营特征配置；实际主要估值方法可能因公司输入不同而与行业默认值不同。专用预测的输入来自冻结快照；其风险在人工核验，不在评分公式本身。','',
            '真龙头：按同花顺细分方向同行排名，第一名与第二名采用同一报告期的扣非净利润，方向内至少两家同行具备同期可比金额、前两名扣非净利润均为正时，第一名相对第二名达到3倍加1分、5倍加2分、7倍及以上加3分，最高3分；未达阈值不得加分。真龙头只加总分、不抬升估值价。核验数值、报告期、证据与模型内公司名次见模型快照 `leaders` 与《投资优先级汇总》的龙头核验表。','',
        ]
    lines += ['', '## 分红财年与估值证据', '',
              '财年以已结转记录为准。滚动及三年平均扣非均不足以覆盖派现时暂停入选。可信度仅提示假设敏感性，不参与评分。', '']
    table(['公司','归属年','已实施次数','税前派现亿元','三年均息率','派现核查','估值可信度','限制'],
          ([small(s),s.get('div_year') or '待核',s.get('div_count') if s.get('div_count') is not None else '待核',
            n(s.get('div_cash'),2),p(s.get('div_yield_3y'),2),'、'.join(s.get('income_flags',[])) or '—',
            s.get('valuation_confidence','待核'),'、'.join(s.get('confidence_reasons',[])) or '—']
           for s in DATA['stocks']),lines)
    lines += ['', '### 券商财务缓冲', '']
    table(['公司','风险覆盖率','资本杠杆率','流动性覆盖率','净稳定资金率','缓冲分'],
          ([small(s),*(p(v,2) for v in (s.get('broker_ratios') or [None]*4)),n(s.get('factor2'),2)]
           for s in DATA['stocks'] if s['sector']=='证券'),lines)
    lines += ['', '### 路段价值', '',
              '金额为亿元。收入为半年金额。待核项保留账面值，已到期项不再外推。合并披露的金额按研究假设分摊，详见[路段依据](模型/研究/年度分红与收费公路.md)。','']
    table(['公司','路段','权益','截止日','收入','成本','压力现值','中性现值','修复现值','归母调整'],
          ([small(s),r['name'],p(r['share'],2),r['end'] or '待核',n(r['receipts'],2),n(r['cost'],2),
            *(n(v,2) for v in r['present']),n((r['present'][1]-r['book'])*r['share'],2)
            if r['end'] and r['end']>DATA['asof'] else '—']
           for s in DATA['stocks'] for r in s.get('road_values',[])),lines)
    from statistics import correlation
    from controls import score_weights,weighted_score
    weights=score_weights(DATA)
    pairs=[]
    for i,(left,_) in enumerate(weights):
        for j,(right,_) in enumerate(weights[:i]):
            values=[(s[left],s[right]) for s in DATA['stocks']
                    if s.get(left) is not None and s.get(right) is not None]
            if len(values)<10:
                continue
            x,y=zip(*values)
            if len(set(x))<2 or len(set(y))<2:
                continue
            r=correlation(x,y)
            if abs(r)>=.7:
                pairs.append([DATA['factors'][i][0],DATA['factors'][j][0],len(x),n(r,3)])
    lines+=['','### 因子重叠核查','',
            '仅列至少十家共同观测且皮尔逊相关系数绝对值达到 0.70 的因子对。相关程度只用于复核，不因单期相关自动调权。','']
    if pairs:
        table(['因子','对照','样本数','相关系数'],pairs,lines)
    else:
        lines+=['没有达到阈值的因子对。','']
    impacts=[]
    for index,(key,_) in enumerate(weights):
        rest=[w for w in weights if w[0]!=key]
        shifts=[abs(weighted_score(s,rest)[0]-s['score_base']) for s in DATA['stocks']]
        impacts.append([DATA['factors'][index][0],n(sum(shifts)/len(shifts),2),n(max(shifts),2)])
    lines+=['依次移除一项并将其余有效权重归一，计算基础分变动绝对值。','']
    table(['移除因子','平均变动','最大变动'],impacts,lines)
    emit(Path(SUMMARY),lines)


def review_status(stock):
    cases = [stock.get(key) for key in ('val_stress', 'val_central', 'val_recovery')]
    if stock.get('publication_hold'):
        return '估值暂停发布'
    if any(value is None or not math.isfinite(value) for value in cases):
        return '估值缺失'
    if stock.get('val_partial') or stock.get('valuation_review_hold'):
        return '估值暂停发布'
    if stock.get('val_central_final') is None or stock.get('price_status') == '估值缺失':
        return '计分估值缺失'
    reasons = []
    if not 0 <= cases[0] <= cases[1] <= cases[2] or cases[1] <= 0:
        reasons.append('情景顺序或中性值异常')
    if cases[0] == 0:
        reasons.append('压力价为零')
    if cases[2] > 0 and stock['price'] >= 2 * cases[2]:
        reasons.append('收盘至少为修复价两倍')
    terminal = stock.get('terminal_share_equity_lo')
    if terminal is not None and terminal >= .90:
        reasons.append(f'中性终值占股权价值 {terminal:.1%}')
    inputs = stock.get('forecast_inputs') or {}
    if reasons:
        return '优先核查 · ' + '，'.join(reasons)
    return '市价分歧' if stock.get('valuation_disagreement') else '可计算'


def valuation_review(data):
    from industry_valuation import run_cases

    def reverse_note(sector):
        codes = {s['code'] for s in data['stocks'] if s['sector']==sector and not s.get('publication_hold')}
        diag = data.get('diagnostics',{})
        messages = [f"{r['name']}在其他条件不变时，现价隐含折现率为{r['r_only']['required']:.2%}。"
                    for r in diag.get('reverse_dcf',[]) if r['code'] in codes]
        messages += [r['name']+r['reason'] for r in diag.get('issues',[]) if r['code'] in codes]
        return ' '.join(messages)

    # Qualitative limits are maintained separately from the recalculated scenario rows.
    limits = {
        '银行': '采用普通股剩余收益法。留存收益使用完整年度支付率，DDM 作为交叉诊断。',
        '保险': '集团险企的主P/EV以报告期NBV同比与NBV利润率各按0/1/2分分层，目标P/EV中值＝0.55＋0.10×合计分，三档±0.05倍；本期分层：' + (common.insurance_tier_summary([s for s in data['stocks'] if s['sector'] == '保险']) or '无') + '。这是可复核的规则校准，不是统计置信区间；EV按10%年化从披露日滚至估值日并扣除期间已除息普通股现金，8%–12%敏感性见保险复核研究；NBV利润率存在集团/寿险及派生代理差异，不能把各公司当完全同质。剩余收益只作交叉，部分公司RI与P/EV跨度仍大，不能据此反推主值。',
        '电力': '水电样本的来水、投资收益、少数股东及资本开支差异大，统一所有者收益路径只是代理；来水偏枯、上网电价与库容调度须另行压力测试。',
        '计算机设备': '收入与现金利润率分阶段折现，回款、研发与资本开支影响现金转化。' + reverse_note('计算机设备'),
        '高速公路': '按权益份额汇总各路段现金流现值与经营权账面值之差，调整归母净资产。未知期限不外推。',
        '化工': '经营、权益法投资与现金分派须分开核算，避免重复计价。',
        '家电': '家电样本的专用或通用DCF隐含的盈利倍数可能明显低于市场PE，对永续增长率、要求回报率及全球渠道资本效率敏感；不能把同一折现率当成监管公允价值，也不能用旧券商DCF参数反向调参。',
        '煤炭': '经营利润剔除投资收益，长期股权投资按持股明细与可回收性单列。长期煤价、资源税及维持资本开支影响终值。',
        '汽车及零部件': '汽车及零部件样本均用统一所有者收益三年显式路径（起点=中枢），三年即快速趋向正常所有者收益率，属审慎情景而非券商一致预测。整车看出口与新能源结构，零部件看海外产能、关税与客户集中；缺少SOTP证据时需以5–8年过渡及分部敏感性复核。',
        '食品饮料': '啤酒、乳品、软饮料均采用统一所有者收益 DCF；公司级现金桥配置已清空，超额现金统一在股权价值中单列。增长、费用率与现金转化均对估值敏感，高增长实现度决定模型与市价差。PE/EV EBITDA仅作外部交叉，不能把券商目标价直接填入模型。',
        '通信': '运营商采用统一所有者收益 DCF（超额现金单列），长期现金流高度依赖资本开支下行、ARPU、折旧税收护城及移动云盈利；终值占比高时须做Capex与分红桥的交叉核验。',
        '油气与石化': '经营现金流受油价、桶油成本和产量接续影响。长期股权投资按合并净额封顶、按回收风险折价。',
        '有色金属': '有色金属样本均按品种中周期价格锚正常化归母盈利并折现；商品价格、产量、成本、冶炼加工费、少数股东与权益法收益均可能偏离稳态。多矿种、多地区与多分部公司未做SOTP时，应作为高风险正常化代理而非点估值。',
        '证券': '按正常化ROE和账面净资产计算剩余收益。综合券商目标ROE上限9.5%，需检查自营波动、杠杆、净资本和财富管理费率。',
        '港口': '港口样本以核心经营现金流＋长期股权投资价值为主，股权投资加回、NAV折扣与超额现金需逐项证明。港口PB-ROE或股息率可外部对照，但不能直接替代各自的平台估值。',
    }
    methods = {'enterprise': 'FCFF', 'owner_cycle': '统一所有者收益 DCF（三年显式）', 'assets': '调整后资产净值',
               'segments_pe': '分部倍数', 'cash_bridge': '经营现金流＋超额现金',
               'revenue': '收入与现金利润率折现',
               'ev_ebitda': '周期正常化EV/EBITDA',
               'normalized_pe': '正常化市盈率', 'book_nav': '账面净资产NAV/PB',
               'sotp_core_investments': '核心经营PE＋股权投资NAV'}
    tracks = json.loads((Path(__file__).resolve().parents[2] / '数据/赛道经营与估值口径.json').read_text('utf8'))
    drivers = {row['赛道']: row['经营预测口径'] for row in tracks}
    stocks = data['stocks']
    statuses = {s['code']: review_status(s) for s in stocks}
    counts = Counter(status.split(' · ')[0] for status in statuses.values())
    priority = [s['name'] for s in stocks if statuses[s['code']].startswith('优先核查')]
    lines = ['# 行业与企业估值复核', '',
             f"基准日 {data['asof']}，覆盖 {len(stocks)} 家公司。三情景缺失 {counts['估值缺失']} 家，"
             f"计分估值缺失 {counts['计分估值缺失']} 家，模型暂停发布 {counts['估值暂停发布']} 家。"
             f"现价与原始中性价双向偏离达到 1.5 倍（现价偏高或偏低）的公司有 {sum(1 for s in stocks if (s.get('val_central') or 0) > 0 and (s.get('price') or 0) > 0 and ((s.get('price') or 0) >= 1.5 * s['val_central'] or s['val_central'] >= 1.5 * (s.get('price') or 0)))} 家。", '',
             f"**优先核查 {len(priority)} 家**　" + '、'.join(priority), '',
            '核查条件包括压力价为零、情景倒挂、中性值非正、中性终值占股权价值达到 90%、收盘达到修复价两倍，'
             '以及两种方法的中性价相差至少一倍或其中一项为零。这些条件用于安排核查顺序，独立于模型评分。', '',
             '价格单位为元/股，均为基本面模型口径。折现率上调一栏仅改变折现率，显式期经营路径固定。'
             '直接使用 P/EV、EV/EBITDA、PE、PB 或账面资产组合的主估值显示“不适用”。'
             '赛道核查项列出所需的经营数据，实际参与计算的假设见公司行。', '']
    lines.extend(['## 中性价逐项复算', '',
                  '空间按中性价除以收盘价减一。现金流折现行按每股列示，显式期现值、终值现值与净调整相加后以零托底。'
                  '净调整包括超额现金或企业价值转股权价值的调整及独立计价资产。终值占比以股权为分母，可能超过 100%。',
                  '', '增长对照仅将永续增速限制在模型无风险利率以内，收入法过渡期同步联动。'
                  '有限期对照保留显式期和其后 20 年现金流，之后经营残值为零。'
                  '两个对照独立计算，不代表储量年限或预测，不改变主值、名次或资格。其余方法见各行业表。', ''])
    def decomposition():
        from cost_of_capital import scenario_parameters
        for s in sorted(stocks, key=lambda s: -(s.get('central_gap') if s.get('central_gap') is not None else -2)):
            d = s.get('central_dcf')
            if not d or s.get('val_partial') or s.get('publication_hold'):
                continue
            sector = s['sector']
            parameters = scenario_parameters(s, data['sectors'][sector])
            g = min(d['growth'], s['cost_of_capital']['risk_free'])
            parameters[3:5] = [g, g]
            capped = run_cases(copy.deepcopy(s), data['industry_valuation'][sector],
                               parameters, data['asof'], market_rates=False)[1]
            tail = d['terminal'] * ((1+d['growth']) / (1+d['rate']))**20
            limited = max(0., d['explicit'] + d['terminal'] + d['bridge'] - tail)
            yield [s['name'], n(s['price']), n(s['val_central_final']), p(s['central_gap']),
                   p(d['rate'],2), p(d['growth'],2), str(d['years']), n(d['explicit']), n(d['terminal']),
                   n(d['bridge']), p(s.get('terminal_share_equity_lo')), n(capped), n(limited)]
    table(['企业','收盘','中性价','空间','折现率','永续增长','显式年数','显式现值','终值现值','净调整',
           '终值占股权','增长对照','有限期对照'], decomposition(), lines)
    for sector, profile in data['industry_valuation'].items():
        lines.extend(['## ' + sector, '', limits[sector], '',
                      profile['drivers'] + '。' + web(profile['source_name'], profile['source']), ''])
        members = [stock for stock in stocks if stock['sector'] == sector]
        for track in dict.fromkeys(stock['track'] for stock in members):
            lines.append(f'- **{track}**　{drivers[track]}')
        rows = []
        for stock in members:
            forecast = stock.get('forecast_inputs') or {}
            method = methods.get(forecast.get('method'), profile['method'])
            if sector == '保险':
                method = 'P/EV' if stock.get('ev_per_share') else '剩余收益'
            central = stock.get('val_central')
            shocked = None if stock.get('publication_hold') else run_cases(copy.deepcopy(stock), profile, data['sectors'][sector], data['asof'],
                                False, rate_shift=.01)[1]
            direct = (method == 'P/EV'
                      or forecast.get('method') in ('ev_ebitda','normalized_pe','book_nav','sotp_core_investments'))
            status = statuses[stock['code']]
            rows.append([stock['name'] + ' ' + stock['code'], stock['track'], method, n(central, 2),
                         '不适用' if direct else n(shocked, 2), status, stock.get('val_note', '')])
        table(['公司', '赛道', '实际方法', '中性价', '折现率上调 1 个百分点', '核查状态', '依据和局限'], rows, lines)
    anchors = (data.get("diagnostics") or {}).get("dividend_anchor", [])
    if anchors:
        lines.extend(["## 分红对照与同向偏差", "",
            "取同花顺最近完整财年税前现金分红总额，按当前总股本折算每股金额。剔除本公司和暂停发布样本，"
            "用每股分红除以其他公司正股息率的中位数，区间下限和上限分别按股息率第75和第25百分位计算。"
            "同行不足三家时改用跨行业样本作弱参考，总样本仍不足三家时留空。收盘优先用同花顺，备选收盘数量单列。", "",
            "主值与交叉值同时偏离区间时应回查共同输入。反向DCF复用原模型，不能视为独立证据。"
            "跨期派息、特殊分红、行业差异和市场整体定价偏差也会使对照失真。该区间只用于核查，不参与评分。", ""])
        table(["公司","样本","样本数","备选收盘数","每股分红","股息率中位数","对照区间","对照中位价","主值","核查提示"],
              ([x["name"], x.get("scope", "—"), x.get("peer_count", "—"), x.get("fallback_count", "—"),
                n(x.get("dps"), 3), p(x["yield_quartiles"][1], 2) if x.get("yield_quartiles") else "—",
                interval(x.get("low"), x.get("high")), n(x["value"]), n(x["primary"]),
                x["status"] + ("，与对照价分处现价两侧" if x.get("opposite_direction") else "")] for x in anchors), lines)
    from diagnostics import implied_driver
    implied = []
    for s in data['stocks']:
        sector = s['sector']
        item = implied_driver(s,data['industry_valuation'][sector],data['sectors'][sector])
        if item:
            label,unit,current,target = item
            fmt = (lambda x:p(x,2)) if unit=='%' else (lambda x:n(x,2)+unit)
            implied.append([s['name'],n(s['price']),n(s['val_central_final']),
                            p(s['val_central_final']/s['price']-1,2),label,fmt(current),fmt(target),
                            n(target/current,2)+' 倍'])
    if implied:
        lines.extend(['','## 现价隐含的经营条件','',
                      '仅反解一个变量。其余业务、折现率、增长、股本与现金转换假设均保持中性值。'
                      '把反解结果代回公式必须能够复现收盘价。隐含值用于定位分歧，不作为盈利预测或评分输入。',''])
        table(['公司','收盘价','中性价','中性价空间','仅变动此项','模型输入','现价所需','所需／输入'],implied,lines)
    emit(Path('模型/研究/估值复核.md'), lines)


def generate(data, output):
    global DATA, STOCKS, FACTORS, FACTOR_IDS, SECTORS, SELECTION, DEST, _SENSITIVITY
    DATA=data
    _SENSITIVITY=None
    DATA.setdefault('periods',{'ttm':data['stocks'][0]['period'],'macro_asof':data['asof'],
                              'solvency':next(s['f2_solvency_date'] for s in data['stocks'] if s['sector']=='保险'),
                              'leader_annual':f'{int(data["stocks"][0]["period"][:4])-1}-12-31',
                              'leader_ttm':data['leader_policy']['period']})
    STOCKS=data['stocks']
    FACTORS, SECTORS, SELECTION=(data[key] for key in ('factors','sectors','selection'))
    FACTOR_IDS=data['factor_ids']
    DEST=Path(output)
    ctx = ReportContext(data=data, stocks=STOCKS, factors=FACTORS, factor_ids=FACTOR_IDS,
                        sectors=SECTORS, selection=SELECTION, n=n, p=p, interval=interval,
                        web=web, local=local, table=table, small=small, group=group, mid=mid, band=band)
    sections = []
    for sector in SECTORS:
        sections.extend(sector_report(sector, ctx))
        sections.append('')
    emit(SUB_INDUSTRIES / TITLE, sections)
    summary()
    if data.get('industry_valuation'):
        valuation_review(data)
        from research_checks import reports
        reports(data, emit, review_status)
