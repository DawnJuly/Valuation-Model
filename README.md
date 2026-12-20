# A 股行业与企业估值

研究范围包括 26 个行业、104 家公司。工作簿按基本面、财务质量和估值情景计算研究优先级，投资排序同时受行业名额和风险门槛约束。

- [估值工作簿](投资优先级与估值模型.xlsx) 与 [投资优先级汇总](投资优先级汇总.md)
- [方法适用性与扩样建议](模型/研究/方法适用性与扩样.md)
- [逐公司估值复核](模型/研究/估值复核.md) 与 [行业报告](行业报告/护城河与估值分析.md)
- [模型说明及数据字典](模型/说明/模型说明.md) 与 [三年预测检验](模型/说明/三年预测检验.md)
- [财报采集清单](采集/数据/采集清单.csv) 登记各报告期原文与披露状态。本地财报归档保存 PDF 原件和财务对比表。

## 复算命令

环境：Python 3.10+、openpyxl、requests、lxml（`pip install -r requirements.txt`）；重建 xlsx 另需 Node.js + `@oai/artifact-tool`（自动定位失败时给 `--node-bin` / `--node-modules`）。以下命令在仓库根执行，`-B` 避免写入 `__pycache__`。

```powershell
# 1) 重建发布物（根 xlsx、投资优先级汇总.md、行业报告及逐公司估值复核，并校验快照）
python -B "模型/代码/rebuild.py" --write-snapshot

# 2) 重算三年预测（使用 模型/数据/model.json；加 --fetch 才联网取行情）
python -B "模型/代码/three_year_prices.py"

# 3) 重算 A/H 同日行情（加 --fetch 联网；不加则用本地 两地普通股同日行情.csv）
python -B "模型/代码/cross_listing.py"

# 4) 测试
python -B -m unittest discover -s "模型/测试" -v
python -B -m unittest discover -s "采集/测试" -v

# 5) 重新采集财报（联网；输出目录必须显式指定）
python -B "采集/代码/batch_finance.py" --start-year 2016 --end-year 2026 --output "财报归档"

# 6) 刷新收盘价/评分（联网；一般由发布流程调用，按需使用）
python -B "模型/代码/refresh_prices.py" --help
```

## 如何解读结果

行业名额、基础分和风险条件共同决定入选。护城河与周期评分含主观判断，三年价格预测的样本外误差见预测检验。公司级估值缺口在逐公司复核表中列示。
