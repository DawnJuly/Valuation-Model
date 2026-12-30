# 可重复验证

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
```

[行情测试](kline.test.mjs) 可直接通过 Node.js 运行。它核对全样本日线与模型月价、五个周期的成交量额守恒、七条均线以及指标计算边界。还会校验除权日可比前收、可见高低点、默认表头和两种排名。浏览器脚本检查表头编辑与保存、横向滑块、财务快照、图表放大与缩放、联动光标、量额和技术指标独立切换，以及行情缺失后的恢复。

Hypothesis 固定生成策略，带边界例和错误注入。缺少本机归档清单时，模型回归跳过归档工作簿检查，仓库不含这些文件。只用仓库追踪的文件可以运行采集测试、属性测试、原始响应全量重放和更新流程检查、规则证明和发布重建核对。重放测试用到仓库内同花顺和东方财富的压缩响应。读取正式缓存时禁止将测试输出写回原缓存。[更新测试](test_updates.py)覆盖收盘时间、任务互斥、发布回滚、两地并发采集、缓存失效、工作簿依赖、任务终止和原件复用。Java 测试使用临时 Python 脚本，浏览器测试拦截两项更新请求，均不会启动真实联网采集。浏览器检查以新的临时会话启动无界面 Chrome，默认访问本机 8765 端口，可通过 VALUATION_URL 改为开发端口。截图与计时日志保存在网页目录下的 .cache，测试结束后正式服务不受影响。

Java 基准在网页目录运行 `mvn "-Dbench=true" test`。没有全局 Maven 时可使用启动脚本已下载的 .cache/apache-maven-3.9.11/bin/mvn.cmd，并将 JAVA_HOME 指向 JDK 17 或 21。

[性能与准确性实测](实测.md) · [修复、属性与反例](回归与反例.md)。测试中会模拟财务失败、公告损坏和无法发布，需以退出码及 unittest 汇总判断测试是否成功。

[发布控制属性](test_release_controls.py) 使用独立的临时目录模拟股数翻倍、更正成本、反向折现无解、全池暂停、季度报告错期及跨年窗口。空研究池也必须正确导出七张表。归档清单与原始报告的历史可得性不能通过单日检验推断。

运行 `python 网页/验证/proofs.py` 检查数学约束，再按[回归与反例](回归与反例.md)复现实例。表头持久化由浏览器检查，数据口径由模型属性测试和工作簿重读分别核验。

## 财报、名单与故障边界

[事实检查](test_facts.py)从[年报分季证据](年报分季证据.csv)读取 49 家 2025 年第四季度原文页码、币种单位及金额，逐家公司核对收入和归母利润。PDF 存在时读取文本层。中国人保的图形表使用人工读数，中国人寿按年报与三季报同口径相减。仓库未携带本地财报 PDF 时，文本层测试会明确跳过，证据表与三表回放仍然执行。

单独运行 `网页/.venv/Scripts/python.exe -X utf8 -B -m unittest discover -s 网页/验证 -p test_facts.py`。全套命令同时覆盖正常换季、股本不变、财报更正、同一控制下合并、会计列报变化、接口超时、空响应、损坏输入、同日修订和名单进出。详见[规则及反例](回归与反例.md)。
