# A 股财报与估值模型

项目包含 A 股定期报告采集、财务指标核验、分行业估值、护城河与周期评分，以及投资研究池排序。代码与文档托管在 [DawnJuly/Valuation-Model](https://github.com/DawnJuly/Valuation-Model)（`main` 分支）。当前模型为 **2026-12-15.6**，覆盖 **21 个行业、71 家企业**，研究池有 **35 家**。行情截至 2026 年 12 月 14 日，财报采用 2026 年三季报。研究池按行业名额筛选，收益回测尚未完成。

## 从哪里开始

| 内容 | 位置 |
| --- | --- |
| 阅读结果 | [投资优先级汇总](投资优先级汇总.md) · [估值工作簿](投资优先级与估值模型.xlsx) |
| 查看方法和参数 | [模型说明](share-finance/投资模型/说明/模型说明.md) · [数据字典](share-finance/投资模型/说明/数据字典.md) |
| 重建工作簿或更新行情 | [重建与刷新说明](share-finance/投资模型/说明/重建说明.md) |
| 回看历史版本 | [历史归档](share-finance/投资模型/历史归档/README.md)：2026-12-14.4 至 2026-12-15.5 快照与重放说明 |
| 批量采集定期报告与三张报表 | [采集手册](share-finance/财报采集/README.md) · [公司清单](share-finance/数据/companies.csv) |
| 浏览 [21 个细分行业](sub-industries/) | 每个行业的护城河与估值报告，以及适用的行业财务对比表 |
| 查找目录说明与本地公告 | [目录与版本管理](docs/项目目录与版本管理.md) · [采集清单](采集清单.csv) |
| 查阅评审、证据及修订情况 | [评审索引](投资模型评审/README.md) |

## 从当前快照重建

在仓库根目录打开 PowerShell。使用 Python 3.10 或更新版本。导出 Excel 需要 Node.js 和已安装的 `@oai/artifact-tool`。程序尝试定位 Codex 运行环境，其他安装位置可通过 `--node-bin` 和 `--node-modules` 指定。

```powershell
python -m pip install -r "share-finance/投资模型/requirements.txt"
python -B "share-finance/投资模型/代码/rebuild.py"
```

结果写入 `share-finance/投资模型/输出/`。重建读取仓库中的 `model.json`。刷新行情或从三表重算估值还需要采集缓存，具体口径与命令见重建说明。财报 PDF、采集缓存与公司级批量工作簿不纳入版本库；收录边界见 [.gitignore](.gitignore) 与[项目目录与版本管理](docs/项目目录与版本管理.md)。

财报和行情估值以同花顺为主，东方财富用于辅助核验。报告原文优先取自巨潮资讯，部分指标另有监管、交易所或公司公告出处。

