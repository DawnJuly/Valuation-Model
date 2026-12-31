# 浏览器界面

这里是 Vue 3 与 Vite 的构建项目。package-lock.json 锁定组件和图标依赖。先在网页目录启动 Spring，然后在这里运行 `npm ci` 与 `npm run dev`。Vite 仅绑定回环地址，开发时将 /api 请求交给 8765 端口。生产构建运行 `npm run build`，生成 dist 后由 Maven 收入 JAR。修改页面源码后需重新打包才会在 Spring 端口看到修改结果。图标和样式均使用本地打包文件。

## 按功能查代码

| 任务 | 文件与约束 |
| --- | --- |
| 榜单、筛选和自选 | [App.vue](src/App.vue) 持有当前快照和视图。筛选和展示排序不能改变原池名次 |
| 表头与单位 | [columns.js](src/columns.js) 定义指标与格式，[ColumnEditor.vue](src/ColumnEditor.vue) 编辑草稿，保存时剔除无效键 |
| 价格与比较 | [format.js](src/format.js) 统一计算空间和线性刻度。榜单、[详情](src/Detail.vue)与[自选比较](src/Comparison.vue)使用未舍入值，暂停标记优先于残留价格 |
| 评分拆解 | [详情](src/Detail.vue)根据 [format.js](src/format.js) 展示原始加减分。加权与合计在模型和 Spring 分别核对，界面只对展示值舍入 |
| K 线 | [kline.js](src/kline.js) 核对日线和月末价格，聚合周期、均线及技术指标。除权参考仅影响可比前收和涨跌。图表与副图共享可见窗口及光标 |
| 任务 | [Updates.vue](src/Updates.vue) 处理本机更新、进度和终止。提交前运行[浏览器检查](../验证/browser_check.py)验证桌面和移动端 |
