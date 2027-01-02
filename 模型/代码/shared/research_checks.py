"""逐股反推市场所需经营条件，输出对应的专项核查证据。"""
from copy import deepcopy
import json
from pathlib import Path

from valuation_engines import cases_for

DATA = Path(__file__).resolve().parents[2]/'数据'
TRACK_FILE = DATA / '赛道经营与估值口径.json'


def required(stock, data):
    """在原始中性情景只改变一个变量，不把反推参数传回估值。"""
    s = deepcopy(stock)
    sector = s['sector']
    params = data['sectors'][sector]
    profile = data['industry_valuation'][sector]
    from cost_of_capital import scenario_parameters
    params = scenario_parameters(s, params)
    _, lo, hi, gl, gh, *_ = params
    r, g = (lo+hi)/2, (gl+gh)/2
    price, shares = s['price'], s['shares']
    f = s.get('forecast_inputs') or {}
    method = f.get('method')
    if method=='ev_ebitda':
        return f"EV/EBITDA {(price*shares+f['net_debt'])/f['ebitda']:.1f}×，假设 {f['multiples'][1]:.1f}×"
    if method in ('enterprise','revenue','cash_bridge','owner_cycle'):
        key = 'anchor'
        base = f[key]
        left, right = 0., 1.
        for _ in range(36):
            f[key] = (left+right)/2
            if cases_for(s,profile,params)[1] < price:
                left = f[key]
            else:
                right = f[key]
        value = '超过100%' if left>.999999 else '低于0%' if right<1e-8 else f'{right:.1%}'
        label = {'enterprise':'EBIT率','owner_cycle':'所有者收益率' if f.get('owner_earnings') else '净利率'}.get(method,'现金率')
        return f'{label} {value}，假设 {base:.1%}'
    if method=='assets':
        return f"额外权益 {(price-s['val_central'])*shares:.1f} 亿元"
    if s.get('ev_per_share'):
        return f"隐含 P/EV {price/s['ev_per_share']:.2f}×"
    if profile['family']=='roy':
        # 对主模型同一剩余收益路径二分反求正常化 ROE：五年线性收敛到目标，
        # 随后线性衰减到股权成本；不再用永续稳态公式近似。
        from industry_valuation import RI_FADE_YEARS, YEARS
        start, anchor, book = s.get('val_start'), s.get('val_normal'), s.get('bps')
        payout = s.get('payout_fy') if sector == '银行' else s.get('payout_proxy')
        retention = 0.0 if profile.get('zero_growth') or payout is None else max(0.0, min(1.0, 1.0 - payout))
        if RI_FADE_YEARS <= 0:
            return f"稳态 ROE {g+price/s['bps']*(r-g):.1%}，锚 {anchor:.1%}"
        def value_at(target):
            b = float(book)
            pv = 0.0
            for year in range(1, YEARS + 1):
                roe = start + (target - start) * year / YEARS
                pv += (roe - r) * b / (1 + r) ** year
                b *= 1 + roe * retention
            for step in range(1, RI_FADE_YEARS + 1):
                roe = target + (r - target) * step / RI_FADE_YEARS
                pv += (roe - r) * b / (1 + r) ** (YEARS + step)
                b *= 1 + roe * retention
            return float(book) + pv
        left, right = 0.0, 1.0
        if start is None or not (book and book > 0):
            return f"正常化 ROE 反推不可用，锚 {anchor:.1%}" if anchor is not None else "正常化 ROE 反推不可用"
        if value_at(left) >= price:
            implied_roe = 0.0
        elif value_at(right) < price:
            return f"反推所需正常化 ROE 超过100%，锚 {anchor:.1%}"
        else:
            for _ in range(40):
                mid = (left + right) / 2
                if value_at(mid) < price:
                    left = mid
                else:
                    right = mid
            implied_roe = (left + right) / 2
        return f"反推所需正常化 ROE {implied_roe:.1%}，锚 {anchor:.1%}"
    if s['sector'] == '高速公路' and s.get('val_central') is not None:
        gap = (price - s['val_central']) * shares
        if gap > 0:
            return f"市场价高于现有收费权价值的差额 {gap:.1f} 亿元（占现价市值 {gap/(price*shares):.1%}，市场隐含续期、改扩建、新路及未核定路段价值）"
        return f"显式路产价值高于现价 {-gap:.1f} 亿元"
    if method:
        return f"权益差 {(price-s['val_central'])*shares:.1f} 亿元"
    from diagnostics import implied_driver
    result = implied_driver(s, profile, data['sectors'][sector])
    if not result:
        return '单变量反推无可核对的正解'
    label, unit, current, target = result
    return f"{label} {target:.1f}，假设 {current:.1f} {unit}"


