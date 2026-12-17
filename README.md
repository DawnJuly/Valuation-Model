# A 股估值与三年价格预测

财务估值和三年市场价格预测使用两个不同的评价口径。工作簿中的「企业估值」给出压力、中性和修复情景，「三年价格预测」列出预测起点、后复权基数和 36 个月目标。原始公告、本地财报与三表缓存沿用原目录。

| 资料 | 入口 |
| --- | --- |
| 投资工作簿 | [投资优先级与估值模型.xlsx](投资优先级与估值模型.xlsx) |
| 投资排名与估值 | [总榜](投资优先级汇总.md) · [行业分析](sub-industries/护城河与估值分析.md) |
| 39 个赛道的估值设计、依据与误差 | [三年预测检验](share-finance/投资模型/说明/三年预测检验.md) |
| 逐笔回放、当前预测与行情 | [回测](share-finance/投资模型/数据/三年价格回测.csv) · [预测](share-finance/投资模型/数据/三年价格预测.csv) · [后复权收盘](share-finance/投资模型/数据/腾讯后复权月收盘.csv) |
| 模型定义 | [模型说明](share-finance/投资模型/说明/模型说明.md) · [数据字典](share-finance/投资模型/说明/数据字典.md) |
| 采集与归档 | [归档目录](财报归档/README.md) · [公告清单](采集清单.csv) · [采集程序](share-finance/财报采集/代码/) |

工作簿中仅少数公司使用的行业专用参数默认隐藏，并在「行业估值」「企业估值」「财务指标」右侧「专项备注」按公司汇总；取消隐藏可查看和编辑原列。扩展因子 1–8 默认权重为 0，对应列一并隐藏。详见[模型说明](share-finance/投资模型/说明/模型说明.md#表格布局)。

## 复算

在仓库根目录运行。三年预测直接读取已存行情；添加 `--fetch` 可按估值快照日期重新获取腾讯后复权数据。行业研究按六个业务组维护，各公司仍通过行业注册表选择原有估值规则。

```powershell
python -m pip install -r "share-finance/投资模型/requirements.txt"
python -B "share-finance/投资模型/代码/three_year_prices.py"
python -B "share-finance/投资模型/代码/rebuild.py"
python -B -m unittest discover -s "share-finance/投资模型/测试"
python -B -m unittest discover -s "share-finance/财报采集/测试"
```

重建工作簿需要 Node.js 和 `@oai/artifact-tool`。可用 `--node-bin` 和 `--node-modules` 指定安装位置。`industry_valuation.py` 从财务输入重算估值，`rebuild.py` 从快照发布 Excel 和 Markdown。原有经核验的估值快照、研究输入和行业财务对比表均可在原目录查阅。
