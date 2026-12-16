# 行业估值模型

本目录把 21 个细分行业的估值和评分规则拆成独立模块。每个模块负责该行业的估值方法名、财务起点、预测分支、评分规则、审核断言和行业报告段落；共享的现金流、剩余收益、预测工具放在 base.py、common.py、forecast.py 和 registry.py。

## 共享模块

| 文件 | 作用 |
| --- | --- |
| base.py | IndustryModel 基类与报告/审核上下文；默认 inputs()、audit()、after_valuation()、report_hooks() 的约定 |
| common.py | 财务锚与评分辅助：ROE 分档、银行缓冲、保险偿付率、现金/扣非锚、年金现值等；也是评分规则的唯一实现 |
| forecast.py | 从同花顺三表缓存读取数据，生成 enterprise、owner_cycle、revenue、cash_bridge、assets、pharma_segments 等预测输入 |
| registry.py | 21 个模块的显式注册表；for_sector、apply_score_rules、validate_profiles 和注册校验 |
| __init__.py | 导出注册与校验函数 |

## 行业模块

| 行业 | 模块 | 方法族 | 当前估值方法 |
| --- | --- | --- | --- |
| 银行 | banks.py | roy | 剩余收益；资本、不良、拨备缓冲 |
| 保险 | insurance.py | roy | P/EV 主估值＋剩余收益交叉；寿险主体偿付率 |
| 电力 | electric_power.py | cash | 可分配现金流 DCF（扣非/现金代理） |
| 计算机设备 | computer.py | growth | 收入与现金利润率分阶段折现 |
| 高速公路 | highway.py | toll | 有限期路产现金流（FCFE 代理） |
| 航运 | shipping.py | cycle | 正常化营业利润 FCFF |
| 化工 | chemicals.py | cycle | 正常化营业利润 FCFF；万华产品毛利校验、藏格联营权益、低 PB 筛选 |
| 家电 | home_appliances.py | growth | 盈利锚 DCF（未做内需/出口分部） |
| 煤炭 | coal.py | cycle | 正常化营业利润 FCFF |
| 汽车及零部件 | autos.py | cycle | 中周期净利率与股东现金流 |
| 食品饮料 | food_beverage.py | growth | 经营现金流 DCF（海天现金桥接） |
| 白酒 | baijiu.py | growth | 盈利锚 DCF（未做量价/渠道分部） |
| 通信 | telecom.py | cash | 资本开支后经营现金流 DCF |
| 养殖 | aquaculture.py | cycle | 中周期净利率与股东现金流 |
| 医疗器械 | medical_devices.py | growth | 设备耗材 DCF；九安金融资产净值 |
| 油气与石化 | oil_gas.py | cycle | 正常化营业利润 FCFF；中国石化综合炼化 |
| 动力电池 | batteries.py | growth | 收入与现金利润率分阶段折现 |
| 医疗研发外包 | cro.py | growth | 收入与现金利润率分阶段折现 |
| 创新药 | innovative_drugs.py | pharma | 商业化 DCF＋管线组合 rNPV |
| 中药 | tcm.py | cash | 经营现金流 DCF（未做品牌/流通分部） |
| 电气设备 | electrical.py | growth | 收入/现金利润率 DCF；特变集团分部 PE |

方法族对应 industry_valuation.py 的通用分支：roy 用剩余收益（保险按内含价值×目标 P/EV 另算），toll 用有限期路产年金，其余用五年显式期加终值的现金流折现。forecast 输入存在时，公司可由预测分支和专项逻辑单独处理。

## 模块约定

- sector、family、method 三个类属性必须与 数据/行业估值方法.json 一致；validate_profiles 会检查。
- inputs() 返回现金起点、正常流量、核心剩余年限和文字说明；没有覆盖时用 common.inputs_for。
- forecast() 或 apply_special() 处理需要逐公司预测的分支；wants_forecast() 决定是否启用。
- score_rules() 返回本行业的 ROE 上限、银行缓冲或保险偿付区间；registry.apply_score_rules 把这部分写进快照的 industry_valuation.score，Excel 公式据此生成。
- audit() 用断言检查本行业的关键假设，check_revision.py 和测试会调用。
- after_valuation()、quality_note() 和 report_hooks() 为行业报告补充专属表格、口径说明和来源。

## 新增一个行业

1. 新建行业模块，继承 base.IndustryModel，设置 sector、family、method，按需覆盖 inputs、forecast、audit、report_hooks。
2. 在 registry.py 注册，并在 数据/行业估值方法.json 增加同名配置。
3. 若引入新方法族，在 valuation_engines.cases_for 和 industry_valuation.run_cases 增加分支，并同步 build_workbook.mjs 的 scenarioFormula。
4. 更新测试中的行业列表和代表公司断言，运行单元测试、check_revision 和另存重建。

## 当前方法边界

- 家电、白酒、中药和通信的方法名已写明未做分部；其估值仍是通用盈利锚或现金流 DCF，不代表完成了内需/出口、量价/渠道或品牌/流通分部拆分。
- 创新药：已商业化产品现金流与未上市管线 rNPV 分开；管线参数是情景，不是公司指引。
- 保险：P/EV 主估值使用 2026 半年报内含价值和目标 P/EV 0.55–0.95 倍；剩余收益区间只作交叉。
- 高速公路：核心路产收入占比 69%、收费期至 2032-06-30，其他路产按 12 年情景；FCFE 代理为滚动经营现金流减维持性资本开支 12 亿元。
- 所有行业参数尚未做历史收益回测，详见模型说明。