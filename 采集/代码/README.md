# 采集程序

看板使用 [dashboard_update.py](dashboard_update.py)。它先按[正式清单](../数据/采集清单.csv)和[港股清单](../数据/港股采集清单.csv)扫描财报目录，再在独立目录核对公告与内容。两地公告查询并行运行，分别核对完成后才生成目录说明。手动命令与看板共用公告、三表和工作簿实现。

看板调用 batch_finance.py 时传递 `--incremental`。公司范围与公告索引吻合时，按上次成功检索日回看三天，距离完整检索达到七日、索引缺失或范围变化时复查全部历史。巨潮与上交所的缺口补查保留，更正公告会触发相应公司及年度的三表核对。披露窗口与宽限期强制刷新，其他记录遵循七天缓存时限。仅复用公告身份、内容摘要和公司报告期核验均通过的文件。公司年度、逐年同比和行业工作簿分别比较模板、输入与成品摘要。无需导出时不启动 Node。清除本地索引会触发重验，不影响已归档原件。

从 batch_finance.py 启动批量采集。只需核查一个环节时，可按下表找到公告匹配、三表下载或工作簿生成程序。公告与表格分别保留来源，便于判断缺失发生在哪一步。

| 文件 | 功能 |
| --- | --- |
| [dashboard_update.py](dashboard_update.py) | 本地看板的一键行情和财报入口，独立目录采集与核验，发布失败自动尝试回滚 |
| [collect_kline.py](collect_kline.py) | 按估值日核对不复权日线、成交量与成交额，调用除权参考采集 |
| [ex_rights.py](ex_rights.py) | 核对证券、除权日和两组系数，逐股输出可比前收依据。缺失不会改写价格或阻止其他公司展示 |
| [batch_finance.py](batch_finance.py) | 批量采集入口，调度公告、财务数据和 Excel 构建 |
| [batch_reports.py](batch_reports.py) | 检索巨潮及交易所公告，匹配报告期，识别更正披露并保存 PDF 与公告索引 |
| [pdf_validation.py](pdf_validation.py) | 校验 PDF 结构及内容：页数、公司名称/证券代码、报告期；区分 verified、unverified、mismatch、invalid |
| [ashare_finance.py](ashare_finance.py) | 以同花顺三张财务报表为金额主源，获取东方财富数据做独立核验并输出年度 CSV；执行缺失报表阻断与白名单审计 |
| [ths_valuation_percentiles.py](ths_valuation_percentiles.py) | 逐公司请求同花顺F10官方估值走势接口，保存PE TTM与PB原始响应，校验日期、倍数和quantile后输出规范化分位快照 |
| [validate_valuation_percentiles_em.py](validate_valuation_percentiles_em.py) | 读取东方财富PE TTM、PB的日度历史，在可得区间内独立计算辅助分位。同花顺缺少当日 PE 时可用经核验的东财同日 PE 补缺，十年 PE 分位留空 |
| [update_daily_market.py](update_daily_market.py) | 每交易日收盘更新：同花顺当日收盘为主（腾讯备选、东财/新浪核验）、腾讯日线补缺、分红与股本、同花顺官方估值走势与 PB 分位延伸，原子写回行情和官方分位快照 |
| [collect_dividend_history.py](collect_dividend_history.py) | 采集最近五个完整年度的实施现金分红与同花顺归母净利润，计算逐年支付率、平均支付率、累计支付率、五年累计现金分红、连续分红年数与待核原因，按最严一档扣分所需字段写入行情快照的 `dividend_history`；保留原有行情、TTM 分红字段 |
| [batch_workbooks.mjs](batch_workbooks.mjs) | 构建逐年同比、年内环比和行业比较工作簿；三张原始明细表保留全部字段，缺中文映射时以同花顺字段代码标识；在“数据核验”页说明同花顺金额主源、东方财富仅核验的口径 |
| [batch_xlsx.py](batch_xlsx.py) | 工作簿发布、结构及链接处理辅助程序 |
| [archive_readmes.py](archive_readmes.py) | 默认汇总清单，`--detailed` 另生成行业目录、公司目录、年度目录、历史披露稿及财务核验目录说明 |
| [build_missing_whitelist.py](build_missing_whitelist.py) | 依据正式采集清单、上市前报告补查表与缺资产负债表补查表，重建缺失报表白名单及逐期依据；仅整理已审核的例外，不补造数据 |

从[采集说明](../README.md)取得批量命令、依赖和工作流程。缓存默认保存在[采集缓存](../数据/采集缓存/README.md)，`batch_finance.py` 默认输出到[财报](../../财报/README.md)并同步正式采集清单；局部补查只允许写入独立目录。调整采集逻辑后运行[采集测试](../测试/README.md)。

