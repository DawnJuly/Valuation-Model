import forecast
from base import IndustryModel


def _chemical_cycle_section(ctx, items, screen, lines):
    cutoff = screen['pb_percentile']
    minimum = screen['min_pb_observations']
    lines.extend(['## 低 PB 与周期底部筛选', '',
                  f'观察门槛取同花顺F10官方日度PB历史分位不超过 {ctx.p(cutoff, 0)}，且官方有效日样本至少 {minimum} 个。并看正常化 ROE、净资产减值风险和 FCFF 中性估值。低 PB 与以下四项全通过才进入周期底部候选。',
                  '',
                  '1. 近三份完整年报的经营现金流逐年为正。观察当期 TTM，并复核应收、存货和预收变化。',
                  '2. 用近三年扣非最低年度和最新 TTM 检查正盈利底线。最低年度只是财务代理，主力产品价差和开工率能确认行业低谷时，才完成周期底部核验。',
                  '3. 最近两年资本开支均低于此前三年峰值，且最新 TTM 同比回落。再用半年报及项目公告核验在建、已承诺未支付及参股项目，确认未进入下一轮建设高峰。',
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
    ctx.table(['公司', '建设进度与待复核事项', '来源'],
              ([ctx.small(stock), screen['companies'][stock['code']]['project_note'],
                ctx.web('2026 半年报', screen['companies'][stock['code']]['project_url'])] for stock in items), lines)
    lines.extend(['参考：' + ctx.web('Damodaran 周期及大宗商品企业估值',
                                    'https://people.stern.nyu.edu/adamodar/pdfiles/papers/commodity.pdf'),
                  '', '财务口径：除息额按实施当时每 10 股汇总，历史股本变动可能影响跨年金额比较。当前快照没有公司完成四项核验。', ''])


def _wangu_adjust(margin, ebit_margin, revenue):
    segments = [(449.566, 327.959, 368.878, 274.158), (477.376, 444.896, 349.336, 350.635),
                (225.477, 188.778, 156.281, 141.355), (130.474, 120.059, 113.298, 96.920)]
    gross = sum(now * (1 - (cost / now + prior_cost / prior) / 2) for now, cost, prior, prior_cost in segments) / sum(segment[0] for segment in segments)
    weight = sum(segment[0] for segment in segments) / 1184.488
    product_actual = sum(now - cost for now, cost, _, _ in segments) / 1184.488
    current_gross = (1184.488 - 983.133) / 1184.488
    product_normal = gross * weight + (current_gross - product_actual)
    note = '聚氨酯、石化、新材料按披露收入和毛利校验；未披露产品级净利润和维护资本开支'
    return .70 * margin + .30 * (ebit_margin + product_normal - current_gross), note, 'https://static.cninfo.com.cn/finalpage/2026-08-25/1225497561.PDF#page=180'


class Chemicals(IndustryModel):
    sector = '化工'
    family = 'cycle'
    method = '正常化营业利润 FCFF'
    forecast_sectors = ('化工',)
    legacy_range = (0.08, 0.105)

    def forecast(self, env):
        adjust = None
        if env.code == '600309.SH' and env.period == '2026-09-30':
            def adjust(margin, ebit_margin, revenue):
                if margin is None:
                    return margin, '以现有收入规模和历史经营利润率估计周期中枢；企业价值扣净融资负债及少数股东权益', None
                return _wangu_adjust(margin, ebit_margin, revenue)
        result = forecast.enterprise(env, adjust=adjust)
        if env.code == '000408.SZ':
            associate = env.data.get('julong_valuation')
            if associate and associate.get('report_period') == env.period:
                result.update(associate=associate, source=associate['sources']['quarterly'] + '#page=7',
                              note='钾锂经营 FCFF＋巨龙铜业 30.78%权益的有限期分红折现。三期、未立项扩产及其他远期资源期权未计值')
            else:
                result.update(partial=True, note='经营 FCFF 部分估值。巨龙铜业联营权益需与最新财报重新桥接')
        return result

    def valuation_detail(self, ctx, lines, items):
        if not ctx.data.get('chemical_cycle'):
            return
        _chemical_cycle_section(ctx, items, ctx.data['chemical_cycle'], lines)
        lines.extend(['化工同行池以同花顺产品分类和主营业务对照为基础。公司证据、周期敞口见对应表；同花顺细分方向龙头核验仅在总分中加分，不调整估值。',
                      ''])
        zangge = next(s for s in items if s['code'] == '000408.SZ')
        associate = (zangge.get('forecast_inputs') or {}).get('associate')
        if associate:
            from valuation_engines import associate_equity

            sources = associate['sources']
            lines.extend(['## 藏格矿业分部估值', '',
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
            lines.extend(['藏格矿业当前情景只覆盖经营 FCFF。巨龙铜业联营价值需与最新财报重新桥接。', ''])

    def audit(self, ctx):
        codes = {s['code'] for s in ctx.sector(self.sector)}
        assert codes and len(codes) == 9, sorted(codes)
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            if inputs.get('method') == 'ev_ebitda':
                assert stock['code'] in ('600143.SH', '600160.SH'), stock['code']
                assert len(inputs.get('cases') or []) == 3 and inputs.get('ebitda', 0) > 0, stock['code']
                continue
            assert inputs.get('method') == 'enterprise', stock['code']
            assert inputs.get('anchor') is not None, stock['code']
            if stock['code'] == '000408.SZ':
                associate = ctx.data.get('julong_valuation') or {}
                if associate.get('report_period') == stock['period']:
                    assert inputs.get('associate') is not None, '000408.SZ'
                    assert inputs['associate']['ownership'] == 0.3078, '000408.SZ'
                    assert inputs['associate']['years'] == 35, '000408.SZ'
                else:
                    assert inputs.get('partial') is True, '000408.SZ'
            if stock['code'] == '600309.SH':
                assert inputs.get('source'), '600309.SH'


class Coal(IndustryModel):
    sector = '煤炭'
    family = 'cycle'
    method = '正常化营业利润 FCFF'
    forecast_sectors = ('煤炭',)
    legacy_range = (0.082, 0.112)

    def forecast(self, env):
        return forecast.enterprise(env)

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
        if env.code == '600028.SH':
            return forecast.owner_cycle(env, note='综合炼化采用普通股盈利现金流；租赁、贸易融资、联营权益有待分部桥接')
        return forecast.enterprise(env)

    def cycle_note(self, ctx, lines, items):
        lines.extend(['油气供给情景按装运、库存和炼化价差判断，调整半年得分。'])
        ctx.table(['公司', '短期基准', '供给恢复', '供应受扰'],
                  ([ctx.small(s), s['cycle_short'], s['cycle_ease'], s['cycle_stress']] for s in items), lines)

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            expected = 'owner_cycle' if stock['code'] == '600028.SH' else 'enterprise'
            assert inputs.get('method') == expected, (stock['code'], inputs.get('method'), expected)
            assert inputs.get('anchor') is not None, stock['code']
