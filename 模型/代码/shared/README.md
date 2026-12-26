# 模型公用代码

本目录是 `模型/代码` 的公用模块层：数据准备、评分、估值引擎、跨市场、诊断、报告与工作簿生成都在这里。根目录的六个行业文件只放行业差异（评分规则、专用预测、审计口径），公用实现不重复写在各行业文件中。

## 文件分组

| 分组 | 文件 | 作用 |
| --- | --- | --- |
| 行情请求 | `market_batch.py` | 限制并发与任务启动间隔，每个工作线程独立维护会话，按输入顺序交付结果。 |
| 数据与评分 | `assemble_model.py`、`history.py`、`refresh_prices.py`、`dividend_quality.py`、`screen_latest.py`、`base.py`、`registry.py`、`audit.py` | 组装快照、刷新行情/财务/分位、计算红利质量与因子加减分、按行业取规则、输出审计检查。 |
| 预测与估值 | `forecast.py`、`industry_valuation.py`、`valuation_engines.py`、`relative_valuation.py`、`segment_fcff.py` | 预测输入、正常化利润率、通用 DCF/RI/EV-EBITDA 与分部/专项方法、三情景估值。 |
| 跨市场 | `cross_listing.py` | A/H 同日价格、历史分位与相对价值加分；`--fetch` 取腾讯 H 股日线与汇率（Frankfurter 缺失时回退人民银行中间价），`--snapshot` 指定带当日 `asof` 的快照。 |
| 诊断复核 | `diagnostics.py`、`highway_valuation.py` | 反向 DCF、银行 DDM、保险 NBV、宁沪高速逐路收费等复核；只作为交叉证据，不直接进入评分主值。 |
| 输出与检查 | `generate_reports.py`、`build_workbook.py`、`rebuild.py`、`research_checks.py`、`valuation_percentiles.py` | 生成研究报告、七表 Excel、重建快照，以及执行报告/分位口径检查。 |

各行业模块由 `registry.py` 注册：`银行`、`保险`、`证券` 在 `financials.py`，其余在根目录对应行业文件；增加行业时在行业文件中定义 `IndustryModel` 子类即可，公用模块不需要改分支。

## 运行方式

从项目根目录运行，入口脚本自己会把 `模型/代码` 与本目录加入导入路径：

```powershell
python -B 模型/代码/shared/rebuild.py --write-snapshot
python -B 模型/代码/shared/audit.py
python -B 模型/代码/shared/screen_latest.py --help
```

也可以直接调用函数：

```python
import sys
sys.path[:0] = ['模型/代码', '模型/代码/shared']
import rebuild
rebuild.build('模型/数据/model.json', '.', write_snapshot=False)
```

- `rebuild.py` 是正式发布入口：读 `模型/数据/model.json`、重算行情驱动因子、校验 A/H 覆盖、生成报告与工作簿；`--write-snapshot` 会把刷新结果写回快照（不含临时 A/H 行情）。
- `模型/数据/model.json` 是输入快照；`投资优先级与估值模型.xlsx`、`投资优先级汇总.md` 和 `行业报告/护城河与估值分析.md` 是输出，不手工改结果区。
- 测试通过 `模型/测试/test_model.py` 把本目录与 `模型/代码` 一起加入导入路径；运行 `python -B -m unittest discover -s "模型/测试"`。
- 数据路径集中在各模块顶部的 `ROOT` / `PACKAGE` 常量；移动项目后只需保留仓库相对结构。数据口径和来源见 `模型/数据/README.md`，输出说明见 `模型/代码/README.md`。
