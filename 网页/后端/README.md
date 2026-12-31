# Spring 应用

main 中的 Java 应用负责提供静态页面、模型查询和工作簿下载。Updates.java 提供本机更新入口和任务状态查询，仅运行固定的两项 Python 任务。test 中的集成测试使用 MockMvc 和项目快照核对返回结果。前端静态目录来自同级 前端/dist，构建清单位于上一层 pom.xml。在网页目录中执行 `mvn test` 可以单独验证 Java 逻辑。以根目录为工作目录执行时请使用启动脚本切换目录，避免相对地址指向错误的模型。

## 榜单与下载一致性

模型接口先检查因子编号唯一且与定义一一对应，再按有效权重复算基础分，将长期盈利、A/H、回购和龙头加分与总扣分合并，核对封顶后的综合得分。即使名次没有变化，分数不符也会拒绝载入。服务还会检查披露日期顺序、估值区间和价格状态，对合格企业复查市值、每股经营现金流和非金融毛利率。随后核对未舍入得分、证券代码、有效行业排名、研究池名次和名额。本文所说的有效行业排名仅包含合格企业。若名次重复、调换顺序或越过行业名额，接口返回 HTTP 503。

下载工作簿时，服务将模型摘要与 Excel 文档属性中的摘要对照，再确认核对期间模型没有切换。异常时返回 HTTP 503，防止网页和下载文件来自两次不同的估值。缺少文件仍返回 HTTP 404。离线核对可运行 [verify_release.py](../验证/verify_release.py)，它还会逐格检查七张工作表。

## 本机接口

| 请求 | 行为 |
| --- | --- |
| `GET /api/model` | [SnapshotStore](main/java/cn/valuation/SnapshotStore.java) 按文件标识、大小与时间复用校验后的字段白名单和月价。支持 ETag、gzip 和 304 |
| `GET /api/workbook` | [Dashboard](main/java/cn/valuation/Dashboard.java) 返回摘要匹配的工作簿字节 |
| `GET /api/kline/{code}`、`GET /api/ex-rights` | 不复权价量和独立除权参考。文件缺失时返回 204，榜单仍可访问 |
| `POST /api/updates/market`、`POST /api/updates/reports` | [Updates](main/java/cn/valuation/Updates.java) 运行固定任务。财报可带 `force=true` 强制联网核对 |
| `GET /api/updates`、`GET /api/updates/stream` | 查询状态或接收任务进度 |
| `POST /api/updates/cancel?startedAt=...` | 只终止起始时间匹配的任务。进入发布阶段后不可取消 |

写操作检查回环地址、本机 Host、同源 Origin 和 `X-Valuation-Update`。终止与发布通过同一任务文件排他创建来互斥。验证时运行 `mvn test`，使用 `mvn "-Dbench=true" test` 比较相同投影的重算与复用。
