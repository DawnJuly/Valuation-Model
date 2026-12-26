# 可重复验证

在仓库根目录使用 PowerShell。验证环境与网页运行环境分开，常规浏览不需要安装 Python 扩展。当前机器已在 网页/.venv 下安装验证工具。

```powershell
# 新机器只需先准备一次环境，另需安装 Google Chrome
python -m venv 网页/.venv
& 网页/.venv/Scripts/python.exe -m pip install -r 网页/验证/requirements.txt

# 现有项目回归、新增属性、数学规则和只读性能实验
& 网页/.venv/Scripts/python.exe -X utf8 -B -m unittest discover -s 模型/测试
& 网页/.venv/Scripts/python.exe -X utf8 -B -m unittest discover -s 采集/测试
& 网页/.venv/Scripts/python.exe -X utf8 -B -m unittest discover -s 网页/验证 -v
& 网页/.venv/Scripts/python.exe -X utf8 -B 网页/验证/proofs.py
& 网页/.venv/Scripts/python.exe -X utf8 -B 网页/验证/verify_release.py
& 网页/.venv/Scripts/python.exe -X utf8 -B 网页/验证/benchmark.py
python -X utf8 -B 模型/代码/shared/audit.py --snapshot 模型/数据/model.json

# 另一个终端已启动网页服务时
& 网页/.venv/Scripts/python.exe -X utf8 -B 网页/验证/browser_check.py
```

Hypothesis 固定生成策略，带边界例和错误注入。模型回归中的归档完整性测试需要本机财报清单和 Excel 底稿，仓库不含这些文件。只用仓库追踪的文件可以运行采集测试、61 条属性测试、2 项原始响应全量重放、规则证明和发布重建核对。重放测试用到仓库内同花顺和东方财富的压缩响应。读取正式缓存时禁止将测试输出写回原缓存。浏览器检查以新的临时会话启动无界面 Chrome，默认访问本机 8765 端口，可通过 VALUATION_URL 改为开发端口。截图与计时日志保存在网页目录下的 .cache，测试结束后正式服务不受影响。

Java 基准在网页目录运行 `mvn "-Dbench=true" test`。没有全局 Maven 时可使用启动脚本已下载的 .cache/apache-maven-3.9.11/bin/mvn.cmd，并将 JAVA_HOME 指向 JDK 17 或 21。

[性能与准确性实测](实测.md) · [修复、属性与反例](回归与反例.md)。测试中会模拟财务失败、公告损坏和无法发布，需以退出码及 unittest 汇总判断测试是否成功。
