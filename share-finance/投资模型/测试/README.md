# 投资模型测试

本目录用标准库 unittest 校验行业模块、评分规则、预测分支、审核和报告输出。测试只读快照和本地缓存，不修改模型和发布物。

运行（仓库根目录）：

    python -m unittest discover -s "share-finance/投资模型/测试" -v

运行依赖：Python 3.10+、openpyxl；同花顺缓存默认位于 share-finance/数据/采集缓存/finance/ths；部分报告测试需要本机 Node.js 和 @oai/artifact-tool 生成 Excel 校验（与 rebuild 相同）。

## 覆盖内容

test_industry_models.py 共 15 项：

- IndustryRegistryTest：21 个行业模块、行业配置和方法名一致；评分规则来自各模块；apply_score_rules 将 ROE 上限、银行缓冲和保险区间注入快照。
- ForecastTest：现金桥接优先于行业预测；桥接公司需要流动性配置；评分辅助函数；各预测分支（enterprise、owner_cycle、cash_bridge、pharma_segments、assets、segments_pe 等）与代表公司匹配；行业方法名写回报告；inputs 由行业模块拥有；代表公司三情景与快照一致。
- AuditTest：当前快照通过全量和逐行业审核；篡改银行缓冲、保险主体或化工联营权益会被发现。
- ReportTest：行业报告包含保险 P/EV、高速公路核心路产与维持性资本开支、电力终值占比提示、高终值占比提示等专属段落。

## 新增或调整模型时

- 改行业参数或方法后，更新对应断言和代表公司；运行测试、check_revision.py 和另存重建。
- 改评分规则时优先改 industry_models/common.py 或模块 score_rules，避免在 Excel、Python 和报告里各写一套。
- 测试失败时先判断是代码变化、快照未重算，还是测试断言过期；不要只改断言掩盖差异。