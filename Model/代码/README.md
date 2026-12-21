# 代码

统一模型入口是 rebuild.py：重建根工作簿、投资优先级汇总、行业报告与逐公司复核。

- industry_valuation.py、valuation_engines.py、industry_models/：118 家、30 个行业的统一估值与打分。行业模型按业务金融、周期、消费、医药、基础设施、制造与材料归类；registry.py 注册 30 个行业，并校验参数与模块一致。
- segment_fcff.py：印制电路板、集成电路封测、玻璃玻纤、合成树脂及亿纬锂能的六年分部收入 FCFF、历史周期 EBIT 率、EV/EBITDA 互检、边际 ROIC 与风险提示，输出 forecast_inputs.method=segment_fcff。
- assemble_model.py：从年报缓存、分部/折旧/倍数数据、护城河与周期研究、治理风险 flags 重建统一快照，按行业连续排序。
- refresh_prices.py：统一打分，含盈利骤降、重大会计差错、披露质量、近一年大额发债与高位减持扣分。
- three_year_prices.py：118 家三年后复权价格预测与检验，基准为零漂移；cross_listing.py：A/H 同日行情与折价。
- audit.py：独立校验模型快照、行业参数与逐公司估值；rebuild.py 还调用 Node 构建工作簿并核对 Python/Excel 结果一致。
