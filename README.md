# A 股行业与企业估值

统一模型覆盖 **30 个行业、57 个细分赛道、118 家公司**。原来的 104 家与新增的 14 家（印制电路板/覆铜板 7、集成电路封测 3、玻璃玻纤 2、合成树脂 1、动力电池 1）在同一套评分、估值、行业名额、主排名和三年价格预测中计算；工作簿不再有单独的「新增企业估值」观察表。模型源文件、数据、测试、研究、说明全部归入 [Model](Model/README.md)，根目录只保留发布物。

- [估值工作簿](投资优先级与估值模型.xlsx) 与 [投资优先级汇总](投资优先级汇总.md)（30 行业、118 家、40 家入选）
- [逐公司估值复核](Model/研究/估值复核.md) 与 [行业报告](行业报告/护城河与估值分析.md)
- [新增五方向估值研究](Model/研究/新增五方向估值研究.md) 与 [公司治理与财务风险核查](Model/研究/公司治理与财务风险核查.md)
- [方法适用性与扩样建议](Model/研究/方法适用性与扩样.md)、[模型说明及数据字典](Model/说明/模型说明.md)、[三年预测检验](Model/说明/三年预测检验.md)
- [财报采集清单](采集/数据/采集清单.csv) 登记各报告期原文与披露状态；本地财报归档保存 PDF 原件与财务对比表。

## 评分与风险口径

- 新增 14 家使用统一估值框架：分部收入权重、近三年销售资本比、2025 年折旧摊销和历史周期 EBIT 率；压力/中性/修复 EBIT 率及行业 WACC 做六年 FCFF，并以正常化 EV/EBITDA 交叉核对。全部进入「企业估值」「行业排名」「计算底稿」。
- 统一扣分：盈利骤降与会计差错取较重项；**披露数据更正/预告修正、近一年大额发债、近一年高位大额减持**为附加扣分。
  - 重大财务数据问题（会计差错/重大更正）8 分；低中度披露质量更正 2 分；
  - 近一年公司自身已实施的债券融资合计达到 20 亿元或重大比例，扣 4 分；
  - 近一年重要股东/董监高已实施减持达到约 1% 股本或 5 亿元，且处于高位区域，扣 4 分。
- 风险事件、金额、比例、公告原文、适用/不适用理由见 [Model/数据/公司治理风险核查.json](Model/数据/公司治理风险核查.json) 和[核查报告](Model/研究/公司治理与财务风险核查.md)。

## 复算命令

环境：Python 3.10+、openpyxl、requests、lxml（`pip install -r requirements.txt`）；重建 xlsx 另需 Node.js + `@oai/artifact-tool`（自动定位失败时给 `--node-bin` / `--node-modules`）。以下命令在仓库根执行，`-B` 避免写入 `__pycache__`。

```powershell
# 1) 当前快照重建发布物（118家、30行业、57赛道；含根 xlsx、汇总、行业报告、逐公司复核）
python -B "Model/代码/rebuild.py" --write-snapshot

# 2) 重算118家三年预测（加 --fetch 才联网取行情）
python -B "Model/代码/three_year_prices.py"

# 3) 重算A/H同日行情（加 --fetch 联网；不加用本地行情）
python -B "Model/代码/cross_listing.py"

# 4) 全部测试
python -B -m unittest discover -s "Model/测试" -v
python -B -m unittest discover -s "采集/测试" -v

# 5) 如修改新增公司假设或风险核查，按统一流程重新整合并估值
python -B "Model/代码/unify_expansion.py" --output "Model/数据/model.rebuilt.json"
python -B "Model/代码/industry_valuation.py" --snapshot "Model/数据/model.rebuilt.json" --output "Model/数据/model.json"
python -B "Model/代码/three_year_prices.py"
python -B "Model/代码/rebuild.py" --write-snapshot

# 6) 重新采集财报（联网；输出目录必须显式指定）
python -B "采集/代码/batch_finance.py" --start-year 2016 --end-year 2026 --output "财报归档"
```

## 如何解读结果

行业名额、行业排名、风险调整后得分和总榜门槛一起决定入选。护城河与周期分是研究判断；重大财务数据、发债和减持扣分只采用可核对公告，不采用未证实传闻。新进入的 14 家中，沪电股份与深南电路入选，生益科技、长电科技等因风险扣分或估值门槛未入选；详见[风险核查报告](Model/研究/公司治理与财务风险核查.md)。三年价格预测仍以零漂移为基准：全样本 3035 个公司季，零漂移后复权 MAE 209.84 元，十分之一目标 20.98 元，**未实现**。估值方法改进不等于股价预测精度提高。
