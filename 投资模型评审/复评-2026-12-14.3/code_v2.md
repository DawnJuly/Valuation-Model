# code_v2 审计报告 — 实现正确性、口径一致性与可复现性（.3）

> **历史阶段文档（2026-12-14.x）**：本文记录当时版本、数字与 \`D:/Files/06_财报\` 旧路径，未按当前版本改写；当前状态与名单见[评审索引](../README.md)与[全样本估值复核](../全样本估值复核.md)，证据与归档边界见[证据与归档说明](../证据与归档说明.md)。


- 审计员：code（task-8）｜复评对象：2026-12-14.3 版代码与发布物｜审计日期：2026-12-15
- 范围：`投资模型/代码` 下 7 个文件（rebuild.py、refresh_prices.py、revise_model.py、build_workbook.mjs、generate_reports.py、apply_review.py、fetch_ths_inputs.py 视需要）＋`说明/{模型说明,数据字典,重建说明}.md`＋README＋`历史归档`＋发布物（根 xlsx/汇总 md）。
- 只读声明：原目录 D:\Files\06_财报 未被修改；所有实验输出写到本目录 `scripts/code_v2/out/` 或本目录 `rebuild_test`。`rebuild_test` 为当前代码＋当前 model.json 的重建结果，用于发布物比对。
- 环境：DSH 指定 python 3.12 缺 `requests`，rebuild 在 import 阶段即失败（`rebuild.py:20`→`batch_finance.py:22`→`ashare_finance.py:24`）。实测使用 `D:\Programming\Python\Python310\python.exe`（Python 3.10.2，requests 2.34.2、openpyxl 3.1.5）；Node 用 `OpenAI.CodexPrimaryRuntime 26.1213.1200.0` 的 `dependencies/node/bin/node.exe`，`--node-modules` 必须传 `dependencies/node/node_modules`（含 `@oai/artifact-tool`），传 `.../node_modules/@oai/artifact-tool` 会触发 `batch_finance.py:123-124` 的 ValueError。

## 0. 结论摘要

| 编号 | 严重度 | 结论 | 关键证据 |
| --- | --- | --- | --- |
| D-1 | **P0** | 改中药/创新药估值假设后，refresh/revise 不重算 PS/FCF 的 fair_m，快照与 Excel 漂移，rebuild 必然 AssertionError 阻断 | refresh_prices.py:92-102 仅 PB/PE；实验 3 家 PS/FCF 公司 fair 不变、对照 PB/PE 变化；out/rebuild_ps.log |
| D-2 | **P1** | 遗留 apply_review.py 无版本/因子守卫，误跑把 .3 快照静默改写成 .2 口径（权重错位、37→45 家、龙头 TTM 被覆盖） | apply_review.py:14,105-120,163-164；out/apply_on_v3.json 对比 |
| D-3 | **P1** | 保险 factor2 在 .3 无重算路径，且 5 家集团/单体口径混用（3 集团、2 单体），太保集团 255% 直接封顶 100 | revise_model.py:320-329；model.json 五家 f2/solvency/entity；模型说明:16 vs 数据字典:10 |
| D-4 | **P1** | 报告与 Excel 的 TTM 期末、年报年份、偿付能力期、宏观日期为硬编码（仅 2 处字符串替换），跨期滚动时静默过期；只改 asof 时估值窗口文字会与样本不一致 | generate_reports.py:85-90,115,187,265,293,298；build_workbook.mjs:304；test_asof_docs.py 输出 |
| D-5 | P2 | 历史归档实际只有 .2 的 model.json；README/数据字典描述的“脚本与阶段数据/另一个文件名”不存在 | README:10；数据字典:14；历史归档/快照-2026-12-14.2.zip 列表 |
| D-6 | P2 | verify_snapshot 覆盖有边界：只验与得分/入选链相关的列，部分展示列、历史行内容、数据核验页、权重文案不校验 | rebuild.py:32-70 |
| D-7 | P2 | verify_snapshot 假设行业首次出现顺序＝Unicode 排序（巧合成立）；一旦 model.json 行业顺序变动会误报 | rebuild.py:35,38-39；实测 first appearance==sorted 为 true，sectors 键序非排序 |
| D-8 | P2 | rebuild 依赖与运行说明不完整：requirements 未锁版本、Node/@oai/artifact-tool 来源与 --node-modules 语义、DSH python 缺 requests | 重建说明:3；requirements.txt；batch_finance.py:123-124；实测 |
| D-9 | P2 | build_workbook --test-inputs 硬编码 600938.SH/600900.SH/食品饮料与 ease=-14/stress=+10，池或参数变化后测试会假失败（仅测试模式） | build_workbook.mjs:505-690 |
| D-10 | P2 | 代码目录残留 .idea/ 与 __pycache__（5 个 .pyc），未入库但随目录分发；无 .git 可追溯 | 代码/.idea、代码/__pycache__ |

## 1. 已证实缺陷（详述）

### D-1【P0】PS/FCF 假设变更不重算 fair_m，快照与 Excel 漂移，rebuild 失败
- **位置**：`refresh_prices.py:92-102`（`if risk and typ in ('PB','PE')` 才重算 `fair_mlo`/`fair_mhi`）；`revise_model.py:333` 调 `update_prices_and_scores`；对照 `build_workbook.mjs:425-463` 对 PS（创新药两阶段）与 FCF（中药）是公式，随 `sectors`/`innov_*` 参数变化；`rebuild.py:46` 校验 `行业排名` 的 fair_plo/fair_phi。
- **触发条件**：修改行业估值蓝底参数中影响 PS/FCF 的项并同步回 model.json（创新药：`sectors['创新药']` 的 rlo/rhi/glo/ghi、`innov_margin`、`innov_growth`、`innov_reinvestment`；中药：`sectors['中药']` 的 r/g），然后按文档“收盘重算/更新”跑 `refresh_prices.py` 或 `revise_model.py` → `rebuild.py`。重建说明:24 明确“手工改 Excel 后需同步回快照”，故这是文档化工作流。
- **实测（`scripts/code_v2/test_ps_stale.py`）**：把中药改为 r=12.5%/16.5%、g=3%/4%，创新药改为 r=16%/22%、g=3%/5%、净利率 15%–28%、增速 10%–25%，对照食品饮料 r=10%/14%、银行 r=10%/14%；调用 `update_prices_and_scores` 后：
  - 云南白药（中药）fair 低/高/高余量 factor6：`(16.4043, 35.0215, f6=0)` **完全不变**；
  - 恒瑞医药 `(3.3796, 22.2533, f6=0)`、百济神州 `(20.2025, 133.024, f6=0)` **完全不变**；
  - 对照：招商银行 `45.5307/83.2953 → 39.6644/64.0733`，f6 100→71.05；东鹏饮料 `48.6455/133.9774 → 42.3005/93.7842`，全部重算。
- **实际后果**：① 快照里 3 家 PS/FCF 公司的估值/余量/得分停留在旧假设（若只产出报告不跑 rebuild 即发布错误数）；② 用该快照 rebuild 必失败：`out/rebuild_ps.log` → `rebuild.py:46 verify_snapshot → AssertionError: ('000538.SZ', 'fair_plo', 15.489895844954745, 16.404250861821975)`，EXIT=1，无法产出工作簿；③ Excel 蓝底改参数即时重算（正确）与快照/报告（错误）分叉，违背重建说明“蓝底参数即时重算＋同步回快照即可复现”的闭环。
- **修复建议**：在 `update_prices_and_scores` 为 `typ in ('PS','FCF')` 实现与 `build_workbook.mjs:425-463` 同构的 `fair_mlo/fair_mhi` 计算（含 PS 的 4 维情景、FCF 的 (1+g)/(r−g)），或抽公共参数化估值函数供 JS/Python 共用并加交叉测试；在 rebuild 失败信息里指明“快照 fair_m 与 Excel 不一致，可能未重算 PS/FCF”；补一条“改全部 4 类行业参数→refresh→rebuild”的回归测试。当前应立即在 refresh 中对 PS/FCF 显式抛错而非沿用旧值。

### D-2【P1】遗留 apply_review.py 误跑会静默产出 .2 口径的“伪 .3”快照
- **位置**：`apply_review.py:14` `MODEL_VERSION='2026-12-14.2'`；`:105-120` `apply()` 用 `factors[5]/[6]/[7]` 硬编码位置修改权重与文案、`:119` `leader_guard(peer_data)`；`:163-164` 默认 `--peers`/`--solvency` 指向现行 `数据/龙头TTM核验-2026Q3.json`、`保险偿付能力-2026H1.json`；无 `model_version`/`factor_ids` 断言或拒绝。
- **触发条件**：对 .3 的 `model.json` 执行该脚本（脚本仍在 `代码/` 目录，且默认输入即当前数据文件；按旧版流程或误当成常规步骤运行）。
- **实测（`scripts/code_v2/out/apply_on_v3.json` + `compare_apply.py`）**：EXIT=0，打印「2026-12-14.2，复算 71 家，研究池 45 家」。差异：
  - `model_version` 2026-12-14.3→2026-12-14.2；`asof/period/factor_ids` 不变；
  - `factors` 位置 5「模型估值余量」权重 **20→0** 且说明被替换为历史 PE/PB 文案；位置 6「近期扣非景气」权重 **5→20** 且说明被替换为估值余量文案；位置 7 行业长波情景说明被替换；
  - 入选 **37→45**：新增云南白药、鱼跃医疗、联影医疗、康龙化成、中国石化、中国广核、华能水电、东方电气、中国电信、江苏银行、农业银行、海天味业；掉出泸州老窖、兴业银行、邮储银行、双汇发展；电力 2→4、白酒 3→2、通信 1→2、医疗器械 1→3、油气 2→3、医疗研发外包 1→2、中药 0→1、电气设备 1→2；
  - 前三由 格力电器 80.74／中国太保 80.30／招商银行 79.76 变为 宁德时代 88.57／宇通客车 86.97／海康威视 82.61；
  - 龙头 TTM 7/30 赛道被东财值覆盖（大型上游油气 1936.96→1921.59、通信服务 1192.61→1192.86、核电运营 second 99.563→100.148 等）；factor6 36 家变化。
- **影响**：一次误跑即污染当前快照，且标签回退为 .2、因子索引错位，结果是“看似成功”的 45 家名单——错误入选/权重；若随后 rebuild，所有校验都会“通过”（因为快照、Excel、报告都按错口径重建），错误被固化。
- **修复建议**：给 apply_review 加版本闸门（`if snapshot.get('model_version')!='2026-12-14.2' or snapshot.get('factor_ids')!=[...]: raise SystemExit`），默认输入改名为历史文件并移入 `历史归档/`，脚本顶部标 legacy 且要求显式 `--legacy-2`；把“因子位置”改为按 `factor_ids`/id 查找而非硬编码下标；当前建议直接在代码目录移除/改名，避免误跑。

### D-3【P1】保险 factor2 无重算路径＋集团/单体口径混用
- **位置**：`revise_model.py:320-329` 仅对银行按披露 `capital/npl` 重算 factor2，无保险分支（保险 f2 沿用 .2 apply_review 写入的 `f2_solvency`）；`refresh_prices.py` 也不重算任何财务因子。
- **数据（model.json，5 家）**：中国平安 601318 f2=65.40，ratio=1.981，entity=中国平安集团；中国人保 601319 f2=97.73，ratio=2.466，entity=中国人保集团；中国太保 601601 f2=100，ratio=2.55，entity=中国太保集团；新华保险 601336 f2=63.83，ratio=1.9574，entity=新华保险单体（集团口径 pdf_solvency=1.9197）；中国人寿 601628 f2=65.19，ratio=1.9778，entity=中国人寿单体（集团口径 1.9756）。
- **后果**：① 3 家集团、2 家单体混用，同一 0–100 分尺度的分母/口径不一致；太保集团 255% 直接线性封顶 100，新华/国寿按单体落在 64–65，横向可比性存疑；② 2026H2 偿付能力数据发布后，现行 revise/refresh 都不会更新保险 f2（除非重跑 legacy apply_review，而它同时带来 D-2 的副作用），下一个报告期 f2 会静默沿用 2026H1 旧值。
- **文档**：模型说明:16 只写“保险统一使用半年报综合偿付能力”，未说明集团/单体选择规则；数据字典:10 写“上市集团或上市单体”，承认混用但无选择规则。
- **修复建议**：明确统一口径（建议按上市主体对应的集团合并口径，或统一单体并注明），在 `revise_model.py` 增加保险 f2 重算分支并接入最新半年报 `solvency` 披露文件；模型说明补充集团/单体规则与封顶说明；在数据核验页输出 entity 与 ratio。

### D-4【P1】报告与工作簿的期间/日期硬编码，跨期滚动静默过期
- **位置**：
  - `generate_reports.py:79-91` `emit()` 仅做两次字符串替换：`'2026 年 12 月 14 日收盘'→新日期+'收盘'`、`'2016-12-15 至 2026-12-14'→(asof−10y+1d)..asof`；
  - 硬编码、不在替换清单：`:115`/`:232`「TTM 财务截至 2026 年 9 月 30 日」；`:187`「评分统一采用 2026-06-30 的综合偿付能力」；`:265`/`:293`「2025 年报归母扣非」「2026Q3 TTM」；`:298`「截至 2026-12-14…EIA 12 月…2027 年 Brent 约 85」；
  - `build_workbook.mjs:304` 龙头核验标题「2025 年扣非净利润与龙头溢价」（数据`leaders` 的 `ttm_period` 动态，但标题不随年份）。
- **实测（`scripts/code_v2/test_asof_docs.py`，把 asof 改为 2027-01-15 后调用 `generate_reports.generate`，输出 `out/reports_asof/`）**：
  - 汇总 md:5 →「行情截止 2027 年 1 月 15 日收盘，财务 TTM 截至 2026 年 9 月 30 日」（TTM 日期未跟随）；
  - :203 仍「2026Q3 TTM」；:213 仍「截至 2026-12-14」；:3 仍「模型 2026-12-14.3」；
  - :223 被改写为「估值窗口为 2017-01-16 至 2027-01-15…**7,982 个公司月**」，但快照 history 实际仍为 2016-12-28..2026-12-14 → 窗口文字与样本自相矛盾（正常 refresh 会裁掉旧月份，但“只改 asof 未刷新”或刷新不完整时即出现）。
- **触发条件**：任一财报季更新（period 变为 2026-12-31、2027-03-31…）或仅换行情日（asof 变化）——都是文档规定的常规操作。
- **影响**：报告/工作簿给读者错误的时间口径（TTM 期末、年报年份、偿付能力期、宏观数据时点、龙头年份）；rebuild 不校验 md 文本，错误不会被拦住；模型说明称报告与工作簿同源，但这一层是“半手工模板”。
- **修复建议**：所有期间/年份由数据生成：TTM 期末取 `stocks[0]['period']`（或统一的 `data['period']`）、年报年份由 period 推 `period[:4]-1`、偿付能力期取 `solvency_period`、宏观时点取 `macro_sources` 的 as-of；`emit` 改为占位符模板（如 `{{ASOF}}`、`{{TTM}}`、`{{WINDOW_START}}`）并校验替换后无残留；在 `verify_snapshot` 或 rebuild 末尾断言 md 中不含与实际 period/asof 矛盾的硬编码日期；`--test-inputs` 里加“改 asof/period 后文档日期全部跟随”的测试。工作簿标题同理（`2025 年`→`${leaderYear} 年`）。

### D-5【P2】历史归档的实际内容与 README/数据字典描述不符
- **位置**：README.md:10「历史归档｜历次制作中的脚本与阶段数据，按代码、数据和阶段分类」；数据字典.md:14「历史归档/历史脚本与阶段数据-2026-12-14.zip｜各阶段的脚本和 JSON、CSV 输入。ZIP 内按代码与数据分开，并保留阶段名称以便追溯」。
- **实物**：`历史归档/` 仅有 `快照-2026-12-14.2.zip`（330,492B），zip 内只有 `model.json`（1,328,536B）；无脚本、无阶段数据、无所称文件名的 zip。
- **影响**：读者会以为 .2 时代脚本与阶段输入可追溯；实际只有 .2 快照一个文件。.2→.3 的 replay 依赖当前版 `revise_model.py`＋同花顺输入＋缓存＋清单（本轮/他组已复现 0 差异），但当时的脚本版本、输入快照、参数变更记录均未归档，长期可审计性不足；重建说明:13 一步只依赖 .2 快照，尚可行。
- **修复建议**：改 README/数据字典为实际内容（“仅保存 .2 快照”），或补齐 zip：.2 时代 7 个脚本、`行业参数`/输入清单、`exceptions`、缓存清单与东财/同花顺原始响应摘要，并用内容哈希命名；zip 命名与实际一致。

### D-6【P2】verify_snapshot 的校验边界
- **已覆盖**（rebuild.py:32-70）：`行业排名` 的 code、score、fair_plo、fair_phi、fair_gap、factor7、factor6、factor2、penalty、bonus、price_status、full_rank；`投资优先级` 的 code/score/min_score/行数/隐藏列；`权重!C8..` 权重值；`企业估值!L` premium；`公司周期评分` cycle_short/medium/long/factor8；`财务指标` C 列代码顺序；`行业排名`/`数据核验` 行数；`计算底稿` 行数；`计算底稿` hidden、12 个可见 sheet、所有 hyperlink 指向一致。
- **未直接校验**：factor0/1/3/4/9-12（其中 0/3/4 经 score 间接、9-12 经 score 间接且 `公司护城河评分` 未直接核对）、`企业估值` 的 F–K（基本面/历史/校准列）、`行业估值` 的 K/L 中位数与 J 名额（仅经入选数间接）、`权重` 的名称/说明文字、`数据核验` 与 `财务指标` 的数值内容、`历史` 行内容（仅总行数）、`龙头核验` 的数值/状态（仅 premium 间接）。
- **实证边界**：本轮原/重建差异为 0，未出现漏检案例；第一轮（.2 代码）原/重建曾有 `权重!D39` 一处文案差异未被任何断言捕获，说明纯展示文字确实不在校验范围。
- **修复建议**：若目标是“快照＝工作簿”的强一致，可对 `数据核验`/`财务指标` 抽样或全量比对关键数值（尤其原始 `adj/parent/roe/bps/rev/shares/fcf`），对 `企业估值` F–K 与 `龙头核验` F/J/Q/R/T 增加断言；若定位为“评分链校验”，在 rebuild 输出/说明里写清边界。

### D-7【P2】verify_snapshot 隐含“行业首次出现顺序＝Unicode 排序”假设
- **位置**：`rebuild.py:35` `ordered = sorted(stocks, key=lambda s: (s['sector'], s['rank']))`；`行业排名` 实际按 `stocks` 的行业首次出现顺序成块（build_workbook 同序）。
- **实测**：当前 `stocks` 行业首次出现顺序 `中药,保险,养殖,创新药,…` 恰与 Unicode 排序完全一致（true），故校验通过；但 `sectors` 键序（`保险,电力,计算机设备,…`）并非排序序，说明这一巧合不是被保证的。若未来调整 `stocks` 排序、新增/改名行业（如加入“半导体”排在前面），Excel `行业排名` 会按新首次出现顺序成块，而 `verify_snapshot` 仍按 Unicode 排序比对 → 必然误报；反之若想靠它发现行业错位也不可靠。
- **修复建议**：由 `stocks` 首次出现顺序推导行业顺序再拼 `ordered`（与 build_workbook 同源），或在 rebuild 里按行业名定位行块后比对；同时断言 `sectors` 与 `stocks` 行业集合一致。

### D-8【P2】环境/依赖可复现性不足
- `requirements.txt` 仅范围约束（`requests>=2.32.4,<3`、`lxml>=5,<7`、`openpyxl>=3.1,<4`），无锁文件/哈希；Node 与 `@oai/artifact-tool` 来自 WindowsApps 商店运行时包（本轮 26.1213.1200.0），版本随商店自动升级，重建说明:3 未给版本号与获取方式。
- `--node-modules` 应为“包含 `@oai/artifact-tool` 的 node_modules 目录”，文档仅写 “Node+@oai/artifact-tool（--node-bin/--node-modules）”；传子目录是常见误解并报 `batch_finance.py:123-124` 的“找不到 Excel 生成环境”。
- 任务指定的 DSH python 3.12 缺 `requests`，按重建说明直接跑 `rebuild.py` 会在 import 失败；说明未写“用含 requirements 的 Python”。
- **建议**：`requirements.lock`＋`npm` 版本记录（或 vendor artifact-tool 版本/哈希）；重建说明写清 `--node-modules` 传父目录、给出实测版本与安装命令、注明 Python 需 capable of requirements；rebuild 启动时预检依赖并给可操作报错。

### D-9【P2】`--test-inputs` 的硬编码假设
- `build_workbook.mjs:505-690`（仅 --test-inputs 调用）：硬编码 `600938.SH`、`600900.SH`、食品饮料、以及油气 ease=-14/stress=+10 的数值预期；公司池、行业参数或周期基准调整后测试会假失败，或更糟——恰好通过但不再验证真实不变量。
- **建议**：改为从数据推导期望（按当前周期基准重算两情景差值、用当前池内样本做权重/门槛测试），至少把标的与数值预期从 model.json 读取。

### D-10【P2】交付目录卫生
- `代码/.idea/`（workspace.xml 2,210B、misc.xml、modules.xml、代码.iml、inspectionProfiles、.gitignore）与 `代码/__pycache__/`（apply_review/generate_reports/rebuild/refresh_prices/revise_model 5 个 cpython-310.pyc）留在源码目录；无 `.git`，版本无法追溯。历史归档 zip 内无这些污染。
- **建议**：删除/忽略 .idea 与 __pycache__（`PYTHONDONTWRITEBYTECODE=1` 或 rebuild 用 `python -B`），发布前打包校验；代码目录加 `.gitignore` 并建议入库或至少留版本号与变更记录。

## 2. 口径/文档不一致（非实现错误）
1. **模型说明:29**「五年 ROE 的计分上限分别设为银行 17%、保险 20%、其他 22%」：实现（`revise_model.py:90,93-94`；`build_workbook.mjs:504`；model.json factors[0] 文案）用 `roe_anchor`=三年/五年 70/30 混合值除以 17/20/22。上限数字一致，但“五年 ROE”与实现的“混合 ROE”不一致；“统一 22% 上限敏感性”确实实现（汇总 md:65）。
2. **保险实体口径**：模型说明:16「保险统一使用半年报综合偿付能力」未提集团/单体；数据字典:10「上市集团或上市单体」；实现混用且无规则（见 D-3）。
3. **重建说明:15/24 与 D-1**：只写“蓝底参数即时重算”“手工改 Excel 后同步回快照”，未提示 PS/FCF 假设改动无法经 refresh 进入快照、且 rebuild 会失败；也未提示 FCF/PS 公司的 fair_m 来自旧假设。
4. **“财务指标是快照”**：重建说明:31 说明盈利韧性/非金融现金缓冲/混合财务锚由更新程序生成——与实现一致（factor1 全静态、factor2 非金融静态；roe_anchor/fcf_anchor/anchor_profit 为快照字段）；但 Excel 中 `财务指标` 蓝字列与 `计算底稿` factor1/factor2 非金融为写值、其余因子/估值是公式，用户改 `财务指标` 的原始 `adj/parent/roe` 不会联动（改 `roe_anchor/growth3/…` 会联动）。建议在“蓝底可编辑”说明里显式区分“写值展示列”与“公式输入列”。
5. **数据字典:14 文件名**与 README:10 描述不实（见 D-5）。
6. **模型说明:27 vs 实现**：景气“单季同比＋两年累计 CAGR 各半、截断 ±25%、50+200×均值、缺项用另一项”与 `revise_model.py`/`build_workbook.mjs:521-528` 一致（已验证）；“至少两份年报”与韧性门限（`adj3` 至少 2 份）需在数据不足时复核，本轮 71 家均满足。
7. **`build_workbook.mjs:304` 标题“2025 年”** 与 `generate_reports.py:265/293` 的 2025 年报硬编码同源，属 D-4。
8. **行业展示顺序**：`行业估值` 按 `sectors` 键序，`行业排名`/`行业报告` 按 `stocks` 首次出现序；两者不同（例如 行业估值 首行保险，行业排名 首行中药），非错误但易让读者误以为排序错位；建议统一顺序或在说明中注明“行业估值按行业代码/名称序”。

## 3. 健壮性建议（低优先）
- `refresh_prices.py` 的 `previous=d['asof']` 跨月断言只能防跳月；建议同时校验 `stocks[0]['period']` 与行情日匹配（如 TTM 期末已过期超过 N 天则警告），并在刷新开始时打印“沿用哪些财务字段/未重算哪些因子”，避免“行情已新、财报仍旧”被误读。
- `fetch_ths_inputs.py`：并发抓取无逐股失败清单/重试记录；失败静默降级为 None 会影响 `histn`/`history_applied`、分红、龙头 TTM；建议落 `fetch_log.json`（每标的每端点状态/重试次数/耗时）并在 rebuild 前打印缺失清单。
- 排名比较：当前全样本相邻最小分差 0.1434（600690 64.741 vs 000338 64.598）、行业内最小 0.1553（601628 72.855 vs 601318 73.010），无近并列，Excel COUNTIF 浮点并列风险本轮为 0；建议在 rebuild 输出“最小分差”并在 <1e-6 时警告，或排序键加代码的确定性兜底（Excel 已用 COUNTIFS 代码升序，Python 用 (-score,code)，一致）。
- `generate_reports.sensitivity()` 计算情景分时排除了 factor6，且只报研究池家数/名单变动/前三；建议在表注写明“情景分不含估值余量”，并同时给出 55 分门槛与名额规则（当前文案写死名额数字，模型说明:65 与 selection 一致但改 selection 后需同步改文案——已在 D-4 类硬编码内）。
- `apply_review` 与 `revise_model` 共享 `update_prices_and_scores`；建议把“版本—因子列表—输入文件”写成快照元数据（`input_hashes`），使任何脚本运行后能验证输入未漂移（本轮 lead 已用哈希/深比较复现，可作为固定步骤）。

## 4. 验证过的正常项（本轮独立复算/实验）
1. **独立复算全快照 0 差异**（`audit_snapshot.py`）：对 71 家逐一按文档规则独立重算 factor0/1/2/3/4/6/7/8/9-12、PB/PE 估值（含历史 blend 75/25 与 60–140% 夹取）、score_base/weight_present/bonus/penalty/score clip、行业 rank、full_rank、selected、price_status、fair_gap——**issues=0**。37 家入选；估值状态 above 18／below 6／within 13。
2. **历史与历史校准 0 差异**（`audit_history.py` 修正 first 字符串比较后）：history **7,982 行**、71 股全覆盖、无重复、2016-12-28..2026-12-14；first/histn/early_n/pe_n/pb_n/pe25/pe75/pb25/pb75/pe_pos/pb_pos 与最后一行 price/market/pe/pb 全部一致；`valuation_history` 21 行业全部与 mature（first≤2021-12-14）重算一致（例：中药 [1, 20.2951, 31.9087, 2.4975, 4.0426, 1, 1]；银行 [12, 5.001, 6.6628, 0.5484, 0.8122, 12, 12]）；`history_applied` 全部符合“PB/PE 且满 5 年且同类≥2 家且 current/倍数>0”；PS/FCF 恒 false（无历史校准）。
3. **发布物无漂移**（`compare_rebuild.py`，原始根 xlsx/md vs `rebuild_test`＝当前代码+model.json 重建）：xlsx 13 个 sheet 名/顺序/状态/max_row/max_col 全同；**全表 cell 值/公式/数值容差比对 0 差异**（含 ArrayFormula 文本）；**22 个 md 字节级全同**（21 行业报告＋汇总）。说明当前 .3 发布物可由 model.json＋当前代码逐字复现（不含历史归档的 .2 脚本）。
4. **快照结构/权重/文档数字一致**：factor_ids=[0,1,2,3,4,6,7,8,9,10,11,12]；权重 12/8/10/8/8/20/5/5/8/6/4/6，合计 100，与模型说明:11-14 一致；g≤0.8×混合 ROE、r∈[rlo,rhi]、PB/PE/PS/FCF 四类公式与模型说明:52-57 一致；premium 规则 2% 起每多 1 倍 +2pct 上限 8%、双期核验、仅赛道第一、加溢价后算余量——build 龙头核验 L/M 与 model.json premium 一致（premium 非 0 的 12 家已核对）。
5. **零分/满分边界**：71 家 score 最小 56.02（入选）～最大 80.74，无被 clip 到 0 或 100 的样本，未出现“factor6 被 clip 为 0 后失分辨”的极端；空因子/缺项处理（factor7 缺一用一、均缺留空；coverage/denominator 只用非空）已由 audit_snapshot 覆盖。
6. **ranking/selection 规则**：名额（ratio .5、cap 5、small_threshold 6、small_limit 3）与 55 分门槛全部按文档实现；行业名额与入选数逐行业核对一致（如银行 12 家→名额 5→入选 5；中药 1 家→名额 1，但云南白药 51.44<55 落选→0 家；白酒 4 家→名额 3；汽车 6 家→名额 3）。同分代码升序在 Excel（COUNTIFS code "<"）与 Python（(-score,code)）一致；当前无同分样本。
7. **重建链路**：`rebuild.py` 可在指定输出目录独立运行（无需覆盖原目录），生成 21 行业报告＋汇总＋xlsx；`计算底稿` 隐藏、12 可见 sheet、hyperlink 目标均校验通过；`verify_snapshot` 在快照/Excel 一致时全过、在 D-1 场景准确报错（不是漏检）。
8. **敏感性表**：汇总 md 的 6 情景（护城河/周期/龙头溢价/PE/ROE 统一 22%/门槛）与“总榜同时计算统一 22% 上限后的排名敏感性”（模型说明:29）对应；ROE 统一 22% 情景下前三变为 格力/太保/新华（md:65），与 apply_review.scenarios 的 roe 情景一致（该情景本身依赖 factor0 重算，仅银行/保险变化）。

## 5. 复现命令与脚本（均在本目录 `scripts/code_v2/`）
- `audit_snapshot.py`：独立复算全量因子/估值/得分/排名；输出 issues 列表（本轮 0）。
- `audit_history.py`：历史行、分位、valuation_history、history_applied 独立复算（本轮 0；注意 first 比较用字符串相等，曾因数值比较产生 71 条误报，已修）。
- `test_ps_stale.py`：复制快照→改中药/创新药/对照行业参数→`update_prices_and_scores`→对比 fair/f6；输出 `out/modified_snapshot.json`。
- `make_modified_snapshot.py`＋`rebuild.py --snapshot out/modified_snapshot.json --output out/rebuild_ps`：复现 D-1 的 AssertionError（`out/rebuild_ps.log`）。
- `apply_review.py --snapshot 数据/model.json --output out/apply_on_v3.json`＋`compare_apply.py`：复现 D-2。
- `test_asof_docs.py`：仅改 asof 后 `generate_reports.generate`→`out/reports_asof/`；复现 D-4。
- `compare_rebuild.py`：原发布物 vs `rebuild_test`（0 差异）。
- rebuild 命令（本轮实测）：
  `& 'D:\Programming\Python\Python310\python.exe' -B 'D:\Files\06_财报\a_share_finance\投资模型\代码\rebuild.py' --snapshot 'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json' --output 'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\rebuild_test' --node-bin 'C:\Program Files\WindowsApps\OpenAI.CodexPrimaryRuntime.v26-1213-1200-0_26.1213.1200.0_x64__3k8sg7r9htsxt\dependencies\node\bin\node.exe' --node-modules 'C:\Program Files\WindowsApps\OpenAI.CodexPrimaryRuntime.v26-1213-1200-0_26.1213.1200.0_x64__3k8sg7r9htsxt\dependencies\node\node_modules'`

## 6. 待核 / 本轮未穷尽
1. **财报采集层**（`ashare_finance.py`、`batch_finance.py`、`batch_reports.py`、`batch_xlsx.py`、`batch_workbooks.mjs`、`财报采集/README.md`）：本轮聚焦 .3 模型/复现链，未重新逐行核对 TTM/单季/同比/环比、扣非口径、ROE 平均权益、FCF=经营现金流−capex、股息除权、复权/股本、披露时点、重试/断点续传、同花顺与东财交叉核对、缓存与增量、覆盖风险；仅通过 `fetch_ths_inputs.py` 与数据层间接验证（history 7,982 行、overlap 111 条、龙头 TTM 双源）。若需覆盖 B 部分，需另排一轮（第一轮未形成正式报告）。
2. `--test-inputs` 未实际执行（依赖当前池与硬编码标的，预计会因 600938/600900 仍在而通过，但未验证）；其断言若与 .3 新权重/新周期参数不符可能假失败。
3. `generate_reports.sensitivity()` 的“名单变动”按“情景下是否入选翻转”计数（`generate_reports.py:100-101`），口径是否与读者理解（研究池变动家数）一致未在文档中定义；建议方法组核。
4. 行业估值 J 名额/ K–L 中位数、历史参考 H/I 的正确性仅通过最终 fair 值间接验证；未逐行业断言中位数来源（audit_history 已验证 valuation_history 与 history 一致，行业估值页由 JS 写入并参与公式，故实际一致）。
5. 未覆盖“手工在 Excel 改蓝底参数后保存”的实测（不改原文件）：静态上蓝底参数即时重算成立，但 Excel 与 JSON 双输入漂移是文档明示设计；D-1 是其中“同步回快照”路径的实证断点。
