# A 股估值与三年价格预测

模型版本 2026-12-18.1（行情 2026-12-16 收盘，财报期 2026-09-30，79 家公司、39 个细分赛道）。财务估值和三年市场价格预测使用两个不同的评价口径：工作簿「企业估值」给出压力、中性和修复情景；「三年价格预测」给出起点、区间与历史基率，点预测为起点价（零漂移），不做倍数回归或赛道漂移。A/H 折价只在同时满足“折价≤−3%”和“A 股低于含溢价中性价”时给排序加 +1/+2，不进入选门槛。原始公告、本地财报与三表缓存沿用原目录。

| 资料 | 入口 |
| --- | --- |
| 投资工作簿 | [投资优先级与估值模型.xlsx](投资优先级与估值模型.xlsx) |
| 投资排名与估值 | [总榜](投资优先级汇总.md) · [行业分析](sub-industries/护城河与估值分析.md) |
| 三年价格预测：口径、回测与误差边界 | [三年预测检验](share-finance/投资模型/说明/三年预测检验.md) |
| 逐笔回放、当前预测与行情 | [回测](share-finance/投资模型/数据/三年价格回测.csv) · [预测](share-finance/投资模型/数据/三年价格预测.csv) · [后复权收盘](share-finance/投资模型/数据/腾讯后复权月收盘.csv) |
| A/H 与三年预测研究 | [A/H 折价研究](share-finance/投资模型/研究/A-H折价研究.md) · [预测检验及39个赛道研报](share-finance/投资模型/说明/三年预测检验.md) · [研究档案](share-finance/投资模型/研究/README.md) |
| 模型定义 | [模型说明](share-finance/投资模型/说明/模型说明.md) · [数据字典](share-finance/投资模型/说明/数据字典.md) |
| 采集与归档 | [归档目录](财报归档/README.md) · [公告清单](采集清单.csv) · [采集程序](share-finance/财报采集/代码/) |

工作簿中仅少数公司使用的行业专用参数默认隐藏，并在「行业估值」「企业估值」「财务指标」右侧「专项备注」按公司汇总；取消隐藏可查看和编辑原列。扩展因子 1–8 默认权重为 0，对应列一并隐藏。三年价格预测与两地定价在「计算底稿」中参与总分的 A/H 加分只影响排序。工作表按结论、估值与预测、参数与评分、基础数据与核验、来源、计算底稿的顺序排列。详见[模型说明](share-finance/投资模型/说明/模型说明.md#表格布局)。

## 复算

在仓库根目录运行。三年预测和 A/H 快照直接读取已存行情；添加 `--fetch` 可按估值快照日期重新采集腾讯后复权数据或两地行情。行业研究按六个业务组维护，各公司仍通过行业注册表选择原有估值规则。

```powershell
python -m pip install -r "share-finance/投资模型/requirements.txt"
python -B "share-finance/投资模型/代码/three_year_prices.py"
python -B "share-finance/投资模型/代码/cross_listing.py"
python -B "share-finance/投资模型/代码/rebuild.py" --write-snapshot
python -B -m unittest discover -s "share-finance/投资模型/测试"
python -B -m unittest discover -s "share-finance/财报采集/测试"
```

`rebuild.py` 默认只写输出目录；`--write-snapshot` 会把去掉瞬态键后的快照写回 `数据/model.json`。`three_year_prices.py` 与 `cross_listing.py` 在无缓存时也可只读复算（A/H 需已存两地行情；`--fetch` 需网络）。重建工作簿需要 Node.js 和 `@oai/artifact-tool`，可用 `--node-bin` 和 `--node-modules` 指定安装位置。`rebuild.py` 从快照发布 Excel、总榜与行业报告；`three_year_prices.py` 生成回测/预测 CSV 与 `说明/三年预测检验.md`；`industry_valuation.py` 从财务输入重算估值。

本次重构移除了旧“倍数回归 + 赛道漂移”预测及其 10x 实验报告、实验脚本与旧预测附件（`研究/scripts/forecast/`、`研究/scripts/research/`、`研究/数据/forecast_predictions.csv`，仅保存在 git 历史）、`leader_tracks.py`、`fetch_ths_inputs.py`、两个数据维护脚本、两份旧同行池 JSON 及 16 份行业财务对比表；理由与证据见[研究档案](share-finance/投资模型/研究/README.md)和[代码审计](share-finance/投资模型/研究/代码审计.md)。经核验的估值快照、研究输入（A/H 行情与评分附件等）与本地财报归档保留；行业财务对比表仍保存在本地 `财报归档`，可按需用 `batch_workbooks.mjs` 重新生成。
