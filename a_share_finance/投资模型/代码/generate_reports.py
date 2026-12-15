from pathlib import Path
from statistics import median
from urllib.parse import quote
import json
import math
from datetime import date, timedelta
from apply_review import scenarios
from valuation_engines import implied_operating_margin
from refresh_prices import multiple_conflict

def industry_quota(count):
    requested=(SELECTION['small_limit'] if count<=SELECTION['small_threshold']
               else math.ceil(count*SELECTION['ratio']))
    return min(count,SELECTION['cap'],requested)
TITLE='护城河与估值分析.md'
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
PMI=('国家统计局 11 月 PMI','https://www.stats.gov.cn/sj/zxfbhjd/202611/t20261130_1965954.html')
PPI=('国家统计局 11 月 PPI','https://www.stats.gov.cn/sj/zxfb/202612/t20261209_1966049.html')

def n(x,places=2):
    return '—' if x is None else f'{x:,.{places}f}'

def p(x,places=1):
    return '—' if x is None else f'{x:.{places}%}'

def interval(a,b):
    return '—' if a is None or b is None else f'{n(a)}–{n(b)}'

def web(label,target):
    return f'[{label}]({target})'

def local(label,target):
    return web(label,quote(target,safe='./'))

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

def coverage(s):
    return p(s['weight_coverage'],0)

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

