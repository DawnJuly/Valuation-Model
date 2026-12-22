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
        ('龙头溢价归零', (), 'premium'),
        ('PE仅用TTM扣非', (), 'earnings'),
        ('ROE评分统一22%上限', (), 'roe'),
        ('最低分改为65', (), 'threshold'),
    ]
    if data.get('review_policy'):
        configs=[item if item[0]!='护城河权重归零' else ('护城河中性化',(), 'moat_neutral') for item in configs]
        configs.extend([(f'估值权重 {w}%',(),('valuation',w)) for w in (10,20,24)])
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
        if adjustment == 'premium':
            scenario['suppress_premium']=True
            for stock in scenario['stocks']:
                stock['premium'] = 0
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
 ('同花顺财务 F10','https://basic.10jqka.com.cn/astockpc/astockmain/index.html#/financen?code=600900'),
 ('同花顺股本','https://basic.10jqka.com.cn/600900/equity.html'),
 ('同花顺分红','https://basic.10jqka.com.cn/600900/bonus.html'),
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
    a,b=s.get('terminal_share_lo'),s.get('terminal_share_hi')
    return '—' if a is None or b is None else f'{a:.0%}–{b:.0%}'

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

def sensitivity(items):
    scores=[]
    for s in items:
        points=[(s[f'factor{i}'],f[1]) for i,f in zip(FACTOR_IDS,FACTORS) if i!=6 and s[f'factor{i}'] is not None]
        base=sum(a*b for a,b in points)/sum(b for _,b in points)-s['penalty']
        score=max(0,min(100,base+s['bonus']))
        scores.append((score,s['code'],base if DATA.get('review_policy') else score))
    return {code: (i,threshold) for i,(score,code,threshold) in enumerate(sorted(scores,key=lambda x:(-x[0],x[1])),1)}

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
    alt=sensitivity(items)
    quota=industry_quota(len(items))
    minimum=DATA['selection']['min_score']
    changed=[s['name'] for s in items if (alt[s['code']][0]<=quota and alt[s['code']][1]>=minimum)!=s['selected']]
    leaders='、'.join(small(s) for s in chosen) if chosen else '暂无'
    model,history,kind=band(ind,items)
    main='PB' if typ=='PB' else 'PE TTM'
    below=sum(s['price']<s['fair_plo'] for s in items if s['fair_plo'] is not None)
    within=sum(s['fair_plo']<=s['price']<=s['fair_phi'] for s in items if s['fair_plo'] is not None)
    above=sum(s['price']>s['fair_phi'] for s in items if s['fair_phi'] is not None)
    current=mid(items,'pb' if typ=='PB' else 'pe')
    sector_link=local('可调权重与估值 Excel',f'../{EXCEL}')
    root_link=local('各行业入选总榜',f'../{SUMMARY}')
    title='食品饮料（非白酒）' if ind=='食品饮料' else ind
    ratio_rule=(f"关注公司不超过 {SELECTION['small_threshold']} 家，名额最多三家"
                if len(items)<=SELECTION['small_threshold']
                else "按前 50% 向上取整，最多取五家")
    lines=[f'# {title}行业护城河与估值分析','',
           f'未做历史收益回测。收盘 {DATA["asof"]}，TTM 财报截至 {DATA["periods"]["ttm"]}。金额为人民币亿元，股价为元。','',
           f'{sector_link} · {root_link}','',
           f'本组关注 **{len(items)} 家**，{ratio_rule}，得分至少 **{minimum} 分**方可入选。研究池名单为 **{leaders}**。','',
           '## 合理估值区间','',
           f'行业模型区间为 **{model} 倍 {kind}**，取公司区间上下端的中位数。名义要求回报率为 **{p(rlo)}–{p(rhi)}**，名义永续增长率为 **{p(glo)}–{p(ghi)}**。两项均可在 Excel「行业估值」修改。','',
           f'满足上市观察期的公司历史 {main} 的 P25–P75 中枢为 **{history} 倍**，本期市场 {main} 中位数为 **{n(current)} 倍**。对照各自的模型价格，{below} 家低于区间、{within} 家在区间内、{above} 家高于区间。','',
           ('模型倍数由估值折算，仅用于行业尺度比较。历史 PE/PB 用于观察交易倍数。' if method else
            '历史 PE/PB 用于观察交易倍数。市场 PE TTM 使用归母利润，模型 PE 使用混合扣非，比较现价时以各公司的价格区间为准。')]
    if method:
        lines.extend(['',f'**{method["method"]}。** 主要检验{method["drivers"]}。 '+web(method['source_name'],method['source']),
                      '', '每家列出压力、中性与修复三种情景；含龙头溢价的中性价用于估值评分。现价高于中性估值时，估值因子按差距自然下调并提示分歧，不以价格高低取消估值或入选资格。对现金流不适用的公司采用周期EV/EBITDA、正常化PE、账面NAV或分部价值，三情景在进入排名前给出；模型中性价≤0时按最低情景0元保留并提示风险。'])
        held=[s for s in items if s.get('val_partial') or s['price_status']=='估值缺失']
        table(['公司','压力价 元','中性价 元','修复价 元','含溢价中性价 元','终值占比','主要范围与缺口'],
              ([small(s),n(s['val_stress']),n(s['val_central']),n(s['val_recovery']),'—' if (s.get('val_partial') or s['price_status']=='估值缺失') else n(s['val_central_final']),share_range(s),s['val_note']]
               for s in items),lines)
        if held:
            lines.extend(['', '数据不足未形成三情景区间：' + '、'.join(small(s) for s in held) + '；需补齐原始报表后再估值。'])
        disagree=[s for s in items if s.get('valuation_disagreement')]
        if disagree:
            lines.extend(['', f'估值分歧提示：{"、".join(small(s) for s in disagree)} 现价达到中性价 1.5 倍以上，估值因子反映差距，请结合正常化区间与情景假设判断。'])
        if ind=='银行':
            lines.extend(['', '银行账面净资产按留存收益复利增长：B_t＝B_(t−1)×(1＋当年 ROE×留存率)，留存率＝1−派息率（派息率缺失时按零留存估算）。'])
        high_terminal=[s['name'] for s in items if s.get('terminal_share_hi') is not None and s['terminal_share_hi']>.75]
        if high_terminal:
            lines.extend(['', f'高情景终值占比超过 75% 的公司：{"、".join(high_terminal)}。终值对永续增长率与折现率高度敏感，应结合 r/g 敏感性复核；该比例不参与计分。',''])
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
    table(['行业名次','全样本名次','公司','最终得分','基础分','十年加分','A/H 加分','回购注销加分','风险扣分','入选','收盘','模型倍数','企业估值区间','估值状态','中值余量'],
        ([s['rank'],s['full_rank'],small(s),n(s['score'],2),n(s['score_base'],2),n(s['bonus'],2),n(s['ah_bonus'],2),n(s['buyback_bonus'],2),n(s['penalty'],2),'是' if s['selected'] else '—',n(s['price']),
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
    lines.extend(['',('把模型估值余量权重设为 0 后，入选状态变化的公司有 **'+'、'.join(changed)+'**。') if changed else
        '把模型估值余量权重设为 0 后，本行业入选名单不变。','',
        '## 估值、分红与十年历史分位','',
        '历史分位采用近十年的月度收盘观测，当前月取截止日。表内 PE、PB 分别统计有效月数。'])
    table(['公司','总市值','PE 动','PE TTM','PE 静','PB','PE 历史分位','PB 历史分位','股息率 TTM','历史 PEG','样本起点','有效月 PE/PB','早期回算月'],
        ([small(s),n(s['market'],1),n(s['pe_dyn']),n(s['pe']),n(s['pe_static']),n(s['pb']),p(s['pe_pos']),p(s['pb_pos']),
          p(s['div_yield']),n(s['peg']),s['first'],f"{s['pe_n']} / {s['pb_n']}",s['early_n']] for s in items),lines)
    gaps=[]
    for s in items:
        changes=[abs(s[a]-s[b]) for a,b in (('pe_pos','pe_em_pct'),('pb_pos','pb_em_pct')) if None not in (s[a],s[b])]
        if any(x>=.05 for x in changes) or any(x is not None and x>=.10 for x in (s['overlap_pe'],s['overlap_pb'])):
            gaps.append([small(s),p(s['pe_em_pct']),p(s['pb_em_pct']),p(s['overlap_pe']),p(s['overlap_pb'])])
    if gaps:
        lines.append('列示与东财分位相差至少 5 个百分点，或同日重叠期倍数误差中位数达到 10% 的公司。')
        table(['公司','PE 分位仅东财','PB 分位仅东财','重叠期 PE 误差','重叠期 PB 误差'],gaps,lines)
    lines.extend(['## 盈利质量、现金与资产负债',''])
    table(['公司','营收 TTM','归母 TTM','扣非 TTM','ROE','ROA','毛利率','净利率','资产负债率','经营现金流','资本开支','自由现金流','FCF 收益率'],
        ([small(s),n(s['rev'],1),n(s['parent'],1),n(s['adj'],1),p(s['roe']),p(s['roa']),p(s['gross']),p(s['net_margin']),p(s['leverage']),
          n(s['cfo'],1),n(s['capex'],1),n(s['fcf'],1),p(s['fcfy'])] for s in items),lines)
    years=[x['year'] for x in reversed(items[0]['annual_finance'][:3])]
    table(['公司',*(f'{y}年扣非' for y in years),'三年 ROE 中位','三年 FCF 中位','五年 ROE 中位','五年扣非中位','累计扣非两年 CAGR'],
        ([small(s),*(n(x['adj'],1) for x in reversed(s['annual_finance'][:3])),p(s['roe3']),n(s['fcf3'],1),
          p(s['roe5']),n(s['adj5'],1),p(s['ytd_cagr2'])] for s in items),lines)
    flagged=[s for s in items if s['penalty']]
    if flagged:
        table(['公司','基础分','十年加分','A/H 加分','回购注销加分','风险扣分','最终得分','计分依据'],
              ([small(s),n(s['score_base']),n(s['bonus'],2),n(s['ah_bonus'],2),n(s['buyback_bonus'],2),n(s['penalty'],2),n(s['score'],2),s['risk_note']+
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
    lines.extend(['## 企业估值与赛道龙头核验',''])
    ttm_label='TTM 对最强同行' if DATA.get('leader_members') else '原前两名TTM'
    table(['公司','赛道','基本面 元','历史参考' if method else '历史校准','年报第一／第二',ttm_label,'公司溢价','企业估值 元'],
          ([small(s),s['track'],interval(s['fund_lo'],s['fund_hi']),
            ('可对照' if s['history_reference'] else '—') if method else ('采用' if s['history_applied'] else '—'),n(DATA['leaders'][s['track']]['ratio']),
            n(DATA['leaders'][s['track']]['ttm_ratio']),p(s['premium'],2),interval(s['fair_plo'],s['fair_phi'])] for s in items),lines)
    lines.extend(['该赛道的第一、第二名和扣非来源详见 Excel「龙头核验」。估值和溢价口径见总榜。',''])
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
      '- 股息率采用近 12 个月已除息的税前 A 股每股股息。FCF 为经营现金流减购建长期资产现金支出。同比的前期扣非为非正时留空。银行及保险的毛利率与 FCF 不适用。',
      '- 表内「—」表示无法计算、数据未披露或指标不适用。工作簿保留股息率、早期估值重叠核验及三季报原始公告链接。',
      '- 同花顺为财报、行情、股本和分红主源，东方财富作辅助核对。部分监管指标以公司公告为准。 '+' · '.join(web(*item) for item in SOURCES),
      '- 估值公式、模型权重和入选规则见'+root_link+'。此报告保留默认参数；编辑后查看 Excel 中实时计算的排名。'
    ])
    return [f'<a id="sector-{ind}"></a>', '', *lines]

RESEARCH = Path('Model/研究')

def _quantile(values, p):
    ordered=sorted(values)
    index=(len(ordered)-1)*p
    low=int(math.floor(index)); high=int(math.ceil(index))
    return ordered[low]+(ordered[high]-ordered[low])*(index-low)

def forecast_stats(rows):
    return {'n':len(rows),
            'mae':mean(abs(float(row['起点价'])-float(row['实际折合起点元'])) for row in rows),
            'hfq':mean(abs(float(row['后复权实际价'])-float(row['起点后复权价'])) for row in rows),
            'coverage':mean(row['区间覆盖']=='是' for row in rows),
            'width':mean((float(row['区间上限'])-float(row['区间下限']))/float(row['起点价']) for row in rows),
            'fit':sum(row.get('赛道拟合')=='是' for row in rows)}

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
        f'当前 {len(rows)} 对：{counts}。其中 {covered} 对至少有12个近三年同日历史月样本。仅当折价≤−3% 且 A 股收盘低于含龙头溢价的中性价时，按幅度加 1 分（−5%＜折价≤−3%）或 2 分（≤−5%），上限 2 分；计入最终得分，统一执行 {SELECTION["min_score"]} 分门槛。A 股已高于中性价时不加分。当前加分：'+('、'.join(bonuses) if bonuses else '无')+'。','']
    if shown:
        table(['公司','H股代码','A股收盘 元','H股收盘 港元','H股折合人民币 元','A/H 折溢价','近三年样本月数','三年分位','含溢价中性价 元','收盘低于中性价','档位','A/H 加分'],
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
    lines.extend(['样本受到当前研究池筛选、重叠持有期及可获取行情的影响。港股收盘与汇率晚于 A 股收盘，只用于收盘后研究。详见 '+local('A/H 折价研究',(RESEARCH/'A-H折价研究.md').as_posix())+'。',''])
    return lines

def forecast_section():
    path=Path(__file__).resolve().parents[1]/'数据/三年价格回测.csv'
    live=DATA.get('three_year_prices') or []
    if not path.exists() or not live:
        return []
    with path.open(encoding='utf-8-sig') as stream:
        rows=list(csv.DictReader(stream))
    if not rows:
        return []
    year=int(DATA['asof'][:4])
    recent=[row for row in rows if int(row['终点'][:4])>=year-1]
    all_stats=forecast_stats(rows)
    recent_stats=forecast_stats(recent)
    low=mean(row[12] for row in live)
    high=mean(row[13] for row in live)
    base=[row[11] for row in live if row[11] is not None]
    sources=Counter(row[15] for row in live)
    returns=sorted(float(row['实际折合起点元'])/float(row['起点价'])-1 for row in rows)
    q10,q50,q90,q99=_quantile(returns,.1),_quantile(returns,.5),_quantile(returns,.9),_quantile(returns,.99)
    by_track=defaultdict(list)
    for row in rows:
        by_track[row['赛道']].append(row['区间覆盖']=='是')
    covs=sorted((sum(v)/len(v), k) for k,v in by_track.items())
    low_txt='、'.join(f'{k} {c:.0%}' for c,k in covs[:4])
    full_n=sum(1 for c,_ in covs if c==1.0)
    fit_n=all_stats['fit']
    lines=['## 三年后复权价格预测与区间','',
        f'**10 倍误差改善（起点元 MAE 降至 {all_stats["mae"]/10:.2f} 元、后复权 MAE 降至 {all_stats["hfq"]/10:.2f} 元）没有实现，也不应作为承诺。** 现行点预测为起点价（零漂移），区间取起点价乘全样本历史对数收益的 10%–90% 分位；最近两个到期年（{year-1}–{year}）的十分之一目标为起点元 {recent_stats["mae"]/10:.2f} 元、后复权 {recent_stats["hfq"]/10:.2f} 元，同样未达。3 年 10 倍（+900%）位于样本极端尾部：三年实际涨跌幅 10%–90% 分位 {q10:.1%}~{q90:.1%}、中位 {q50:.1%}，99% 分位 {q99:.1%}（约 {1+q99:.1f} 倍）、最大 {returns[-1]:.1%}（约 {1+returns[-1]:.1f} 倍）。','',
        f'全窗口 {all_stats["n"]} 个公司季：零漂移后复权 MAE {n(all_stats["hfq"])} 元、起点元 MAE {n(all_stats["mae"])} 元；最近两个到期年 {recent_stats["n"]} 个公司季：后复权 {n(recent_stats["hfq"])} 元／起点元 {n(recent_stats["mae"])} 元。点预测保留零漂移；下表同时报告目标、区间和宽度，不对任何单一股票作收益承诺。','',
        f'两个候选也差于零漂移：盈利收益率候选后复权 MAE {n(mean(float(r["候选后复权绝对误差"]) for r in rows))} 元（最近两个到期年 {n(mean(float(r["候选后复权绝对误差"]) for r in recent))} 元），赛道加权中位数候选 {n(mean(float(r["赛道候选后复权误差"]) for r in rows))} 元（{n(mean(float(r["赛道候选后复权误差"]) for r in recent))} 元）。赛道历史倍数拟合覆盖 {fit_n}/{all_stats["n"]} 个公司季（{fit_n/all_stats["n"]:.1%}），其余回退 1.0（零漂移）。','',
        f'区间覆盖率：全窗口 {p(all_stats["coverage"])}（名义 80%）、最近两个到期年 {p(recent_stats["coverage"])}；平均宽度分别为起点价的 {p(all_stats["width"])} 与 {p(recent_stats["width"])}。分赛道覆盖率差异大（最低为 {low_txt}，{full_n} 个赛道为 100%），早期样本不足 30 笔时回退默认区间，故统一采用全样本区间（至少 30 笔到期样本；不足用默认 −55%/+65%）。','',
        f'当前 {len(live)} 家：目标收益 0.0%，区间平均为起点价 {p(low)} 至 {p(high)}，历史基率均值 {p(mean(base)) if base else "—"}，区间来源 '+ '、'.join(f'{k} {v}' for k,v in sources.most_common()) + '。历史基率是扩张窗口内已到期样本的正收益占比，仅作参考，不是概率模型（Brier 不优于常数基率，不用于加权）。','']
    table(['范围','公司季','零漂移后复权 MAE','十分之一目标（后复权）','零漂移起点元 MAE','区间覆盖率','平均宽度'],
          ([label,s['n'],n(s['hfq']),n(s['hfq']/10),n(s['mae']),p(s['coverage']),p(s['width'])]
           for label,s in (('全部',all_stats),(f'到期于 {year-1}–{year}',recent_stats))),lines)
    lines.extend(['A/H 折价不调整点预测与区间；它只用于相对价值复核。10 倍目标的否证依据、误差分解与逐赛道误差见 '+local('三年预测检验', 'Model/说明/三年预测检验.md')+'；当前预测明细见 '+local('三年价格预测', 'Model/数据/三年价格预测.csv')+'，逐笔回放见 '+local('三年价格回测', 'Model/数据/三年价格回测.csv')+'（含第 24 列“赛道拟合”）。',''])
    return lines

def summary():
    industry=DATA.get('industry_valuation')
    chosen=sorted([s for s in STOCKS if s['selected']],key=lambda s:s['global_rank'])
    above=sum(s['price_status']=='高于区间' for s in chosen)
    hist=DATA['history']
    diffs=DATA['overlap']
    overlap_pe=median(abs(x[4]) for x in diffs if x[4] is not None)
    overlap_pb=median(abs(x[7]) for x in diffs if x[7] is not None)
    lines=['# A 股行业均衡研究池（未回测）','',
           f'**{len(SECTORS)} 个行业 · {len(STOCKS)} 家公司 · {len(chosen)} 家入选**','',
           f'收盘 {DATA["asof"]}，TTM 财报截至 {DATA["periods"]["ttm"]}。7 家及以上取前半、向上取整且最多 5 家。6 家及以下最多 3 家。最终得分至少 {SELECTION["min_score"]} 分，含全部加减分。同分按代码。','',
           local('可编辑的投资优先级与估值模型 Excel',EXCEL),'',
           '## 行业均衡研究池','',
           f'默认参数下的前三名为 **{"、".join(small(x) for x in chosen[:3])}**。研究池中 **{above} 家高于各自估值上限**。行业配额和分数决定研究顺序，价格位置单列供定价判断。价格区间单位为元。']
    table(['研究池次序','公司','行业','行业名次','分数','收盘／模型价格区间','中性价／收盘 − 1','估值状态','PE／PB 分位','股息率 TTM'],
          ([s['global_rank'],small(s),s['sector'],s['rank'],n(s['score'],2),n(s['price'])+' / '+interval(s['fair_plo'],s['fair_phi']),
            p(s['val_central_final']/s['price']-1) if s.get('val_central_final') is not None else '—',
            s['price_status'],f"{p(s['pe_pos'])} / {p(s['pb_pos'])}",p(s['div_yield'])] for s in chosen),lines)
    valued=sorted([s for s in STOCKS if s.get('val_central_final') is not None and s.get('price')],key=lambda s:(-(s['val_central_final']/s['price']-1),s['code']))
    lines.extend(['## 估值余量排序（全样本）','',
        f'按含龙头溢价中性价 ÷ 收盘 − 1 降序，覆盖全部 {len(valued)} 家可估值公司（研究池内外均列）；余量为正表示现价低于中性价。该排序只用价格位置，不含质量、护城河、成长与周期分；综合分名次为全样本 full_rank。',''])
    table(['估值次序','公司','行业','综合分名次','收盘','中性价','中性价余量','估值状态'],
          ([i,small(s),s['sector'],s.get('full_rank','—'),n(s['price']),n(s['val_central_final']),p(s['val_central_final']/s['price']-1),s['price_status']]
           for i,s in enumerate(valued,1)),lines)
    lines.extend(['## 投资前复核','',
        '本报告是单日快照。历史估值分位使用当下样本及可找回的行情和财报，不能据此推算策略收益。检验筛选规则时，应按历史披露版本和当期可交易证券滚动建池，覆盖退市样本，计入交易成本并验证样本外结果。 '+
        web('CFA Institute 回测方法', 'https://www.cfainstitute.org/insights/professional-learning/refresher-readings/2026/backtesting-and-simulation'),
        '',
        '行业现金流的折现率、正常化利润率、再投资和终值会同时影响估值。应用到个股时，优先核对分部贡献、净债务与联营资产的权益桥、扩产承诺及现金分红覆盖。下方敏感性检验列示当前快照在不同设定下的变化。',''])
    lines.extend(['## 当前快照敏感性检验','', '按单项情景重算。估值权重变动时其余权重按比例调整；护城河中性化时四项分数统一为 50，权重照常。名单变动按与默认研究池的对称差计数。',''])
    baseline={s['code'] for s in chosen}
    table(['情景','研究池家数','高于上限','研究池名单变动','研究池前三'],
          ([label,len(result),sum(x['price_status']=='高于区间' for x in result),
            len({s['code'] for s in result} ^ baseline),'、'.join(s['name'] for s in result[:3])]
           for label,result in scenarios(DATA)),lines)
    lines.extend(ah_section())
    lines.extend(forecast_section())
    lines.extend([f'## {len(SECTORS)} 个行业估值与入选','',
      ('压力、中性、修复三种情景按行业估值。行业倍数由各公司估值区间折算后取中位数。历史汇总只纳入能验证上市满五年的公司。'
       if industry else '基本面估值按行业用 PB、归一化扣非 PE、两阶段商业化 PS 或 P/FCF。行业区间取公司倍数上下端的中位数。历史 PE TTM 和 PB 仅纳入能验证上市满 5 年的公司。星号表示只有一家合格公司，历史区间仅展示。'),''])
    rows=[]
    tracks=[]
    for k in SECTORS:
        members=group(k)
        typ={'PB':'PB','PE':'PE（扣非）','PS':'PS（两阶段商业化）','FCF':'P/FCF（混合）'}[SECTORS[k][0]]
        hist_count,pe_low,pe_high,pb_low,pb_high,*_=DATA['valuation_history'][k]
        premium='、'.join(f'{s["name"]} {s["premium"]:.2%}' for s in members if s['premium']) or '无'
        picked='、'.join(s['name'] for s in members if s['selected']) or '暂无'
        rows.append([local(k, (SUB_INDUSTRIES / TITLE).as_posix() + '#sector-' + k),f'{len(members)}／{hist_count}'+('*' if hist_count==1 else ''),
         *([industry[k]['method']] if industry else []),
         interval(mid(members,'fair_mlo'),mid(members,'fair_mhi'))+' '+(band(k,members)[2] if industry else typ),
         interval(pe_low,pe_high),interval(pb_low,pb_high),premium,picked])
        for track in dict.fromkeys(s['track'] for s in members):
            lead=DATA['leaders'][track]
            first,second=lead['first'],lead['second']
            coverage = (f'{lead["sample"]}／{lead["ttm_count"]}／{lead["candidate_count"]}'
                        if 'candidate_count' in lead else lead['sample'])
            label = web(track,lead['classification_url']) if 'classification_url' in lead else track
            tracks.append([k,label,coverage,f'{first[1]} {n(first[2])}',f'{second[1]} {n(second[2])}',
              n(lead['ratio']),n(lead['ttm_ratio']),p(lead['premium'],2),lead['premium_status']])
    table(['行业','公司数／历史合格',*(['估值方法'] if industry else []),'基本面倍数','历史 PE TTM P25–P75','历史 PB P25–P75','获溢价公司','入选顺序'],rows,lines)
    lines.extend([f'## {len(tracks)} 个细分赛道龙头核验','',
       f'采用 {DATA["periods"]["leader_annual"][:4]} 年报归母扣非净利润排名，单位亿元。TTM 截至 {DATA["periods"]["leader_ttm"]}。'])
    coverage_label='同花顺年报／TTM／候选' if DATA.get('leader_members') else '可比公司数'
    if DATA.get('leader_members'):
        lines.extend(['候选取同花顺最细公开分类，或按主营业务筛选。以同花顺数据排序，东方财富年报仅作并列核对。TTM 倍数比较年报第一与同组 TTM 最强的其他同行。候选名单和采集原值见模型数据。',''])
    table(['归档行业','核验赛道',coverage_label,'第一名与扣非','第二名与扣非','年报倍数','TTM 倍数','溢价','核验结论'],tracks,lines)
    lines.extend([f'## {len(SECTORS)} 个行业未来周期定调',''])
    table(['行业','半年','3–5 年','8–10 年','验证指标'],
          ([sector,f"{sb} 分 · {sy}",f"{mb} 分 · {my}",f"{lb} 分 · {ly}",watch]
           for sector in SECTORS for sb,mb,lb,sy,my,ly,watch in [DATA['outlook'][sector]]),lines)
    lines.extend(['## 模型与可编辑参数','',
       '用巴菲特关于持久资本回报的思路，把财务结果作为护城河的可量化代理。行业报告还列出了需要用公告核验的品牌、渠道、成本、转换壁垒或特许经营假设。'+web(*MOAT),'',
       '最终得分＝有效因子加权基础分＋十年加分＋A/H 加分＋大规模回购注销加分－风险扣分，限制在 0–100 分。会计差错与盈利压力取较高扣分，再叠加披露质量、非银行发债、高位减持及股权事项扣分。各行业按未四舍五入的最终得分排名、筛选。详见[逐公司核查](Model/研究/公司治理与财务风险核查.md)。'])
    table(['因子','默认权重','计分规则'],([f[0],f'{f[1]}%',f[2]] for f in FACTORS),lines)
    lines.extend([
      '1. 在 Excel「权重」修改蓝底权重，填写非负整数。C30–C33 可调整入选比例、行业上限、小样本行业门槛和小样本入选名额。C34 可调整总榜最低得分。',
      '2. 使用扩展因子时，从 8 个位置中选择一个，填写名称和权重，再到「财务指标」右侧按证券代码填写该因子的公司得分。留空的公司按其余有效因子重新归一，0 分会计入。',
      '3. 在「行业估值」修改要求回报率和永续增长率。在「行业周期展望」修改行业基准，在「公司周期评分」修改敞口调整和情景参数。行业排名、公司估值区间和入选总榜会重新计算。',
      '4. 数据页、Markdown 行业报告及总榜保留本次的行情财务快照。',
      '',
      '## 合理估值公式','',
      'ROE 依 TTM／三年／五年按 30%／50%／20% 混合。保险以 TTM 与 2024 年起可比年报各半，混合值不超过正 TTM ROE 的 1.10 倍。r、g 为行业情景输入，有效 g 不高于混合 ROE 的 80%。',
      '',
      '- 银行与保险的合理 PB ＝ (ROE − g) ÷ (r − g)，乘最新每股净资产得到模型价格区间。银行还要检查普通股资本归属、贷款质量和拨备。保险账面权益受投资资产波动及会计准则影响。'+web(*PB),
      '- 创新药按 TTM 每股营收构建商业化情景，预测期与终值分别按 h、g 计算再投资率，并展示终值占比。逐项管线估值需要项目级研发成本、成功率及销售假设。 '+web(*DATA['macro_sources'][-2]),
      '- 中药以三年、五年 FCF 中位数按 70%／30% 混合，折算每股后乘 (1 + g) ÷ (r − g)。历史 PE/PB 用于观察。',
      '- 其他行业 PE ＝ (1 − g/ROE) × (1 + g) ÷ (r − g)，乘混合扣非 EPS。盈利锚用 TTM／三年／五年 50%／35%／15%。正 TTM 盈利低于五年中位数 70% 时，混合锚最高取 TTM 的 1.3 倍。 '+web(*PE),
      '- 周期正常化EV/EBITDA、正常化PE、账面NAV/PB、核心经营PE＋股权投资组合SOTP用于现金流不能代表经济价值的公司；参数、公式与逐家理由见 Model/数据/相对估值参数.json。三情景与中性价仍进入统一评分，现价偏高只降低估值分并提示分歧。',
      '- 模型余量等于估值价格区间中值除以收盘价再减 1。历史分位表示相对自身过去的倍数位置，价格是否落在模型区间以公司估值为准。',
      '',
      '## 估值复核、企业估值及龙头溢价','',
      '合格历史 PE/PB 已进入企业估值校准，独立加入历史分位会重复使用行情估值信号。因此排名只保留模型估值余量。创新药对未来增长的预期由商业化收入、利润率及再投资回报情景体现。','',
      '行业历史倍数校准采用同行历史端点中位，按默认 25% 权重最多调整基本面同端价格 ±10%。企业估值页展示基本面、校准后区间和适用公司的 TTM 口径。','',
      '龙头至少三家有效同行。第一名达到正数第二名 2 倍时初步给 2%，每多 1 倍加 2 个百分点，最高 8%。原前两名再用 TTM 复核，暂缓项见核验表。','',
      '## 周期情景','',
      '周期占总分 5%。半年、3–5 年、8–10 年的默认权重为 30%、40%、30%。半年看利率、库存及回款，中期看产能与需求兑现，长期看技术扩散、人口结构及资本回报。康波末段与 AI 早期扩散作为情景假设。 '+web(*WAVE),'',
      '**AI、金属与化工。** 数据中心扩容优先影响供电、配网、电缆与散热。IEA 估算 2030 年数据中心自身耗铜约占全球铜需求的 1%–2%，更大的铜需求背景是电网与电气化。化工的机会集中在通过验证并获得真实订单的电子、冷却及绝缘材料。通用化工还要消化新房下行及供给扩张。铜价敏感性见有色金属行业的逐公司估值。'+' · '.join(web(*s) for s in (DATA['macro_sources'][5],DATA['macro_sources'][6],DATA['macro_sources'][10])),'',
      '**利率、地产和城建。** 美联储 12 月 9 日加息至 4.00%–4.25%，国内 11 月两档 LPR 为 3.00% 和 3.50%。2026 年 1–10 月房地产投资、新开工及竣工同比下降 21.6%、24.4% 和 26.6%。家电、建材、银行以较低的新房需求中枢建模。城市存量更新、换新和海外收入分别作为缓冲。'+' · '.join(web(*s) for s in DATA['macro_sources'][:4]),'',
      f'**美伊与原油。** 宏观资料截至 {DATA["periods"]["macro_asof"]}。油气半年情景关注装运、库存与炼化价差，详见行业报告。 '+' · '.join(web(*s) for s in DATA['macro_sources'][7:9]),'',
      '8–10 年的石油判断以交通电动化、石化原料替代与低成本储量为主。 '+web(*DATA['macro_sources'][9]),'',
      '## 四类护城河如何评分','',
      f'四项合计 24%。{len(DATA["company_evidence"])} 家有公司级核验线索；其余公司按维度核查年报。达到持续商业优势证据标准的分项使用原判断，其余分项向 50 分收缩一半。 '+web(*DATA['macro_sources'][-1]),'',

      '## 估值历史、财报和分红核验','',
      f'- 估值窗口为 2016-12-15 至 2026-12-14，按同花顺及腾讯收盘、同花顺股本及披露后可用财报回算，得到 **{len(hist):,} 个可用公司月**。'+
      (f'估值窗口内有 {DATA["history_coverage"]["candidate_months"]:,} 个候选公司月。' if DATA.get("history_coverage") else '')+'缺数据月份不补值。',
      '- 分位只用有效正倍数。以低于当前倍数的样本数加一半同值样本数，再除以有效样本数。',
      f'- 同日重叠核验保留 {len(diffs)} 个，误差中位数为 PE {p(overlap_pe,2)}、PB {p(overlap_pb,2)}；历史回算可能使用后续追溯修订的财报口径。',
      '- TTM 流量按上一年年报加本年累计减上年同期。ROE 和 ROA 用两期平均权益与资产，毛利率及净利率从 TTM 财报计算。股息率为近 12 个月已除息的税前 A 股股息除以最新收盘价。',
      '- 同花顺提供财报、未复权收盘、股本及分红。东方财富用来交叉核对三季报、行情、估值和股息率。 '+' · '.join(web(*item) for item in SOURCES),'',
      '「行业排名」每家公司一行，列示行业次序、分项得分及历史估值摘要。「数据核验」每家公司一行，含财报交叉校验及该公司的全部同日回算记录。十年历史月度数据保存在隐藏的「计算底稿」。仅少数公司使用的行业专用参数默认隐藏，并在「行业估值」「企业估值」「财务指标」行末的「专项备注」按公司汇总；「行业排名」和「财务指标」的扩展因子 1–8 默认权重为 0，对应列一并隐藏。取消隐藏可查看和编辑原列。'
    ])
    hold=[s for s in STOCKS if s.get('val_partial') or s['price_status']=='估值缺失']
    disagree=[s for s in STOCKS if s.get('valuation_disagreement')]
    review_notes=[]
    if hold:
        review_notes += ['数据不足未形成三情景区间：'+'、'.join(small(s) for s in hold)+'；需补齐原始报表后再估值。','']
    if disagree:
        review_notes += ['本期估值分歧提示：'+'、'.join(small(s) for s in disagree)+'（现价达到中性价 1.5 倍以上，保留低估值分并请结合正常化区间与情景假设判断）。','']
    if industry:
        first=lines.index('## 合理估值公式')
        last=lines.index('## 周期情景')
        lines[first:last]=[
            '## 估值情景与评分','',
            '每家企业用压力、中性、修复三种情景，价格区间取三种情景价格的最小与最大值。折现率为 r（企业现金流用企业资本成本，股东现金流用股权资本成本），终值增长率为 g；中性参数取 r、g 中点，压力情景取更高 r、更低 g 和较弱经营假设，修复情景取更低 r、更高 g 和改善后的经营假设。','',
            '- 银行：股权价值＝当前普通股净资产＋五年超额回报现值＋终值现值，超额回报为期初净资产 ×（ROE − r）；三份年报 ROE 逐年走低且滚动 ROE 仍低于前两年时，常态 ROE 按 85% 滚动与 15% 最新年报加权；账面净资产按留存收益复利增长：B_t＝B_(t−1)×(1＋当年 ROE×留存率)，留存率＝1−派息率（派息率缺失时按零留存估算）。'+web(*PB),
            '- 保险：四家披露可比集团 EV 的公司以 2026 半年报内含价值（EV）× 目标 P/EV 0.55／0.75／0.95 倍作为压力／中性／修复三情景；中国人保使用剩余收益；其余四家的剩余收益作交叉核对，不参与计分；ROE 锚为 TTM 与 2024 年起可比年报各半，最高为正 TTM ROE 的 1.10 倍。',
            '- 采用 FCFF 的化工、煤炭、航运及上游油气企业：以正常化营业利润率与当前业务规模估计企业 FCFF，按股权与债务以上的企业折现率折现，再扣净融资负债与少数股东权益；万华另用半年报产品毛利校验。',
            '- 整车、综合炼化：起始实际现金率向“正常扣非率 × 现金转化率”过渡；商用车与零部件的常态率额外参考最近三年。',
            '- 计算机设备、宁德时代及采用收入折现的器械、研发外包、电气设备企业：显式期八年，收入增长与现金利润率分开预测，后四年降低收入增速。',
            '- 印制电路板、集成电路封测、玻璃玻纤、合成树脂及亿纬锂能：分部收入六年 FCFF，压力/修复 EBIT 率取历史极值与中枢的中点，WACC 8.5%–9.5%；东山精密、长电科技、通富微电、华天科技以第三年正常化 EV/EBITDA 折现为主估值、FCFF交叉，其余十家以FCFF为主、EV/EBITDA交叉。',
            '- 周期谷底、折旧／扩产拐点或控股平台：牧原、温氏、金发、巨化、康龙、华能水电、东方电气、中远海能、中远海特、北方稀土、中国稀土采用周期正常化EV/EBITDA；赣锋锂业采用2025与TTM扣非等权的正常化PE；雅戈尔采用账面NAV/PB；上港集团采用核心经营PE＋股权投资组合NAV。参数、倍数、公式与依据见 Model/数据/相对估值参数.json，全部公司均给出三情景与中性价。',
            '- 高速公路：核心路产按公告收费期至 2032-06-30 折现，其余路产按收入加权剩余期约 12 年；现金流为滚动经营现金流减维持性资本开支 12 亿元。',
            '- 创新药：已商业化现金与未上市管线分开，未上市组合按阶段成功率、峰值销售、有限销售期及增量研发支出估 rNPV（恒瑞、百济）。',
            '- 专项估值：九安为调整后的金融资产净值加医疗主营经营现值（金融资产分设折价，扣有息负债、递延税与少数权益）；特变电工按输变电、煤炭与煤电、新能源、黄金分部远期归母利润乘各自情景倍数后折现；藏格矿业为钾锂经营 FCFF 加巨龙铜业联营权益的有限期分红现值；海天、云南白药为经营现金流现值加调整后的超额流动资产（现金桥）；联影医疗的设备与装机后服务分开估计；其余行业按经营特征确定现金流起点、正常流量与前五年增长率。','',
            '压力情景取高要求回报、低永续增长和较低现金流；修复情景采用另一端。含龙头溢价的中性价决定估值分；估值分＝50＋50×tanh〔ln（含核验溢价中性价／收盘）÷0.7〕。','',
            '估值分歧：现价高于中性估值时，估值因子按差距自然下调并提示；模型不因市价高而将上市公司标为不可估值。原现金流模型不适用的周期与控股公司采用周期EV/EBITDA、正常化PE、账面NAV或分段SOTP。','',
            *review_notes,
            '当前行业模型直接使用基本面三情景；同行历史 PE/PB、TTM 检查与历史倍数冲突列只供交叉核对。','',
            '龙头溢价：同一主营赛道至少三家有效可比公司，2025 年报归母扣非第一名为正数第二名的两倍时初步给 2%，按未舍入倍数每多 1 倍增加 2 个百分点，最高 8%；原前两名的 TTM 扣非再次满足正数与两倍差距后才计入估值，暂缓项见「龙头核验」。','',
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
    terminal = stock.get('terminal_share_lo')
    if terminal is not None and terminal >= .90:
        reasons.append(f'中性终值占比 {terminal:.1%}')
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

    # Qualitative limits are maintained separately from the recalculated scenario rows.
    limits = {
        '银行': '资本约束适合用剩余收益描述，优先分派影响普通股回报。',
        '保险': '寿险使用集团口径内含价值，人保缺同范围 EV 时使用剩余收益。',
        '电力': '水电来水、核电寿期与火电煤价差异使统一终值只能作经营代理。',
        '计算机设备': '硬件与软件的毛利和回款不同，产品组合变化时应重新估计现金利润率。',
        '高速公路': '收费权到期适用有限年金，其他路产收入权重只能代理现金流权重。',
        '航运': '中远海能的油轮、中远海特的特种运输船队须分别核价。账面价值供 PB 对照，船队二手市价、租约与净债务才能支持 NAV。',
        '化工': '历史价差适合作存量产能基准，新增产能须核实投产时间与边际成本。',
        '家电': '成熟业务可用盈利锚，海外渠道、汇率及库存变动影响现金转化。',
        '煤炭': '永续经营隐含矿权接续，剩余储量与维持开支须支持这一假设。',
        '汽车及零部件': '中周期利润率适合制造业务，金融子公司的资本需求需独立审视。',
        '食品饮料': '经营必需现金应从超额现金加回项中剔除。',
        '白酒': '渠道去库存会拉开出厂收入与最终需求，盈利锚应结合回款验证。',
        '通信': '设备投资后现金流可描述成熟运营商，频谱和租赁付款会减少可分配现金。',
        '养殖': '用出栏量乘以猪价与完全成本之差检验两家公司的正常利润，并扣除补栏与偿债需求。',
        '医疗器械': '设备与售后服务分拆合理，金融资产占比较高的企业以调整后资产净值交叉验证。',
        '油气与石化': '上游储量递减与炼化价差需要分别估计，永续经营须包含储量补充支出。',
        '动力电池': '出货增长并不保证现金利润同步增长，扩产与单位售价是主要约束。',
        '医疗研发外包': '合同订单需按执行和收款转化，客户集中与取消订单会削弱终值依据。',
        '创新药': '已上市产品与未上市管线分估合理，组合成功率仍需逐品种验证。',
        '中药': '品牌生产与流通业务资本需求不同，合并现金流适合初步区间。',
        '电气设备': '订单型设备业务可用收入模型，跨煤电等异质分部宜用分部估值。',
        '有色金属': '按品种正常化适合跨周期筛选。单一金属价格锚可能遗漏伴生矿与冶炼的利润，矿权剩余期限也会约束永续价值。',
        '证券': '净资产驱动的券商适用剩余收益，须剔除并购一次性项并正常化自营收益。',
        '服装': '供应商账期影响品牌现金流，兼营地产和股权投资时需要独立分部估值。',
        '能源及重型设备': '分部利润乘倍数可区分煤机与汽零的周期，两者须与集团归母利润勾稽。',
        '港口': '主业估值加回金融股权时必须剔除投资收益，上港的拆分依据仍不足。',
        '印制电路板': '按最新分部收入权重与历史周期 EBIT 率区间做六年 FCFF，正常化 EV/EBITDA 互检。高 capex、AI 订单持续性和客户集中度仍需逐年验证。',
        '集成电路封测': '重资产、折旧压低会计 EBIT；FCFF 提示正常化回报，EV/EBITDA 衡量折旧回收能力。先进封装占比、稼动率与少数股东权益需拆分复核。',
        '玻璃玻纤': '中周期盈利框架可用于粗纱与电子布合并口径；中材科技多产品分部尚未分配分部利润率，完整 SOTP 仍待补证。',
        '合成树脂': '传统酚醛/铸造树脂与先进电子材料、电池材料共用集团利润率和资本周转，属于近似分部模型；PPO 等高端材料放量仍需验证。',
    }
    methods = {'enterprise': 'FCFF', 'owner_cycle': '中周期股东现金流', 'assets': '调整后资产净值',
               'segments_pe': '分部倍数', 'cash_bridge': '经营现金流＋超额现金',
               'revenue': '收入与现金利润率折现', 'pharma_segments': '药品分部估值',
               'segment_fcff': '分部收入FCFF＋EV/EBITDA互检', 'ev_ebitda': '周期正常化EV/EBITDA',
               'normalized_pe': '正常化市盈率', 'book_nav': '账面净资产NAV/PB',
               'sotp_core_investments': '核心经营PE＋股权投资NAV'}
    tracks = json.loads((Path(__file__).resolve().parents[1] / '数据/三年预测赛道.json').read_text('utf8'))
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
             '核查条件包括压力价为零、情景倒挂、中性值非正、中性终值占比达到 90%、收盘达到修复价两倍，'
             '以及两种方法的中性价相差至少一倍或其中一项为零。这些条件用于安排核查顺序，独立于模型评分。', '',
             '价格单位为元/股，均在龙头溢价之前。折现率上调一栏仅改变折现率，显式期经营路径固定。'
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
                                bool(data.get('conflict_revision')))[1]
            direct = (method == 'P/EV'
                      or forecast.get('method') in ('ev_ebitda','normalized_pe','book_nav','sotp_core_investments'))
            status = statuses[stock['code']]
            rows.append([stock['name'] + ' ' + stock['code'], stock['track'], method, n(central, 2),
                         '不适用' if direct else n(shocked, 2), status, stock.get('val_note', '')])
        table(['公司', '赛道', '实际方法', '中性价', '折现率上调 1 个百分点', '核查状态', '依据和局限'], rows, lines)
    emit(Path('Model/研究/估值复核.md'), lines)


def generate(data, output):
    global DATA, STOCKS, FACTORS, FACTOR_IDS, SECTORS, SELECTION, DEST
    DATA=data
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
