import forecast
import holdings
from base import IndustryModel


def _chemical_cycle_section(ctx, items, screen, lines):
    cutoff = screen['pb_percentile']
    minimum = screen['min_pb_observations']
    lines.extend(['## 低 PB 与周期底部筛选', '',
                  f'观察门槛取同花顺F10官方日度PB历史分位不超过 {ctx.p(cutoff, 0)}，且官方有效日样本至少 {minimum} 个。并看正常化 ROE、净资产减值风险和 FCFF 中性估值。低 PB 与以下四项全通过才进入周期底部候选。',
                  '',
                  '1. 近三份完整年报的经营现金流逐年为正。观察当期 TTM，并复核应收、存货和预收变化。',
                  '2. 用近三年扣非最低年度和当期 TTM 检查正盈利底线。最低年度只是财务代理，主力产品价差和开工率能确认行业低谷时，才完成周期底部核验。',
                  '3. 最近两年资本开支均低于此前三年峰值，且当期 TTM 同比回落。再用半年报及项目公告核验在建、已承诺未支付及参股项目，确认未进入下一轮建设高峰。',
                  '4. 最近三个完整自然年均有实际税前现金除息，并核对低谷期分红覆盖、资金来源和特别股息。现金流偏弱时需要查清是否由举债或资产处置支持。',
                  '',
                  '以下为快照筛选，保持现有 FCFF 和总榜评分。统计值按从早到晚排列，待核验不能视为通过。'])
    rows = []
    for stock in items:
        record = screen.get('companies', {}).get(stock['code'])
        if record is None:
            rows.append([ctx.small(stock), '待补数据', '待补数据', '待补数据', '待补数据', '待补数据', '待补数据'])
            continue
        pb_pos = stock.get('pb_pos')
        pb_n = stock.get('pb_n') or 0
        low = pb_pos is not None and pb_n >= minimum and pb_pos <= cutoff
        ocf = all(x > 0 for x in record['cfo'][-3:])
        floor = min(record['earnings'][-3:])
        earnings = min(floor, stock['adj']) > 0
        peak = max(record['capex'][:-2])
        capex = max(record['capex'][-2:]) < peak and stock['capex'] < record['prior_ttm_capex']
        events = record['dividends']
        cash = [sum(x['cash_per_ten'] for x in events if x['date'][:4] == year)
                for year in record['years'][-3:]] if events is not None else []
        paid = bool(cash) and min(cash) > 0
        result = ('PB 未达门槛' if not low else '未通过' if not (ocf and earnings and capex and paid)
                  else '待确认周期与项目支出')
        rows.append([ctx.small(stock), f"{ctx.n(stock['pb'])}x／{ctx.p(stock['pb_pos'])}",
                     '／'.join(ctx.n(x, 1) for x in record['cfo'][-3:]) + ('，通过' if ocf else '，未通过'),
                     f"{ctx.n(floor, 1)}／{ctx.n(stock['adj'], 1)}" + ('，底部待核验' if earnings else '，未通过'),
                     f"{ctx.n(peak, 1)}；" + '／'.join(ctx.n(x, 1) for x in record['capex'][-2:]) +
                     f"；{ctx.n(record['prior_ttm_capex'], 1)}→{ctx.n(stock['capex'], 1)}" +
                     ('，项目待核验' if capex else '，未通过'),
                     ('／'.join(ctx.n(x, 2) for x in cash) + ('，覆盖待核验' if paid else '，未通过')) if cash else '待补数据',
                     result])
    ctx.table(['公司', 'PB／历史分位', '三年经营现金流 亿元', '最低年扣非／TTM 亿元',
               '前期峰值；近两年；TTM同比 亿元', '三年实际现金除息 元／10股', '筛选状态'], rows, lines)
    ctx.table(['公司', '建设进度与核验依据', '来源'],
              ([ctx.small(stock), (screen.get('companies', {}).get(stock['code']) or {}).get('project_note', '待补数据'),
                ctx.web('2026 半年报', (screen.get('companies', {}).get(stock['code']) or {}).get('project_url'))
                if (screen.get('companies', {}).get(stock['code']) or {}).get('project_url') else '待补数据'] for stock in items), lines)
    lines.extend(['参考：' + ctx.web('Damodaran 周期及大宗商品企业估值',
                                    'https://people.stern.nyu.edu/adamodar/pdfiles/papers/commodity.pdf'),
                  '', '财务口径：除息额按实施当时每 10 股汇总，历史股本变动可能影响跨年金额比较。当前快照没有公司完成四项核验。', ''])


