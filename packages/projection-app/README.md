# Projection App

OAP 应用 ID：`carwith_projection`，当前版本 `0.1.1`。

第一阶段当前实现：

- 最小 OAP 入口 `src/app.js`，使用 MGU Store 生成的 `oap-sdk`；
- ID7 RHMI 页面 `src/wireless.xml`：标题、安装状态、提示、作者和仓库信息；
- `build.py` 生成扁平 OAP 包，供 `tools/build-release.py` 打成 `carwith_projection@<version>.tgz`；
- `platform/manifest.json` 与 `platform/permissions.json` 来自 OAP 平台接口清单；
- 应用包不包含 `node_modules/oap-sdk`，由车机 MGU Store 从原厂 donor 生成。

后续工作：

1. 连接控制页：模式选择、手机列表、连接/取消/断开；
2. 导航调试页：显示 `NavState`；
3. 调试设置页：抓包开关、日志位置、清理会话；
4. 中控显示后端选型完成后的投屏集成。