def sector_report(ind):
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
           f'模型 {DATA["model_version"]}，未做历史收益回测。收盘 {DATA["asof"]}，TTM 财报截至 {DATA["periods"]["ttm"]}。金额为人民币亿元，股价为元。','',
           f'{sector_link} · {root_link}','',
           f'本组关注 **{len(items)} 家**，{ratio_rule}，得分至少 **{minimum} 分**方可入选。研究池名单为 **{leaders}**。','',
           '## 合理估值区间','',
           f'行业模型区间为 **{model} 倍 {kind}**，取公司区间上下端的中位数。名义要求回报率为 **{p(rlo)}–{p(rhi)}**，名义永续增长率为 **{p(glo)}–{p(ghi)}**。两项均可在 Excel「行业估值」修改。','',
           f'满足上市观察期的公司历史 {main} 的 P25–P75 中枢为 **{history} 倍**，本期市场 {main} 中位数为 **{n(current)} 倍**。对照各自的模型价格，{below} 家低于区间、{within} 家在区间内、{above} 家高于区间。','',
           ('模型倍数由估值折算，仅用于行业尺度比较。历史 PE/PB 用于观察交易倍数。' if method else
            '历史 PE/PB 用于观察交易倍数。市场 PE TTM 使用归母利润，模型 PE 使用混合扣非，比较现价时以各公司的价格区间为准。')]
    if method:
        lines.extend(['',f'**{method["method"]}。** 主要检验{method["drivers"]}。 '+web(method['source_name'],method['source']),
                      '', '每家列出压力、中性与修复三种情景。中性价用于估值评分。部分估值单独展示，完整价格和总榜资格须等待关键缺口补齐。'])
        table(['公司','压力价 元','中性价 元','修复价 元','含溢价中性价 元','主要范围与缺口'],
              ([small(s),n(s['val_stress']),n(s['val_central']),n(s['val_recovery']),n(s['val_central_final']),s['val_note']]
               for s in items),lines)
        if ind=='保险':
            ev=DATA.get('insurance_ev',{})
            lines.extend(['对照使用同范围上市主体内含价值。人保仅披露寿险和健康险子公司的 EV，集团市值对应的 P/EV 留空。'])
            table(['公司','内含价值 亿元','P/EV','主体','财报'],
                  ([small(s),n(ev[s['code']]['amount']),n(s['val_ev_multiple']),ev[s['code']]['scope'],
                    web(ev[s['code']]['period'],ev[s['code']]['source'])] for s in items if s['code'] in ev),lines)
    if ind=='食品饮料':
        lines.extend(['', '本组包含乳品、啤酒、调味品、饮料和肉制品。白酒在独立组内排名。'+local('白酒行业报告',f'../白酒/{TITLE}')])
    if ind=='白酒':
        lines.extend(['', '白酒单独排名，估值参数沿用拆分时的设置。可从报告末尾打开公司财报目录。'])
    if ind in {'白酒','食品饮料','养殖','汽车及零部件'}:
        lines.extend(['',local('打开 2016–2026 年行业财务对比','行业财务对比.xlsx')])
    if ind in {'医疗器械','医疗研发外包','创新药','电力','电气设备','汽车及零部件'}:
        if len(items)>1 and not any('打开 2016–2026 年行业财务对比' in line for line in lines):
            lines.extend(['',local('打开 2016–2026 年行业财务对比','行业财务对比.xlsx')])
    if not method and ind=='创新药':
        lines.extend(['', '创新药采用两阶段商业化 PS。预测期以营收增长 h 计算再投资，终值用永续增长 g。临床管线尚未逐项估价，历史 PE/PB 用于对照。 '+web(*DATA['macro_sources'][-2])])
        if DATA.get('review_policy'):
            table(['公司','模型终值占比范围','企业估值 元'],
                  ([small(s),f'{p(s["terminal_share_lo"])} 至 {p(s["terminal_share_hi"])}',interval(s['fair_plo'],s['fair_phi'])]
                   for s in items),lines)
    if not method and ind=='医疗研发外包':
        lines.extend(['','医疗研发外包按混合扣非 PE 估值。与创新药使用不同的折现及增长参数，风险主要来自订单、海外监管和产能利用。'])
    if not method and ind=='中药':
        lines.extend(['','中药采用三年与五年每股 FCF 中位数按 70%／30% 混合，再作永续增长折现。历史 PE/PB 用于观察。'])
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
    table(['行业名次','全样本名次','公司','分数','十年加分','风险扣分','入选','收盘','模型倍数','企业估值区间','估值状态','中值余量'],
        ([s['rank'],s['full_rank'],small(s),n(s['score'],2),n(s['bonus'],2),n(s['penalty'],2),'是' if s['selected'] else '—',n(s['price']),
          interval(s['fair_mlo'],s['fair_mhi']),interval(s['fair_plo'],s['fair_phi']),s['price_status'],p(s['fair_gap'])] for s in items),lines)
    for s in items:
        if not s['selected'] and s['score']>=minimum>s['eligibility_score']:
            lines.append(f'{s["name"]}综合分 {n(s["score"])}，扣除风险后、十年加分前为 {n(s["eligibility_score"])}，未达到 {minimum} 分门槛。')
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
        lines.append('列示与东财分位相差至少 5 个百分点，或旧版重叠期倍数误差中位数达到 10% 的公司。')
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
        table(['公司','基础分','十年加分','风险扣分','扣分依据'],
              ([small(s),n(s['score_base']),n(s['bonus'],0),n(s['penalty'],0),s['risk_note']+
                (' '+web('会计更正公告',s['correction_url']) if s['correction_url'] else '')] for s in flagged),lines)
    weak=[s for s in items if s['earnings_ratio'] is not None and s['earnings_ratio'] < .70]
    if weak:
        lines.extend(['TTM 扣非低于五年中位数 70% 的公司为 **'+'、'.join(small(s) for s in weak)+'**。使用混合盈利估值时仍有部分历史盈利权重，应同时对照 TTM 情景。',''])
    if ind=='银行':
        lines.append('银行优先看息差、信用风险与资本空间。经营现金流同时受存贷款及金融交易变动影响。')
        table(['公司','净息差或净利息收益率','核心一级资本充足率','不良贷款率','拨备覆盖率','监管指标公告'],
              ([small(s),p(s['nim'],2),p(s['capital'],2),p(s['npl'],2),p(s['provision'],1),
                web('三季报',s['bank_url'])] for s in items),lines)
    if ind=='保险':
        lines.append(f'评分采用 {DATA["periods"]["solvency"]} 披露的综合偿付率。上市主体水平另列作比较。')
        table(['公司','计分主体','综合偿付能力','上市主体参考','财务缓冲分','公告'],
              ([small(s),s['f2_solvency_entity'],p(s['f2_solvency'],2),p(s.get('f2_group_solvency'),2),
                n(s['factor2'],1),web('偿付能力原文',s['f2_solvency_url'])] for s in items),lines)
        table(['公司','综合偿付能力 母公司或单体','寿险子公司偿付能力','财险综合成本率','保险净投资收益率','寿险新业务价值','新业务价值同比'],
              ([small(s),p(s['pdf_solvency'],2),p(s['life_solvency'],2),p(s['combined'],2),p(s['insurance_return'],2),
                n(s['pdf_nbv'],1),p(s['pdf_nbv_yoy'])] for s in items),lines)
    lines.extend(['## 护城河判断与跟踪','',
                  f'{ind}的护城河线索包括{moat}。结合近三年资本回报、现金与金融资本缓冲验证。{risk} '+web(*MOAT),'',
                  f'周期层跟踪{focus}。近期财报景气结合单季扣非同比和累计扣非两年 CAGR。 '+web(*WAVE),''])
    table(['公司','线索范围','研究假设及需要核对的项目','归档财报'],
          ([small(s),s['moat_evidence_type'],s['moat'],local('打开公司目录',s['dir']+'/' if s.get('archive_sector',ind)==ind else '../'+s['archive_sector']+'/'+s['dir']+'/')] for s in items),lines)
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
    if ind=='油气与石化':
        lines.extend(['油气供给情景按装运、库存和炼化价差判断，调整半年得分。'])
        table(['公司','短期基准','供给恢复','供应受扰'],
              ([small(s),s['cycle_short'],s['cycle_ease'],s['cycle_stress']] for s in items),lines)
    lines.extend(['## 企业估值与赛道龙头核验',''])
    table(['公司','赛道','基本面 元','历史参考' if method else '历史校准','年报第一／第二','原前两名TTM','公司溢价','企业估值 元'],
          ([small(s),s['track'],interval(s['fund_lo'],s['fund_hi']),
            ('可对照' if s['history_reference'] else '—') if method else ('采用' if s['history_applied'] else '—'),n(DATA['leaders'][s['track']]['ratio']),
            n(DATA['leaders'][s['track']]['ttm_ratio']),p(s['premium'],2),interval(s['fair_plo'],s['fair_phi'])] for s in items),lines)
    lines.extend(['该赛道的第一、第二名和扣非来源详见 Excel「龙头核验」。估值和溢价口径见总榜。',''])
    if DATA.get('review_policy') and typ in ('PB','PE'):
        table(['公司','新版基本面 元' if method else '混合锚基本面 元','旧法 TTM 对照 元' if method else 'TTM 基本面 元','盈利锚复核'],
              ([small(s),interval(s['fund_lo'],s['fund_hi']),interval(s['ttm_fund_lo'],s['ttm_fund_hi']),
                s['anchor_review']] for s in items),lines)
    if ind=='白酒' and DATA.get('review_policy'):
        lines.extend(['五粮液的近 12 个月股息含同一财年的中期和年度派息，持续性需结合盈利和现金覆盖判断。近期景气采用重述后可比单季同比；跨口径 CAGR 留空。',''])
    lines.extend(['## 口径与来源','',
      '- 市盈率动以截至三季末累计归母利润年化，TTM 采用滚动四季利润，静态口径采用上一年度财报。历史 PEG 为正的 PE TTM 除以三年扣非 TTM 增速的百分点，要求两期扣非和增长均为正。',
      '- 历史窗口为 2016-12-15 至 2026-12-14。用同花顺未复权收盘、股本和交易日前已披露财报回算。历史财报可能含后续追溯修订。缺数据的月份留空。',
      '- 股息率采用近 12 个月已除息的税前 A 股每股股息。FCF 为经营现金流减购建长期资产现金支出。同比的前期扣非为非正时留空。银行及保险的毛利率与 FCF 不适用。',
      '- 表内「—」表示无法计算、数据未披露或指标不适用。工作簿保留股息率、早期估值重叠核验及三季报原始公告链接。',
      '- 同花顺为财报、行情、股本和分红主源，东方财富作辅助核对。部分监管指标以公司公告为准。 '+' · '.join(web(*item) for item in SOURCES),
      '- 估值公式、模型权重和入选规则见'+root_link+'。此报告保留默认参数；编辑后查看 Excel 中实时计算的排名。'
    ])
    emit(Path(ind)/TITLE,lines)

