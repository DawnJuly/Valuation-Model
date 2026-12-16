# 财报采集代码

本目录负责公告 PDF、三张财务报表、东方财富核验值和公司/行业 Excel 的采集与生成。安装依赖和命令行说明见 [财报采集 README](../README.md)；公司清单见 [数据/companies.csv](../../数据/companies.csv)；缓存结构见 [数据 README](../../数据/README.md)。

| 文件 | 作用 |
| --- | --- |
| ashare_finance.py | 从同花顺 F10 采集 2016 年以来的合并资产负债表、利润表、现金流量表，计算财务指标，并逐科目与东方财富核对；输出按年份的 6 个 CSV。 |
| batch_reports.py | 从巨潮资讯批量检索和下载定期报告 PDF，沪市缺项补查上交所；维护公告索引 announcements.json，供重复运行复用。 |
| batch_finance.py | 批量归档入口：下载 PDF、生成公司年内环比/逐年同比工作簿、合并行业财务对比表，并输出本次采集清单。 |
| batch_xlsx.py | 用 lxml 给生成的 xlsx 写入原生超链接、字体和工作表设置，再由 batch_finance 发布工作簿。 |
| batch_workbooks.mjs | Node 端工作簿生成器：读取批处理生成的 excel_inputs.json，生成公司财务工作簿和行业对比工作簿；由 batch_finance.py 调用。 |

## 运行关系

- 仅取结构化财务数据：直接运行 ashare_finance.py，命令见 [财报采集 README](../README.md)。
- 归档 PDF 并生成 Excel：运行 batch_finance.py。它导入 ashare_finance 的财务采集与校验函数，调用 batch_reports 下载公告，再用 batch_workbooks.mjs 生成工作簿、batch_xlsx 补超链接。
- 单独下载公告：运行 batch_reports.py，参数为公司清单、输出目录和缓存目录。
- 运行环境为 Python 3.10+，依赖 requests、lxml、openpyxl；生成 Excel 另需 Node.js 和 @oai/artifact-tool，可用 --node-bin 和 --node-modules 指定。

## 修改提示

- 数据源限流、缓存或重试策略集中在 ashare_finance.py 与 batch_reports.py；调整请求间隔优先用命令行参数。
- 财务指标口径写在 ashare_finance.py 的财务分析导出部分；指标解释见 [财报采集 README](../README.md) 的指标口径表。
- 改公告索引结构时同步测试 test_announcement_index.py，确保按行业刷新不会覆盖其他报告且可重复运行。