归档采用“行业—公司—年份”布局：同一家公司同一年度的 A 股与港交所报告放在 `财报/{行业}/{6位代码+公司名}/{年份}/`，A 股定期报告名为 `一季报.pdf`、`中报.pdf`、`三季报.pdf`、`年报.pdf`，港交所定期报告前加“港交所”，业绩公告为 `港交所{报告类型}业绩公告.pdf`、个别 A 股转版为 `港交所{报告类型}业绩报告.pdf`；季度经营数据、比较数据线索和招股说明书单独标注为补充资料。年内环比留在年度目录，公司 `逐年财务同比.xlsx` 放在公司目录、行业 `行业财务对比.xlsx` 放在行业目录。`batch_reports.py` 复用旧稿时兼容新布局与早期“公司-年份”布局，`--reuse-root` 可指向旧归档根目录。

港股定期报告与业绩公告逐份登记在[港股采集清单](../数据/港股采集清单.csv)，未归档期间的原因记录在[港股报告可得性矩阵](../数据/港股报告可得性矩阵.csv)。`archive_readmes.py --detailed` 会读取港股清单，在年度说明中同时列出定期报告与业绩公告的披露日期、文档类型和本地原件链接；清单缺失时按文件名推断文档类型。

港股补充采集使用独立的 [hk_reports](hk_reports/README.md) 流程：抓取并筛选港交所 2016–2026 年公告标题、下载校验 PDF、生成[港股采集清单](../数据/港股采集清单.csv)与可得性矩阵，再重生成归档说明；该流程与 `batch_finance.py` 的 A 股采集互不改写。

报表金额始终以同花顺为准。东方财富只用于逐科目独立核验，差异、仅单边有值或币种待核对只写入核验记录，不覆盖金额，也不补足同花顺缺失的报表。已到期报告期缺少三表时，财务采集默认以状态码 `3` 阻止发布；仅在[报表缺失白名单](../数据/报表缺失白名单.csv)逐项登记且覆盖全部缺失报表时放行。白名单审计由 `ashare_finance.py` 完成，`batch_finance.py` 通过 `--missing-whitelist` 传递路径并在状态码 `3` 时停止写出清单、核验 CSV 和工作簿。

## 同日核验与分项归集

[collect_market_checks.py](collect_market_checks.py) 提供同花顺生效股本采集，收盘更新在估值续算前调用。独立核验复用同批股本证据，分批读取东方财富总股本、市值、PE、PB 和已披露报告期。[collect_leaders.py](collect_leaders.py) 按[同花顺 F10 行业对比](../数据/采集缓存/leaders/README.md)的可见成员比较累计扣非净利润。任一企业披露年报或中报后，全池取上一期年报或中报的扣非净利润。分派历史使用 [collect_dividend_history.py](collect_dividend_history.py) 与实施公告核对。建议通过 [dashboard_update.py](dashboard_update.py) 运行，暂存区通过检查后才替换正式文件。

## 日常数据核对

在项目根目录执行 `python -B 采集/代码/dashboard_update.py market`。该命令在独立目录作业，收盘行情、财务、风险公告、分红与筛选结果通过检查才替换正式文件。发生异常按反序恢复，模型最后替换。

- [collect_facts.py](collect_facts.py) 分公司获取同花顺 F10 累计与单季度数据，同期东方财富辅助指标及巨潮公告。报告期、指标或更正公告触发三表采集。指定行情日与 `--statements` 可强制查询全部三表。公告查询重叠两天，按编号去重。
- [dividend_events.py](dividend_events.py) 读取同花顺实施记录。[collect_dividend_history.py](collect_dividend_history.py) 对照东方财富与巨潮，年报披露日缺失时使用次年 4 月 30 日，无法形成五年窗口时返回空窗口。
- [archive_dividends.py](archive_dividends.py) 单独核对滚动模型起点前的分派。可在根目录用 Python 直接运行。专项证据和股改对价另列，输出 [历史分派](../数据/采集缓存/dividends/历史分派.csv)。
- PE 请求分别记录连接和读取超时，单次限时分别为 5 秒和 12 秒，最多三次。仅全部尝试超时才标为超时缺失。格式错、证券错和矛盾响应不能降级为普通空值。日线优先使用同花顺成交量额，新浪同日收盘相符后可补齐，仍要核对成交股数和最高最低价范围。
- 独立核对按批检查证券、交易日、分页和总记录数。连接失败、超时或 HTTP 502、503、504 时至多请求三次。限流、证书错误、分页或解析异常直接报告。同一期财报按截止日内的披露日期选择，日期相同而利润冲突、或同一生效日的总股本冲突时，暂停对应公司的估值。
- [并发请求](../../模型/代码/shared/market_batch.py)限制同时工作的线程数与请求间隔，在途队列最多容纳两批任务。按输入顺序取回结果，避免较快的响应与其他公司错配。