def summary():
    industry=DATA.get('industry_valuation')
    chosen=sorted([s for s in STOCKS if s['selected']],key=lambda s:s['global_rank'])
    above=sum(s['price_status']=='高于区间' for s in chosen)
    hist=DATA['history']
    diffs=DATA['overlap']
    overlap_pe=median(abs(x[4]) for x in diffs if x[4] is not None)
    overlap_pb=median(abs(x[7]) for x in diffs if x[7] is not None)
    lines=['# A 股行业均衡研究池（未回测）','',
           f'**模型 {DATA["model_version"]} · {len(SECTORS)} 个行业 · {len(STOCKS)} 家公司 · {len(chosen)} 家入选**','',
           f'收盘 {DATA["asof"]}，TTM 财报截至 {DATA["periods"]["ttm"]}。7 家及以上取前半、向上取整且最多 5 家。6 家及以下最多 3 家。风险调整后基础分至少 {SELECTION["min_score"]} 分，十年加分用于排序。同分按代码。','',
           local('可编辑的投资优先级与估值模型 Excel',EXCEL),'',
           '## 行业均衡研究池','',
           f'默认参数下的前三名为 **{"、".join(small(x) for x in chosen[:3])}**。研究池中 **{above} 家高于各自估值上限**，适合跟踪和复核价格。价格区间单位为元。']
    table(['研究池次序','公司','行业','行业名次','分数','收盘／模型价格区间','估值状态','PE／PB 分位','股息率 TTM'],
          ([s['global_rank'],small(s),s['sector'],s['rank'],n(s['score'],2),n(s['price'])+' / '+interval(s['fair_plo'],s['fair_phi']),
            s['price_status'],f"{p(s['pe_pos'])} / {p(s['pb_pos'])}",p(s['div_yield'])] for s in chosen),lines)
    lines.extend(['## 当前快照敏感性检验','', '按单项情景重算。估值权重变动时其余权重按比例调整；护城河中性化时四项分数统一为 50，权重照常。名单变动按与默认研究池的对称差计数。',''])
    baseline={s['code'] for s in chosen}
    table(['情景','研究池家数','高于上限','研究池名单变动','研究池前三'],
          ([label,len(result),sum(x['price_status']=='高于区间' for x in result),
            len({s['code'] for s in result} ^ baseline),'、'.join(s['name'] for s in result[:3])]
           for label,result in scenarios(DATA)),lines)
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
        rows.append([local(k,k+'/'+TITLE),f'{len(members)}／{hist_count}'+('*' if hist_count==1 else ''),
         *([industry[k]['method']] if industry else []),
         interval(mid(members,'fair_mlo'),mid(members,'fair_mhi'))+' '+(band(k,members)[2] if industry else typ),
         interval(pe_low,pe_high),interval(pb_low,pb_high),premium,picked])
        for track in dict.fromkeys(s['track'] for s in members):
            lead=DATA['leaders'][track]
            first,second=lead['first'],lead['second']
            tracks.append([k,track,lead['sample'],f'{first[1]} {n(first[2])}',f'{second[1]} {n(second[2])}',
              n(lead['ratio']),n(lead['ttm_ratio']),p(lead['premium'],2),lead['premium_status']])
    table(['行业','公司数／历史合格',*(['估值方法'] if industry else []),'基本面倍数','历史 PE TTM P25–P75','历史 PB P25–P75','获溢价公司','入选顺序'],rows,lines)
    lines.extend([f'## {len(tracks)} 个细分赛道龙头核验','',
       f'采用 {DATA["periods"]["leader_annual"][:4]} 年报归母扣非净利润排名，单位亿元。TTM 截至 {DATA["periods"]["leader_ttm"]}，复核年报前两名。'])
    table(['归档行业','核验赛道','可比公司数','第一名与扣非','第二名与扣非','年报倍数','TTM 倍数','溢价','核验结论'],tracks,lines)
    lines.extend([f'## {len(SECTORS)} 个行业未来周期定调',''])
    table(['行业','半年','3–5 年','8–10 年','验证指标'],
          ([sector,f"{sb} 分 · {sy}",f"{mb} 分 · {my}",f"{lb} 分 · {ly}",watch]
           for sector in SECTORS for sb,mb,lb,sy,my,ly,watch in [DATA['outlook'][sector]]),lines)
    lines.extend(['## 模型与可编辑参数','',
       '用巴菲特关于持久资本回报的思路，把财务结果作为护城河的可量化代理。行业报告还列出了需要用公告核验的品牌、渠道、成本、转换壁垒或特许经营假设。'+web(*MOAT),'',
       '基础分为有效因子加权平均。扣非降幅从 40% 起计风险分，70% 达最高 4 分；近三份年报时效系数为 1、0.75、0.5，TTM 为 1。基期至少 1 亿元。重大会计差错和盈利压力取较重项。十年最多加 2 分，入选门槛在加分前判断。'])
    table(['因子','默认权重','计分规则'],([f[0],f'{f[1]}%',f[2]] for f in FACTORS),lines)
    lines.extend([
      '1. 在 Excel「权重」修改蓝底权重，填写非负整数。C30–C33 可调整入选比例、行业上限、小样本行业门槛和小样本入选名额。C34 可调整总榜最低得分。',
      '2. 新增因子时，从 8 个扩展位置中选择一个，填写名称和权重，再到「财务指标」右侧按证券代码填写该因子的公司得分。留空的公司按其余有效因子重新归一，0 分会计入。',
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
      '- 模型余量等于估值价格区间中值除以收盘价再减 1。历史分位表示相对自身过去的倍数位置，价格是否落在模型区间以公司估值为准。',
      '',
      '## 估值复核、企业估值及龙头溢价','',
      '合格历史 PE/PB 已进入企业估值校准，独立加入历史分位会重复使用行情估值信号。因此排名只保留模型估值余量。创新药对未来增长的预期由商业化收入、利润率及再投资回报情景体现。','',
      '行业历史倍数校准采用同行历史端点中位，按默认 25% 权重最多调整基本面同端价格 ±10%。企业估值页展示基本面、校准后区间和适用公司的 TTM 口径。','',
      '龙头至少三家有效同行。第一名达到正数第二名 2 倍时初步给 2%，每多 1 倍加 2 个百分点，最高 8%。原前两名再用 TTM 复核，暂缓项见核验表。','',
      '## 周期情景','',
      '周期占总分 5%。半年、3–5 年、8–10 年的默认权重为 30%、40%、30%。半年看利率、库存及回款，中期看产能与需求兑现，长期看技术扩散、人口结构及资本回报。康波末段与 AI 早期扩散作为情景假设。 '+web(*WAVE),'',
      '**AI、金属与化工。** 数据中心扩容优先影响供电、配网、电缆与散热。IEA 估算 2030 年数据中心自身耗铜约占全球铜需求的 1%–2%，更大的铜需求背景是电网与电气化。化工的机会集中在通过验证并获得真实订单的电子、冷却及绝缘材料。通用化工还要消化新房下行及供给扩张。当前归档没有铜矿或铜加工公司，铜作为电网和材料产业链判断的背景。'+' · '.join(web(*s) for s in (DATA['macro_sources'][5],DATA['macro_sources'][6],DATA['macro_sources'][10])),'',
      '**利率、地产和城建。** 美联储 12 月 9 日加息至 4.00%–4.25%，国内 11 月两档 LPR 为 3.00% 和 3.50%。2026 年 1–10 月房地产投资、新开工及竣工同比下降 21.6%、24.4% 和 26.6%。家电、建材、银行以较低的新房需求中枢建模。城市存量更新、换新和海外收入分别作为缓冲。'+' · '.join(web(*s) for s in DATA['macro_sources'][:4]),'',
      f'**美伊与原油。** 宏观资料截至 {DATA["periods"]["macro_asof"]}。油气半年情景关注装运、库存与炼化价差，详见行业报告。 '+' · '.join(web(*s) for s in DATA['macro_sources'][7:9]),'',
      '8–10 年的石油判断以交通电动化、石化原料替代与低成本储量为主。 '+web(*DATA['macro_sources'][9]),'',
      '## 四类护城河如何评分','',
      f'四项合计 24%。{len(DATA["company_evidence"])} 家有公司级核验线索；其余公司按维度核查年报。达到持续商业优势证据标准的分项使用原判断，其余分项向 50 分收缩一半。 '+web(*DATA['macro_sources'][-1]),'',

      '## 估值历史、财报和分红核验','',
      f'- 估值窗口为 2016-12-15 至 2026-12-14，按同花顺股价、股本及披露后可用财报回算，得到 **{len(hist):,} 个可用公司月**。'+
      (f'本次重放有 {DATA["history_coverage"]["candidate_months"]:,} 个原候选公司月。' if DATA.get("history_coverage") else '')+'缺数据月份不补值。',
      '- 分位只用有效正倍数。以低于当前倍数的样本数加一半同值样本数，再除以有效样本数。',
      f'- 旧版归档保留 {len(diffs)} 个同日重叠核验，误差中位数为 PE {p(overlap_pe,2)}、PB {p(overlap_pb,2)}。新版回算的历史财报可能含后续追溯修订。',
      '- TTM 流量按上一年年报加本年累计减上年同期。ROE 和 ROA 用两期平均权益与资产，毛利率及净利率从 TTM 财报计算。股息率为近 12 个月已除息的税前 A 股股息除以最新收盘价。',
      '- 同花顺提供财报、未复权收盘、股本及分红。东方财富用来交叉核对三季报、行情、估值和股息率。 '+' · '.join(web(*item) for item in SOURCES),'',
      '「行业排名」每家公司一行，列示行业次序、分项得分及历史估值摘要。「数据核验」每家公司一行，含财报交叉校验及该公司的全部同日回算记录。十年历史月度数据保存在隐藏的「计算底稿」。'
    ])
    if industry:
        first=lines.index('## 合理估值公式')
        last=lines.index('## 周期情景')
        lines[first:last]=[
            '## 估值情景与评分','',
            '银行与保险按五年剩余收益加终值估计。金融公司用普通股净资产及现有报告 ROE，保险内含价值另作核验。','',
            ('重资产周期企业用当前经营规模与可比经营利润率估计企业 FCFF，再扣净融资负债和少数股东权益。整车与养殖用跨周期扣非净利率。科技制造按八年收入与现金利润率估值。收费公路使用有限期折现。'
             if DATA.get('forecast_revision') else '一般企业以当期与正常现金流为锚，按行业路径过渡五年。周期企业以多年度扣非和实际现金流水平校正，收费公路使用有限期折现。'),'',
            '压力取高要求回报、低永续增长和较低现金流。修复采用另一端。含龙头溢价的中性价决定估值分。历史 PE/PB 保留为参照。','',
            ('恒瑞与百济采用商业化 DCF 加管线组合 rNPV，九安采用金融资产调整净值加医疗主营，特变采用分部股权估值。专项参数由公告锚定、以可编辑情景表达。'
             if DATA.get('special_valuation') else
             '恒瑞仅列已上市产品和已知授权的部分价值，百济需逐项核对管线 rNPV，九安需核对金融资产及负债。缺少完整估值的公司保留行业评分，暂不参加总榜。'
             if DATA.get('forecast_revision') else '百济神州需逐项核对管线 rNPV，九安医疗需核对金融资产及负债。缺少可信估值的公司保留行业评分，暂不参加总榜。'),'',
            '龙头溢价继续采用至少三家同行、年报与 TTM 双期核验。按年报倍数连续计算，溢价为 2% ×（倍数－1），最高 8%。','',
            local('21 个细分行业估值依据', '投资模型评审/21个细分行业估值方法.md'),'',
        ]
        if DATA.get('forecast_revision'):
            lines.insert(first+len(lines[first:lines.index('## 周期情景')])-1,
                         local('71 家公司估值逐项复核', '投资模型评审/全样本估值复核.md'))
        if DATA.get('conflict_revision'):
            lines.insert(lines.index('## 周期情景'),local('历史倍数冲突与修正', '投资模型评审/历史倍数冲突与修正.md'))
    emit(Path(SUMMARY),lines)


