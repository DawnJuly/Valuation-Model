"""逐股反推市场所需经营条件，输出对应的专项核查证据。"""
from copy import deepcopy
import json
from pathlib import Path

from operations import assumptions
from valuation_engines import cases_for

DATA = Path(__file__).resolve().parents[1]/'数据'
FOCUS = dict(line.split(' ',1) for line in """云南白药 经营现金流和金融资产分估，复核牙膏份额及投资折价
中国太保 检验内含价值对投资回报和退保率的敏感度，折价不等同低估
恒瑞医药 国内创新药渗透、仿制药降价、授权净款和未获批管线分开
百济神州 核对海外产品净价、销售费用率与专利期，不重复计入未获批适应症
万华化学 MDI与石化价差分开看，验证在建工程转固后回报
龙佰集团 钛白粉吨毛利与钛矿自给率，扣环保改造
云天化 磷矿自供与化肥价差，留意出口节奏
藏格矿业 巨龙铜业权益分红独立核算，避免把矿山收益计入钾肥倍数
华鲁恒升 跟踪煤头产品价差和荆州基地开工率
鱼跃医疗 区分呼吸、血糖耗材复购与一次性设备
九安医疗 先查理财折价和可动用现金，再估常态诊断业务
迈瑞医疗 分产线核对海外装机、试剂复购及国内招标
联影医疗 装机验收、服务率和应收周转约束现金率
药明康德 验证在手订单转收入与多肽产能利用，排除重复扩产
美的集团 核对外销结构、关税和工业自动化资本回报
潍柴动力 分国内重卡销量、海外发动机与液压业务
比亚迪 出口销量与单车净利分拆，核查经销库存及供应商账期
宇通客车 海外大巴交付、单车毛利和公交应收回款
福耀玻璃 天幕渗透、单车玻璃面积与海外工厂能源成本
长城汽车 越野及海外占比能否抵消单车降价
中国石化 炼化价差、库存损益与成品油零售单列
中国石油 原油实现价、产量、天然气采购价与储量接替成本
中国神华 长协煤兑现量与铁路、电厂内部抵销，核对注入范围
中国广核 在建机组按并网年度计量，核实核准电价及退役基金
川投能源 雅砻江按实际收到股利，避免将权益利润全额当现金
国电电力 入炉煤价、现货电价与容量补偿分项核对
国投电力 雅砻江来水、权益装机与少数股东分配
长江电力 梯级来水、外送电价与偿债后可分红现金
中国核电 将在运和核准待建装机分离，确认投产日期和融资成本
国电南瑞 电网招标中标份额、确认进度与回款
五粮液 经销商库存、批价与返利，按更正后财务数据验证
贵州茅台 直营占比和吨价拆开，验证真实动销及预收款
海康威视 海外限制、创新业务毛利与回款减值
中国移动 云业务收入需扣智算折旧与资本支出，交叉核对股息
双汇发展 生猪价差、屠宰开工率与肉制品吨利
青岛啤酒 高端销量、千升价与包材成本
伊利股份 原奶价差、渠道库存、奶粉盈利和现金转化
海天味业 餐饮复苏、吨价与经销商库存，分离超额现金
东鹏饮料 单点动销、渠道扩张和冰柜投入，避免外推铺货
宁沪高速 路产收费期限及改扩建资本开支，拒绝无限续期
紫金矿业 金铜分矿山产量、品位及单位成本，核验储量寿命
洛阳钼业 铜钴联产成本分摊、出口约束和库存变化
天齐锂业 锂价中枢与海外参股分红分开压力测试
中国稀土 配额和矿权必须归属上市主体，未落地注入不计入终值
中信证券 检验经纪份额、自营回报和杠杆约束下ROE
东方财富 拆分证券经纪与基金代销净费率，平台价值需盈利支撑
陕西煤业 经济可采储量、长协与现货价差及资本开支
中远海特 特种船运价与船队重置价值交叉验证
江苏银行 城投信用成本、息差与资本留存
工商银行 息差、拨备前利润与风险加权资产
邮储银行 代理费率变化与县域贷款信用成本
建设银行 按揭重定价、信用成本和资本充足率
中信银行 企业贷款利差与不良生成率
海澜之家 直营存货折价和加盟渠道回款""".splitlines())


