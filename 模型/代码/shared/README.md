# 模型公用代码

组装阶段用 assemble_model.py --inputs-only 固定收盘、股本和财报。日线与除权资料齐备后由 industry_valuation.py 执行定价。每股拆分在 central_dcf 中，explicit、terminal、bridge 依次为显式期现值、终值现值、净调整。equity_cash 保存扣息代理和缺项估计，原表字段继续供现金质量与历史核对使用。详见[模型说明](../../说明/模型说明.md)。

本目录是 `模型/代码` 的公用模块层：数据准备、评分、估值引擎、跨市场、诊断、报告与工作簿生成都在这里。根目录的六个行业文件只放行业差异（评分规则、专用预测、审计口径），公用实现不重复写在各行业文件中。保险内含价值按数据文件中的滚动率滚至估值日并扣已除息现金；环境义务只在企业 FCFF 路径按归母份额扣减一次；证券业适用 8.0% 股权成本下限，其余行业不设下限。

## 文件分组

| 分组 | 文件 | 作用 |
| --- | --- | --- |
| 行情请求 | `market_batch.py` | 限制并发与任务启动间隔，每个工作线程独立维护会话，按输入顺序交付结果。 |
| 数据与评分 | `assemble_model.py`、`history.py`、`refresh_prices.py`、`dividend_quality.py`、`screen_latest.py`、`base.py`、`registry.py`、`audit.py`、`post_period.py`、`restricted_cash.py`、`environmental_obligations.py`、`cash_reconciliation.py` | 组装快照、刷新行情/财务/分位、计算红利质量与因子加减分、按行业取规则、核对期后资本与分派、受限资金、企业环境义务净额及实施分红证据、输出审计检查。 |
| 预测与估值 | `forecast.py`、`industry_valuation.py`、`valuation_engines.py`、`relative_valuation.py` | 预测输入、正常化利润率、经济少数股东、结构负增长护栏、通用 DCF/RI/EV-EBITDA 与专项方法、三情景估值。 |
| 跨市场 | `cross_listing.py` | A/H 同日价格、历史分位与相对价值加分；`--fetch` 取腾讯 H 股日线与汇率（Frankfurter 缺失时回退人民银行中间价），`--snapshot` 指定带当日 `asof` 的快照。 |
| 诊断复核 | `diagnostics.py` | 反向 DCF、银行 DDM、保险 NBV 等复核；只作为交叉证据，不直接进入评分主值。 |
| 输出与检查 | `generate_reports.py`、`build_workbook.py`、`rebuild.py`、`research_checks.py`、`valuation_percentiles.py` | 生成研究报告、七表 Excel、重建快照，以及执行报告/分位口径检查。 |

各行业模块由 `registry.py` 注册：`银行`、`保险`、`证券` 在 `financials.py`，其余在根目录对应行业文件；增加行业时在行业文件中定义 `IndustryModel` 子类即可，公用模块不需要改分支。

## 运行方式

从项目根目录运行，入口脚本自己会把 `模型/代码` 与本目录加入导入路径：

```powershell
python -B 模型/代码/shared/rebuild.py --write-snapshot
python -B 模型/代码/shared/audit.py
python -B 模型/代码/shared/screen_latest.py --help
```

也可以直接调用函数：

```python
import sys
sys.path[:0] = ['模型/代码', '模型/代码/shared']
import rebuild
rebuild.build('模型/数据/model.json', '.', write_snapshot=False)
```

- `rebuild.py` 是正式发布入口：读 `模型/数据/model.json`、重算行情驱动因子、校验 A/H 覆盖、生成报告与工作簿；`--write-snapshot` 会把刷新结果写回快照（不含临时 A/H 行情）。
- `模型/数据/model.json` 是输入快照；`投资优先级与估值模型.xlsx`、`投资优先级汇总.md` 和 `财报/护城河与估值分析.md` 是输出，不手工改结果区。
- 测试通过 `模型/测试/test_model.py` 把本目录与 `模型/代码` 一起加入导入路径；运行 `python -B -m unittest discover -s "模型/测试"`。
- 数据路径集中在各模块顶部的 `ROOT` / `PACKAGE` 常量；移动项目后只需保留仓库相对结构。数据口径和来源见 `模型/数据/README.md`，输出说明见 `模型/代码/README.md`。

## 发布入口

[assemble_model.py](assemble_model.py) 从三表和公告选择每家可用的报告期。[controls.py](controls.py) 共用硬性筛选、新股本生效日期与同口径外部复算，原因直接写回公司字段。行业名次按照已通过全部资格的公司生成。[holdings.py](holdings.py) 用合并财务及持股分项重算权益法投资。重建 Excel 前执行与命令行一致的审计，运行方式见[模型说明](../../说明/模型说明.md)。

## 发布前复算

审计从财务、估值分位、分派和护城河底稿重算公司字段，同时检查入选原因、行业名额、入选顺序和全样本顺序。年度分红复算只读取缓存和实施公告。复算失败会停止本次发布，保留正式结果。复算可以发现快照偏离输入，无法单凭一致性判断原始研究假设是否合理。

工作簿的文档属性 identifier 保存生成时模型文件的 SHA-256 摘要。网页据此拒绝错批次下载。该标记用于关联快照，工作表内容由重建检查和离线重放逐格核对。

## 从原始事实到输出

`history.py` 将采集到的三表与已核实的分季证据对齐，`assemble_model.py` 核对公司范围和行情日，`controls.py` 区分经营利润与供应商 PE 的分母。重建时 `screen_latest.from_close` 用同批事实生成筛选底稿。`diagnostics.dividend_anchors` 将不依赖利润预测的股息对照写入诊断区。`audit.py` 重放分派缓存和财务输入。运行方式见[模型代码](../README.md)，口径见[模型说明](../../说明/模型说明.md)。
