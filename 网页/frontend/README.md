# 浏览器界面

这里是 Vue 3 与 Vite 的构建项目。package-lock.json 锁定组件和图标依赖。先在网页目录启动 Spring，然后在这里运行 `npm ci` 与 `npm run dev`。Vite 仅绑定回环地址，开发时将 /api 请求交给 8765 端口。生产构建运行 `npm run build`，生成 dist 后由 Maven 收入 JAR。修改页面源码后需重新打包才会在 Spring 端口看到新版。图标和样式均使用本地打包文件。
