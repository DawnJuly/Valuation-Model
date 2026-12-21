# 代码

统一模型入口是 rebuild.py：重建根工作簿、投资优先级汇总、行业报告与逐公司复核。

- industry_valuation.py、valuation_engines.py、registry.py：118 家、30 个行业的统一估值与打分；registry.py 注册 30 个行业并校验参数与模块一致。
- financials.py、infrastructure.py、materials.py、manufacturing.py、consumer.py、healthcare.py、specialized.py：各行业模型直接放在本目录，按业务族归类，不再另设子文件夹；base.py、common.py、forecast.py 是共享基类、正常化工具和预测引擎。
- segment_fcff.py：印制电路板、集成电路封测、玻璃玻纤、合成树脂及亿纬锂能的六年分部收入 FCFF、历史周期 EBIT 率、EV/EBITDA 互检、边际 ROIC 与风险提示，输出 forecast_inputs.method=segment_fcff；东山精密、长电科技、通富微电、华天科技以正常化 EV/EBITDA 为主引擎。
- relative_valuation.py：为周期谷底或控股平台公司提供周期正常化 EV/EBITDA、正常化 PE、账面 NAV/PB、核心经营 PE＋股权投资组合 NAV，读取 数据/相对估值参数.json；全部118家公司均形成三情景与中性价，不再因现价远高于模型而留空。
- assemble_model.py：从年报缓存、分部/折旧/倍数数据、护城河与周期研究、治理风险 flags 重建统一快照，按行业连续排序。
- refresh_prices.py：统一打分，含盈利骤降、重大会计差错、披露质量、近一年大额发债与高位减持扣分。
- three_year_prices.py：118 家三年后复权价格预测与检验，基准为零漂移；cross_listing.py：A/H 同日行情与折价。
- audit.py：独立校验模型快照、行业参数与逐公司估值；rebuild.py 还调用 Node 构建工作簿并核对 Python/Excel 结果一致。