def required(stock, data):
    """在原始中性情景只改变一个变量，不把反推参数传回估值。"""
    s = deepcopy(stock)
    sector = s['sector']
    params = data['sectors'][sector]
    profile = data['industry_valuation'][sector]
    _, lo, hi, gl, gh, *_ = params
    r, g = (lo+hi)/2, (gl+gh)/2
    price, shares = s['price'], s['shares']
    f = s.get('forecast_inputs') or {}
    method = f.get('method')
    if method == 'segment_fcff':
        path = f['cash_paths'][1]
        q = 1+path['rate']
        cash = path['annual_cash']
        if f['primary_engine']=='ev_ebitda':
            explicit = sum(v/q**t for t,v in enumerate(cash[:3],1))
            multiple = (price*shares+f['bridge']-explicit)*q**3/f['exit_ebitda'][1]
            return f"退出倍数 {multiple:.1f}×，假设 {f['exit_multiples'][1]:.1f}×"
        explicit = sum(v/q**t for t,v in enumerate(cash,1))
        growth = path['perpetual']
        net = (price*shares+f['bridge']-explicit)*q**6*(path['rate']-growth)
        margin = (net+growth*path['capital'])/(path['sales'][-1]*(1+growth)*(1-f['tax']))
        return f"终值 EBIT 率 {margin:.1%}，假设 {f['anchor']:.1%}"
    if method=='ev_ebitda':
        return f"EV/EBITDA {(price*shares+f['net_debt'])/f['ebitda']:.1f}×，假设 {f['multiples'][1]:.1f}×"
    if method in ('enterprise','revenue','cash_bridge','owner_cycle','pharma_segments'):
        key = 'innovation_cash_margin' if method=='pharma_segments' else 'anchor'
        base = f[key]
        left, right = 0., 1.
        for _ in range(36):
            f[key] = (left+right)/2
            if cases_for(s,profile,params)[1] < price:
                left = f[key]
            else:
                right = f[key]
        value = '超过100%' if left>.999999 else '低于0%' if right<1e-8 else f'{right:.1%}'
        label = {'enterprise':'EBIT率','owner_cycle':'净利率','pharma_segments':'创新药现金率'}.get(method,'现金率')
        return f'{label} {value}，假设 {base:.1%}'
    if method=='assets':
        return f"额外权益 {(price-s['val_central'])*shares:.1f} 亿元"
    if s.get('ev_per_share'):
        return f"隐含 P/EV {price/s['ev_per_share']:.2f}×"
    if profile['family']=='roy':
        # 仅作稳态 PB-ROE 互检，非五年剩余收益模型的精确逆解。
        return f"稳态 ROE {g+price/s['bps']*(r-g):.1%}，锚 {s['val_normal']:.1%}"
    if profile['family']=='toll':
        return f"同期限现金 {price/s['val_central']:.2f} 倍"
    if method:
        return f"权益差 {(price-s['val_central'])*shares:.1f} 亿元"
    progress = s.get('cycle_progress') or [i/5 for i in range(1,6)]
    first = sum((1-w)*s['val_start']/(1+r)**t for t,w in enumerate(progress,1))
    coefficient = sum(w/(1+r)**t for t,w in enumerate(progress,1))+(1+g)/(r-g)/(1+r)**5
    implied = (price*shares-first)/coefficient/(1+profile['growth'])**5
    return f"常态现金 {implied:.1f}，假设 {s['val_normal']:.1f} 亿元"


