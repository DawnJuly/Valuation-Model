# 估值模型代码

工作簿中的每股估值、得分和行业排名都能从这里的程序追溯。查估值时先定位公司的行业方法，查分数时从 refresh_prices.py 开始，查 Excel 与快照的差异时使用 rebuild.py。下表按文件列出计算职责。

## 文件职责

| 文件 | 功能 |
| --- | --- |
| [assemble_model.py](assemble_model.py) | 从财报缓存、行情股本、公告及研究输入组装快照 |
| [registry.py](registry.py)、[industry_valuation.py](industry_valuation.py) | 注册行业、选择估值方法、生成三情景结果 |
| [valuation_engines.py](valuation_engines.py)、[forecast.py](forecast.py) | 运行分行业预测、现金流折现与资本回报模型 |
| [operations.py](operations.py)、[segment_fcff.py](segment_fcff.py) | 经营路径辅助及历史分部估值兼容函数；`prepare` 当前调用 `apply_growth`，50家中没有公司使用 `segment_fcff` |
| [relative_valuation.py](relative_valuation.py) | 读取公司专用参数运行正常化 EV/EBITDA、核心经营 PE＋股权投资等；当前只配置中远海能、上港集团 |
| [financials.py](financials.py)、[infrastructure.py](infrastructure.py)、[materials.py](materials.py)、[manufacturing.py](manufacturing.py)、[consumer.py](consumer.py)、[specialized.py](specialized.py) | 按金融、基础设施、材料、制造、消费等商业模式定义行业规则 |
| [base.py](base.py)、[common.py](common.py) | 共享行业接口、数学和财务辅助函数 |
| [history.py](history.py)、[refresh_prices.py](refresh_prices.py) | 读取财报历史、按披露时点回算、更新收盘、风险扣分与研究池排序；本地月线回算用于历史倍数锚P25/P75和核对 |
| [valuation_percentiles.py](valuation_percentiles.py) | 校验同花顺官方分位快照并写入PE/PB主分位、样本起止及有效日数；按官方分位计算历史估值位置因子（6分、PE/PB等权，PE不适用仅PB，均不适用留空）。东方财富分位仅写入辅助字段，不计分、不复算或替代主分位 |
| [screen_latest.py](screen_latest.py) | 按指定日期更新收盘、实际派息率及总市值，重新计算 TTM 毛利率、每股经营现金流并输出筛选原因。银行、保险、证券毛利率留空。 |
| [cross_listing.py](cross_listing.py) | A/H 同日行情比较及历史对照（可用 `--fetch --codes A股代码` 单独补采指定配对） |
| [diagnostics.py](diagnostics.py)、[highway_valuation.py](highway_valuation.py) | 在原模型内做反向DCF、12家银行DDM、按NBV增速与利润率给险企P/EV分层，并逐路贴现宁沪收费权；输出结构化诊断和表格数据。反向折现求解、DDM和逐路不回写主估值；NBV分层用于四家集团险企主估值。审计规则及表达式见[模型说明](../说明/模型说明.md) |
| [audit.py](audit.py)、[research_checks.py](research_checks.py) | 独立核查、反向估值与治理报告 |
| [generate_reports.py](generate_reports.py)、[build_workbook.mjs](build_workbook.mjs)、[rebuild.py](rebuild.py) | 由快照生成 Markdown 和 Excel，并验证公式缓存与 Python 结果 |

## 复算

从仓库根运行命令，输入位于[数据目录](../数据/README.md)，完整流程及依赖见[项目说明](../../README.md)。

Python 依赖见根目录 `requirements.txt`。生成 Excel 还要本机 Node.js 与 Node 模块 `@oai/artifact-tool`（非 pip 包）；程序会尝试定位运行时，必要时在 `rebuild.py` 后加 `--node-bin <node.exe>`、`--node-modules <含该包的 node_modules>`。纯 Python 的估值、评分和 Markdown 测试不依赖联网。

```powershell
python -B "Model/代码/rebuild.py" --write-snapshot
python -B -m unittest discover -s "Model/测试" -v
```

有财务、行情及经营假设改动时，先按项目说明重新组装并估值，再按需更新 A/H 行情及研究输入，最后重建工作簿及报告。

一键更新项目公司的财务指标与筛选结果：

```powershell
python -B Model/代码/screen_latest.py --date 2026-12-22 --output output-screening.json
```

程序默认刷新项目公司的同花顺三表、生成东方财富逐科目辅助核验，获取同日收盘及总市值，检查实际分红并重算每股经营现金流、股息率和销售毛利率。若同花顺的当日行情缺失，腾讯行情作为备选，东方财富独立核验状态写入结果。核验失败不会被标记为通过筛选。财务核验文件在输出文件旁的同名财务核验目录。仅使用已确认的本地三表时可加 `--skip-financial-refresh`。
