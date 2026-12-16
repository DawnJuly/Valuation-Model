# A 股财报与估值模型

项目包含 A 股定期报告采集、财务指标核验、分行业估值、护城河与周期评分，以及投资研究池排序。代码与文档托管在 [DawnJuly/Valuation-Model](https://github.com/DawnJuly/Valuation-Model)（`main` 分支）。当前模型为 **2026-12-16.2**，覆盖 **21 个行业、79 家企业**，研究池有 **39 家**。行情截至 2026 年 12 月 16 日，财报采用 2026 年三季报。研究池按行业名额筛选，收益回测尚未完成。保险以 P/EV 为主估值并用剩余收益交叉；高速公路按有限期路产现金流（核心路产至 2032 年、维持性资本开支为配置参数）估值。

## 从哪里开始

| 内容 | 位置 |
| --- | --- |
| 阅读结果 | [投资优先级汇总](投资优先级汇总.md) · [估值工作簿](投资优先级与估值模型.xlsx) |
| 查看方法和参数 | [模型说明](share-finance/投资模型/说明/模型说明.md) · [数据字典](share-finance/投资模型/说明/数据字典.md) |
| 重建工作簿或更新行情 | [重建与刷新说明](share-finance/投资模型/说明/重建说明.md) |
| 批量采集定期报告与三张报表 | [采集手册](share-finance/财报采集/README.md) · [公司清单](share-finance/数据/companies.csv) |
| 浏览 [21 个细分行业](sub-industries/) | 每个行业的护城河与估值报告和 README，以及适用的行业财务对比表 |
| 查找本地公告 | [采集清单](采集清单.csv) |

## 目录结构

| 路径 | 用途 |
| --- | --- |
| `share-finance/财报采集/代码/` | 采集公告 PDF、三张财务报表及东方财富对照值，生成财务工作簿 |
| `share-finance/数据/companies.csv` | 批量采集用的公司与行业分组 |
| `share-finance/投资模型/代码/` | 估值、评分、行情刷新、校验与导出的共享入口 |
| `share-finance/投资模型/代码/industry_models/` | 21 个行业各自的估值模型：行业参数、财务起点、预测分支、评分规则、审核与报告段落 |
| `share-finance/投资模型/数据/` | 当前模型快照、估值假设、核验输入和历史财报版本索引 |
| `share-finance/投资模型/说明/` | 模型规则、数据字典及重建说明 |
| `sub-industries/<行业>/` | 每个行业一份 `护城河与估值分析.md` 和 `README.md`。16 个含多家公司的行业另有 `行业财务对比.xlsx` |
| `财报归档/<行业>/<公司>/` | 本机的 PDF、历史披露版本、年内环比和逐年同比 |

根目录另放置发布版工作簿、汇总和采集清单。代码、数据、说明、测试、财报采集、各行业和本机财报归档目录内均有 `README.md`，说明该目录各文件的用途和边界。

## 本地财报怎么查

按[采集清单](采集清单.csv)筛选证券代码和报告期，`来源`列可打开公告。历史修订或更正版本查[历史财报版本索引](share-finance/投资模型/数据/历史财报版本索引.csv)。两个索引中的文件路径均以项目根目录为起点。PDF、年内环比和公司逐年同比集中存放在 `财报归档/`；根目录版索引中的 `财报归档/` 前缀可定位本机文件。新一轮采集生成在归档目录内的索引以该次输出目录为起点。

## 从当前快照重建

在仓库根目录打开 PowerShell。使用 Python 3.10 或更新版本。导出 Excel 需要 Node.js 和已安装的 `@oai/artifact-tool`。程序尝试定位 Codex 运行环境，其他安装位置可通过 `--node-bin` 和 `--node-modules` 指定。

```powershell
python -m pip install -r "share-finance/投资模型/requirements.txt"
python -B "share-finance/投资模型/代码/rebuild.py"
```

重建直接更新仓库根目录的总榜工作簿、汇总 Markdown 和 `sub-industries/<行业>/` 报告；`--output` 可另存到临时目录核验。重建读取仓库中的 `model.json`；刷新行情或从三表重算估值还需要采集缓存，具体口径与命令见重建说明。

行业估值逻辑按行业拆分在 `share-finance/投资模型/代码/industry_models/`，公共的现金流、剩余收益、评分和报告工具放在同一目录的共享模块，入口脚本只做调度。模型与审核测试位于 `share-finance/投资模型/测试/`：

```powershell
python -m unittest discover -s "share-finance/投资模型/测试" -v
python -B "share-finance/投资模型/代码/check_revision.py"
```

## Git 收录与发布

- 版本库记录源代码、依赖声明、配置与数据快照、公告索引、各目录 README、项目说明、行业 Markdown、行业对比工作簿和发布版 Excel；压缩包文件不入库。
- 根目录 `.gitignore` 以 `*.[pP][dD][fF]` 忽略各类大小写的 PDF，并排除压缩包、`财报归档/`、公司级批量工作簿、查询缓存、IDE 配置、虚拟环境、临时输出及凭据文件。
- `sub-industries/<行业>/` 的 Git 忽略规则只放行 `护城河与估值分析.md`、`行业财务对比.xlsx` 和 `README.md` 三个文件名。公告原件可通过[采集清单](采集清单.csv)中的来源链接查阅。
- 发布新版本时同步更新：`share-finance/投资模型/数据/model.json` 的 `model_version`、根目录工作簿与汇总、`sub-industries/` 行业报告和 `share-finance/投资模型/说明/` 下的说明。
- 提交前先运行 `git status`，确认没有 PDF、`财报归档/`、采集缓存、`__pycache__`、临时输出目录等本机文件；再 `git add -A`、`git commit`、`git push origin main`。
- 重建默认直接覆盖根目录发布版；若需先比较，可用 `--output <临时目录>`，核验后再重建到根目录。根目录只保留一个 `投资优先级与估值模型.xlsx`。

财报和行情估值以同花顺为主，东方财富用于辅助核验。报告原文优先取自巨潮资讯，部分指标另有监管、交易所或公司公告出处。
