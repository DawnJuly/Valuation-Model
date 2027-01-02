# 估值模型代码

这里保存模型的全部计算与生成代码，分两层：

- **行业文件（本目录）**：只定义行业差异——评分规则、专用预测、估值方法与审计口径。
- **[shared/](shared/README.md)（公用模块）**：数据组装、历史与行情、评分、估值引擎、诊断、报告、Excel 与重建入口。

入口脚本会把 `模型/代码` 与 `模型/代码/shared` 加入导入路径，因此既可从仓库根用 `python -B 模型/代码/shared/rebuild.py` 运行，也可以直接 `import rebuild`（先设置 `sys.path`，示例见 [shared/README.md](shared/README.md)）。

## 行业文件

| 文件 | 行业 | 职责 |
| --- | --- | --- |
| [financials.py](financials.py) | 银行、保险 | 银行资本／不良／拨备缓冲与 ROE 复核；险企 NBV 分层 P/EV、偿付率缓冲和 RI 交叉口径 |
| [infrastructure.py](infrastructure.py) | 电力、通信、高速公路 | 电力与通信的现金流模型，收费公路按期限折现分路段现金流 |
| [materials.py](materials.py) | 化工、煤炭、油气与石化 | 化工按资源型／煤化工企业 FCFF、精细化工所有者收益分派；煤炭、油气正常化营业利润 FCFF；联营权益与煤油分部核验 |
| [manufacturing.py](manufacturing.py) | 计算机设备、汽车及零部件、家电 | 计算机设备收入与现金利润率、汽车中周期所有者收益、家电所有者收益 |
| [consumer.py](consumer.py) | 食品饮料 | 统一所有者收益与超额现金桥接（公司级现金桥配置当前为空，保留通用现金桥输入接口） |
| [specialized.py](specialized.py) | 有色金属、证券、港口 | 分品种盈利、证券剩余收益、港口核心经营 PE 与投资 NAV |

行业类都由 `shared/registry.py` 注册；扩展行业时在对应行业文件中继承 `shared/base.py` 的 `IndustryModel` 并加入注册表，公用模块不必加分支。

## 公用模块（shared/）

完整文件表见 [shared/README.md](shared/README.md)，主要链路：

1. **输入与数据**：`screen_latest.py` 更新筛选指标和行情核验；`cross_listing.py` 更新 A/H 同日比较；`assemble_model.py` 从财报缓存、公告、研究参数组装快照；`history.py`、`refresh_prices.py` 负责财报历史、行情与评分；`update_daily_market.py` 在 `采集/代码` 中负责每日收盘行情与官方分位延伸。
2. **估值**：`registry.py` 选择行业类，`industry_valuation.py` 生成行业方法与三情景；`forecast.py`、`valuation_engines.py`、`relative_valuation.py` 是共用预测与估值引擎。
3. **诊断**：`diagnostics.py` 计算反向 DCF、银行 DDM、保险 NBV 交叉。这些结果写入快照和「企业估值」的“估值方法与说明”，不再单独占工作表，也不回写主估值。
4. **发布**：`generate_reports.py` 生成研究 Markdown；`build_workbook.py` 生成七表 Excel；`rebuild.py` 是统一入口，读取 `模型/数据/model.json`，重算行情驱动的因子、风险扣分与三情景，生成报告、工作簿并校验一致性。评分链路共 14 个因子，其中 `dividend_quality.py` 用近五个完整年度的相邻年度支付率变化计算稳定性，另核对逐年、平均与累计支付率和连续分红；未达标按最严一档在总分扣 8 分、仍可入选，待核不入选。年度分红历史由 `采集/代码/collect_dividend_history.py` 单独采集，不随每日行情脚本自动重算。

## 日常重建

在仓库根目录运行：

```powershell
# 每交易日收盘更新（行情/分位/ A-H）按模型说明第 4.0 节日更命令执行后，再重建发布物

# 从当前快照重建工作簿、总榜、行业报告和逐公司复核
python -B 模型/代码/shared/rebuild.py --write-snapshot

# 仅需更新筛选或材料输入时
python -B 采集/代码/dashboard_update.py market
python -B 模型/代码/shared/assemble_model.py --snapshot 模型/数据/model.json --output 模型/数据/model.assembled.json
python -B 模型/代码/shared/industry_valuation.py --snapshot 模型/数据/model.assembled.json --output 模型/数据/model.json
python -B 模型/代码/shared/audit.py --snapshot 模型/数据/model.json
python -B 模型/代码/shared/rebuild.py --write-snapshot

# 回归测试
python -B -m unittest discover -s "模型/测试" -v
```

`assemble_model.py` 默认会把 `模型/数据/model.json` 当增量底稿，重建基础财务与预测输入，并保留东方财富辅助字段、估值复核链接及金融企业的既有现金流口径；但输出不含更新后的行业估值与完整诊断，**不要**直接覆盖正式快照，需经 `industry_valuation.py` 统一生成行业估值与诊断后再写回。只改可由快照直接重算的行情、权重或研究参数时，可从 `rebuild.py` 开始，它不会重新生成行业方法、专用预测或交叉诊断。完整口径见[模型说明](../说明/模型说明.md)。

滚动更新行情时不要走 `assemble_model.py`，而按[模型说明第 4.0 节](../说明/模型说明.md#40-每交易日收盘更新)顺序运行 `采集/代码/update_daily_market.py`、`采集/代码/validate_valuation_percentiles_em.py`、`refresh_prices.py`、`cross_listing.py --fetch`、`industry_valuation.py`、`audit.py` 和 `rebuild.py`；`model.priced.json` 只是带当日 asof 的中间稿，完成后删除。

Excel 用 `openpyxl` 直接写静态结果，不需要 Node.js；Python 依赖见根目录 `requirements.txt`。工作簿只保留七张可见工作表：`投资优先级`、`行业估值`、`企业估值`、`红利质量`、`两地定价`、`权重`、`说明`。修改生成逻辑时同步运行测试；数值与排名依赖快照基准日和参数，口径变化时先查[数据说明](../数据/README.md)与[模型说明](../说明/模型说明.md)。

## 估值方法与输入核对

公司代码用于关联证券、报表和权益凭证。估值方法由行业、业务特征及相对估值参数决定。审计统一检查相对估值方法，分部模型只有在 FCFF 中性股权价值非正、替代方法三个情景均为正时才采用 EV/EBITDA。联营矿山的持有方与公告期须匹配，收益与资产不能重复加回。