def reports(data, emit, status):
    from refresh_prices import exposure_pct
    stocks = data['stocks']
    risk = json.loads((DATA/'公司治理风险核查.json').read_text('utf8'))
    if risk['asof'] > data['asof']:
        raise ValueError('专项核查日期晚于估值日')
    firms = risk['companies']
    counts = {k:sum(x[k]['flag'] for x in firms.values()) for k in ['bond','reduction','disclosure','accounting']}
    from refresh_prices import FINANCIAL_SECTORS
    exempt=sum(s['bond_risk'] and s['sector'] in FINANCIAL_SECTORS for s in stocks)
    rows = [f"# 公司治理与财务风险核查", '',
        f"巨潮公告跟踪截至 {stocks[0]['governance_through']}，专项证据基准日 {risk['asof']}，估值日 {data['asof']}，{len(stocks)} 家上市公司。巨潮索引 {sum(x['screened'] for x in firms.values()):,} 条，"
        f"筛出 {sum(sum(x['candidates'].values()) for x in firms.values())} 份发债、减持及披露候选原文，另核对股权操作公告和定期报告。"
        f"发债 {counts['bond']} 家，其中银行、保险、证券持牌金融机构经营负债豁免 {exempt} 家。高位减持 {counts['reduction']} 家，披露质量 {counts['disclosure']} 家，重大会计事项 {counts['accounting']} 家。股权扣分 {sum(s['equity_penalty']>0 for s in stocks)} 家，回购注销加分 {sum(s['buyback_bonus']>0 for s in stocks)} 家。各项可重叠。",'',
        '见[公告原文索引](../数据/治理公告索引.csv)及[逐项证据与阈值](../数据/公司治理风险核查.json)。索引表列示全部巨潮原文；非巨潮来源的候选原文直接保留在逐项证据的原文链接中。披露筛查从2024年起，保留已查实的历史事项。债券与减持窗口从2025年12月21日起。标题筛查涵盖更正、警示、监管、处罚、融资券、票据、公司债、减持结果和权益变动。候选原文已提取文本，扣分事项按证据判断。仅在银行间市场披露的发行、未单独公告的交易或非标准标题可能遗漏。','',
        '银行、证券、保险等持牌金融机构的债券发行通常用于负债经营、流动性或资本工具管理，不与普通工商企业的融资稀释同罚。普通工商企业按近一年已核实发行规模相对净资产分档。金额可能只是下限，未扣到期偿还。缺同口径金额时暂扣1分。','',
        '潜在稀释单独观察：已获注册但未实施的定增、存量可转债的未转股余额，不按发行上限或全额转股视作已发生，不计分；在风险备注与Excel列示。同一批次新股发行和其后解禁只按发行计一次。','',
        '高位减持按比例扣 0.5 至 5 分，无金额或股数下限。核实重要股东及董监高成交价，对照交易起点前一年新浪未复权收盘价第 80 百分位。部分依据持股变化及区间价格推断，证据较弱。只公告计划、跨期无法确认成交、仅解除质押均不扣。','',
        '发行或转股、解禁及库存股释放、质押、司法拍卖按代表性证据相对股本分档。同类取最高档，与发债、高位减持合计最多扣6分。中性照扣，明确利好须记录依据。未核实司法拍卖。详见[分档表](../说明/模型说明.md)。','',
        '近半年单次市场回购实际注销达到注销前总股本 1% 才按规模及均价加 1 至 5 分，最多一次。仅回购、拟注销、激励股回收不加分。下表股权事项列代表性原文，优先用实施日，未精确到日时以已确认发生在窗口内的报告或公告日期标识。候选数仅统计原有发债、减持、披露三项。','',
        '披露更正计1至2分，严重偿债事项凭独立证据计4至8分，重大会计问题计8分并与盈利压力取较高。零扣分只表示证据未达阈值。候选数量按发债、减持、披露排列，未计分的关注项不代表公司财报存在重大差错。','',
        '|公司|索引数|候选数|核实事项与原文|','|---|---:|---|---|']
    for s in stocks:
        x = firms[s['code']]
        flags = []
        for k in ('accounting','disclosure','bond','reduction','watch'):
            e = x.get(k) or {}
            if not e.get('note'):
                continue
            links = e.get('evidence') or [e.get('url')]
            refs = ' '.join(f'[原文{i}]({url})' for i,url in enumerate(links,1) if url)
            tag = '金融经营负债豁免' if k=='bond' and s['sector'] in FINANCIAL_SECTORS and e.get('flag') else '计入' if e.get('flag') else '关注'
            flags.append(tag+' '+e['note']+' '+refs)
        for event in s['capital_events']:
            comparison = f" [对比原文]({event['comparison_url']})" if event.get('comparison_url') else ''
            pct = exposure_pct(event,s['shares'])
            if pct is not None:
                comparison += f'（基准股本占比 {pct:.5g}%）'
            if event.get('average_price') and s.get('val_central_final') is not None:
                comparison += f" 均价 {event['average_price']:.2f} 元，中性价 {s['val_central_final']:.2f} 元"
                if event.get('price_url'):
                    comparison += f" [成交依据]({event['price_url']})"
            flags.append(f"{event.get('date',event['published'])} [{event['kind']}]({event['url']}) {event.get('note',event['title'])}{comparison}")
        for announcement in s.get('governance_notices', []):
            flags.append(f"{announcement['date']} [{announcement['title']}]({announcement['url']})" + (' '+announcement['finding'] if announcement.get('finding') else ''))
        for item in s.get('pending_dilution') or []:
            flags.append(f"待实施/潜在稀释（未计分）：{item.get('note','')} [依据]({item['url']})")
        n = '/'.join(str(x['candidates'].get(k,0)) for k in ('发债','减持','披露'))
        inputs = s['risk_inputs']
        if s['bond_penalty']:
            amount = inputs['bond_yi']
            flags.append(f"发债核实口径 {amount:g} 亿元，占净资产 {100*amount/(s['asset']-s['liab']):.2f}%" if amount and s['asset']>s['liab'] else '缺可比融资比例，暂扣1分')
        if inputs['sold_pct']:
            flags.append(f"高位减持计分比例 {inputs['sold_pct']:.5g}%")
        detail = '；'.join(flags) or '未确认触发'
        rows.append(f"|{s['name']} {s['code']}|{x['screened']}|{n}|{detail}|")
    rows.extend(['','## 最终得分与入选核对','',
        '按未舍入的最终得分执行最低分和行业名额。','',
        '|公司|行业|行业名次|最终得分|入选状态|','|---|---|---:|---:|---|'])
    for s in sorted(stocks,key=lambda x:(x['sector'],x['rank'] or 1000000)):
        if s['selected']:
            reason = '已入选（红利质量未达标）' if s.get('dividend_quality_label') == '未达标' else '已入选'
        elif s.get('eligibility_reasons'):
            reason='、'.join(s['eligibility_reasons'])
        elif s.get('val_partial') or s['price_status'] == '估值缺失':
            reason = '暂停发布'
        elif s.get('factor13') is None or s.get('dividend_quality_label') == '待核':
            reason = '红利质量待核'
        else:
            suffix = '（红利扣分）' if s.get('dividend_quality_label') == '未达标' else ''
            reason = ('低于最低分' if s['score'] < data['selection']['min_score'] else '超过行业名额') + suffix
        rows.append(f"|{s['name']}|{s['sector']}|{s['rank'] or '—'}|{s['score']:.2f}|{reason}|")
    emit(Path('模型/研究/公司治理与财务风险核查.md'), rows)
    rows = ['# 市场分歧与经营情景','',
        f"{data['asof']}。覆盖全部有完整估值的样本。以基本面中性情景为基准，保持其他变量不变。案例金额为人民币元/股，归母所有者收益为亿元。反推结果只描述市场需要的条件，不回填评分。",'',
        '对统一所有者收益与分阶段现金流预测，保持其余变量不变，反求达到现价所需的正常化利润率或归母所有者收益；对正常化 EV/EBITDA 反求市场隐含倍数。剩余收益类按五年显式加十年衰减的同一路径反求所需正常化 ROE，P/EV 类列市场隐含 P/EV。反推结果是市场定价所隐含的条件，不是预测，不回填评分。对比[实际计价方法与风险](估值复核.md)及[研究依据](行业估值方法研究.md)。','',
        '|公司|收盘|中性|价格/中性|反推条件|核查重点|','|---|---:|---:|---:|---|---|']
    tracks = {row['赛道']: row for row in json.loads(TRACK_FILE.read_text('utf8'))}
    for s in stocks:
        c = s['code']
        if s.get('val_central_final') is None:
            continue
        row = tracks.get(s.get('track')) or tracks.get(s.get('valuation_track'))
        notes = [row.get('经营预测口径'), row.get('估值方法')] if row else [data['industry_valuation'][s['sector']]['drivers']]
        focus = '；'.join(x for x in notes if x) or data['industry_valuation'][s['sector']]['drivers']
        ratio = f"{s['price']/s['val_central']:.2f}" if s['val_central'] else "—"
        rows.append(f"|{s['name']} {c}|{s['price']:.2f}|{s['val_central']:.2f}|{ratio}|{required(s,data)}|{focus}|")
    emit(Path('模型/研究/市场分歧与经营情景.md'), rows)
