# 数据维护脚本

本目录保存一次性数据维护工具和 2026-12-16.3 补全脚本，不属于日常估值和发布路径。

## 2026-12-16.3 补全顺序

8 家化工扩样公司的护城河、周期、年报证据、细分赛道同行核验与 79 家东财核验，按以下顺序在临时快照上执行，最后发布：

1. `东财核验补全.py`：回填 `em_*` 与 8 家化工 `adjem/adjdiff`。
2. `化工龙头核验.py`：写入 8 个化工细分赛道的同行池、年报前两名和两期 TTM。
3. `化工护城河与周期研究.py`：写入 8 家 `moat_scores`、`cycle_input`、`factor8`、`factor9–12`、`company_evidence`，并向 `数据/公司护城河年报证据.json` 追加 8 条。
4. `industry_valuation.py`：统一计算龙头倍率、状态、溢价并重算评分，写入版本 `2026-12-16.3`。
5. `rebuild.py`：重建 Excel 与 Markdown 发布物。

## 东财核验补全.py

用途：把 `数据/东财核验-2026-12-16.json` 的 2026-12-16 行情、TTM 实施分红和 2026Q3 财务核验回填到快照，不重建 `history`。`em_div_yield` 只用东财 `实施分配` 事件独立计算（窗口为截至 asof 的过去 12 个月，含送转调整），不与同花顺事件合并；无东财事件按 0 计。`adjem` 取东财 2026Q3 扣非，`adjdiff` 按 `adjths` 与 `adjem` 的相对差计算。

输入与命令：

    python -B "share-finance/投资模型/代码/数据维护/东财核验补全.py" --snapshot "<快照.json>" --em "share-finance/投资模型/数据/东财核验-2026-12-16.json" --output "<新快照.json>"

校验：东财快照日期与模型 `asof` 一致；行情覆盖模型内全部证券代码且交易日同日；输出不能覆盖输入。元数据写入 `eastmoney_verification`。已知东财事件库缺 000538、603288、002709 的 3 笔中期/特别分红，模型仍用同花顺值，差异在「数据核验」显示为“股息率有差异”。

## 化工龙头核验.py

用途：按 `数据/化工赛道同行扣非-2026Q3.json` 的 `tracks` 同行池，用 `数据/同行扣非年报-2025.json` 的 2025 年报扣非和两期累计扣非计算 8 个化工细分赛道的年报前两名、TTM、样本数与判断说明。TTM = 2025 年报扣非 + 2026Q3 累计 − 2025Q3 累计；同行池至少 3 家；按年报扣非降序排序。脚本只写同行池与 `quality_note/quality_url` 等输入，龙头倍率、状态和溢价由随后的 `industry_valuation.py` 统一写入（脚本内仅用副本预览）。

    python -B "share-finance/投资模型/代码/数据维护/化工龙头核验.py" --snapshot "<快照.json>" --annual "share-finance/投资模型/数据/同行扣非年报-2025.json" --ttm "share-finance/投资模型/数据/化工赛道同行扣非-2026Q3.json" --output "<新快照.json>"

## 化工护城河与周期研究.py

用途：把 `数据/化工公司研究-2026-12-16.json` 的 8 家护城河四维、周期输入、判断、公司证据四句与年报分项证据写入快照，显式写 `factor9–12`、`factor8` 与 `cycle_short/medium/long/ease/stress`，并向 `数据/公司护城河年报证据.json` 追加 8 条（默认就地更新该文件；`--evidence` 可指定其他路径）。写入后需再运行 `industry_valuation.py` 计算评分与龙头溢价。

    python -B "share-finance/投资模型/代码/数据维护/化工护城河与周期研究.py" --snapshot "<快照.json>" --research "share-finance/投资模型/数据/化工公司研究-2026-12-16.json" --output "<新快照.json>"

## 化工扩样.py

用途：把 2026-12-15.5 快照扩充到 2026-12-16.1，新增 8 家化工公司，并写入化工低 PB 筛选所需的五年财务、分红和公告线索。扩样后的数据已包含在当前 数据/model.json 中；日常估值直接运行 industry_valuation.py，不需要再执行本脚本。

保留原因：扩样步骤依赖一份现已不随仓库保存的旧快照、2026 财务核验 CSV 和本地归档公告，重跑条件不具备；保留脚本是为了说明化工组新增样本和 chemical_cycle 字段的来源。它不是历史版本备份，也不参与 rebuild.py 或 refresh_prices.py。

输入与命令：

    python -B "share-finance/投资模型/代码/数据维护/化工扩样.py" --snapshot "<扩样前 .5 快照>" --source "share-finance/投资模型/数据/化工扩样与周期筛选.json" --manifest "采集清单.csv" --properties "<2026 财务核验文件>" --verification "<核验目录或文件>" --output "<扩样后快照.json>"

注意：在当前 2026-12-16.3 快照上直接运行会在新增公司断言处失败（提示 002601.SZ 已存在），这是为了防止重复扩样。需要复查扩样结果时，请直接读取 model.json 的 chemical_cycle、chemical_company_research 和化工行业报告。
