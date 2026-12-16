# 投资模型代码

本目录是估值、评分、行情刷新、审核和发布程序的入口。行业专属逻辑在 [industry_models](industry_models/README.md)，一次性数据维护脚本在 [数据维护](数据维护/README.md)，模型规则见 [模型说明](../说明/模型说明.md)，目录和文件用途见 [数据字典](../说明/数据字典.md)。

运行环境为 Python 3.10 及以上；生成 Excel 另需 Node.js 和 @oai/artifact-tool。以下命令均可在仓库根目录执行。

## 数据流

1. 采集行情和分红：fetch_ths_inputs.py 输出同花顺输入 JSON。
2. 重算行情：refresh_prices.py 用一期完整收盘数据重算历史样本、股息、估值、因子和排名；只换价格不改财报期。
3. 重算估值：industry_valuation.py 读取快照、行业估值方法.json 和同花顺三表缓存，调用行业模块生成三情景估值、估值因子和排名，输出一份新快照。
4. 生成发布物：rebuild.py 先调用 generate_reports.py 生成 Markdown，再调用 build_workbook.mjs 生成 Excel（14 个工作表，含「读表说明」），并校验快照与 Excel 结果一致，最后写入根目录或 --output 目录。
5. 独立审核：check_revision.py 和测试目录中的单元测试只读复核，不修改快照和发布物。

## 入口与共享模块

| 文件 | 作用 |
| --- | --- |
| industry_valuation.py | 估值重算入口。读取快照、行业配置和缓存，调用 valuation_engines 与 industry_models，附上保险内含价值，重算三情景估值、估值因子、基础分和排名。支持 --snapshot、--output、--profiles、--cache。 |
| refresh_prices.py | 收盘重算入口。新版用 --ths 读同花顺行情、股本和分红，重算历史月度 PE/PB、股息率、三情景估值、因子、长期加分/风险扣分和入选名单；--market 与 --dividends 仍用于东财辅助核验。 |
| fetch_ths_inputs.py | 采集同花顺未复权收盘、股本变动、实施分红和外部可比公司扣非，输出行情输入 JSON。支持 --snapshot、--asof、--output、--threads、--direct。 |
| rebuild.py | 发布入口。读取 model.json，生成 Markdown 和 Excel，校验 Excel 结果与快照一致，检查工作表、超链接和隐藏表，再发布到根目录。支持 --snapshot、--output、--node-bin、--node-modules。 |
| generate_reports.py | Markdown 报告生成器：投资优先级汇总、21 个行业报告、敏感性情景、估值表、终值占比提示和护城河/周期段落。由 rebuild.py 调用。 |
| build_workbook.mjs | Node 端 Excel 生成器：14 个工作表（含「读表说明」）、评分与估值公式、数据核验、条件格式、隐藏计算底稿和超链接。由 rebuild.py 调用；--test-inputs 用于检查蓝底参数联动。 |
| check_revision.py | 只读复核当前快照：全样本、逐公司和行业审核，检查现金口径、除息、日期、入选门槛和龙头溢价。 |
| audit_policy.py | 审核与龙头规则共享函数：龙头双期核验、现金归属调整、股息覆盖检查。 |
| valuation_engines.py | 从同花顺缓存生成预测输入：enterprise、owner_cycle、revenue、cash_bridge、assets、pharma_segments、segments_pe；并把行业配置接到企业现金流和剩余收益情景。 |
| revise_model.py | 旧版 2026-12-14.2 到 2026-12-14.4 的升级入口，现仅保留共享财务函数（audit_policy、forecast、refresh_prices 和化工扩样使用）。对非 .2 快照会拒绝运行。 |
| apply_review.py | 旧版 2026-12-14.2 评审入口；现仅保留生成报告所需的 scenarios() 和部分共享函数。对非 .2 快照会拒绝运行。 |
| 数据维护/东财核验补全.py | 2026-12-16.3：回填 79 家东财行情、TTM 分红与 2026Q3 扣非核验，不重建历史样本。详见子目录 README。 |
| 数据维护/化工龙头核验.py | 2026-12-16.3：按主营产品同行池重算 8 个化工细分赛道的年报/两期 TTM 输入，由 industry_valuation 写入溢价。 |
| 数据维护/化工护城河与周期研究.py | 2026-12-16.3：回填 8 家化工扩样公司的护城河、周期与年报分项证据，并向证据文件追加 8 条。 |
| 数据维护/化工扩样.py | 2026-12-15.5 到 2026-12-16.1 的一次性化工扩样重放，不参与日常估值路径，详见子目录 README。 |

注意：revise_model.py 的 VERSION 和 apply_review.py 的 MODEL_VERSION 是旧版字段，不代表当前快照版本；当前版本由 industry_valuation.py 的 VERSION 写入。

## 常用命令

重建发布物：

    python -B "share-finance/投资模型/代码/rebuild.py"

另存核验：

    python -B "share-finance/投资模型/代码/rebuild.py" --output "<临时目录>"

从缓存重算估值并写新快照：

    python -B "share-finance/投资模型/代码/industry_valuation.py" --snapshot "share-finance/投资模型/数据/model.json" --output "<新快照.json>"

刷新行情：

    python -B "share-finance/投资模型/代码/fetch_ths_inputs.py" --snapshot "share-finance/投资模型/数据/model.json" --asof "<交易日>" --output "<同花顺输入.json>"
    python -B "share-finance/投资模型/代码/refresh_prices.py" --ths "<同花顺输入.json>" --output "<新快照.json>"

独立复核和测试：

    python -B "share-finance/投资模型/代码/check_revision.py"
    python -m unittest discover -s "share-finance/投资模型/测试" -v

## 修改约定

- 新增或调整行业方法：修改 industry_models/<模块>.py 和 数据/行业估值方法.json；两者都写 method，validate_profiles 会检查一致性。折现率 r 与永续增长率 g 保存在 model.json 的 sectors 中。
- 改行业参数后运行 industry_valuation.py 生成新快照，再运行 rebuild.py；只改蓝底参数会即时重算 Excel 中的公式，但不会更新 model.json。
- 改变评分权重、门槛或估值参数后，先跑测试、check_revision 和一次另存重建，再覆盖根目录发布物。
