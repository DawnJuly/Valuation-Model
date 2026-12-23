# 采集程序

从 batch_finance.py 启动批量采集。只需核查一个环节时，可按下表找到公告匹配、三表下载或工作簿生成程序。公告与表格分别保留来源，便于判断缺失发生在哪一步。

| 文件 | 功能 |
| --- | --- |
| [batch_finance.py](batch_finance.py) | 批量采集入口，调度公告、财务数据和 Excel 构建 |
| [batch_reports.py](batch_reports.py) | 检索巨潮及交易所公告，匹配报告期，保存 PDF 与公告索引 |
| [ashare_finance.py](ashare_finance.py) | 获取同花顺三张财务报表、东方财富核验数据及年度 CSV |
| [ths_valuation_percentiles.py](ths_valuation_percentiles.py) | 逐公司请求同花顺F10官方估值走势接口，保存PE TTM与PB原始响应，校验日期、倍数和quantile后输出规范化分位快照 |
| [validate_valuation_percentiles_em.py](validate_valuation_percentiles_em.py) | 读取东方财富PE TTM、PB的日度历史，在可得区间内独立计算分位；只供辅助核验，不产出模型主分位 |
| [batch_workbooks.mjs](batch_workbooks.mjs) | 构建逐年同比、年内环比和行业比较工作簿；三张原始明细表保留全部字段，缺中文映射时以同花顺字段代码标识 |
| [batch_xlsx.py](batch_xlsx.py) | 工作簿发布、结构及链接处理辅助程序 |
| [archive_readmes.py](archive_readmes.py) | 依据采集清单与本地归档内容生成行业、公司、年度及历史披露稿的目录说明 |

从[采集说明](../README.md)取得批量命令、依赖和工作流程。缓存默认保存在[采集缓存](../数据/采集缓存/README.md)，输出应显式指定[财报归档](../../财报归档/README.md)。调整采集逻辑后运行[采集测试](../测试/README.md)。
