# 采集缓存

采集程序把接口响应和公告索引保存在这里。排查某一报告期缺表时，核对 finance 中的同花顺原始响应、cninfo 中的公告索引，以及财报归档中的报告和比较工作簿。

| 内容 | 用途 |
| --- | --- |
| [cninfo](cninfo/README.md) | 巨潮公告检索响应及治理、行情核查底稿 |
| [finance](finance/README.md) | 财务接口压缩响应及同花顺三表缓存 |
| announcements.json | 跨公司和报告期的公告索引，用于复用已检索报告 |
| valuation、valuation_em | 同花顺官方PE/PB估值的原始压缩响应，以及东方财富辅助核验的日度响应；用于离线重算分位与核对截止日 |

财务缓存默认由 [batch_finance.py](../../代码/batch_finance.py) 与 [ashare_finance.py](../../代码/ashare_finance.py) 管理，估值分位缓存由 [ths_valuation_percentiles.py](../../代码/ths_valuation_percentiles.py) 与 [validate_valuation_percentiles_em.py](../../代码/validate_valuation_percentiles_em.py) 管理。需要复核时优先读取已保存的同花顺三表响应和公告索引；年度拆分 CSV、财务报表的东方财富核验响应等属于采集过程的中间文件，由脚本按需生成，当前本地不保留。
