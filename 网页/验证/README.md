# 可重复验证

[现金与利率属性](test_cashflow_properties.py)独立验证同一规则对所有样本生效。查看[模型不变量](../../模型/说明/不变量清单.md)和[网页不变量](不变量审计.md)区分证明、有限枚举和故障构造。运行 web_bench.py 或 progress_check.py 时可通过 VALUATION_JAR 指向隔离构建，避免触碰正在使用的 JAR。

在仓库根目录使用 PowerShell。验证环境与网页运行环境分开，常规浏览不需要安装 Python 扩展。

```powershell
# 新机器只需先准备一次环境，另需安装 Google Chrome
python -m venv 网页/.venv
& 网页/.venv/Scripts/python.exe -m pip install -r 网页/验证/requirements.txt

# 运行回归、属性测试、数学规则和只读性能实验
& 网页/.venv/Scripts/python.exe -X utf8 -B -m unittest discover -s 模型/测试
& 网页/.venv/Scripts/python.exe -X utf8 -B -m unittest discover -s 采集/测试
& 网页/.venv/Scripts/python.exe -X utf8 -B -m unittest discover -s 网页/验证 -v
node --test 网页/验证/kline.test.mjs
& 网页/.venv/Scripts/python.exe -X utf8 -B 网页/验证/proofs.py
& 网页/.venv/Scripts/python.exe -X utf8 -B 网页/验证/verify_release.py
& 网页/.venv/Scripts/python.exe -X utf8 -B 网页/验证/benchmark.py
python -X utf8 -B 模型/代码/shared/audit.py --snapshot 模型/数据/model.json

# 另一个终端已启动网页服务时
& 网页/.venv/Scripts/python.exe -X utf8 -B 网页/验证/browser_check.py
# 使用已打包的 JAR、临时端口和模拟任务测量推送与轮询延迟
& 网页/.venv/Scripts/python.exe -X utf8 -B 网页/验证/progress_check.py

# 后端冷启动、接口、并发、传输字节与内存基准（自动启动临时端口 JAR）
& 网页/.venv/Scripts/python.exe -X utf8 -B 网页/验证/web_bench.py --port 8771 --runs 3 --requests 100 --json 网页/.cache/web_bench_after.json
# 浏览器冷/暖加载与搜索、排序、详情、K 线、刷新交互基准（需已启动服务与 Chrome）
& 网页/.venv/Scripts/python.exe -X utf8 -B 网页/验证/web_interaction_bench.py --url http://127.0.0.1:8765/ --json 网页/.cache/interaction_after.json
```

[行情测试](kline.test.mjs) 可直接通过 Node.js 运行。它核对全样本日线与模型月价、五个周期的成交量额守恒、七条均线以及指标计算边界。还会校验除权日可比前收、可见高低点、默认表头和两种排名。浏览器脚本检查表头编辑与保存、横向滑块、财务快照、图表放大与缩放、联动光标、量额和技术指标独立切换，以及行情缺失后的恢复。

Hypothesis 固定生成策略，带边界例和错误注入。财报 PDF 与行业比较工作簿保存在本机，仓库不随附；缺少本机归档时，模型回归与网页验证直接失败，不跳过。只用仓库追踪的文件可以运行采集测试、属性测试、原始响应全量重放和更新流程检查、规则证明和发布重建核对。重放测试用到仓库内同花顺和东方财富的压缩响应。读取正式缓存时禁止将测试输出写回原缓存。[更新测试](test_updates.py)覆盖收盘时间、任务互斥、发布回滚、两地并发采集、缓存失效、工作簿依赖、任务终止和原件复用。Java 测试使用临时 Python 脚本，浏览器测试拦截两项更新请求，均不会启动真实联网采集。浏览器检查以新的临时会话启动无界面 Chrome，默认访问本机 8765 端口，可通过 VALUATION_URL 改为开发端口。截图与计时日志保存在网页目录下的 .cache，测试结束后正式服务不受影响。

Java 基准在网页目录运行 `mvn "-Dbench=true" test`。没有全局 Maven 时可使用启动脚本已下载的 .cache/apache-maven-3.9.11/bin/mvn.cmd，并将 JAVA_HOME 指向 JDK 17 或 21。

[web_bench.py](web_bench.py) 用 `--jvm-arg` 与 `--app-arg` 复现启动参数（例如 `--jvm-arg=-XX:+UseSerialGC`、`--jvm-arg=-Dspring.aot.enabled=true`、`--jvm-arg=-Dspring.main.lazy-initialization=true`、`--jvm-arg=-XX:SharedArchiveFile=...`），输出冷启动、就绪后首个模型请求、各接口中位与 P95、1,280 次模型并发、压缩后线字节与进程内存。`web_interaction_bench.py` 用无界面 Chrome 分别记录冷加载、暖重载和事件到 DOM 与下一帧的延迟，结果含 FCP、LCP、长任务与资源字节。两项脚本只读，不改模型、工作簿或采集缓存；同一快照下的对照结果见[实测](实测.md)。

[性能与准确性实测](实测.md) · [修复、属性与反例](回归与反例.md)。测试中会模拟财务失败、公告损坏和无法发布，需以退出码及 unittest 汇总判断测试是否成功。

[发布控制属性](test_release_controls.py) 使用独立的临时目录模拟股数翻倍、更正成本、反向折现无解、全池暂停、季度报告错期及跨年窗口。空研究池也必须正确导出七张表。归档清单与原始报告的历史可得性不能通过单日检验推断。

运行 `python 网页/验证/proofs.py` 检查数学约束，再按[回归与反例](回归与反例.md)复现实例。表头持久化由浏览器检查，数据口径由模型属性测试和工作簿重读分别核验。

## 财报、名单与故障边界

[事实检查](test_facts.py)从[年报分季证据](年报分季证据.csv)读取样本公司 2025 年第四季度原文页码、币种单位及金额，逐家公司核对收入和归母利润。读取本地财报 PDF 文本层；缺少 PDF 时测试失败，不跳过。证据表与三表回放始终执行。

单独运行 `网页/.venv/Scripts/python.exe -X utf8 -B -m unittest discover -s 网页/验证 -p test_facts.py`。全套命令同时覆盖正常换季、股本不变、财报更正、同一控制下合并、会计列报变化、接口超时、空响应、损坏输入、同日修订和名单进出。详见[规则及反例](回归与反例.md)。