def associate_for(data, code):
    """联营权益以底稿中的持有人为准，避免将其他公司的持仓计入本公司。"""
    asset = data.get('julong_valuation') or {}
    if not asset:
        return None
    owner = asset.get('holder')
    if not owner or f"/{owner[:6]}/" not in asset['sources']['ths']:
        raise ValueError('联营资产持有人与来源不符')
    return asset if owner == code else None


CHEMICAL_METHOD = '化工分赛道：资源型与煤化工 FCFF、精细化工所有者收益'


def chemical_track(stock):
    """按业务属性分派化工子方法，不使用证券代码或公司名称特判。

    赛道标签（valuation_track/track）中出现“精细”归入精细化工，使用归母
    所有者收益；出现“煤”“盐湖”“钾”“资源”“铜”归入资源型/煤化工，使用
    企业 FCFF。无法归类时显式报错，避免静默套用错误方法。
    """
    label = ' '.join(str(stock.get(key) or '') for key in ('valuation_track', 'track'))
    if '精细' in label:
        return '精细化工'
    if any(token in label for token in ('煤', '盐湖', '钾', '资源', '铜')):
        return '煤化工' if '煤' in label else '资源型'
    raise ValueError(f"{stock.get('code')} 化工赛道无法分派：{label.strip() or '缺失'}")


def separate_operating_capital(env, result, associate):
    """经营利润已排除投资收益，经营资本也排除对应长投和已宣告应收股利。"""
    from history import field
    from math import isclose, isfinite
    values = [field(env.debt,env.period,k) for k in
              ('parent_holder_equity_total','long_term_equity_investment','dividends_receivable')]
    if any(v is None or not isfinite(v) for v in values):
        raise ValueError(f'{env.code} 归母权益、长期股权投资或应收股利缺证')
    equity, book, receivable = (v / 1e8 for v in values)
    if not isclose(receivable,associate['dividend_receivable'],rel_tol=0,abs_tol=1e-8):
        raise ValueError(f'{env.code} 应收股利与分部估值底稿不符')
    gross = equity + result['bridge']
    capital = gross-book-receivable
    if min(book,receivable)<0 or not isfinite(capital) or capital<=0:
        raise ValueError(f'{env.code} 联营资产或经营资本无效')
    nopat = result['revenue'] * (result['anchor'] or 0) * (1-result['tax'])
    result['capital_split'] = dict(total=gross, investments=book, receivable=receivable,
                                   operating=capital, nopat=nopat)
    result['secondary'] = forecast.bounded(nopat/capital,.065,.28)


