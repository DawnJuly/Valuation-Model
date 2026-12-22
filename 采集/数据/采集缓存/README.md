# 采集缓存

采集程序把接口响应和按年拆分的数据保存在这里。排查某一报告期缺表时，先查年度 CSV，再核对 finance 中的原始响应和 cninfo 中的公告索引。

| 内容 | 用途 |
| --- | --- |
| [cninfo](cninfo/README.md) | 巨潮公告检索响应及治理、行情核查底稿 |
| [csv](csv/README.md) | 按会计年度组织的财务三表、财务分析和交叉核验 CSV |
| [finance](finance/README.md) | 财务接口压缩响应及同花顺三表缓存 |
| announcements.json | 跨公司和报告期的公告索引，用于复用已检索报告 |

默认由 [batch_finance.py](../../代码/batch_finance.py) 与 [ashare_finance.py](../../代码/ashare_finance.py) 管理。在完整缓存可用时优先复用，确需更新时由采集程序指定刷新。缓存中的巨潮、年度 CSV 和东方财富原始响应留在本机，同花顺主报表缓存随 Git 仓库发布以支持复算。
