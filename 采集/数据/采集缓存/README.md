# 采集缓存

采集程序把接口响应和公告索引保存在这里。排查某一报告期缺表时，核对 finance 中的同花顺原始响应、cninfo 中的公告索引，以及财报中的报告和比较工作簿。

| 内容 | 用途 |
| --- | --- |
| cninfo（本机 `cninfo`） | 按证券代码保存的巨潮公告检索响应 |
| [finance](finance/README.md) | 财务接口压缩响应及同花顺三表缓存 |
| announcements.json | 跨公司和报告期的公告索引，用于复用已检索报告 |
| [kline](kline/README.md) | 不复权日线、成交股数、按交易日核验的成交金额及来源 |
| valuation、valuation_em | 同花顺官方PE/PB估值的原始压缩响应，以及东方财富辅助核验的日度响应；用于离线重算分位与核对截止日 |
| hk_reports（本机 `hk_reports`） | 港股 2016–2026 年公告标题目录（`raw/`）、筛选候选与复核底稿（`out/`）、下载临时文件、失败明细与逐份日志；由 [hk_reports 流程](../../代码/hk_reports/README.md) 管理，本地保留、不纳入版本控制 |

财务缓存默认由 [batch_finance.py](../../代码/batch_finance.py) 与 [ashare_finance.py](../../代码/ashare_finance.py) 管理，估值分位缓存由 [ths_valuation_percentiles.py](../../代码/ths_valuation_percentiles.py) 与 [validate_valuation_percentiles_em.py](../../代码/validate_valuation_percentiles_em.py) 管理。需要复核时优先读取已保存的同花顺三表响应和公告索引；新取得的东方财富核验响应按查询哈希保存在 `finance`。接口中间响应与临时文件不随财报发布，核验明细只发布到[财报](../../../财报/README.md)的 `数据核验/<年份>.csv`。
