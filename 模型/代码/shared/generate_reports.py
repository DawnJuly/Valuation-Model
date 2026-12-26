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
        configs.append(('显式期现金流增长设为零',(), 'zero_forecast_growth'))
    for label, indices, adjustment in configs:
        scenario = copy.deepcopy(data)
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
            for profile in scenario['industry_valuation'].values():
                profile['growth']=0
        if isinstance(adjustment,tuple):
            method,value=adjustment
            if method=='valuation':
                focal=scenario['factor_ids'].index(6)
                total=sum(x[1] for x in scenario['factors'])
                multiplier=(100-value)/(total-scenario['factors'][focal][1])
                for index,factor in enumerate(scenario['factors']):
                    factor[1]=value if index==focal else factor[1]*multiplier
            else:
                for assumption in scenario['sectors'].values():
                    assumption[1]+=value
                    assumption[2]+=value
        selected = update_prices_and_scores(scenario, cutoff)
        yield label, selected


def industry_quota(count):
    requested=(SELECTION['small_limit'] if count<=SELECTION['small_threshold']
               else math.ceil(count*SELECTION['ratio']))
    return min(count,SELECTION['cap'],requested)
TITLE='护城河与估值分析.md'
SUB_INDUSTRIES = Path('行业报告')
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
    return sorted((x for x in STOCKS if x['sector']==label),key=lambda x:x['rank'])

def mid(items,key):
    a=[s[key] for s in items if s[key] is not None]
    return median(a) if a else None

