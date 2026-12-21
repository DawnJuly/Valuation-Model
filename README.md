# A 股行业与企业估值

覆盖 **30 个行业、57 个细分赛道、118 家上市公司**。估值基准日为 2026-12-18，财务数据截至 2026 年三季报。按行业选择现金流、剩余收益、倍数或分部估值，结合财务质量和治理风险确定研究优先级。

- [估值工作簿](投资优先级与估值模型.xlsx) 与 [投资优先级汇总](投资优先级汇总.md)
- [逐公司估值复核](Model/研究/估值复核.md) 与 [行业报告](行业报告/护城河与估值分析.md)
- [行业估值方法研究](Model/研究/行业估值方法研究.md)、[公司治理与财务风险核查](Model/研究/公司治理与财务风险核查.md)
- [模型说明及数据字典](Model/说明/模型说明.md)、[三年预测检验](Model/说明/三年预测检验.md)
- [财报采集清单](采集/数据/采集清单.csv)：报告期原文、披露状态与本地归档索引。

## 模型要点

- 评分由长期资本回报、盈利韧性、现金转化与财务缓冲、增长、分红、估值余量、景气、行业周期与护城河四维等因子组成；行业名额、风险调整后最低分和估值可用性共同决定入选。118 家公司均有三情景和计分中性价，45 家入选。模型标记待复核和估值缺失均为 0 家。逐公司复核另列 14 家需要优先核查假设的公司，其中沪电股份、深南电路、东山精密进入研究池。
- 风险扣分：会计差错与盈利压力取较重项，最高 8 分；披露质量更正 2 分、近一年大额发债 4 分、高位大额减持 4 分为附加项。披露质量、融资与减持的专项核查覆盖 14 家公司，其余公司的相关项目仍缺同口径核验。事实、阈值和证据见[风险核查报告](Model/研究/公司治理与财务风险核查.md)。
- 估值方法随商业模式：银行、保险、证券用资本回报或内含价值；资源与周期行业用正常化盈利；成熟消费与基础设施用现金分配；印制电路板／覆铜板、集成电路封测、玻璃玻纤、合成树脂与动力电池公司用分部收入 FCFF与EV/EBITDA双引擎；当现金流模型被周期谷底或扩张期折旧失真时，使用正常化EV/EBITDA、正常化PE、账面NAV/PB或核心经营＋股权投资SOTP。详见[行业估值方法研究](Model/研究/行业估值方法研究.md)。
- 估值研究与股价点预测分开：基本面情景用于排序和复核；三年后复权价格预测以零漂移为基准，3,035 个已到期公司季度的平均绝对误差为 209.84 元。详见[三年预测检验](Model/说明/三年预测检验.md)。

## 复算命令

环境：Python 3.10+、openpyxl、requests、lxml（pip install -r requirements.txt）；重建 xlsx 另需 Node.js + @oai/artifact-tool（自动定位失败时给 --node-bin / --node-modules）。以下命令在仓库根执行，-B 避免写入 __pycache__。

~~~powershell
# 1) 从当前快照重建发布物（工作簿、汇总、行业报告、逐公司复核）
python -B "Model/代码/rebuild.py" --write-snapshot

# 2) 重算118家三年预测（加 --fetch 才联网取行情）
python -B "Model/代码/three_year_prices.py"

# 3) 重算 A/H 同日行情（加 --fetch 联网；不加用本地行情）
python -B "Model/代码/cross_listing.py"

# 4) 全部测试
python -B -m unittest discover -s "Model/测试" -v
python -B -m unittest discover -s "采集/测试" -v

# 5) 从研究输入、公告缓存和行情重建统一快照
python -B "Model/代码/assemble_model.py" --output "Model/数据/model.assembled.json"
python -B "Model/代码/industry_valuation.py" --snapshot "Model/数据/model.assembled.json" --output "Model/数据/model.json"
python -B "Model/代码/three_year_prices.py"
python -B "Model/代码/rebuild.py" --write-snapshot

# 6) 重新采集财报（联网；输出目录必须显式指定）
python -B "采集/代码/batch_finance.py" --start-year 2016 --end-year 2026 --output "财报归档"
~~~

## 如何解读结果

入选表示通过行业名额、风险调整分和估值可用性约束，不等于股价被低估或买入建议。同行业公司共用估值框架，便于识别哪些回报取决于毛利率恢复、资本开支下降、资产处置、商品价格或资本成本。折现率、永续增长、商品中枢、EV/EBITDA 倍数和护城河评分都是研究判断；需要用年报、公告和暴露的敏感性持续复核。
