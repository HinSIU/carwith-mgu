# Projection App

OAP 应用 ID：`carwith_projection`，当前版本：`0.5.0`。

当前实现：

- 最小 OAP 入口 `src/app.js`，使用 MGU Store 生成的 `oap-sdk`；
- ID7 RHMI 页面 `src/wireless.xml`：标题、版本/安装状态、提示、作者和仓库信息；
- `build.py` 生成扁平 OAP 包，由 `tools/build-release.py` 打包为 `carwith_projection@<version>.tgz`；
- `platform/manifest.json` 与 `platform/permissions.json` 使用 OAP 平台接口清单；
- 不包含 `node_modules/oap-sdk`，由车机 MGU Store 从原厂 donor 生成；
- 应用本身不接管连接/投屏；连接由 `carwith-receiver` 服务自动完成，中控画面由原厂 CarLife 显示桥接呈现；
- catalog 中应用条目声明 `requires: {"carwith-receiver": "<version>"}`，在 MGU Store 中只点击 `CarWith Bridge` 安装/更新时会自动安装或更新接收器依赖。

后续工作：

1. 连接控制页：模式选择、手机列表、连接/取消/断开；
2. 导航调试页：显示 `NavState`；
3. 调试设置页：抓包开关、日志位置、诊断导出；
4. WLAN Direct 模式和后续仪表/HUD 渲染的状态集成。
