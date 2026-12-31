# Projection App

OAP 应用 ID：`carwith_projection`，当前版本：`0.10.7`。

当前实现：

- 五页中文 ID7 RHMI 原生界面（`build.py` 生成 `application.xml` 与 `uiDescription.json`，`src/wireless.xml` 为生成结果的源文件副本）：
  - `CarWith 连接`：状态、手动连接/取消/断开、Wi-Fi 设置、手机调试与显示设置入口；
  - `Wi-Fi 设置`：Wi-Fi 开关、允许 5 GHz、扫描、网络列表、忘记已保存网络入口；
  - `忘记已保存网络`：已保存网络列表，点击即忘记并显示结果；
  - `手机调试`：调试接口开关、端口修改、访问地址、访问地址二维码、只读接口说明；
  - `显示设置`：`中央媒体区` 与 `扩展区` 两个开关（统一控制 `panel` 区域：顶部 xView + BC 功能卡）；`xView 垂直位置` 进入 iDrive 旋钮调整模式（左旋降低、右旋升高，每次 8px，8–120，默认 22），`xView 精确输入` 通过系统输入键盘直接输入。
- `src/app.js`：初始化即通过 `/run/carwith-ui.sock` 开始状态轮询（不依赖页面 visible 事件，修复界面停在“未连接”）；普通页面 1 秒刷新，旋钮调整期间降到 300ms，页面全部隐藏停止轮询；调整页隐藏时自动发送 `xview-adjust {on:false}`；无自绘、无动画、无图片资源；Wi-Fi 命令超时 10 秒；仅调试页可见时更新二维码。
- `src/ui_model.js`：纯视图状态模型（中文文案、按钮状态、列表行、端口/密码校验），可在 Node 离线测试。
- `src/speller.js`：调用 ID7 系统输入键盘（Wi-Fi 密码、调试端口）。
- `src/qr_png.js` + `src/qrcodegen.js`：调试接口开启时离线生成访问地址二维码 PNG，通过 RHMI ResourceBundle 显示到 `debugQr` 图片控件；关闭/断开时清理临时文件与资源句柄。qrcodegen 为 Project Nayuki（MIT），许可头保留在文件内。
- `v0.8.1` 启动容错：只加载入口状态资源，子页首次打开再 `updateResources`；RHMI 初始化失败仍调用 `initialized()`，避免 OAP 管理器重启循环。
- `v0.8.2` 修复入口打开时序：`entryPointExecute` 在入口 UUID 或 RHMI 就绪前到达时记录待打开请求，初始化完成后自动打开入口页；二维码图片控件初始可见性与原生模板一致，调试开启且有地址时才显示。
- `v0.8.3` 修复应用生命周期（根因：oap-sdk 24.10 不会调用自定义 `initializeApp()`）：改为监听 `this.on('initialized', ...)`，在回调中初始化 RHMI、`entry.init()`、`mapEntryState(entryUuid, mainState)`、`entry.setAvailability('ENABLED')`，再 `registerActive()` / `initialized()` 并打开入口页（对 `INVALID_UUID` 重试）；页面隐藏后上报 inactive；入口 `bookmarkable: true`、包声明 `oap-sdk 24.10.2` 并提高内存/CPU 限额。
- 不直接访问 root 文件：Wi-Fi 控制、手动连接与调试接口由 `carwith-receiver` 的 `carwith-ui.service` 转发/管理。
- 不包含 `node_modules/oap-sdk`，由车机 MGU Store 从原厂 donor 生成；
- 应用本身不接管投屏；中控画面由原厂 CarLife 显示桥接呈现；
- catalog 中应用条目声明 `requires: {"carwith-receiver": "<version>"}`，在 MGU Store 中只点击 `CarWith Bridge` 安装/更新时会自动安装或更新接收器依赖。

设计、接口与实车验证说明：[docs/app-ui-design.md](../../docs/app-ui-design.md)、[docs/v0.7.0-app-ui.md](../../docs/v0.7.0-app-ui.md)、[docs/v0.8.0-bc-web.md](../../docs/v0.8.0-bc-web.md)。

后续工作：

1. 实车验证五页界面、系统输入键盘、`mgu-uplink` 转发、手动连接、调试 API 与显示区域开关；
2. 根据实车反馈修正布局/文案/错误提示；
3. 导航调试页等支撑界面按需完善。
