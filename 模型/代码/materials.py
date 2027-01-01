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
        record = screen['companies'][stock['code']]
        low = stock['pb_pos'] is not None and stock['pb_n'] >= minimum and stock['pb_pos'] <= cutoff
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
              ([ctx.small(stock), screen['companies'][stock['code']]['project_note'],
                ctx.web('2026 半年报', screen['companies'][stock['code']]['project_url'])] for stock in items), lines)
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
    method = '钾锂 FCFF＋参股铜矿权益有限期分红'
    forecast_sectors = ('化工',)
    legacy_range = (0.08, 0.105)

    def forecast(self, env):
        result = forecast.enterprise(env)
        associate = associate_for(env.data, env.code)
        if associate:
            if associate.get('report_period') == env.period:
                separate_operating_capital(env,result,associate)
                result.update(associate=associate, source=associate['sources']['quarterly'] + '#page=7',
                              note=f"钾锂经营 FCFF＋巨龙铜业 {associate['ownership']:.2%}权益的有限期分红折现。经营资本剔除长投与应收股利，经营回报率{result['secondary']:.2%}。三期、未立项扩产及其他远期资源期权未计值")
            else:
                result.update(partial=True, note='经营 FCFF 部分估值。巨龙铜业联营权益需与当期财报重新桥接')
        return result

    def valuation_detail(self, ctx, lines, items):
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
            lines.extend(['## 藏格矿业分部估值', '',
                          f"经营资本 {split['operating']:.2f} 亿元 = 融资调整后资本 {split['total']:.2f} 亿元 − "
                          f"长期股权投资 {split['investments']:.2f} 亿元 − 应收股利 {split['receivable']:.2f} 亿元。"
                          f"经营税后利润 {split['nopat']:.2f} 亿元，按经营资本计算再投资率。"
                          "长投整体退出经营资本，其中仅巨龙的权益分红和已宣告的应收款单独作价。", '',
                          '2025 年巨龙铜业产铜 19.38 万吨、净利润 91.41 亿元。2026 年前三季产铜 21.65 万吨、净利润 153.98 亿元。藏格矿业持股 30.78%，同期确认投资收益 47.08 亿元，占归母净利润 77.06%。同花顺复核后以公告字段入模。 ' + ctx.web('同花顺 F10', sources['ths']) + ' · ' + ctx.web('2025 年报', sources['annual']) + ' · ' + ctx.web('2026 三季报第 7 页', sources['quarterly'] + '#page=7'),
                          '',
                          '二期已投产，达产指引为 30–35 万吨。巨龙权益以正常化净利乘持股和可持续分红比例，按股权回报要求进行 35 年零增长折现，期末残值取零。期限从立项披露 36 年服务年限扣减约一年。每吨净利为巨龙全口径净利除以铜产量，含伴生产品贡献。2025 年约 4.72 万元，2026 年前三季约 7.11 万元。下表盈利、分红率及折现率为模型假设。 ' + ctx.web('紫金投产公告', sources['phase_two']) + ' · ' + ctx.web('二期立项公告', sources['mine_life']),
                          '',
                          '桥接采用 2026 年 9 月 30 日合并资产负债。经营 FCFF 已从营业利润剔除联营投资收益，巨龙投资账面价值不重复计入；另加期末应收且 10 月已到账的巨龙分红 15.39 亿元。三期扩产及远期海外项目未计值，麻米错一期仅随已并表经营数据进入。项目后续实际支出和可分红能力是主要不确定性。 ' + ctx.web('三季报分红应收款', sources['quarterly'] + '#page=3') + ' · ' + ctx.web('东方财富收款核对', sources['dividend'])])
            scenarios_zangge = [zangge[key] for key in ('val_stress', 'val_central', 'val_recovery')]

            def segment_row(i, label):
                stake = associate_equity(associate, i)
                per_share = stake / zangge['shares']
                return [label, ctx.n(associate['production'][i], 1), ctx.n(associate['net_profit_per_ton'][i], 1),
                        ctx.p(associate['payout'][i]), ctx.p(associate['discount_rate'][i]), ctx.n(stake), ctx.n(per_share),
                        ctx.n(scenarios_zangge[i] - per_share), ctx.n(scenarios_zangge[i])]

            ctx.table(['情景', '产铜 万吨', '每吨净利 万元', '分红率', '权益折现率', '巨龙权益及应收 亿元',
                       '巨龙权益及应收 元／股', '钾锂经营及净现金 元／股', '合计 元／股'],
                      (segment_row(i, label) for i, label in enumerate(('压力', '中性', '修复'))), lines)
        else:
            lines.extend(['藏格矿业当前情景只覆盖经营 FCFF。巨龙铜业联营价值需与当期财报重新桥接。', ''])

    def audit(self, ctx):
        codes = {s['code'] for s in ctx.sector(self.sector)}
        assert len(codes) == len(ctx.sector(self.sector)), '行业证券重复'
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            assert inputs.get('method') == 'enterprise', stock['code']
            assert inputs.get('anchor') is not None, stock['code']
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