def reports(data, emit, status):
    from refresh_prices import exposure_pct
    stocks = data['stocks']
    risk = json.loads((DATA/'公司治理风险核查.json').read_text('utf8'))
    if risk['asof'] > data['asof']:
        raise ValueError('专项核查日期晚于估值日')
    firms = risk['companies']
    counts = {k:sum(x[k]['flag'] for x in firms.values()) for k in ['bond','reduction','disclosure','accounting']}
    rows = [f"# 公司治理与财务风险核查", '',
        f"治理核查截至 {risk['asof']}，估值日 {data['asof']}，{len(stocks)} 家上市公司。巨潮索引 {sum(x['screened'] for x in firms.values()):,} 条，"
        f"筛出 {sum(sum(x['candidates'].values()) for x in firms.values())} 份发债、减持及披露候选原文，另核对股权操作公告和定期报告。"
        f"发债 {counts['bond']} 家，其中银行豁免 {sum(s['bond_risk'] and s['sector']=='银行' for s in stocks)} 家。高位减持 {counts['reduction']} 家，披露质量 {counts['disclosure']} 家，重大会计事项 {counts['accounting']} 家。股权扣分 {sum(s['equity_penalty']>0 for s in stocks)} 家，回购注销加分 {sum(s['buyback_bonus']>0 for s in stocks)} 家。各项可重叠。",'',
        '见[公告原文索引](../数据/治理公告索引.csv)及[逐项证据与阈值](../数据/公司治理风险核查.json)。披露筛查从2024年起，保留已查实的历史事项。债券与减持窗口从2025年12月21日起。标题筛查涵盖更正、警示、监管、处罚、融资券、票据、公司债、减持结果和权益变动。候选原文已提取文本，扣分事项按证据判断。仅在银行间市场披露的发行、未单独公告的交易或非标准标题可能遗漏。','',
        '银行普通发债豁免。非银行按近一年已核实发行规模相对净资产分档。金额可能只是下限，未扣到期偿还。缺同口径金额时暂扣1分。普通债反映融资压力。','',
        '高位减持按比例扣 0.5 至 5 分，无金额或股数下限。核实重要股东及董监高成交价，对照交易起点前一年新浪未复权收盘价第 80 百分位。部分依据持股变化及区间价格推断，证据较弱。只公告计划、跨期无法确认成交、仅解除质押均不扣。','',
        '发行或转股、解禁及库存股释放、质押、司法拍卖按代表性证据相对股本分档。同类取最高档，与发债、高位减持合计最多扣6分。中性照扣，明确利好须记录依据。未核实司法拍卖。详见[分档表](../说明/模型说明.md)。','',
        '近半年单次市场回购实际注销达到注销前总股本 1% 才按规模及均价加 1 至 5 分，最多一次。仅回购、拟注销、激励股回收不加分。下表股权事项列代表性原文，优先用实施日，未精确到日时以已确认发生在窗口内的报告或公告日期标识。候选数仅统计原有发债、减持、披露三项。','',
        '披露更正计1至2分，严重偿债事项凭独立证据计4至8分，重大会计问题计8分并与盈利压力取较高。零扣分只表示证据未达阈值。候选数量按发债、减持、披露排列，未计分的关注项不代表公司财报存在重大差错。','',
        '|公司|索引数|候选数|核实事项与原文|发债|减持|股权原值|普通封顶后|披露|偿债|治理合计|回购加分|','|---|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for s in stocks:
        x = firms[s['code']]
        flags = []
        for k in ('accounting','disclosure','bond','reduction','watch'):
            e = x.get(k) or {}
            if not e.get('note'):
                continue
            links = e.get('evidence') or [e.get('url')]
            refs = ' '.join(f'[原文{i}]({url})' for i,url in enumerate(links,1) if url)
            tag = '银行豁免' if k=='bond' and s['sector']=='银行' and e.get('flag') else '计入' if e.get('flag') else '关注'
            flags.append(tag+' '+e['note']+' '+refs)
        for event in s['capital_events']:
            comparison = f" [对比原文]({event['comparison_url']})" if event.get('comparison_url') else ''
            pct = exposure_pct(event,s['shares'])
            if pct is not None:
                comparison += f'（基准股本占比 {pct:.5g}%）'
            if event.get('average_price'):
                comparison += f" 均价 {event['average_price']:.2f} 元，中性价 {s['val_central_final']:.2f} 元"
                if event.get('price_url'):
                    comparison += f" [成交依据]({event['price_url']})"
            flags.append(f"{event.get('date',event['published'])} [{event['kind']}]({event['url']}) {event.get('note',event['title'])}{comparison}")
        n = '/'.join(str(x['candidates'].get(k,0)) for k in ('发债','减持','披露'))
        inputs = s['risk_inputs']
        if s['bond_penalty']:
            amount = inputs['bond_yi']
            flags.append(f"发债核实口径 {amount:g} 亿元，占净资产 {100*amount/(s['asset']-s['liab']):.2f}%" if amount and s['asset']>s['liab'] else '缺可比融资比例，暂扣1分')
        if inputs['sold_pct']:
            flags.append(f"高位减持计分比例 {inputs['sold_pct']:.5g}%")
        detail = '；'.join(flags) or '未确认触发'
        points = '|'.join(f'{s[k]:g}' for k in ('bond_penalty','reduction_penalty','equity_penalty','ordinary_penalty','disclosure_penalty','distress_penalty','conduct_penalty','buyback_bonus'))
        rows.append(f"|{s['name']} {s['code']}|{x['screened']}|{n}|{detail}|{points}|")
    rows.extend(['','## 最终得分与入选核对','',
        '基础分加十年、A/H 和回购加分，再减总扣分。总扣分包含治理扣分和会计差错与盈利压力两者中的较高值。按未舍入结果执行最低分和行业名额。','',
        '|公司|行业|行业名次|基础分|十年|A/H|回购|总扣分|最终得分|入选状态|','|---|---|---:|---:|---:|---:|---:|---:|---:|---|'])
    for s in sorted(stocks,key=lambda x:(x['sector'],x['rank'])):
        reason = ('已入选' if s['selected'] else '估值待复核' if s.get('val_partial') or s['price_status']=='估值缺失'
                  else '低于最低分' if s['score']<data['selection']['min_score'] else '超过行业名额')
        rows.append(f"|{s['name']}|{s['sector']}|{s['rank']}|{s['score_base']:.2f}|{s['bonus']:.2f}|{s['ah_bonus']:.2f}|{s['buyback_bonus']}|{s['penalty']:.2f}|{s['score']:.2f}|{reason}|")
    emit(Path('Model/研究/公司治理与财务风险核查.md'), rows)
    rows = ['# 市场分歧与经营情景','',
        f"{data['asof']}。同时覆盖价格双向偏离、估值分位冲突、重点行业与持续跟踪企业。以未加龙头溢价的中性情景为基准，保持其他变量不变。案例金额为人民币元/股，常态现金为亿元。反推结果只描述市场需要的条件，不回填评分。",'',
        '现金流模型固定折现率、再投资规则及其他业务后反求利润率或现金。分部 FCFF 固定六年显式现金，仅反求终值 EBIT 率。三年退出模型固定经营路径后反求倍数。剩余收益用稳态 ROE ≈ g + PB × (股权成本 − g) 互检。对比[实际计价方法与风险](估值复核.md)及[研究依据](行业估值方法研究.md)。','',
        '|公司|收盘|中性|价格/中性|反推条件|核查重点|','|---|---:|---:|---:|---|---|']
    for s in stocks:
        c = s['code']
        op = assumptions().get(c)
        focus = FOCUS.get(s['name']) or (op and op['依据与关键约束'])
        if not (focus or s.get('valuation_conflict') or '优先' in status(s)
                or s['price'] >= 1.5*s['val_central'] or s['val_central']>=1.5*s['price']):
            continue
        focus = focus or data['industry_valuation'][s['sector']]['drivers']
        ratio = s['price']/s['val_central'] if s['val_central'] else float('inf')
        rows.append(f"|{s['name']} {c}|{s['price']:.2f}|{s['val_central']:.2f}|{ratio:.2f}|{required(s,data)}|{focus}|")
    rows += ['','## 订单、产能和产品结构','',
        '基期合格产出标准化为1。三年年均销量增幅取需求与有效产能增幅的较低者。有效产能包含扩产兑现和可用闲置产能释放。下表单价已合并产品升级和降价。分部模型再与产品线增长路径等权融合，宁德时代按中报动力、储能及其他权重拆分，比亚迪采用整车经营增速代理。各项详见[经营情景](../数据/经营情景.csv)。缺少可核实订单数量、良率或单位价格时采用情景，未把扩产规划或协议金额直接计为订单。','',
        '|公司|销量增速|单价变化|第三年收入（亿元）|证据及约束|','|---|---:|---:|---:|---|']
    for s in stocks:
        c = s['code']
        if c not in assumptions():
            continue
        f = s['forecast_inputs']
        if f.get('cash_paths'):
            case = f['cash_paths'][1]['operating']
            sales = f['cash_paths'][1]['sales'][2]
        else:
            case = f['operating_case']
            growth = data['industry_valuation'][s['sector']]['growth']+f.get('extra',0)+f.get('growth_offset',0)
            sales = f['revenue']*(1+growth)**3
        rows.append(f"|{s['name']}|{case['volume']:+.1%}|{case['asp']:+.1%}|{sales:.1f}|{assumptions()[c]['依据与关键约束']}|")
    emit(Path('Model/研究/市场分歧与经营情景.md'), rows)
