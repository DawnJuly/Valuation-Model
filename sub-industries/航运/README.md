# 航运

本目录保存航运行业的发布物和说明。模型版本 2026-12-16.2，收盘 2026-12-16，TTM 财报截至 2026-09-30。行业建模代码见 [shipping.py](../../share-finance/投资模型/代码/industry_models/shipping.py)，方法口径见 [模型说明](../../share-finance/投资模型/说明/模型说明.md)，行业一览见 [sub-industries/README](../README.md)。

## 文件

| 文件 | 内容 |
| --- | --- |
| [护城河与估值分析.md](护城河与估值分析.md) | 行业模型区间、三情景估值、行业排名、护城河与周期判断、来源与缺口 |
| README.md | 本说明 |

## 行业方法

- 方法：正常化营业利润 FCFF
- 方法族：cycle
- 公司（1 家）：中远海控（601919.SH）

## 行业口径与边界

- 按正常化营业利润与当前业务规模估计 FCFF；运价周期是主要敏感项。
- 单公司行业：模型区间等于公司区间，仍需达到最低分。

## 关联

- [行业报告](护城河与估值分析.md) · [行业模型 shipping.py](../../share-finance/投资模型/代码/industry_models/shipping.py) · [模型说明](../../share-finance/投资模型/说明/模型说明.md) · [数据字典](../../share-finance/投资模型/说明/数据字典.md)
- 全部行业见 [sub-industries/README](../README.md)；总榜见 [投资优先级汇总](../../投资优先级汇总.md)。