def full_audit():
    previous=DATA['previous_valuation']
    lines=['# 全样本估值复核','',
           f'模型 {DATA["model_version"]}，公司收盘价截至 {DATA["asof"]}。旧区间来自 {previous["version"]}，收盘快照为 {previous["asof"]}。','',
           '按细分行业逐家公司比较价格、历史分位、模型变化和最需要核对的假设。分位以同花顺有效月度样本计算。部分估值列出可估业务的中性价，完整区间留空。','']
    companies={s['code']:s for s in STOCKS}
    hengrui=companies.get('600276.SH',{})
    wanhua=companies.get('600309.SH',{})
    hf=hengrui.get('forecast_inputs',{})
    wf=wanhua.get('forecast_inputs',{})
    if DATA.get('special_valuation'):
        lines.extend(['## 四项专项估值',''])
        table(['公司','收盘 元','压力 元','中性 元','修复 元','单独的关键假设'],
              ([small(s),n(s['price']),n(s['val_stress']),n(s['val_central_final']),n(s['val_recovery']),
                s['val_note']+('，中性管线 rNPV '+n(s['val_pipeline_central'])+' 元/股' if s.get('val_pipeline_central') is not None else '')]
               for s in STOCKS if s['code'] in DATA['special_valuation']),lines)
        lines.extend([
            '两家药企对已商业化业务单列估值，未上市组合按阶段成功率、峰值销售、有限商业期、增量研发支出算折现值。峰值和管线阶段权重是情景估计，需随着临床数据更新。'
            +' '+web('BIO 临床阶段成功率','https://www.bio.org/clinical-development-success-rates-and-contributing-factors-2011-2020')+' · '+web('WIPO rNPV','https://www.wipo.int/web-publications/intellectual-property-valuation-in-biotechnology-and-pharmaceuticals/en/3-the-income-approach.html'),
            '',
            '九安的短、长期金融资产分设折价，主营亏损压力按五年折现。特变以四块归母盈利预测为锚，分别给予行业倍数，再把一年后权益价值折现到快照日。特变的分部归母预测来自券商，和财报披露毛利口径不同。'
            +' '+web('九安金融资产公允价值层级','https://disc.static.szse.cn/disc/disk03/finalpage/2026-08-25/52328e97-8204-4351-b181-f4908918067a.PDF#page=156')+' · '+web('同花顺预期及分部估值','https://basic.10jqka.com.cn/176/600089/worth.html'),
            '',local('21 个细分行业逐项模型检查','21个细分行业模型检查.md'),''
        ])
    elif hf.get('method')=='pharma_segments' and wf.get('source'):
        margin=implied_operating_margin(wanhua,DATA['industry_valuation']['化工'],SECTORS['化工'])
        lines.extend([
        '## 恒瑞医药与万华化学','',
        f'**恒瑞医药。** 旧模型的 {interval(*previous["companies"][hengrui["code"]][:2])} 元来自商业化代理。新版以三季报披露的创新药销售 138.71 亿元、仿制药销售 76.05 亿元分别建模。合同授权收入不作为永久产品收入，已收 BMS 首付款通过期末现金进入，2027 年确认不可取消的到账款单列折现。现有可核对部分为 {interval(hengrui["val_stress"],hengrui["val_recovery"])} 元，中性 {n(hengrui["val_central"])} 元。收盘 {n(hengrui["price"])} 元与该中性估值相差 {n(hengrui["price"]-hengrui["val_central"])} 元，差额包含尚未量化的产品、在研管线及市场对现有产品增速或利润率的不同预期。外部合作的最高里程碑金额需逐项目考虑支付条件和成功概率。'
        +' '+web('恒瑞三季报',hengrui['forecast_inputs']['source'])+' · '+web('BMS 季报',hengrui['forecast_inputs']['licensing_source'])+' · '+web('WIPO rNPV','https://www.wipo.int/web-publications/intellectual-property-valuation-in-biotechnology-and-pharmaceuticals/en/3-the-income-approach.html'),
        '',
        f'**万华化学。** 以聚氨酯、石化、精细化学品及新材料的收入和毛利核对周期位置，考虑产品间抵销。用正常化 EBIT、再投资、融资负债和少数股东权益从企业价值桥接到普通股。当前经营利润率约 {p(wf["begin"])}，历史和产品结构修正后的中性利润率约 {p(wf["anchor"])}。价格为 {n(wanhua["price"])} 元，在其他中性假设下需要未来正常化 EBIT 利润率约 {p(margin)}。股价位于新估值区间 {interval(wanhua["fair_plo"],wanhua["fair_phi"])} 元，判断是否低估，取决于产品价差、在建项目回报和兑现后净负债。'
        +' '+web('万华中报产品利润',wf['source'])+' · '+web('交易所披露的在建项目及价格风险','https://static.sse.com.cn/disclosure/bond/announcement/company/c/new/2026-07-21/245730_20260721_5C1C.pdf#page=9'),
        '',
        ])
    lines.extend(['## 逐家公司复核',''])
    for sector,profile in DATA['industry_valuation'].items():
        lines.extend([f'## {sector}','',profile['method']+'。'+profile['drivers']+'。 '+web(profile['source_name'],profile['source'])])
        rows=[]
        for s in group(sector):
            old=previous['companies'].get(s['code'],[None,None,None,False])
            f=s.get('forecast_inputs',{})
            notes=[]
            if s.get('val_partial') and s['val_central'] is not None:
                notes.append(f'现价比可估部分中性价高 {n(s["price"]-s["val_central"])} 元，待核验部分未定价')
            elif s['val_central_final'] is None:
                notes.append('估值待复核')
            elif f.get('begin') is not None and f.get('anchor') is not None and f.get('method') in ('enterprise','owner_cycle','revenue'):
                notes.append('当前／正常化利润率 '+p(f['begin'])+'／'+p(f['anchor']))
                required=implied_operating_margin(s,profile,SECTORS[sector])
                if required is not None:
                    notes.append('现价需要的正常化利润率 '+p(required))
                if f['method']=='enterprise':
                    notes.append('净融资及少数权益调整 '+n(f['bridge'])+' 亿元')
            elif f.get('method')=='cash_bridge':
                notes.append('常态经营现金率 '+p(s['val_normal'])+'，流动资产净调整 '+n(s['val_nonoperating_per_share'])+' 元／股')
            elif f.get('method')=='assets':
                notes.append('金融资产分层折价加医疗主营价值')
            elif f.get('method')=='pharma_segments':
                notes.append('创新药／仿制药年化收入 '+n(s['val_start'])+'／'+n(s['val_normal'])+' 亿元')
            elif f.get('method')=='segments_pe':
                notes.append('中性远期分部权益合计 '+n(s['val_normal'])+' 亿元')
            elif s.get('val_normal') is not None and profile['family']=='roy':
                r=(SECTORS[sector][1]+SECTORS[sector][2])/2
                g=(SECTORS[sector][3]+SECTORS[sector][4])/2
                needed=g+s['pb']*(r-g)
                notes.append('中枢参数隐含稳态 ROE '+p(needed)+'，模型常态 ROE '+p(s['val_normal']))
            elif s.get('val_normal') is not None:
                notes.append('正常化现金 '+n(s['val_normal'])+' 亿元')
            if s.get('terminal_share_lo') is not None and s['terminal_share_lo']>.75:
                notes.append('中性终值占比 '+p(s['terminal_share_lo']))
            if s['price_status']=='高于区间' and s['pe_pos'] is not None and s['pb_pos'] is not None and max(s['pe_pos'],s['pb_pos'])<=.25:
                notes.append('两项分位偏低，仍需验证现金流')
            notes.append(s['val_note'])
            rows.append([small(s),n(s['price']),f'{p(s["pe_pos"])}／{p(s["pb_pos"])}',interval(*old[:2]),
                         n(s['val_central'] if s.get('val_partial') else s['val_central_final']),
                         interval(s['fair_plo'],s['fair_phi']),s['price_status'],'。'.join(notes)])
        table(['公司','收盘 元','PE／PB 分位','旧区间 元','新版中性／部分价 元','新版全公司区间 元','状态','复核要点'],rows,lines)
    emit(Path('投资模型评审/全样本估值复核.md'),lines)