def table(head,rows,lines):
    lines.extend(['','| '+' | '.join(head)+' |','| '+' | '.join('---' for _ in head)+' |'])
    for row in rows:
        lines.append('| '+' | '.join(str(x).replace('|',r'\|').replace('\n',' ') for x in row)+' |')
    lines.append('')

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
        _SENSITIVITY={s['code'] for s in update_prices_and_scores(scenario,cutoff)}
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
    title='食品饮料（非白酒）' if ind=='食品饮料' else ind
    ratio_rule=(f"关注公司不超过 {SELECTION['small_threshold']} 家，名额最多三家"
                if len(items)<=SELECTION['small_threshold']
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
                      '', '每家列出压力、中性与修复三种情景；基本面中性价用于估值评分。现价高于中性估值时，估值因子按差距自然下调并提示分歧，不以价格高低取消估值或入选资格。对现金流不适用的公司采用周期EV/EBITDA、正常化PE、账面NAV或分部价值，三情景在进入排名前给出；模型中性价≤0时按最低情景0元保留并提示风险。'])
        held=[s for s in items if s.get('val_partial') or s['price_status']=='估值缺失']
        table(['公司','压力价 元','中性价 元','修复价 元','计分中性价 元','终值占比（中性／修复）','主要范围与缺口'],
              ([small(s),n(s['val_stress']),n(s['val_central']),n(s['val_recovery']),'—' if (s.get('val_partial') or s['price_status']=='估值缺失') else n(s['val_central_final']),share_range(s),s['val_note']]
               for s in items),lines)
        if held:
            lines.extend(['', '数据不足未形成三情景区间：' + '、'.join(small(s) for s in held) + '；需补齐原始报表后再估值。'])
        disagree=[s for s in items if s.get('valuation_disagreement')]
        if disagree:
            lines.extend(['', f'估值分歧提示：{"、".join(small(s) for s in disagree)} 现价达到中性价 1.5 倍以上，估值因子反映差距，请结合正常化区间与情景假设判断。'])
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
        lines.extend(['','归档样本只有一家，行业模型区间等于该公司区间，入选名额为一，仍需达到最低得分。'])
    if DATA.get('audit_revision'):
        affected=[s for s in items if s.get('cash_parent_share') is not None]
        if affected:
            lines.extend(['','合并经营现金流扣资本开支后，按近三年有效归母利润占比的中位数估算归母部分。有效年份少于两年时，使用期末权益占比。归母扣非部分保持原值。'])
            table(['公司','现金归母比例假设','依据','合并经营现金／合并净利 三年中位'],(
                [small(s),p(s['cash_parent_share'],2),s['cash_share_basis'],p(s['cfo3pct'])] for s in affected),lines)
        risky=[s for s in items if s['payout_flag'] in ('股息超过盈利','亏损期分红')]
        if risky:
            lines.extend(['','分红覆盖提示按实际除息每股股息与按当前股本折算的 TTM 归母每股收益比较。两者所属财年可能不同，仅提示持续性风险。'])
            table(['公司','税前股息率 TTM','分红／盈利估计','提示'],(
                [small(s),p(s['div_yield'],2),p(s['payout_proxy']),s['payout_flag']] for s in risky),lines)
    lines.extend(['','## 行业内优先级'])
    table(['行业名次','全样本名次','公司','最终得分','基础分','十年加分','A/H 加分','真龙头加分','回购注销加分','风险扣分','入选','收盘','模型倍数','企业估值区间','估值状态','中值余量'],
        ([s['rank'],s['full_rank'],small(s),n(s['score'],2),n(s['score_base'],2),n(s['bonus'],2),n(s['ah_bonus'],2),n(s.get('leader_bonus',0),2),n(s['buyback_bonus'],2),n(s['penalty'],2),'是' if s['selected'] else '—',n(s['price']),
          interval(s['fair_mlo'],s['fair_mhi']),'—' if s.get('valuation_review_hold') else interval(s['fair_plo'],s['fair_phi']),
          '估值待复核' if (s.get('val_partial') or s['price_status']=='估值缺失') else s['price_status'],'—' if (s.get('val_partial') or s['price_status']=='估值缺失') else p(s['fair_gap'])] for s in items),lines)
    held=[s for s in items if s.get('val_partial') or s['price_status']=='估值缺失']
    if held:
        lines.extend(['', '待复核或缺少估值的公司有' + '、'.join(small(s) for s in held) + '。'])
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
        'PE TTM与PB历史分位直接采用同花顺F10官方估值走势接口的quantile，按近十年日度观测、截至最新收盘日；原值0–100百分位点除以100转为项目0–1比例。表内分别统计官方有效日样本数，上市不足十年者从可得日期起算。官方分位同时计入历史估值位置因子（权重6%）：每项有效指标得100×(1−分位)，PE、PB均适用时等权平均。'])
    table(['公司','总市值','PE 动','PE TTM','PE 静','PB','PE 历史分位','PB 历史分位','股息率 TTM','历史 PEG','官方样本起点','有效日 PE/PB'],
        ([small(s),n(s['market'],1),n(s['pe_dyn']),n(s['pe']),n(s['pe_static']),n(s['pb']),p(s['pe_pos']),p(s['pb_pos']),
          p(s['div_yield']),n(s['peg']),s['pe_start'],f"{s['pe_n']} / {s['pb_n']}"] for s in items),lines)
    gaps=[]
    for s in items:
        changes=[abs(s[a]-s[b]) for a,b in (('pe_pos','pe_em_pct'),('pb_pos','pb_em_pct'))]
        if any(x>=.05 for x in changes):
            gaps.append([small(s),p(s['pe_pos']),p(s['pe_em_pct']),n(abs(s['pe_pos']-s['pe_em_pct'])*100,2),
                         p(s['pb_pos']),p(s['pb_em_pct']),n(abs(s['pb_pos']-s['pb_em_pct'])*100,2)])
    if gaps:
        lines.append('同花顺官方分位计入历史估值位置因子；东方财富日度估值分位只作独立辅助核验，不计入该因子，也不替换同花顺官方分位。下表列示两者绝对差至少5.00个百分点的公司；样本起点和可得区间不同，差异不等于官方数据错误。')
        table(['公司','同花顺 PE','东财 PE 辅助','PE 差（百分点）','同花顺 PB','东财 PB 辅助','PB 差（百分点）'],gaps,lines)
    else:
        lines.append('同花顺官方分位计入历史估值位置因子；东方财富日度估值分位仅作独立辅助核验，不计入该因子；本行业各公司与其差异均小于5.00个百分点。')
    earliest=(DATA.get('valuation_percentiles') or {}).get('official',{}).get('coverage',{}).get('earliest_sample_start','')
    short=[s for s in items if earliest and s['pe_start']!=earliest]
    if short:
        lines.extend(['', '官方日度样本不足十年的公司：'+'；'.join(f"{small(s)}（{s['pe_start']}起，{s['pe_n']}个有效日）" for s in short)+'。较短样本不补造历史，阈值比较需考虑起点差异。', ''])
    lines.extend(['## 盈利质量、现金与资产负债',''])
    table(['公司','营收 TTM','归母 TTM','扣非 TTM','ROE','ROA','毛利率','净利率','资产负债率','经营现金流','资本开支','自由现金流','FCF 收益率'],
        ([small(s),n(s['rev'],1),n(s['parent'],1),n(s['adj'],1),p(s['roe']),p(s['roa']),p(s['gross']),p(s['net_margin']),p(s['leverage']),
          n(s['cfo'],1),n(s['capex'],1),n(s['fcf'],1),p(s['fcfy'])] for s in items),lines)
    years=[x['year'] for x in reversed(items[0]['annual_finance'][:3])]
    table(['公司',*(f'{y}年扣非' for y in years),'三年 ROE 中位','三年 FCF 中位','五年 ROE 中位','五年扣非中位','累计扣非两年 CAGR'],
        ([small(s),*(n(x['adj'],1) for x in reversed(s['annual_finance'][:3])),p(s['roe3']),n(s['fcf3'],1),
          p(s['roe5']),n(s['adj5'],1),p(s['ytd_cagr2'])] for s in items),lines)
    flagged=[s for s in items if s['penalty'] or s.get('leader_bonus')]
    if flagged:
        table(['公司','基础分','十年加分','A/H 加分','真龙头加分','回购注销加分','风险扣分','最终得分','计分依据'],
              ([small(s),n(s['score_base']),n(s['bonus'],2),n(s['ah_bonus'],2),n(s.get('leader_bonus',0),2),n(s['buyback_bonus'],2),n(s['penalty'],2),n(s['score'],2),(s['risk_note'] or (s.get('leader_status') or ''))+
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
    verified=[s['moat_report'] for s in items if s.get('moat_report')]
    if verified:
        table(['公司','年报证据维度','披露事实','判断边界','出处'],
              ([e['name'],('无形资产','转换成本','网络效应','成本优势')[e['dimension']],e['fact'],e['boundary'],
                web(f"2025年报 PDF 第{e['page']}页",e['url'])] for e in verified),lines)
    sb,mb,lb,sy,my,ly,watch=DATA['outlook'][ind]
    lines.extend(['## 行业周期展望','',f'**半年 {sb} 分。** {sy}','',f'**3–5 年 {mb} 分。** {my}','',
                  f'**8–10 年 {lb} 分。** {ly}','',f'验证指标包括{watch}。'])
    table(['公司','无形资产','转换成本','网络效应','成本优势','半年','3–5 年','8–10 年','周期综合','主要敞口'],
          ([small(s),*s['moat_scores'],s['cycle_short'],s['cycle_medium'],s['cycle_long'],n(s['factor8'],1),s['cycle_reason']] for s in items),lines)
    sector_model.cycle_note(ctx, lines, items)
    lines.extend(['## 企业估值与同花顺细分方向龙头核验',''])
    table(['公司','同花顺细分方向','模型内名次','基本面 元','历史参考' if method else '历史校准','第一／第二扣非净利润倍数','真龙头判定','真龙头加分','企业估值 元'],
          ([small(s),s['leader_group'],s.get('leader_rank','—'),interval(s['fund_lo'],s['fund_hi']),
            ('可对照' if s['history_reference'] else '—') if method else ('采用' if s['history_applied'] else '—'),n(DATA['leaders'][s['leader_group']]['ratio']),
            s.get('leader_status','—'),n(s.get('leader_bonus',0),2),interval(s['fair_plo'],s['fair_phi'])] for s in items),lines)
    lines.extend(['同花顺细分方向全市场第一、第二名的扣非净利润与来源保存在模型快照 `leaders`，完整明细见《投资优先级汇总》的龙头核验表。仅全方向排名第一且扣非净利润至少为第二名3.00倍的公司获得真龙头加分；估值区间本身不含该加分。',''])
    if DATA.get('review_policy') and typ in ('PB','PE'):
        table(['公司','情景基本面 元' if method else '混合锚基本面 元','TTM 交叉核对 元' if method else 'TTM 基本面 元','盈利锚复核'],
              ([small(s),interval(s['fund_lo'],s['fund_hi']),interval(s['ttm_fund_lo'],s['ttm_fund_hi']),
                s['anchor_review']] for s in items),lines)
    sector_model.valuation_detail(ctx, lines, items)
    fallback = [s for s in items if s.get('close_url')]
    if fallback:
        lines.extend(['当日未复权收盘采用腾讯日线及新浪交叉核对值：'+'、'.join(web(s['name'],s['close_url']) for s in fallback)+'。',''])
    sector_model.closing_note(ctx, lines, items)
    lines.extend(['## 口径与来源','',
      '- 市盈率动以截至三季末累计归母利润年化，TTM 采用滚动四季利润，静态口径采用上一年度财报。历史 PEG 为正的 PE TTM 除以三年扣非 TTM 增速的百分点，要求两期扣非和增长均为正。',
      f'- 历史窗口为 {ago(date.fromisoformat(DATA["asof"]),10)+timedelta(days=1)} 至 {DATA["asof"]}。用未复权收盘、同花顺股本和交易日前已披露财报回算。历史财报可能含后续追溯修订。缺数据的月份留空。',
      '- 股息率采用近 12 个月已除息的税前 A 股每股股息，分红收益因子（权重 6%）按股息率 2.5%–8% 线性映射为 0–100 分（高于 8% 为 100）。红利质量因子（权重 2%）使用 2021–2025 年现金分红、归母净利润与 2015 年以来的连续分红年数：年度支付率允许一次小幅超限，五年内仅一年超过 100% 但低于 103% 的可容忍；五年内 2 次及以上超过 100%、任一年达到 103% 或以上、任一年为负，或五年平均、累计支付率不在 0–1，或连续分红不足 3 年，即未达标；未达标不直接排除，按最严一档扣 8 分后仍可入选，待核不进入研究池。因子分由支付率约束 50 分、连续性 25 分与五年累计股息率 25 分组成，未达标保留已得因子分。FCF 为经营现金流减购建长期资产现金支出。同比的前期扣非为非正时留空。银行、保险及证券的毛利率不适用；金融企业的现金流需按行业口径单独解读。',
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
        table(['公司','H股代码','A股收盘 元','H股收盘 港元','H股折合人民币 元','A/H 折溢价','近三年样本月数','三年分位','中性价 元','收盘低于中性价','档位','A/H 加分'],
              ([small(by_code[row[0]]) if row[0] in by_code else row[1],row[2],n(row[5]),n(row[6],3),n(row[8]),p(row[9],2),row[11],
                p(row[12]) if row[12] is not None else '—',n(row[10]),
                '是' if row[10] is not None and row[5]<row[10] else '否',row[14],
                f'+{row[15]:.0f}' if row[15] else '—'] for row in shown),lines)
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
           '各项交叉诊断的处理边界不同：保险按NBV增速与利润率分层的P/EV用于主估值；反向DCF、银行DDM和高速逐路模型用于交叉核对，不回写参数、主估值或得分。报告与工作簿保留推导前提，诊断价不能当成目标价或券商一致预期。', '']
    for row in diag.get('reverse_dcf') or []:
        joint = ('即使同时把r降至模型下沿10%并把第八年归母现金率提高到五年最高代理' if not row['history_margin_reaches_price_at_rlo'] else '把r降至模型下沿10%并推高终点归母现金率至五年最高代理附近')
        out.append(f"- **{row['name']}反向DCF**：现价{row['price']:.2f}元、中性{row['central']:.2f}元、修复{row['recovery']:.2f}元。维持其他中心假设，单靠一个变量追平现价需r={row['r_only']['required']*100:.2f}%（较中心低{row['r_only']['required_drop_bp']:.1f}个基点）、g={row['g_only']['required']*100:.2f}%、前四年收入增速h={row['h_only']['required']*100:.2f}%、期末归母现金率={row['end_only']['required']*100:.2f}%；五年最高归母现金率代理为{row['history_max']*100:.2f}%。{joint}，模型价为{row['value_rlo_with_history_max_margin']:.2f}元"+('，仍低于现价。' if not row['history_margin_reaches_price_at_rlo'] else '，虽可高于现价，但仍属联合参数边界，不等同于稳态现金率已经兑现。'))
    nbv = [x for x in (diag.get('insurance_nbv') or []) if x.get('eligible_for_group_target')]
    if nbv:
        detail = '；'.join(f"{x['name']}{x['tier']}档：NBV同比{x['nbv_yoy_pct']:.2f}%、NBVM {x['nbvm_pct']:.2f}%，目标P/EV {x['target_pev_low']:.2f}/{x['target_pev_mid']:.2f}/{x['target_pev_high']:.2f}倍，压力/中性/修复{ x['val_stress']:.2f}/{x['val_central']:.2f}/{x['val_recovery']:.2f}元" for x in nbv)
        out.append('- **保险NBV分层**：增速低/中/高分别<8%／8–20%／≥20%，NBV利润率低/中/高分别<18%／18–22%／≥22%，各给0/1/2分；目标P/EV中值＝0.55＋0.10×两项合计分，三档为中值±0.05倍。'+detail+'。这是透明的规则校准，不是统计置信区间；EV停留于2026-06-30，未加至年末的时间价值，集团与寿险口径、国寿全公司NBVM代理均限制横比。')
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
        detail = '；'.join(f"{x['name']}{x['ddm_low']:.2f}/{x['ddm_central']:.2f}/{x['ddm_high']:.2f}元（隐含r {x['ddm_implied_coe']*100:.2f}%，较RI中性{x['ddm_vs_ri_pct']:+.2f}%）" for x in banks)
        consistent = sum(bool(x.get('consistent_with_ri')) for x in banks)
        below = [x['name'] for x in banks if x.get('price_zone') == '低于压力值']
        coverage = f'{len(banks)}家DDM中性值全部' if consistent == len(banks) else f'{len(banks)}家中{consistent}家的DDM中性值'
        out.append(f'- **银行DDM交叉**：以2025年度现金DPS／归母净利为派息基数，避免近12个月TTM分红跨期把交行、邮储等派息率抬高；五年ROE线性收敛，终值用清洁盈余恒等式。{coverage}'+'落在RI主值±10%内，'+('仅'+'、'.join(below)+'现价低于DDM压力值，其余在DDM压力至修复区间内；' if below else '现价均在DDM压力至修复区间内；')+'这不证明DDM与RI哪一个是真值，且派息、ROE与终值假设能令结果大幅移动，主排名仍是RI。')
        out.append('  - 逐家压力／中性／修复（元）：'+detail+'。')
    roads = diag.get('highway_roads') or {}
    base = (roads.get('base_illustrative') or {}).get('value_per_share')
    if base is not None:
        cases = roads.get('combined_scenarios') or []
        if cases:
            lo = min(x['value_per_share'] for x in cases); hi = max(x['value_per_share'] for x in cases)
            capital = roads.get('capital_structure') or {}; price = capital.get('price')
            ext = [x for x in (roads.get('sensitivities') or []) if x.get('group') == 'core_extension_upper_bound' and x.get('value_per_share') is not None]
            ext_text = ('；即便仅把沪宁收费期零追加capex延长10年，偏松上限也仅%.2f元' % max(x['value_per_share'] for x in ext)) if ext else ''
            out.append(f'- **宁沪高速逐路诊断**：2026H1年化、未核定期限路产按10年基准示意，按逐路到期日贴现并显式桥接其他资产账面、负债与少数股东权益后为{base:.2f}元，联合压力至修复情景{lo:.2f}–{hi:.2f}元；现价{price:.2f}元'+ (f'，比基准示意高{(price/base-1)*100:.2f}%' if price else '') + ext_text + '。逐路结果依赖半年报年化、维护capex收入4%、未核定路产10年等条件；该逐路结果不回写主模型，也不能把示意值当作目标价。')
    out.extend(['', '上述方法与复算见[反向DCF量化复核](模型/研究/反向DCF量化复核.md)、[保险NBV分层与估值复核](模型/研究/保险NBV分层与估值复核.md)、[银行DDM交叉估值](模型/研究/银行DDM交叉估值.md)、[宁沪高速逐路收费期估值](模型/研究/宁沪高速逐路收费期估值.md)。', ''])
    return out


def summary():
    industry=DATA.get('industry_valuation')
    chosen=sorted([s for s in STOCKS if s['selected']],key=lambda s:s['global_rank'])
    above=sum(s['price_status']=='高于区间' for s in chosen)
    hist=DATA['history']
    pe_gaps=[abs(s['pe_em_pct']-s['pe_pos'])*100 for s in STOCKS]
    pb_gaps=[abs(s['pb_em_pct']-s['pb_pos'])*100 for s in STOCKS]
    vp=(DATA.get('valuation_percentiles') or {}).get('official',{}).get('coverage',{})
    pe_obs=[s['pe_n'] for s in STOCKS if s.get('pe_n')]
    lowest=min(STOCKS,key=lambda s:s['pe_points'] if s.get('pe_points') is not None else float('inf'))
    lines=['# A 股行业均衡研究池（未回测）','',
           f'**{len(SECTORS)} 个行业 · {len(STOCKS)} 家公司 · {len(chosen)} 家入选**','',
           f'收盘 {DATA["asof"]}，TTM 财报截至 {DATA["periods"]["ttm"]}。7 家及以上取前半、向上取整且最多 5 家。6 家及以下最多 3 家。最终得分至少 {SELECTION["min_score"]} 分，含全部加减分。同分按代码。','',
           local('可编辑的投资优先级与估值模型 Excel',EXCEL),'',
           '## 行业均衡研究池','',
           f'默认参数下的前三名为 **{"、".join(small(x) for x in chosen[:3])}**。研究池中 **{above} 家高于各自估值上限**。行业配额和分数决定研究顺序，价格位置单列供定价判断。价格区间单位为元。']
    table(['研究池次序','公司','行业','行业名次','分数','收盘／模型价格区间','中性价／收盘 − 1','估值状态','同花顺PE／PB十年分位','股息率 TTM'],
          ([s['global_rank'],small(s),s['sector'],s['rank'],n(s['score'],2),n(s['price'])+' / '+interval(s['fair_plo'],s['fair_phi']),
            p(s['val_central_final']/s['price']-1) if s.get('val_central_final') is not None else '—',
            s['price_status'],f"{p(s['pe_pos'])} / {p(s['pb_pos'])}",p(s['div_yield'])] for s in chosen),lines)
    valued=sorted([s for s in STOCKS if s.get('val_central_final') is not None and s.get('price')],key=lambda s:(-(s['val_central_final']/s['price']-1),s['code']))
    lines.extend(['## 估值余量排序（全样本）','',
        f'按基本面中性价 ÷ 收盘 − 1 降序，覆盖全部 {len(valued)} 家可估值公司（样本池全部列出）；余量为正表示现价低于中性价。该排序只用价格位置，不含质量、护城河、成长、周期分与真龙头加分；综合分名次为全样本 full_rank。',''])
    table(['估值次序','公司','行业','综合分名次','收盘','中性价','中性价余量','估值状态'],
          ([i,small(s),s['sector'],s.get('full_rank','—'),n(s['price']),n(s['val_central_final']),p(s['val_central_final']/s['price']-1),s['price_status']]
           for i,s in enumerate(valued,1)),lines)
    lines.extend(['## 投资前复核','',
        '本报告是单日快照。历史估值分位使用当下样本及可找回的行情和财报，不能据此推算策略收益。检验筛选规则时，应按历史披露版本和当期可交易证券滚动建池，覆盖退市样本，计入交易成本并验证样本外结果。 '+
        web('CFA Institute 回测方法', 'https://www.cfainstitute.org/insights/professional-learning/refresher-readings/2026/backtesting-and-simulation'),
        '',
        '行业现金流的折现率、正常化利润率、再投资和终值会同时影响估值。应用到个股时，优先核对分部贡献、净债务与联营资产的权益桥、扩产承诺及现金分红覆盖。下方敏感性检验列示当前快照在不同设定下的变化。',''])
    lines.extend(['## 当前快照敏感性检验','', '按单项情景重算。模型估值余量权重变动时其余因子权重按比例调整；护城河中性化时四项分数统一为 50，权重照常。名单变动按与默认入选名单（研究池）的对称差计数。',''])
    baseline={s['code'] for s in chosen}
    table(['情景','研究池家数','高于上限','研究池名单变动','研究池前三'],
          ([label,len(result),sum(x['price_status']=='高于区间' for x in result),
            len({s['code'] for s in result} ^ baseline),'、'.join(s['name'] for s in result[:3])]
           for label,result in scenarios(DATA)),lines)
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
        leaders_here='、'.join(f'{s["name"]} +{s["leader_bonus"]:g}' for s in members if s.get('is_true_leader')) or '无'
        picked='、'.join(s['name'] for s in members if s['selected']) or '暂无'
        rows.append([local(k, (SUB_INDUSTRIES / TITLE).as_posix() + '#sector-' + k),f'{len(members)}／{hist_count}'+('*' if hist_count==1 else ''),
         *([industry[k]['method']] if industry else []),
         interval(mid(members,'fair_mlo'),mid(members,'fair_mhi'))+' '+(band(k,members)[2] if industry else typ),
         interval(pe_low,pe_high),interval(pb_low,pb_high),leaders_here,picked])
    table(['行业','公司数／历史合格',*(['估值方法'] if industry else []),'基本面倍数','历史 PE TTM P25–P75','历史 PB P25–P75','真龙头加分公司','入选顺序'],rows,lines)
    for name, lead in DATA['leaders'].items():
        held='、'.join(f'{s["name"]}（第{s.get("leader_rank", "—")}名）' for s in STOCKS if s.get('leader_group')==name)
        source=web('同花顺来源',lead.get('evidence_url') or 'https://basic.10jqka.com.cn/') if lead.get('evidence_url') else '同花顺'
        tracks.append([name,held,f'{lead["first_name"]}（{lead["first_code"]}）',n(lead.get('first_amount')),
                       f'{lead["second_name"]}（{lead["second_code"]}）' if lead.get('second_code') else '—',n(lead.get('second_amount')),
                       n(lead.get('ratio')),
                       f'{lead.get("period", "—")} · {lead.get("metric", "扣非净利润")}',
                       p(lead.get('leader_bonus',0),1),lead.get('status','—'),source])
    lines.extend([f'## {len(tracks)} 个同花顺细分方向龙头核验','',
       '同花顺细分方向按全市场对应方向的公司排名（不限于本模型50家），比较其公布的同报告期扣非净利润，单位亿元。'])
    lines.extend(['只有方向排名第一、且第一名扣非净利润至少为第二名3.00倍者才是真龙头，得+3.0分；第二名、其他名次或倍数不足者不加分。负值或缺失金额不判真龙头。真龙头加分计入总分，不进入估值区间，也不再把同一事实叠加成估值溢价。各方向具体报告期、口径与同花顺来源见下表。',''])
    table(['同花顺细分方向','模型内公司（方向名次）','第一名','第一名扣非／亿元','第二名','第二名扣非／亿元','第一／第二倍数','报告期与口径','加分','核验结论','来源'],tracks,lines)
    lines.extend([f'## {len(SECTORS)} 个行业未来周期定调',''])
    table(['行业','半年','3–5 年','8–10 年','验证指标'],
          ([sector,f"{sb} 分 · {sy}",f"{mb} 分 · {my}",f"{lb} 分 · {ly}",watch]
           for sector in SECTORS for sb,mb,lb,sy,my,ly,watch in [DATA['outlook'][sector]]),lines)
    lines.extend(['## 模型与可编辑参数','',
       '用巴菲特关于持久资本回报的思路，把财务结果作为护城河的可量化代理。行业报告还列出了需要用公告核验的品牌、渠道、成本、转换壁垒或特许经营假设。'+web(*MOAT),'',
       '最终得分＝有效因子加权基础分＋十年加分＋A/H 加分＋真龙头加分＋大规模回购注销加分－风险扣分，限制在 0–100 分。会计差错与盈利压力取较高扣分，再叠加披露质量、工商企业发债、高位减持及股权事项扣分；银行、保险、证券的持牌经营负债按规则判断。各行业按未四舍五入的最终得分排名、筛选。详见[逐公司核查](模型/研究/公司治理与财务风险核查.md)。'])
    table(['因子','默认权重','计分规则'],([f[0],f'{f[1]}%',f[2]] for f in FACTORS),lines)
    lines.extend([
      '1. 权重、入选规则与风险参数保存在模型快照和代码中；Excel「权重」只是当前参数的静态说明，不是公式输入区。修改后须重跑组装、估值和重建。',
      '2. 扩展因子仅为预留位置，默认权重为 0、当前不参与计分；启用须改模型数据和评分代码并重建，Excel 中没有填写该因子的输入区。',
      '3. 行业要求回报率、永续增长率、专用经营假设、治理事实与扣分参数都由模型输入生成；调整公告、财务、参数或源码后，按模型说明依次重组装、估值并生成工作簿。',
      '4. 工作簿只保留七张可见表，不含隐藏行列、公式或动态数组；六张结果表冻结表头与关键列并启用表头筛选，默认显示全部记录。Markdown 行业报告、总榜与工作簿来自同一份快照，重建时逐表校验一致。',
      '',
      '## 估值方法与结果边界','',
      '每家公司同时给出压力、中性、修复三种情景。中性价用于估值因子；压力与修复只定义区间，不表示修复情景必然兑现。逐家实际方法、参数和结果见[模型说明](模型/说明/模型说明.md)与[估值复核](模型/研究/估值复核.md)。','',
      '- 银行与证券使用剩余收益（PB-ROE）。四家集团险企以2026年半年报每股内含价值乘按NBV增速与NBV利润率分层的目标P/EV作为主估值：平安、国寿A档0.80／0.85／0.90倍，新华、太保C档0.60／0.65／0.70倍；剩余收益只作交叉，中国人保使用剩余收益。',
      '- 其余公司按行业特征使用正常化企业现金流、中周期股东现金流、收入与现金利润率折现、正常化EV/EBITDA、有限期路产现金流、金融股权加回等方法。专用预测仅用于有相应经营数据的企业，不能把行业通用名称套到每家公司。',
      '- 剩余收益按行业永续增长率g计算标准终值：第五年末净资产乘目标ROE与要求回报率r之差，除r－g并折现，不再乘1＋g；它隐含第六年起派息率上升至1－g／目标ROE。若r－g不超过1个百分点，则不输出有限终值。',
      '- 保险分层基于半年报NBV增速与利润率，EV时间价值未另加，属于透明规则而非统计校准；宇通、宁沪高速及终值占比较高的企业依赖较强的经营或期限假设。定量交叉诊断、折现率、利润率、期限与终值敏感性及逐家局限见估值复核，不能把模型误差当成确定高估或低估。',
      '- 现价达到中性价1.5倍仅提示估值分歧，仍可参与综合评分；入选表示规则下综合得分及行业内相对次序靠前，不等于充分安全边际或买卖建议。','',
      '## 估值复核、企业估值及真龙头加分','',
      '历史估值位置因子占6%，按同花顺官方分位计分：每项有效指标=100×(1−分位)，PE、PB均适用时各占一半；TTM归母净利润为正且PE为正时PE适用，PE不适用时只用PB，两项均不适用时留空并按其余有效因子归一，不按0分。东方财富分位只作辅助核验，不计入该因子。模型估值余量因子占10%，按中性情景股权价与收盘价计算；真龙头身份、护城河分和行业长波分均不直接改估值价。','',
      '行业历史倍数只作对照，当前主估值来自各行业的基本面模型、专用预测或行业专用方法；三档结果、计分中性价及敏感性见《逐公司估值复核》，个别高分歧或高终值依赖公司应优先复核经营假设。','',
      '龙头核验以同花顺细分方向为单位，在全市场排名中比较第一名与第二名的同报告期扣非净利润。只有方向第一名且第一名金额至少为第二名3.00倍时才判为真龙头，在总分中加3.0分；第二名或其他名次均不加分。真龙头加分只影响综合得分，不抬升模型估值。','',
      '## 周期情景','',
      '周期占总分 5%。半年、3–5 年、8–10 年的默认权重为 30%、40%、30%。半年看利率、库存及回款，中期看产能与需求兑现，长期看技术扩散、人口结构及资本回报。康波末段与 AI 早期扩散作为情景假设。 '+web(*WAVE),'',
      '**AI、金属与化工。** 数据中心扩容优先影响供电、配网、电缆与散热。IEA 估算 2030 年数据中心自身耗铜约占全球铜需求的 1%–2%，更大的铜需求背景是电网与电气化。化工的机会集中在通过验证并获得真实订单的电子、冷却及绝缘材料。通用化工还要消化新房下行及供给扩张。铜价敏感性见有色金属行业的逐公司估值。'+' · '.join(web(*s) for s in (DATA['macro_sources'][5],DATA['macro_sources'][6],DATA['macro_sources'][10])),'',
      '**利率、地产和城建。** 美联储 12 月 9 日加息至 4.00%–4.25%，国内 11 月两档 LPR 为 3.00% 和 3.50%。2026 年 1–10 月房地产投资、新开工及竣工同比下降 21.6%、24.4% 和 26.6%。家电、建材、银行以较低的新房需求中枢建模。城市存量更新、换新和海外收入分别作为缓冲。'+' · '.join(web(*s) for s in DATA['macro_sources'][:4]),'',
      f'**美伊与原油。** 宏观资料截至 {DATA["periods"]["macro_asof"]}。油气半年情景关注装运、库存与炼化价差，详见行业报告。 '+' · '.join(web(*s) for s in DATA['macro_sources'][7:9]),'',
      '8–10 年的石油判断以交通电动化、石化原料替代与低成本储量为主。 '+web(*DATA['macro_sources'][9]),'',
      '## 四类护城河如何评分','',
      f'四项合计 24%。{len(DATA["company_evidence"])} 家有公司级核验线索；其余公司按维度核查年报。达到持续商业优势证据标准的分项使用原判断，其余分项向 50 分收缩一半。 '+web(*DATA['macro_sources'][-1]),'',

      '## 估值历史、财报和分红核验','',
      f'- **主分位来源。** 50家公司的PE TTM、PB共100条序列直接取自同花顺F10官方估值走势接口（period=10，截至{DATA["asof"]}），脚本保存原始响应并校验后，采用接口返回的quantile原值；原值以0–100百分位点表示，例如{lowest["pe_points"]:.6f}显示为{lowest["pe_points"]/100:.2f}，项目内除以100记为0–1比例。未用本地回算结果替代官方主分位。',
      f'- **样本覆盖。** {int(vp.get("full_window_count",0))}家从{vp.get("earliest_sample_start","")}起有完整窗口，共{int(vp.get("instrument_count",50))*2}条PE/PB序列；另{len(vp.get("shorter_history",[]))}家从上市可得日起算（最早起点{vp.get("latest_sample_start","")}），有效日样本{min(pe_obs)}–{max(pe_obs)}个。较短历史不补值。',
      f'- **辅助核验。** 东方财富日度估值分位仅用于独立核验，不计入历史估值位置因子、不回写主分位。两者样本期不同，绝对差平均PE {sum(pe_gaps)/len(pe_gaps):.2f}、PB {sum(pb_gaps)/len(pb_gaps):.2f}个百分点，最大PE {max(pe_gaps):.2f}、PB {max(pb_gaps):.2f}个百分点；低于0.25阈值的判断PE同向{sum((s["pe_pos"]<.25)==(s["pe_em_pct"]<.25) for s in STOCKS)}/50、PB同向{sum((s["pb_pos"]<.25)==(s["pb_em_pct"]<.25) for s in STOCKS)}/50。行业报告的逐公司表列出差值至少5个百分点的公司。',
      f'- **本地回算的用途。** 按同花顺及腾讯收盘、同花顺股本及披露后可用财报只回算本地月线 **{len(hist):,} 个公司月**，用于相对估值的历史倍数锚P25/P75及交叉核验；这些回算值不作为主分位。历史回算可能使用后来追溯修订的财报口径，缺数据月份不补值。',
      '- TTM 流量按上一年年报加本年累计减上年同期。ROE 和 ROA 用两期平均权益与资产，毛利率及净利率从 TTM 财报计算。股息率为近 12 个月已除息的税前 A 股股息除以最新收盘价。',
      '- 同花顺提供财报、未复权收盘、股本、分红及官方估值分位。东方财富只作独立辅助核验：财报、行情、股息率及另一套日度估值分位，不替代主数据，也不计入历史估值位置因子。 '+' · '.join(web(*item) for item in SOURCES),'',
      '工作簿只保留七张可见表（投资优先级、行业估值、企业估值、红利质量、两地定价、权重、说明），不含隐藏行列与公式；结果表冻结表头与关键列并启用表头筛选，默认显示全部记录。逐公司因子细项、治理事件、历史分位、本地回算月线与东财对照保存在模型快照和 `模型/研究` 文档中，不另设工作表；主分位采用同花顺 F10 官方值，东方财富只作辅助核验；红利质量五年明细单列在「红利质量」表。扩展因子默认权重为 0、当前不参与计分，如需启用须改模型数据与评分代码后重建。'
    ])
    hold=[s for s in STOCKS if s.get('val_partial') or s['price_status']=='估值缺失']
    disagree=[s for s in STOCKS if s.get('valuation_disagreement')]
    review_notes=[]
    if hold:
        review_notes += ['数据不足未形成三情景区间：'+'、'.join(small(s) for s in hold)+'；需补齐原始报表后再估值。','']
    if disagree:
        review_notes += ['本期估值分歧提示：'+'、'.join(small(s) for s in disagree)+'（现价达到中性价 1.5 倍以上，保留低估值分并请结合正常化区间与情景假设判断）。','']
    if industry:
        first=lines.index('## 估值方法与结果边界')
        last=lines.index('## 周期情景')
        lines[first:last]=[
            '## 估值情景与评分','',
            '每家公司同时给出压力、中性、修复三种情景。r为要求回报率，企业现金流与股东现金流使用各自口径；g为永续增长率。中性档用于计分，压力档提高r、降低g并弱化经营假设，修复档反向调整；它们不是收益预测。逐家公司实际方法、计分结果与参数单位见下表及「行业估值」「企业估值」表。','',
            '- 银行与证券：股权价值＝当前普通股净资产＋五年超额回报现值＋终值现值。期初净资产乘目标ROE得出盈利，超过要求回报的部分按r折现；留存收益按目标ROE和留存率复利增加净资产。终值为第五年末剩余收益除r－g后折现，不再乘1＋g；它隐含第六年起派息率升至1－g／目标ROE。g为行业情景而非模型倒推值；r－g不超过1个百分点时不输出有限终值。证券综合券商的目标ROE受9.5%上限约束，属于保守假设。'+web(*PB),
            '- 银行的质量分支：仅对代码列明的11家银行启用，且须近三年年报ROE逐年下降、TTM ROE低于上一年年报，才把常态ROE改为85%TTM＋15%最近年报；其余情形保持65%TTM＋35%三年均值。名单、年报趋势及影响见公司治理与财务风险核查和估值复核；未列入名单或不符合条件的银行采用65%TTM＋35%三年均值。',
            '- 保险：四家以2026年半年报每股集团内含价值乘分层目标P/EV作为压力／中性／修复价。2026H1 NBV同比与NBV利润率各按0/1/2分，合计分越高目标倍数越高；中国平安、中国人寿为A档0.80／0.85／0.90倍，新华保险、中国太保为C档0.60／0.65／0.70倍。目标倍数是透明规则而非统计置信区间；EV未加至年末的时间价值，集团/寿险范围、国寿全公司NBVM代理等口径限制仍须横比，剩余收益只作交叉，不反向调整主值。中国人保缺集团同口径EV，其人身险EV仅作备忘，主模型仍用剩余收益。',
            '- 实业公司：没有专用预测时按行业通用引擎估计可分配现金流或正常化盈利，折现r、长期增长率g由行业参数与公司质量驱动。专用预测只用于有对应经营数据的企业：藏格矿业、中国海油、中国神华、陕西煤业、中煤能源、电投能源、青岛港使用正常化企业FCFF；宇通客车、福耀玻璃使用三年向中周期过渡的股东现金流；国电南瑞、海康威视使用收入与现金利润率分阶段折现；中远海能使用正常化EV/EBITDA；海天味业使用经营现金流并加回超额现金；上港集团使用核心经营PE＋股权投资NAV。其余公司按行业通用方法；估值复核表的“实际方法”列为逐家结果。',
            '- 高速与高敏感公司：主模型以宁沪高速合并经营现金流减约3.8亿元维持性开支（按2025年通行费收入4%假设）为股东现金代理，不扣利息、本金与少数股东，是有限期而非逐路段结果；逐路收费期与维持性资本开支另以专项诊断量化并披露，不回写主值。宇通、煤炭、有色等仍依赖正常化利润率或高终值，必须连同专项压力情景阅读；敏感性检验与交叉诊断都不消除参数不确定性。',
            *diagnostic_report_lines(DATA),
            '- 计分：模型估值余量因子（权重10%）＝50＋50×tanh〔ln（中性价／收盘价）÷0.7〕，现价越高该因子越低；达到中性价1.5倍仅标记分歧，不禁止入选。历史估值位置因子（权重6%）使用同花顺官方PE、PB分位，越低得分越高；PE不适用时只用PB，两项都不适用则留空并按其余有效因子归一。分红收益因子（权重6%）按近12个月股息率映射；红利质量因子（权重2%）考察2021–2025年各年、五年平均与五年累计支付率、连续分红与五年累计现金回报。单年支付率超过100%但低于103%且五年仅1次的可容忍；五年内2次及以上超过100%、任一年达到103%或以上、任一年为负、五年平均或累计支付率越界、连续分红不足3年即未达标；未达标不直接排除，按最严一档扣8分后仍可入选，待核不进入研究池，未达标保留已得因子分。最终得分＝有效因子加权基础分＋长期股权或十年加分＋A/H加分＋真龙头加分＋大规模回购注销加分－风险扣分；风险扣分包含治理、披露、发债、减持等常规项，重大会计更正与盈利骤降取较高项，再加红利质量未达标扣分。其中长期加分、A/H加分只对有证据的公司生效。入选还受红利质量非待核、行业内名次、评分阈值与不满足估值条件的限制，详见「权重」、模型快照 `leaders` 与[公司治理与财务风险核查](模型/研究/公司治理与财务风险核查.md)。','',
            *review_notes,
            '行业通用引擎按17个行业的经营特征配置；实际主要估值方法可能因公司输入不同而与行业默认值不同。专用预测的输入来自冻结快照；其风险在人工核验，不在评分公式本身。','',
            '真龙头：按同花顺细分方向全市场排名，第一名与第二名采用同一报告期的扣非净利润，只有第一名至少为第二名3.00倍才加3.0分；未达阈值不得加分。真龙头只加总分、不抬升估值价。核验数值、报告期、证据与模型内公司名次见模型快照 `leaders` 与《投资优先级汇总》的龙头核验表。','',
        ]
    emit(Path(SUMMARY),lines)


def review_status(stock):
    cases = [stock.get(key) for key in ('val_stress', 'val_central', 'val_recovery')]
    if any(value is None or not math.isfinite(value) for value in cases):
        return '估值缺失'
    if stock.get('val_partial') or stock.get('valuation_review_hold'):
        return '估值待复核'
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
    if inputs.get('method') == 'segment_fcff':
        low, high = sorted((inputs['fcff_cases'][1], inputs['ev_cases'][1]))
        if low <= 0 or high >= 2 * low:
            reasons.append(f"FCFF {n(inputs['fcff_cases'][1])} 元，倍数法 {n(inputs['ev_cases'][1])} 元")
    if reasons:
        return '优先核查 · ' + '，'.join(reasons)
    return '市价分歧' if stock.get('valuation_disagreement') else '可计算'


def valuation_review(data):
    from industry_valuation import run_cases

    by_name = {s['name']: s for s in data['stocks']}
    rv = {x['name']: x for x in data.get('diagnostics', {}).get('reverse_dcf', [])}
    nr, hik = rv['国电南瑞'], rv['海康威视']
    road = data.get('diagnostics', {}).get('highway_roads', {})
    road_scenarios = {x['name']: x['value_per_share'] for x in road.get('combined_scenarios', [])}
    road_extension = next((x['value_per_share'] for x in road.get('sensitivities', [])
                           if x.get('group') == 'core_extension_upper_bound' and x.get('value') == 10), None)
    road_price = by_name['宁沪高速']['price']
    road_base = road['base_illustrative']['value_per_share']

    # Qualitative limits are maintained separately from the recalculated scenario rows.
    limits = {
        '银行': '普通股剩余收益（PB-ROE）适合受资本约束的银行，但归母ROE、每股净资产与留存口径仍需逐家核对；11家指定银行走质量下行分支，其余用65%TTM＋35%三年均值。另以2025年度归母口径派息率做五年过渡后的清洁盈余DDM交叉，12家中性值均落在RI主值±10%内；平安银行、兴业银行现价低于DDM压力值，其余在DDM区间内。DDM只作诊断，不回写RI主值，也不把压力/修复价当作置信区间。',
        '保险': '四家集团险企的主P/EV以2026H1 NBV同比与NBV利润率各按0/1/2分分层：平安、国寿合计3分为A档，目标P/EV 0.80／0.85／0.90倍；新华、太保合计1分为C档，0.60／0.65／0.70倍。这是可复核的规则校准，不是统计置信区间；EV日为2026-06-30，未计至年末的时间价值，NBV利润率存在集团/寿险及派生代理差异，不能把四家当完全同质。剩余收益只作交叉，尤其新华、太保的RI与P/EV跨度仍大，不能据此反推主值；人保缺集团同口径EV，主模型仍用剩余收益。',
        '电力': '国投水电、川投参股水电与长电六库在来水、投资收益、少数股东及资本开支上差异大，统一水电现金平滑路径只是代理；来水偏枯、上网电价与库容调度须另行压力测试。',
        '计算机设备': f'海康威视主模型是收入与现金利润率分阶段折现，近年利润增速回升不保证现金率回到历史高点；政府与企事业回款、创新业务占比和研发效率是主要变量。反向DCF显示，其他条件固定时单靠r需降至{hik["r_only"]["required"]:.2%}、单靠g需{hik["g_only"]["required"]:.2%}、单靠前四年收入增速需{hik["h_only"]["required"]:.2%}或单靠期末归母现金率需{hik["end_only"]["required"]:.2%}才能追平现价；r取下沿且期末现金率达五年最高代理时估值{hik["value_rlo_with_history_max_margin"]:.2f}元可高于现价，但仍属联合边界。市场PE与模型DCF口径不同，不把券商PE目标价填入DCF，也不据此确认高估。',
        '高速公路': f'宁沪高速主模型是合并经营现金流减约3.8亿元维持性开支的有限期股东现金代理，不扣利息、本金与少数股东，并非逐路DCF；维持性开支按2025年通行费收入95.55亿元的4%假设（约3.82亿元），2025年养护成本4.41亿元，纯维持性资本开支未单独披露。独立交叉诊断按已披露收费期逐路贴现、未核定期限路产假设10年并显式桥接其他资产账面与净负债，基准示意{road_base:.2f}元，综合压力至修复{road_scenarios["combined_downside"]:.2f}–{road_scenarios["combined_upside"]:.2f}元，低于现价{road_price:.2f}元；即使沪宁收费期零追加capex延长10年的偏松上限也只有{road_extension:.2f}元。逐路结果依赖2026H1年化、维护capex收入4%、未核定路期限及其他资产账面，是条件情景，不回写主模型或当作目标价。',
        '航运': '仅中远海能使用正常化EV/EBITDA，结果依赖正常化EBIT利润率22.23%、收入319.7亿元、TTM折旧摊销40.4亿元、净债务264.2亿元及8/10/12倍退出倍数。正常化EBIT率将TTM单期高盈利封顶在五年均值的1.6倍；仅当TTM与最近完整年报同时高于该阈值时，才把当前利润率权重由15%平滑提高至25%。油运运价、船龄和租约周期波动大，不把周期高点永久化。',
        '化工': '当前仅藏格矿业采用钾肥经营FCFF＋巨龙铜业权益有限期分红估值；铜权益的产量、期限与折现未公开逐项验证，投资收益占归母高，需分开压力测试。其他化工公司当前不在50家样本池。',
        '家电': '美的、格力、海尔的专用或通用DCF隐含的盈利倍数可能明显低于市场PE，对永续增长率、要求回报率及全球渠道资本效率敏感；不能把同一折现率当成监管公允价值，也不能用旧券商DCF参数反向调参。',
        '煤炭': '四家均用正常化营业利润FCFF。煤价长协与现货占比、单位成本、安全环保资本开支、资源税与矿业权接续决定稳态；模型统一25%所得税，终值或经营利润率稍变会使结果大幅移动。神华、陕煤、中煤、电投能源的资产与税负还须个别核对。',
        '汽车及零部件': '宇通客车与福耀玻璃均用中周期股东现金流路径，三年即快速趋向正常现金率／利润率，属审慎情景而非券商一致预测。宇通的客车出口与新能源结构、福耀的美国关税、海外扩产与客户集中尚无足够SOTP证据，需以5–8年过渡及分部敏感性复核。',
        '食品饮料': '啤酒、乳品、软饮料的通用DCF及海天的现金桥均对增长、费用率与现金转化敏感；海天现金桥需检视超额现金定义，东鹏的高增长实现度决定模型与市价差。PE/EV EBITDA仅作外部交叉，不能把券商目标价直接填入模型。',
        '通信': '运营商采用资本开支后经营现金流折现，长期现金流高度依赖资本开支下行、ARPU、折旧税收护城及移动云盈利；终值占比高时须做Capex与分红桥的交叉核验。',
        '油气与石化': '中国海油用正常化营业利润FCFF，结果依赖长期油价、桶油成本与产量接续；不把当期高油价永久化。上游储量补充、资本开支与特别收益金是主要未单列风险。',
        '电气设备': f'当前仅国电南瑞采用收入与现金利润率分阶段DCF，订单、合同资产与研发资本化是收入兑现和现金流的基础。反向DCF显示其他条件不变时单靠r需降至{nr["r_only"]["required"]:.2%}、单靠g需{nr["g_only"]["required"]:.2%}、单靠前四年收入增速需{nr["h_only"]["required"]:.2%}或单靠期末归母现金率需{nr["end_only"]["required"]:.2%}才能追平现价，均超出相应模型区间/增长通道或五年历史最高代理；即使r取下沿10%并把终点现金率提到五年最高代理{nr["inputs"]["histmax_attributable_proxy"]:.2%}，价值{nr["value_rlo_with_history_max_margin"]:.2f}元仍低于现价{nr["price"]:.2f}元。当前DCF偏低是路径、增速与折现率共同假设，不证明市场定价错误；不按券商目标价改参数。',
        '有色金属': '紫金、中铝、云铝均按品种中周期价格锚正常化归母盈利并折现；商品价格、产量、成本、冶炼加工费、少数股东与权益法收益均可能偏离稳态。紫金多矿种、多地区风险及中铝多分部未做SOTP，应作为高风险正常化代理而非点估值。',
        '证券': '四家采用PB-ROE剩余收益并正常化自营等波动收益，综合券商目标ROE上限9.5%。仅招商证券的TTM起点（14.6%）及正常化锚（10.1%）均被上限约束至9.5%；中信证券仅TTM起点11.1%压至9.5%，正常化锚仍为9.0%；国泰海通（TTM 8.8%、锚8.0%）与中国银河（TTM 8.1%、锚7.7%）未触发上限。市场成交额、两融余额与投行周期性需单独压力测试，不能仅凭目标PB突破模型封顶。',
        '港口': '上港集团以核心经营现金流＋长期股权投资价值为主，股权投资加回、NAV折扣与现金桥需逐项证明；青岛港用正常化企业FCFF再作权益桥。港口PB-ROE或股息率可外部对照，但不能直接替代各自的平台估值。',
    }
    methods = {'enterprise': 'FCFF', 'owner_cycle': '中周期股东现金流', 'assets': '调整后资产净值',
               'segments_pe': '分部倍数', 'cash_bridge': '经营现金流＋超额现金',
               'revenue': '收入与现金利润率折现', 'pharma_segments': '药品分部估值',
               'segment_fcff': '分部收入FCFF＋EV/EBITDA互检', 'ev_ebitda': '周期正常化EV/EBITDA',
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
             f"计分估值缺失 {counts['计分估值缺失']} 家，模型待复核 {counts['估值待复核']} 家。"
             f"收盘达到原始中性价 1.5 倍的公司有 {sum(1 for s in stocks if (s.get('val_central') or 0) > 0 and (s.get('price') or 0) >= 1.5 * s['val_central'])} 家。", '',
             f"**优先核查 {len(priority)} 家**　" + '、'.join(priority), '',
            '核查条件包括压力价为零、情景倒挂、中性值非正、中性终值占股权价值达到 90%、收盘达到修复价两倍，'
             '以及两种方法的中性价相差至少一倍或其中一项为零。这些条件用于安排核查顺序，独立于模型评分。', '',
             '价格单位为元/股，均为基本面模型口径。折现率上调一栏仅改变折现率，显式期经营路径固定。'
             '直接使用 P/EV、EV/EBITDA、PE、PB 或账面资产组合的主估值显示“不适用”。'
             '赛道核查项列出所需的经营数据，实际参与计算的假设见公司行。', '']
    for sector, profile in data['industry_valuation'].items():
        params = list(data['sectors'][sector])
        params[1] += .01
        params[2] += .01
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
            elif sector == '食品饮料' and not forecast:
                method = '经营现金流 DCF'
            if forecast.get('method') == 'segment_fcff':
                method = '分部收入 FCFF' if forecast['primary_engine'] == 'fcff' else '第三年退出 EV/EBITDA 折现'
            if forecast.get('pipeline_peak'):
                method += '＋组合 rNPV'
            central = stock.get('val_central')
            shocked = run_cases(copy.deepcopy(stock), profile, params, data['asof'],
                                False)[1]
            direct = (method == 'P/EV'
                      or forecast.get('method') in ('ev_ebitda','normalized_pe','book_nav','sotp_core_investments'))
            status = statuses[stock['code']]
            rows.append([stock['name'] + ' ' + stock['code'], stock['track'], method, n(central, 2),
                         '不适用' if direct else n(shocked, 2), status, stock.get('val_note', '')])
        table(['公司', '赛道', '实际方法', '中性价', '折现率上调 1 个百分点', '核查状态', '依据和局限'], rows, lines)
    emit(Path('模型/研究/估值复核.md'), lines)


def generate(data, output):
    global DATA, STOCKS, FACTORS, FACTOR_IDS, SECTORS, SELECTION, DEST, _SENSITIVITY
    DATA=data
    _SENSITIVITY=None
    DATA.setdefault('periods',{'ttm':data['stocks'][0]['period'],'macro_asof':data['asof'],
                              'solvency':next(s['f2_solvency_date'] for s in data['stocks'] if s['sector']=='保险'),
                              'leader_annual':f'{int(data["stocks"][0]["period"][:4])-1}-12-31',
                              'leader_ttm':data['stocks'][0]['period']})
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