class Chemicals(IndustryModel):
    sector = '化工'
    family = 'cycle'
    method = CHEMICAL_METHOD
    forecast_sectors = ('化工',)
    legacy_range = (0.08, 0.105)

    def forecast(self, env):
        track = chemical_track(env.stock)
        if track == '精细化工':
            result = forecast.owner_cycle(
                env, note='精细化工采用归母所有者收益（扣非利润与经营现金流混合），产品价格周期由TTM与3/5年中值平滑，超额现金单列')
            result['chemical_track'] = track
            return result
        result = forecast.enterprise(env)
        result['chemical_track'] = track
        associate = associate_for(env.data, env.code)
        if associate:
            if associate.get('report_period') == env.period:
                separate_operating_capital(env,result,associate)
                result.update(associate=associate, source=associate['sources']['quarterly'] + '#page=7',
                              note=f"经营业务 FCFF＋{associate.get('asset_name', '联营资产')} {associate['ownership']:.2%}权益的有限期分红折现。经营资本剔除长投与应收股利，经营回报率{result['secondary']:.2%}。未立项扩产及其他远期资源期权未计值")
            else:
                result.update(partial=True, note=f"经营 FCFF 部分估值。{associate.get('asset_name', '联营资产')}联营权益需与当期财报重新桥接")
        elif track == '煤化工':
            result['note'] += '；煤化工一体化按正常化营业利润 FCFF，资本开支通过再投资率与净融资负债桥接反映'
        else:
            result['note'] += '；资源型化工按正常化营业利润 FCFF，未计未立项扩产及远期资源期权'
        return result

    def valuation_detail(self, ctx, lines, items):
        rows = []
        for stock in items:
            inputs = stock.get('forecast_inputs') or {}
            try:
                track = inputs.get('chemical_track') or chemical_track(stock)
            except ValueError:
                track = '待分派'
            if inputs.get('method') == 'owner_cycle':
                rows.append([ctx.small(stock), track, '归母所有者收益 DCF',
                             f"{ctx.p(inputs.get('anchor'))}／{ctx.n(stock.get('val_normal'), 1)}亿元",
                             '—', f"{ctx.n(stock.get('excess_cash_ps'), 2)}元／股"])
            else:
                rows.append([ctx.small(stock), track, '企业 FCFF',
                             f"{ctx.p(inputs.get('anchor'))}／{ctx.n(stock.get('val_normal'), 1)}亿元",
                             f"{ctx.n(inputs.get('bridge'), 1)}亿元",
                             f"{ctx.n(stock.get('excess_cash_ps'), 2)}元／股"])
        lines.extend(['## 化工分赛道估值', '',
                      '化工按业务属性选择统一方法：资源型与煤化工使用企业自由现金流（FCFF），精细化工使用归母所有者收益 DCF。'
                      '同一方法内使用相同的公式、折现率与情景带宽；赛道标签来自研究口径，不按证券代码或公司名称特判。', ''])
        ctx.table(['公司', '赛道', '估值方法', '正常化利润率／中枢利润', '净融资负债桥', '超额现金'], rows, lines)
        lines.append('')
        if not ctx.data.get('chemical_cycle'):
            return
        _chemical_cycle_section(ctx, items, ctx.data['chemical_cycle'], lines)
        lines.extend(['化工同行池以同花顺产品分类和主营业务对照为基础。公司证据、周期敞口见对应表；同花顺细分方向龙头核验仅在总分中加分，不调整估值。',
                      ''])
        zangge = next((s for s in items if associate_for(ctx.data,s['code'])),None)
        if not zangge or zangge.get('publication_hold'):
            return
        associate = (zangge.get('forecast_inputs') or {}).get('associate')
        if associate:
            from valuation_engines import associate_equity

            sources = associate['sources']
            split = zangge['forecast_inputs']['capital_split']
            asset = associate.get('asset_name', '联营资产')
            lines.extend([f'## {zangge["name"]}联营权益分部估值', '',
                          f"经营资本 {split['operating']:.2f} 亿元 = 融资调整后资本 {split['total']:.2f} 亿元 − "
                          f"长期股权投资 {split['investments']:.2f} 亿元 − 应收股利 {split['receivable']:.2f} 亿元。"
                          f"经营税后利润 {split['nopat']:.2f} 亿元，按经营资本计算再投资率。"
                          f'联营资产为{asset}；长投整体退出经营资本，其中仅联营权益分红和已宣告的应收款单独作价。', '',
                          associate.get('overview', '') + '同花顺复核后以公告字段入模。 ' + ctx.web('同花顺 F10', sources['ths']) + ' · ' + ctx.web('最近年报', sources['annual']) + ' · ' + ctx.web('最近三季报第 7 页', sources['quarterly'] + '#page=7'),
                          '',
                          associate.get('phase_basis', '') + f'每吨净利为{asset}全口径净利除以铜产量，含伴生产品贡献。' + associate.get('profit_basis', '') + '。下表盈利、分红率及折现率为模型假设，折现率依据：' + associate.get('rate_basis', '股权成本加风险溢价') + '。 ' + ctx.web('投产公告', sources['phase_two']) + ' · ' + ctx.web('立项公告', sources['mine_life']),
                          '',
                          f"桥接采用 {associate['report_period']} 合并资产负债。" + associate.get('bridge_note', '') + '项目后续实际支出和可分红能力是主要不确定性。 ' + ctx.web('三季报分红应收款', sources['quarterly'] + '#page=3') + ' · ' + ctx.web('东方财富收款核对', sources['dividend'])])
            scenarios_zangge = [zangge[key] for key in ('val_stress', 'val_central', 'val_recovery')]

            def segment_row(i, label):
                stake = associate_equity(associate, i)
                per_share = stake / zangge['shares']
                return [label, ctx.n(associate['production'][i], 1), ctx.n(associate['net_profit_per_ton'][i], 1),
                        ctx.p(associate['payout'][i]), ctx.p(associate['discount_rate'][i]), ctx.n(stake), ctx.n(per_share),
                        ctx.n(scenarios_zangge[i] - per_share), ctx.n(scenarios_zangge[i])]

            ctx.table(['情景', '产铜 万吨', '每吨净利 万元', '分红率', '权益折现率', '联营权益及应收 亿元',
                       '联营权益及应收 元／股', '经营业务及净现金 元／股', '合计 元／股'],
                      (segment_row(i, label) for i, label in enumerate(('压力', '中性', '修复'))), lines)
        else:
            asset = (ctx.data.get('julong_valuation') or {}).get('asset_name', '联营资产')
            lines.extend([f'{zangge["name"]}当前情景只覆盖经营 FCFF。{asset}联营价值需与当期财报重新桥接。', ''])

    def audit(self, ctx):
        codes = {s['code'] for s in ctx.sector(self.sector)}
        assert len(codes) == len(ctx.sector(self.sector)), '行业证券重复'
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            track = chemical_track(stock)
            expected = 'owner_cycle' if track == '精细化工' else 'enterprise'
            assert inputs.get('method') == expected, (stock['code'], inputs.get('method'), expected)
            assert inputs.get('anchor') is not None, stock['code']
            if expected == 'owner_cycle':
                assert inputs.get('owner_earnings') is True and inputs.get('direct_cash_path') is True, stock['code']
                assert inputs.get('owner_earnings_components'), stock['code']
                assert not inputs.get('associate') and inputs.get('investment_value') is None, stock['code']
                continue
            code = stock['code']
            asset = associate_for(ctx.data, code)
            if asset and asset['report_period'] == stock['period']:
                assert inputs.get('associate') == asset, code
                assert 0 < asset['ownership'] <= 1 and asset['years'] > 0, code
                assert not inputs.get('investment_value'), code
            else:
                assert not inputs.get('associate'), code
                if asset:
                    assert inputs.get('partial') is True, code


