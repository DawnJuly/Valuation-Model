# 代码

统一模型入口是 `rebuild.py`：重建根工作簿、投资优先级汇总、行业报告与逐公司复核。

- `industry_valuation.py`、`valuation_engines.py`、`industry_models/`：118 家、30 个行业的统一估值/打分；新增四行业走 `expansion_dual`（分部收入 FCFF＋EV/EBITDA 互检）。
- `expansion.py`：为新增 14 家生成六年分部收入情景 FCFF、历史周期 EBIT 率、EV/EBITDA 互检与风险提示；`unify_expansion.py` 把这些结果和评分/风险字段并入 118 家主快照。
- `refresh_prices.py`：统一打分，含盈利骤降、重大会计差错与新增的披露质量/大额发债/高位减持扣分。
- `three_year_prices.py`：118 家三年后复权价格预测与检验（基准为零漂移）；`audit.py` 独立检查快照。