def valuation_conflicts_report():
    previous=DATA['previous_valuation']
    before=previous['companies']
    signals=previous['signals']
    notes={
        '603288.SH':'账面货币资金和理财曾未单列。用经营现金流估营业价值，加扣除营运储备及融资后的净调整；龙头溢价只乘经营价值。',
        '000538.SZ':'已披露部分理财来自闲置自有资金。中药现金流与可确认流动资金拆开，保留流通业务营运现金，未核验的长期投资留在复核说明。',
        '002714.SZ':'滚动亏损，PE 无正值。低 PB 主要提示周期和资产回报风险。保留实际负现金率，以中周期利润和完全成本验证修复。',
        '600276.SH':'历史 PE 偏低仍有管线、商业化和同类竞争预期。保留已上市产品及管线 rNPV，新增商业权利、上市概率与销售兑现可改变区间。',
        '688235.SH':'PE 分位只统计正盈利月。保留商业化现金流加管线 rNPV，观察核心品种利润和后续适应症，不沿用过去亏损阶段的估值尺度。',
        '002432.SZ':'投资公允价值变动压低报告 PE。沿用分层金融资产 NAV 加医疗主营，优先核验长期投资退出折价及实际税负。',
        '688271.SH':'集团现金流忽略了设备装机后服务的不同放量节奏。拆出已披露服务收入，设备与服务分别增长，初期集团现金率作为总约束。',
        '002594.SZ':'低倍数伴随大额资本开支与现金流压力。显式期保留实际现金率，终值由中周期扣非率和回报率驱动，不重复打折。',
        '600066.SH':'历史 PE 低、PB 高，属于现金生成和业务结构变化。用最近三年份盈利率补充商用车跨周期锚，实际现金率进入过渡。',
        '601633.SH':'低 PB 与盈利波动并存。显式期按已实现现金率起算，再过渡至中周期现金率，继续检查单车毛利与投资。',
        '600875.SH':'PE 偏低、PB 居中偏高，报表利润向现金的转化是核心差异。沿用收入与现金率估值，以项目验收和回款验证，订单额不直接进自由现金流。',
        '601225.SH':'高分位但仍在区间内，现金流恢复与高历史分位可以同时出现。保留正常化 FCFF，关注当前吨煤利润与长协兑现。',
    }
    lines=['# 历史倍数冲突与估值修正','',
           f'模型 {DATA["model_version"]}，沿用 {DATA["asof"]} 收盘快照，与 {previous["version"]} 比较。PE TTM 和 PB 各自用有效历史月度样本。第 25 分位及以下为偏低，第 75 分位及以上为偏高。历史分位用于复核，估值仍由经营现金流、资产或股东回报决定。','']
    rows=[]
    counts=[0,0,0]
    newest=[0,0,0]
    levels=('低分位／高于区间','高分位／低于区间','高分位／低于中性')
    for s in STOCKS:
        old=before[s['code']]
        sig=multiple_conflict(signals[s['code']],s['pe_pos'],s['pb_pos'],old[2] is not None and s['price']<old[2])
        current=s['valuation_conflict']
        for i,level in enumerate(levels):
            counts[i]+=sig.startswith(level)
            newest[i]+=current.startswith(level)
        if sig or current:
            note=notes.get(s['code'],s['val_note'])
            rows.append([small(s),sig or '—',n(s['price']),f'{p(s["pe_pos"])}／{p(s["pb_pos"])}',
                         interval(*old[:2]),n(old[2]),interval(s['fair_plo'],s['fair_phi']),n(s['val_central_final']),
                         current or s['price_status'],note])
    table(['复核类型','原样本数','现样本数'],zip(levels,counts,newest),lines)
    lines.extend(['高分位公司若收盘仍高于估值下限，仅列为低于中性情景的复核项。连续三份年报 ROE 走低、且滚动 ROE 仍低于前两年时，银行常态 ROE 取 85% 滚动和 15% 最近年报。煤炭用正常化单位盈利和资本开支判断，短期回升单独保留。'
                  +' '+web('银行 PB 与 ROE 的关系','https://pages.stern.nyu.edu/~adamodar/New_Home_Page/lectures/pbv.html')+' · '+web('银行业监管数据','https://www.nfra.gov.cn/cn/view/pages/ItemDetail.html?docId=1279786')+' · '+web('陕西煤业三季报','https://static.cninfo.com.cn/finalpage/2026-10-28/1225627982.PDF#page=1'),''])
    table(['公司','原复核类型','收盘 元','PE／PB 历史分位','原区间 元','原中性 元','新区间 元','新中性 元','新复核状态','原因与处理'],rows,lines)
    lines.extend(['- 海天与云南白药采用经营现金流和流动非经营资产分部估值。起点取经营净现金流减购建长期资产，正常现金率取三年和五年年度中位。折扣后的交易资产与现金扣营运储备、有息融资及少数股东账面权益。营运储备设为 TTM 收入的 10% 和 15%，是可编辑假设。'
                  +' '+web('海天三季报','https://static.cninfo.com.cn/finalpage/2026-10-30/1225642742.PDF#page=5')+' · '+web('云南白药三季报','https://static.cninfo.com.cn/finalpage/2026-10-30/1225642607.PDF#page=4')+' · '+web('非经营资产估值方法','https://people.stern.nyu.edu/adamodar/pdfiles/papers/cashval.pdf#page=5'),
                  '- 整车、商用车、零部件、养殖及综合炼化的中周期公式改用两种口径过渡。已观察现金率作为起点，终值端才从正常扣非率乘现金转化率。商用车和零部件另外加入最近三年盈利率信息。'
                  +' '+web('周期现金流估值','https://www.mckinsey.com/capabilities/strategy-and-corporate-finance/our-insights/how-to-value-cyclical-companies')+' · '+web('宇通现金流披露','https://static.cninfo.com.cn/finalpage/2026-10-15/1225604484.PDF'),
                  '- 联影 2026 年前三季度服务收入 15.10 亿元，同比增长 21.50%。服务现金利润率 22%、增速 10%／17%／22% 属估值假设。先从集团现金流拆出服务，再按设备和服务各自增速预测。'
                  +' '+web('联影投资者交流','https://dataclouds.cninfo.com.cn/shgonggao/investor/2026/20261030/74f137414a05ce02b80c63d879abe67e.pdf#page=8')])
    emit(Path('投资模型评审/历史倍数冲突与修正.md'),lines)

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
    for sector in SECTORS:
        sector_report(sector)
    summary()
    if DATA.get('forecast_revision'):
        full_audit()
    if DATA.get('conflict_revision'):
        valuation_conflicts_report()