class Coal(IndustryModel):
    sector = '煤炭'
    family = 'cycle'
    method = '正常化营业利润 FCFF'
    forecast_sectors = ('煤炭',)
    legacy_range = (0.082, 0.112)

    def forecast(self, env):
        return holdings.apply(env, forecast.enterprise(env))

    def valuation_detail(self, ctx, lines, items):
        holdings.report(ctx, lines, items)

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            assert inputs.get('method') == 'enterprise', stock['code']
            assert inputs.get('anchor') is not None and inputs.get('bridge') is not None, stock['code']


class OilGas(IndustryModel):
    sector = '油气与石化'
    family = 'cycle'
    method = '正常化营业利润 FCFF'
    forecast_sectors = ('油气与石化',)
    legacy_range = (0.085, 0.115)

    def forecast(self, env):
        if env.track == '综合炼化':
            return forecast.owner_cycle(env, note='综合炼化采用普通股盈利现金流；租赁、贸易融资、联营权益有待分部桥接')
        result = forecast.enterprise(env)
        return holdings.apply(env, result)

    def valuation_detail(self, ctx, lines, items):
        holdings.report(ctx, lines, items)

    def cycle_note(self, ctx, lines, items):
        lines.extend(['油气供给情景按装运、库存和炼化价差判断，调整半年得分。'])
        ctx.table(['公司', '短期基准', '供给恢复', '供应受扰'],
                  ([ctx.small(s), s['cycle_short'], s['cycle_ease'], s['cycle_stress']] for s in items), lines)

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            expected = 'owner_cycle' if stock.get('valuation_track',stock['track']) == '综合炼化' else 'enterprise'
            assert inputs.get('method') == expected, (stock['code'], inputs.get('method'), expected)
            assert inputs.get('anchor') is not None, stock['code']
