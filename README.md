# CarWith MGU Bridge

独立实现的 BMW MGU / iDrive 7 CarWith 无线接收、仪表盘重绘与手机调试项目。项目采用 **GPL-3.0-only**，不修改原 `mgu-carlife-plus` 源码树，不修改原厂固件或原厂二进制文件。

- 当前开发版本：**v0.10.3-dev**（预发布，不进入 MGU Store catalog）
- Release：<https://github.com/HinSIU/carwith-mgu/releases/tag/v0.10.3-dev>
- MGU Store 目录：<https://github.com/HinSIU/carwith-mgu/releases/tag/catalog>
- 离线 U 盘包：`dist/carwith-mgu-usb-0.10.3.zip`（8,929,203 字节，SHA256 `b4e2b15fdabf42ed43bc0afb1c67c7370980237d9294a6467bb3108c7378ab1c`）

---

## 1. 项目简介

### 1.1 目标环境

| 项目 | 基线 |
|---|---|
| 车型 / 车机 | 2023 BMW G32 630GT，MGU / iDrive 7 |
| 固件 | `P18_23w44.2-1-3` |
| 手机 | 小米 CarWith `4.0.25-20261125` / CarLife+ `8.8.5` |
| 车机运行时 | Node.js 8.16.2（ES2017）、`mgu-python` 3.12 标准库 |

### 1.2 基本原理

核心思路是**“数据在 MGU 本地采集、重绘和桥接，不把 CarLife 视频流直接投到仪表盘/HUD”**。车机通过手机热点连接 CarWith，Receiver 的常驻服务完成协议会话、数据显示、仪表盘绘制和调试，CarWith Bridge OAP 应用只提供控制界面。

```text
手机 CarWith / CarLife+
        │  手机热点（mgu-uplink，WLAN Direct 当前暂停）
        ▼
CarWith Receiver（root 工具组件，systemd 常驻服务）
  ├─ carwith-netd        网络/热点状态与配置
  ├─ carwith-navd        导航状态（/run/carwith/nav.json）
  ├─ carwith-transport   AF_PACKET 发现 CarlifeHost → CarLife 7 通道握手
  │                      → 接收视频/音频/控制/触摸/按键 → 中控投屏桥接
  │                      → 解析媒体 0x10035/0x10036（歌名/歌手/封面/歌词/进度）
  │                      → 解析导航 0x10030/0x10026
  ├─ carwith-mediasource 自动切换已连接手机的蓝牙媒体源
  ├─ carwith-vehicle     SOME/IP 车辆信号 + 只读 TASU/UDS
  │                      → 胎压/温度/油耗/里程/加速度/功率/扭矩/涡轮压力、单位设置
  ├─ carwith-cluster     读取媒体/歌词/车辆数据 → 经 cluster-render 本地绘制
  │                      → 仪表盘 map（中央媒体+单行歌词+进度）与 panel（日期+海拔、BC 三页）
  └─ carwith-ui          控制/状态桥（/run/carwith-ui.sock）
                         只读调试 HTTP/Web 页面与数据包（自动开启，默认 8787）
        │
        ├─ cluster-render（独立工具组件，Store 依赖自动安装）
        │    通过 /dev/shm/cluster-render/render.sock 绘制图层到仪表盘/HUD
        │
        └─ CarWith Bridge（OAP 应用，应用 UID，仅界面）
             四页中文 RHMI 原生界面：CarWith 连接 / Wi-Fi 设置 /
             忘记已保存网络 / 手机调试（含访问地址二维码）
```

- **Receiver（`carwith-receiver`，`kind: tool`）**：root 工具组件，包含 `carwith-netd`、`carwith-navd`、`carwith-vehicle`、`carwith-ui`、`carwith-transport`、`carwith-mediasource`、`carwith-cluster` 七个 systemd 服务；负责后台数据采集、显示适配层 drop-in、仪表盘渲染和调试服务。**即使不打开 Bridge 界面，CarWith 连接和仪表盘重绘也会工作。**
- **Bridge（`carwith_projection`，`kind: app`）**：非 root 的 OAP 界面壳，只负责四页控制/状态界面、系统输入键盘和调试地址二维码，不参与仪表盘绘制。
- **一次点击安装**：Bridge 的 `requires` 声明 Receiver，MGU Store 中只需点击 **CarWith Bridge**，会自动安装/更新 Receiver 及 `mgu-python`、`mgu-deploy`、`cluster-render` 依赖；安装/更新不再自动重启车机，由用户按 Store 提示手动重启生效。
- **不修改原厂固件/二进制**：通过 MGU Store 组件、systemd 服务、显示适配层 drop-in（`carlife.service` 加载 `factory-bridge.so`）、SOME/IP 订阅、只读 TASU/UDS 和 `cluster-render` 图层接口工作。

### 1.3 主要功能

1. **手机热点无线连接 CarWith**：默认 `phone_hotspot` 模式，自动发现并连接手机 CarLife 服务；支持手动连接/取消/断开并暂停自动连接。
2. **中控投屏与音频**：显示桥接适配层在原厂中控 CarLife 界面显示 CarWith 画面；自动切换蓝牙媒体源（`v0.10.0` 修复桥接 `route=4` 报告导致停止重试、CarWith 手机名后备匹配、持续重试至菜单确认）；手机断连或视频流停止 12 秒后看门狗自动清理会话。
3. **xView、导航 ETA 与中央媒体**：xView 改为底部中央极简单行样式：`[海拔图标] 45 m | [指南针图标] 南 184°`（28px 主读数、细线图标、渐隐细分隔线、Comfort 橙指针，无底卡；应用可微调垂直位置 520–642）；顶部新增导航 ETA：`[旗帜图标] 12.4 km [时钟图标] 14:35 80 min`（主读数 22px、单位/剩余时长 14px 蓝灰、无竖线，应用可微调垂直位置 8–120，无导航数据自动隐藏）；中央媒体封面模糊背景、无边框仅阴影封面、标题/歌手/专辑、居中可拆分两行单句歌词（不联网）、光效无圆点进度条与大号时间、播放时跳动/暂停静止的均衡条。
4. **右侧多功能 BC 三页卡片**：`BC1 车辆状态`、`BC2 油耗里程`、`BC3 性能数据`（加大 G-force 仪表、Max G、功率、扭矩、涡轮压力）；无页点指示；方向盘左侧 BC 按键短按三页循环，不自动切页；快速数据 200ms/120ms 刷新。
5. **单位跟随车机设置**：温度、压力、里程、油耗、功率、扭矩全部按车机单位设置换算显示；涡轮压力按 `0.01 bar × raw` 解码。
6. **MGU 应用界面**：五页中文 ID7 RHMI 界面（CarWith 连接 / Wi-Fi 设置 / 忘记已保存网络 / 手机调试 / 显示设置），支持系统输入键盘、Wi-Fi 扫描/连接/忘记网络，以及开关中央媒体区与统一的扩展区（`panel`：顶部 xView + BC 功能卡），并可分别微调 xView / ETA 垂直位置。
7. **手机调试能力**：只读调试 HTTP API + 中文 Web 页面（实时状态、调试数据、最近日志、`carwith-debug-*.tgz` 数据包下载），应用内显示访问地址二维码；状态落盘 `/run/carwith/debug-api.json`，显示开关镜像 `/run/carwith/display.json`。
8. **诊断与工具**：`carwith-netd` 每 60 秒自动生成诊断包；`carwith-ui` 后台自动重扫/重连已保存手机热点；仓库提供协议解析、抓包回放、脱敏、离线测试和自动发布工具。

---

## 2. 展示设计

仪表盘展示以原厂 iDrive 7 / 1920×720 仪表为基准叠加显示，当前版本包含中央媒体展示（`map` target）、顶部日期/海拔与右侧三页多功能 BC 卡片（`panel` target）。

### 2.1 多功能 BC 三页卡片（v0.10.0 当前设计）

![多功能 BC 三页 v0.10.0 渲染设计图](docs/bc-v0.10-cards-design.png)

> v0.10.0 实际渲染：字号放大、删除页点、蓄电池电压/电量上下垂直布局（中心水平对齐）、G-force 仪表半径 78、`Max G` 移至仪表上方、涡轮压力 `×0.01 bar`；历史设计稿见 `docs/bc-three-cards-design.png`。

- 右侧 `panel` target（slot `0x203`，`392×338 @ 1268,186`，全透明/无边框/无标题行），方向盘左侧 BC 按键短按按 **BC1 → BC2 → BC3 → BC1** 循环切换；`v0.10.0` 删除底部页点指示并整体放大文字/数值、调整内容位置；取消自动切页，三页均静态、无动态光效，仅数据或页面变化时重绘。
- **BC1 · 车辆状态**：
  - 上方胎压/俯视车辆区加大：`car_schematic.js` 俯视车辆图放大到 `112×224`，轮胎条同步加大并位于前/后轴位置；四轮胎压/胎温文本与对应轮胎条垂直对齐；
  - 下方压缩为紧凑四列：`蓄电池`（电压在上、电量在下垂直排列，`V` 与 `%` 作为独立小号灰蓝单位，数值为白色粗体，两行整体中心与温度数值中心水平对齐）、`水温`、`机油`、`变速箱`（只显示温度数值，无状态小字）；标签与数值间距收紧，为上方俯视车辆图让出高度。
- **BC2 · 油耗里程**：
  - 2×2 布局：`行程里程`、`总里程`、`瞬时油耗`、`行程平均油耗`，油耗项带进度条；无小字副标题。
- **BC3 · 性能数据**：
  - 加大圆形 G-force 仪表（半径 78，同心圆 + 十字轴 + 刻度 + 当前点/轨迹点），左右外移 `纵向 G`、`横向 G` 仅显示带符号数值（无单位）；
  - 仪表下方胶囊显示 `Max G 0.62`（车机实时 G 值计算的最近 60 秒滚动最大值）；
  - 底部三列：`功率`、`扭矩`、`涡轮压力`，各带进度条；负功率/扭矩按 0 显示。
- **单位跟随车机设置**：温度 `°C/°F`、压力 `bar/psi/kPa`、里程 `km/mi`、油耗 `L/100km / MPG (US) / MPG UK / km/L`、功率 `kW/PS/hp`、扭矩 `N·m/lb-ft` 自动换算；G 值 / Max G 无单位，蓄电池固定 `V`/`%`；单位信号变化后自动重绘。
- 详细数据来源、单位解码和验证要点：[docs/v0.9.0-bc3cards.md](docs/v0.9.0-bc3cards.md)。

### 2.2 仪表盘中央媒体与顶部 xView

![v0.10.0 仪表盘整体预览（中央媒体 + 顶部 xView + BC3）](docs/cluster-v0.10-preview.png)

![v0.10.0 中央媒体区渲染设计图（1088×480）](docs/media-v0.10-design.png)

![中央媒体展示独立图层历史布局](docs/idrive7-media-display.png)

- 中央屏替换 `map` target（slot `0x100`，1088×480 @ 416,120）：封面放大模糊背景（`v0.8.3` 扩大为几乎铺满媒体区域并柔和羽化）、侧置封面、标题/歌手/专辑、单行歌词（`v0.9.1` 起只高亮显示 CarLife 最新推送的一句，不联网、不显示第二行）、底部进度条（深色底轨 + 明亮填充/圆点/时间小图层）、均衡条独立小图层；`v0.9.1` 已移除封面右侧两个静态音乐符号，`v0.9.2` 移除无封面占位音符；媒体不活跃时隐藏并释放原厂中央区域。
- xView（`panel` target，默认 `480×78 @ 720,600` 底部中央）：透明无底卡极简单行样式，`[细线海拔图标] 45 m | [细线指南针] 南 184°`（海拔缺失 `--`、航向缺失 `方向 --`）；28px 白色主读数、渐隐细分隔线、Comfort 橙指针；垂直位置可在应用显示设置输入 520–642 微调；海拔来自 `GPSData.GPSPositionExtendedCAN.statusHeightGPSCAN`（`Positioning` 后备），航向来自 `statusHeadingGPSCAN`（`currentLocation.heading` 后备）。
- 顶部导航 ETA（`panel` target，默认 `480×78 @ 720,22` 顶部中央）：`[细线旗帜] 12.4 km [细线时钟] 14:35 80 min`，主读数 22px、单位与剩余时长 14px 蓝灰、无竖线；数据来自 `nav.json`（`remainingDistanceMeters` / `remainingTimeSeconds` / `etaEpochSeconds`），导航未激活或缺少剩余数据时整层隐藏；垂直位置可在应用显示设置输入 8–120 微调。
- 布局源自 `v0.6.0` 设计确认稿；设计说明见 [docs/idrive7-cluster-design.md](docs/idrive7-cluster-design.md)，历史 SVG 源文件见 `docs/idrive7-*.svg`（旧两页 BC 已由 v0.9.0 三页设计替代）。

### 2.3 中央媒体 Apple 风格极简玻璃质感方案（方案 C 已实现）

![中央媒体 Apple 风格极简玻璃质感方案](docs/media-apple-glass-design.png)

- v0.9.2 设计图对比了：当前亮青渐变+脉冲光环圆点；方案 A · 极简玻璃；方案 B · 通透玻璃板；**方案 C · 克制无圆点**（v0.9.3 实现，v0.10.0 继续演进）。
- **v0.10.0 中央媒体**：封面取消所有描边/缝线/高光弧，仅保留多层柔和阴影；进度条改为 6px 深色玻璃胶囊底轨 + 纯白→浅冰灰蓝渐变亮芯 + 柔和泛光（无圆点/无滑块），时间标签放大到 16px；歌名/歌手/专辑行距加大；背景上下羽化 64px、左右 52px；均衡条播放时跳动、暂停时静止；超长单句歌词居中自动拆分为两行。详见 [docs/v0.10.0-fixes.md](docs/v0.10.0-fixes.md)。

### 2.4 顶部 xView 图标与文字方向（v0.10.0 已实现）

![顶部 xView 渲染设计图](docs/top-bar-xview-design.png)

- xView 为底部中央极简单行样式：`[海拔图标] 45 m | [指南针图标] 南 184°`；细线山峰图标带橙色上升箭头、细线指南针环带橙色指针，渐隐细分隔线；28px 主读数、14px 单位，480px 内自动缩放并居中；缺失显示 `--` / `方向 --`。
- 应用“显示设置”新增 `xView 垂直位置`（`520–642`，默认 `600`），通过系统输入键盘输入数值即可微调垂直位置，设置保存到 `config.json.display.xviewY` 并镜像到 `/run/carwith/display.json`。
- 航向主来源 `GPSData.GPSPositionExtendedCAN.statusHeadingGPSCAN`（`360 - raw × 1.40625`，255 无效），后备 `Positioning.currentLocation.heading`；`vehicle.json` 输出 `headingDeg/headingSource/headingAt`。顶部仅在海拔/航向整数变化时重绘。详见 [docs/v0.10.0-fixes.md](docs/v0.10.0-fixes.md)。

> HUD 展示尚未出设计稿：后续主要展示导航相关数据，具体展示内容、布局与视觉样式待确认后补充。

---

## 3. 当前功能未完善与已知限制

> 本项目仍处于实车逐步验证和修正阶段，更新前请先阅读：

- **HUD 独立渲染尚未实现**：目前只实现仪表盘中央媒体、日期与 BC 三页卡片；HUD 仅保留后续规划，展示内容、布局和视觉样式均未确定。
- **WLAN Direct / P2P 直连暂停**：当前只保证手机热点模式（`phone_hotspot`）的验证和使用；WLAN Direct 代码保留但未继续调试，可能存在未修复问题；车机热点模式（`wlan_bridge`）未作为主要验证模式。
- **CarWith Bridge 应用界面仍需实车复测**：`v0.8.3` 改为 oap-sdk 24.10 的 `initialized` 事件 + 入口点映射/`setAvailability('ENABLED')`；`v0.9.1` 修正 `application.xml` 文字组件 `type="label"`；`v0.10.0` 新增第 5 页显示设置，应用初始化即轮询状态修复界面停在“未连接”，二维码仅调试页可见以消除 `INVALID_MODELID`。五页界面、二维码、Speller、状态显示与显示开关仍待实车确认。
- **应用界面功能范围有限**：仅提供五页中文界面（连接 / Wi-Fi / 忘记网络 / 手机调试 / 显示设置），无导航调试页或更多媒体控制页；只做原生列表/按钮，无自绘/动画/图片资源。
- **BC 车辆数据依赖车型/固件信号**：
  - 12V 电压、DME 燃油流量（瞬时油耗）、EGS 变速箱油温依赖 `InternalTasu` 只读 UDS 在该车的 DME/EGS 是否应答，不应答时仍显示 `--`；
  - 瞬时油耗只在行驶（≥5 km/h）且燃油流量可用时显示，静止时显示 `--`；
  - 总里程/行程里程依赖 `KombiIF.statusRangeTankStatus.mileageKilometre` 与 `statusBordcomputerTravelData.wayPassed`；
  - G-force 与 Max G 依赖 `CDS2` 纵/横向加速度字段，Max G 默认为最近 60 秒滚动最大值；
  - 某车机未提供功率/扭矩单位字段时保持 `kW`/`N·m`；功率/扭矩为带符号曲轴扭矩钳制非负后的数值，仅供参考；涡轮压力按 `displayBoostPressure × 0.01 bar` 换算；
  - BC 按键依赖转向柱 `de.bmw.body.Light` 的 bit `0x40`，以 `KombiIF.statusKombiSelection` 为后备。
- **歌词仅单行且不联网**：CarLife 协议只推送当前句，`v0.9.1` 起不再拉取在线 LRC，也不再显示第二行/上一句/下一句，只高亮显示最新推送的一句；无歌词时显示“暂无歌词”。
- **天气显示已删除**：`v0.9.1` 起顶部不再显示天气，不再联网抓取天气，也不再依赖手机热点访问 Open-Meteo；`v0.9.2` 起日期后改为显示海拔。
- **升级自动迁移旧配置**：`install.js activate` 会把旧版 `/var/opt/carwith/config.json` 的 `mode: auto/direct` 迁为 `phone_hotspot`，并将 `direct.enabled`、`hotspot.requireDirect` 设为 `false`（保留其他自定义配置，幂等），升级重启后 `carwith-transport` 不再运行蓝牙直连定时唤醒；新安装默认也关闭直连。
- **自动蓝牙音频切换仍需实车复测**：`v0.10.0` 修复桥接 `route=4/announced` 导致 `nativeMusic` 粘滞停止重试的问题，并将重试窗口延长到 30 分钟、支持 CarWith 手机名后备匹配、日志记录目标不满足原因；若仍无声请提供新调试包查看 `carwith-mediasource` 日志。
- **热点偶发搜不到/连不上**：`carwith-ui` 后台在 Wi-Fi 开启且有已保存网络时每 8 秒重扫、看到已保存网络后每 12 秒重连；用户手动关闭 Wi-Fi 时不会自动打开。仍待实车确认开机时序稳定。
- **显示区域开关**：应用“显示设置”页提供两个开关：`中央媒体区` 与 `扩展区`（统一控制 `panel` target：顶部 xView + BC 功能卡）。设置保存在 `/var/opt/carwith/config.json` 的 `display`（`media` / `panel`）并镜像到 `/run/carwith/display.json`；中央媒体关闭释放 `map` target，扩展区关闭同时隐藏顶部 xView 与 BC 图层并释放 `panel` target，约 3 秒后原厂 `0x200` BC 卡片恢复。旧配置中的 `display.top` / `display.bc` 会自动兼容：两者均开才视为扩展区开启，否则统一为关闭。
- **海拔依赖 GPS/xView 高度信号**：优先 `GPSData.GPSPositionExtendedCAN.statusHeightGPSCAN`（`raw - 32768` 米），后备 `Positioning.currentLocation.height`；若车辆未广播有效高度或字段不可用则显示 `海拔 --`。当前固定以米显示，不随英制单位换算。
- **顶部 xView 样式**：`v0.10.0` 起删除日期仅显示海拔图标/值、方向文字与指南针图标，36px 同字号并在 480px 内自动缩放；无海拔显示 `--`、无航向显示 `方向 --`。
- **调试 API 默认自动开启且只读但不带 Token**：随 `carwith-ui.service` 启动并在手机热点上线后自动监听（默认端口 `8787`，可在应用内修改 `1024–65535`）；同一热点内的设备可直接访问状态/日志/调试数据包。只想在需要时开启时，请在应用“手机调试”页关闭，或在服务启动参数添加 `--no-auto-debug`；调试接口会临时修改 `inet mgu_uplink input` 与主机 `ip filter input` 的 nftables 规则，关闭/断网/停止服务时清理。
- **Receiver 与 Bridge 不能合并为单一 OAP 应用**：受 MGU 权限模型限制（OAP 应用不能安装 root systemd 服务、写 `/etc/systemd` drop-in、使用 raw socket/nftables），必须保留两个组件；由 Store 依赖自动安装，用户只需点击 Bridge。
- **依赖与安装环境限制**：需要 MGU Store / `mgu-deploy >= 0.8.2`、`mgu-python >= 1.0.2`、`mgu-uplink >= 0.7.34`、`cluster-render 0.11.4`；在线安装需要访问 GitHub Release，国内网络可能超时/失败；离线安装需 U 盘被车机识别。
- **实车验证基线有限**：仅以 G32 630GT / MGU P18 固件和小米 CarWith `4.0.25-20261125` / CarLife+ `8.8.5` 为基线；其他手机型号、CarWith/CarLife 版本、iDrive 7 车型或 iDrive 8 车机未验证；`v0.9.4` 顶部文字方向/度数、`v0.9.3` 的方案 C 媒体视觉、`v0.9.2` 的自动蓝牙音频重试与海拔显示，以`v0.10.0` 的热点恢复、自动蓝牙媒体源、顶部 xView 图标、中央媒体/BC 优化、应用显示开关与状态刷新，以及 `v0.9.1` 的应用界面/蓄电池/变速箱温度修复仍待实车复测（[docs/v0.10.0-fixes.md](docs/v0.10.0-fixes.md)、[docs/v0.9.4-fixes.md](docs/v0.9.4-fixes.md)、[docs/v0.9.3-fixes.md](docs/v0.9.3-fixes.md)、[docs/v0.9.2-fixes.md](docs/v0.9.2-fixes.md)、[docs/v0.9.1-fixes.md](docs/v0.9.1-fixes.md)、[docs/v0.8.3-fixes.md](docs/v0.8.3-fixes.md)、[docs/v0.9.0-bc3cards.md](docs/v0.9.0-bc3cards.md)）。
- **性能与稳定性依赖车机运行环境**：已做底图缓存、小图层更新、静态 BC 卡片、移除封面光环等优化，但车机负载、其他 OAP 应用、存储/内存和网络状况都会影响流畅度；数据缺失/延迟时可能显示 `--` 或保留上一状态。
- **诊断包包含敏感信息**：调试数据包/自动诊断包包含导航路名、媒体信息、封面、车辆数据、网络状态和最近日志；分享前请自行检查并脱敏。

---

## 4. 免责声明与风险告知

> **重要：本项目为个人独立开发的开源实验性项目。下载、安装或使用即表示已理解并自愿承担以下全部风险；如不同意，请勿安装或使用。**

1. **非官方项目与商标声明**：本项目与 BMW、BMW Group、小米、Baidu/CarLife 及其关联公司无任何隶属、合作或背书关系；相关名称与商标仅用于说明兼容对象，归其各自权利人所有。
2. **按“现状”提供，不作任何担保**：本项目及发布物按 GPL-3.0-only 许可“按现状”提供，不附带任何明示或默示担保（包括适销性、特定用途适用性、准确性、不侵权、持续可用性或无错误）。作者不保证功能在您的车辆、固件、手机或地区可用，也不保证胎压、温度、油耗、功率、扭矩、G 值、导航、歌词等数据准确、完整或及时。
3. **系统修改与使用风险**：安装会通过 MGU Store/工具修改车机系统服务、写入 `carlife.service` drop-in、启用多个 root systemd 服务、使用 SOME/IP/只读 TASU-UDS、修改 nftables 入站规则、安装 OAP 应用并接入手机热点。上述操作可能导致显示/音频异常、原厂应用异常、启动/休眠/耗电问题、网络或防火墙配置改变、升级失败、保养/保修争议或数据丢失。在法律允许的最大范围内，作者与贡献者不对因使用或无法使用本项目造成的任何直接、间接、附带、特殊、惩罚性或后果性损害承担责任。
4. **行车安全**：本项目会覆盖/重绘仪表盘中央媒体区域和右侧 BC 卡片，可能隐藏原厂 `0x200` BC 卡片，并在中控显示 CarWith 画面。请务必确认车速、挡位、转向灯、警告灯、故障提示、胎压报警等原厂安全信息仍正常显示；**驾驶过程中不要操作安装、调试、抓包或查看调试页面**。若发现仪表显示异常、警告缺失、卡顿、黑屏、重启或影响驾驶，请立即停止使用并卸载/回滚。本项目不能替代车辆仪表、胎压监测或任何安全/诊断设备，不得用于依赖其数据做出安全或维修决策。
5. **合规与授权**：请确保安装、使用、修改车机软件和访问网络服务符合当地法律法规、车辆使用条款及第三方许可（[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)）；因违反法律、法规、合同或第三方条款产生的责任由用户自行承担。
6. **隐私与网络安全**：调试接口/Web 页面会暴露车辆/导航/媒体/日志等只读数据，默认随手机热点自动开启且不带 Token，同一热点内的设备均可访问（默认端口 `8787`）。请在不可信网络中关闭调试开关、加 `--no-auto-debug` 或停止 `carwith-ui.service`，并妥善保管调试数据包；`v0.9.1` 起仪表盘不再发起天气或在线歌词查询。
7. **第三方组件与回滚**：`cluster-render`、`mgu-uplink`、`mgu-python`、`mgu-deploy` 等来自车机或上游项目，其许可、行为、接口变更和可用性不由本项目控制；U 盘包内 `vendor/idrive-apps/cluster-render@0.11.4.tgz` 仅为构建后备的原样上游副本。更新/卸载前请确认可通过 MGU Store 卸载 CarWith Bridge / CarWith Receiver；本项目不承诺任何故障都能完全恢复原状，不了解 MGU Store 组件、root 权限或 systemd 恢复方式者请勿安装。

---

## 5. 版本与文档入口

当前最新版本：**v0.10.3**

| 文档 | 内容 |
|---|---|
| [CHANGELOG.md](CHANGELOG.md) | 版本变更记录（每次发布同步更新） |
| [docs/v0.10.3-changes.md](docs/v0.10.3-changes.md) | v0.10.3 应用启动优化、GBK 字库、封面阴影、扩展区统一控制、底部 xView、顶部导航 ETA |
| [docs/v0.10.2-fixes.md](docs/v0.10.2-fixes.md) | v0.10.2 修复 `display` 配置被 Python 校验拒绝导致 CarWith/CarLife 服务无法启动与无法连接 |
| [docs/v0.10.1-fixes.md](docs/v0.10.1-fixes.md) | v0.10.1 修复切歌时封面/背景滞后一首歌、升级迁移旧配置关闭旧直连/手机热点唤醒 |
| [docs/v0.10.0-fixes.md](docs/v0.10.0-fixes.md) | v0.10.0 连接/音频修复、顶部 xView 图标、中央媒体/BC 优化、应用显示开关与 17 项问题说明 |
| [docs/top-bar-xview-design.png](docs/top-bar-xview-design.png) | v0.10.0 顶部 xView 实际渲染设计图（海拔图标 + 10m + 南184° + 指南针图标） |
| [docs/media-v0.10-design.png](docs/media-v0.10-design.png) | v0.10.0 中央媒体实际渲染设计图（两行居中歌词/光效进度条/无边框阴影封面） |
| [docs/bc-v0.10-cards-design.png](docs/bc-v0.10-cards-design.png) | v0.10.0 BC 三页实际渲染设计图（大字/去页点/加大 G 仪表/涡轮压力修正） |
| [docs/cluster-v0.10-preview.png](docs/cluster-v0.10-preview.png) | v0.10.0 仪表盘整体预览（原厂仪表底图 + 中央媒体 + 顶部 xView + BC3） |
| [docs/v0.9.4-fixes.md](docs/v0.9.4-fixes.md) | v0.9.4 顶部去除分隔点、指南针改为文字方向与度数（历史） |
| [docs/top-bar-compass.png](docs/top-bar-compass.png) | 顶部文字指南针历史预览（v0.10.0 已改为 xView 图标样式） |
| [docs/v0.9.3-fixes.md](docs/v0.9.3-fixes.md) | v0.9.3 中央媒体方案 C 实现、顶部海拔与日期同字体 |
| [docs/media-apple-glass-design.png](docs/media-apple-glass-design.png) | v0.9.2 中央媒体进度条/封面边框 Apple 风格极简玻璃方案展示图（方案 C 已实现） |
| [docs/v0.9.2-fixes.md](docs/v0.9.2-fixes.md) | v0.9.2 自动蓝牙音频重试、顶部日期后海拔显示（xView/GPS 高度）、中央媒体 Apple 风格极简玻璃设计说明 |
| [docs/v0.9.1-fixes.md](docs/v0.9.1-fixes.md) | v0.9.1 实车调试包修复：应用 XML 类型/应用日志、TASU 电压/变速箱油温、单位字段、删除天气/在线歌词、单行歌词、去掉音符、封面边框设计 |
| [docs/cover-frame-design.png](docs/cover-frame-design.png) | v0.9.1 封面边框高级感优化方案展示图（旧稿，已被 v0.9.2 设计替代） |
| [docs/v0.9.0-bc3cards.md](docs/v0.9.0-bc3cards.md) | v0.9.0 多功能 BC 三页设计、数据来源、单位换算与验证要点 |
| [docs/bc-three-cards-design.png](docs/bc-three-cards-design.png) | 多功能 BC 三页设计示意图 |
| [docs/v0.8.3-fixes.md](docs/v0.8.3-fixes.md) | v0.8.3 实车日志修复（应用生命周期/双链防火墙/UDS/静态 BC2/背景/下一句歌词） |
| [docs/v0.8.2-ensure.md](docs/v0.8.2-ensure.md) | v0.8.2 应用可打开与调试数据获取加固 |
| [docs/v0.8.1-fixes.md](docs/v0.8.1-fixes.md) | v0.8.1 实车问题修复（性能/安装/天气/车辆数据/歌词/媒体视觉） |
| [docs/v0.8.0-bc-web.md](docs/v0.8.0-bc-web.md) | v0.8.0 调试 Web 页面/二维码与 BC 按键切页 |
| [docs/v0.7.0-app-ui.md](docs/v0.7.0-app-ui.md)、[docs/app-ui-design.md](docs/app-ui-design.md) | 应用界面与手机调试 API 设计 |
| [docs/v0.6.0-cluster-overlay.md](docs/v0.6.0-cluster-overlay.md)、[docs/idrive7-cluster-design.md](docs/idrive7-cluster-design.md) | v0.6.0 仪表盘展示与设计确认稿（历史参考） |
| [docs/v0.3.0-display-adapter.md](docs/v0.3.0-display-adapter.md)、[docs/v0.4.0-wlan-direct.md](docs/v0.4.0-wlan-direct.md) | 显示适配层/WLAN Direct 风险与回滚 |
| [docs/project-plan.md](docs/project-plan.md)、[docs/progress.md](docs/progress.md) | 项目计划与进度 |
| [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) | 第三方许可与来源声明 |

---

## 6. 适用范围与安装

### 6.1 适用车型与固件

当前只验证并允许：

- 2023 BMW G32 630GT，MGU / iDrive 7
- 固件 `P18_23w44.2-1-3`
- 原厂文件 SHA-256 指纹匹配：`/usr/bin/carlife`、`/usr/lib/libCarLife.so`、`/usr/lib/libCarLifeMedia.so`（`install.js` 激活前校验，不匹配时拒绝安装，不覆盖原厂文件）
- 原厂 `carlife.service` 用户 UID `13005`，存在 `/usr/lib/libschedconfig.so.1`

尚未验证/不支持：iDrive 8 / MGU21、其他 MGU 固件版本、除基线外的手机 CarWith/CarLife 版本（可尝试但未验证）、多手机并发/复杂投影抢占场景。

### 6.2 依赖与前置条件

- **MGU Store / `mgu-deploy >= 0.8.2`**（依赖解析与重启提示）
- **`mgu-python >= 1.0.2`**（实车验证 1.0.4/1.0.5）
- **`mgu-uplink >= 0.7.34`**（手机热点上行、应用 Wi-Fi 设置与调试 API 地址来源，通过 `/run/mgu-uplink/ctl.sock` 控制）
- **`cluster-render >= 0.11.4`**：仪表盘展示依赖，MGU Store 自动安装。`cluster-render@0.11.4.tgz` 来自 <https://github.com/robertnisipeanu/idrive-apps> Release（不是本仓库自行打包）；U 盘离线包放在 `mgu-repo/idrive-apps/` 并附 `mgu-copy.json`（`copyOf: github:robertnisipeanu/idrive-apps`）与 SHA-256 校验。`tools/build-release.py` 优先使用本地缓存，其次校验仓库内原样上游副本 `vendor/idrive-apps/cluster-render@0.11.4.tgz`，最后联网下载，因此 U 盘包始终包含该依赖。
- 车机 Node.js `8.16.2`（ES2017）；不需要安装 Cockpit+，只需 `cluster-render` 服务。
- 本项目仅提供 MGU Store 组件包，不在电脑上直接安装到车机；车机需已有 MGU Store/updater。

### 6.3 安装前清理（建议）

如之前安装过旧调试放通或 `mgu-carlife-plus`：

```sh
cat /var/opt/mgu-uplink/uids.d/jackiez-carlife-receiver 2>/dev/null
rm -f /var/opt/mgu-uplink/uids.d/jackiez-carlife-receiver
nft list table inet mgu_uplink | grep 65534 || echo "65534 cleaned"
```

建议先通过 MGU Store 卸载旧 `jackiez_carlife_review` 应用和旧 `jackiez-carlife-receiver` 工具，不要手工删除旧项目文件；新项目使用独立的 `99-carwith-display.conf`。

### 6.4 方式 A：MGU Store 在线安装/更新

1. 打开车机 MGU Store → **Sources / 来源 → Add source**；
2. 输入 `HinSIU/carwith-mgu`，选择 **Releases**，刷新商店；
3. 只点击 **CarWith Bridge** 的安装/更新：Store/updater 会按 `requires` 自动安装或更新 **CarWith Receiver** 及 `mgu-python`/`mgu-deploy`/`cluster-render` 依赖；
4. 安装/更新不会自动重启 `carlife.service` 或车机；按 Store 提示**手动重启一次车机**使新服务与显示适配层生效。

### 6.5 方式 B：U 盘离线安装/更新

适用于车机无网络或希望离线安装/更新：

1. 在电脑上获取/解压带版本号的离线包（当前 `dist/carwith-mgu-usb-0.10.3.zip`），使 U 盘根目录包含：
   ```text
   <U盘>/mgu-repo/carwith-mgu/
   <U盘>/mgu-repo/idrive-apps/   # cluster-render 依赖
   ```
   - 包内目录名固定为 `mgu-repo/carwith-mgu/`（不带版本号），`mgu-copy.json` 为 `{"copyOf":"github:HinSIU/carwith-mgu"}`，可与在线来源互相更新；
   - 不要只替换 `catalog.json`，`.tgz` 产物必须一起更新。
2. 也可本地构建后复制 `dist/usb/mgu-repo` 到 U 盘根目录（构建命令见第 9 节）。
3. 将 U 盘插入车机 USB，打开 MGU Store，等待识别 USB 来源；只选择 **CarWith Bridge** 点击安装/更新，Store 会从同一 U 盘自动安装/更新 **CarWith Receiver** 及依赖；
4. 按 Store 提示**手动重启一次车机**，完成后可拔掉 U 盘。

> `CarWith Receiver` 在商店中仍单独列出（便于查看状态/排查依赖），正常安装/更新只需操作 `CarWith Bridge`。如果之前不是从 `github:HinSIU/carwith-mgu` 来源安装的，U 盘来源可能不会被视为同一来源，建议先添加在线来源或卸载旧来源后安装。

### 6.6 安装后检查

```sh
cat /var/opt/mgu-uplink/uids.d/carwith-receiver
# 应为 61010

systemctl status carwith-netd carwith-navd carwith-transport carwith-mediasource \
  carwith-cluster carwith-vehicle carwith-ui carlife.service --no-pager
```

---

## 7. 使用说明

### 7.1 建立手机热点上行

在车机 MGU Store / `mgu-uplink` 或 **CarWith Bridge** 应用的“Wi-Fi 设置”页将车机 Wi-Fi 连接到手机热点，确认：

```sh
cat /run/mgu-uplink/status.json
```

状态为 `online`，且 `mgu-uplink` 允许 UID 包含 `61010`。

### 7.2 连接 CarWith 与中控投屏

1. 手机开启个人热点，车机连接该手机热点（见 7.1）；
2. 手机打开 CarWith 并开始无线连接；
3. 车机自动通过 AF_PACKET 发现手机并发起 CarLife 7 通道会话，中控屏出现 CarWith 投屏画面；
4. 若自动连接未触发，可在 **CarWith Bridge → CarWith 连接** 中手动点击连接/取消/断开；手动断开后暂停自动连接，重新点击连接或重启车机后恢复默认自动连接；
5. 手机断连或视频流停止 12 秒后，看门狗自动结束会话、关闭桥接并恢复原厂 CarLife 状态。

WLAN Direct 自 `v0.5.0` 起暂停调试，默认 `mode: "phone_hotspot"`；如旧配置为 `mode: "auto"` 且直连干扰，可改为 `"phone_hotspot"` 或设置 `"direct": {"enabled": false}` 后重启 `carwith-transport.service`。

### 7.3 音频

- 播放音乐/导航语音后，`carwith-mediasource.service` 会尝试自动切换到已连接手机的蓝牙媒体源（通常等待约 5–10 秒出声）；
- `v0.10.0`：`nativeMusic` 不再粘滞锁存，桥接 `route=4/announced` 即使报出也不再阻止蓝牙媒体源选择（实车调试包显示该状态下仍可能无声）；重试窗口延长到 30 分钟，支持 CarWith 手机名后备匹配，目标不满足时记录 `Bluetooth target not ready: ...`；`HmiMediaState.menu` 读取超时仍为 3500 ms、1800 ms 周期间隔；
- 自动切换仅适用于“单一已连接蓝牙手机 + 前排菜单只有单一蓝牙音源且无其他投影占用”的场景；手动选择仍保留为兜底，调试日志位于 `carwith-mediasource`（`/api/logs` 可查看）。

### 7.4 CarWith Bridge 应用界面

界面为五页中文 ID7 RHMI 原生界面（无自绘/动画/图片资源；初始化即轮询状态并在页面可见时每 1 秒刷新，隐藏后停止）：

- **CarWith 连接**：显示 CarWith 与手机热点状态、主按钮（连接/取消/断开）、Wi-Fi 设置入口、手机调试入口；
- **Wi-Fi 设置**：Wi-Fi 开关、允许 5 GHz、扫描网络、连接已保存/开放网络、系统密码键盘输入加密网络密码、忘记已保存网络；
- **忘记已保存网络**：查看并移除已保存配置（点击即忘记，密码不保存、不写日志）；
- **手机调试**：调试接口开关、端口修改（`1024–65535`）、访问地址、访问地址二维码、只读接口说明；仅调试页可见时更新二维码。
- **显示设置**：两个开关 `中央媒体区` 与 `扩展区`（统一控制 `panel` 区域：顶部 xView + BC 功能卡），以及 `xView 垂直位置`（默认 600，可调 520–642）和 `ETA 垂直位置`（默认 22，可调 8–120）；中央媒体关闭释放 `map` target，扩展区关闭后顶部 xView、ETA 与 BC 卡片一并隐藏并释放 `panel` target，恢复原厂 `0x200` BC 卡片；设置写入 `/var/opt/carwith/config.json` 的 `display`（`media`/`panel`/`xviewY`/`etaY`）并镜像 `/run/carwith/display.json`。

应用内二维码由离线 qrcodegen 生成（`debugQr` 图片控件），调试关闭/断开时清理临时文件。

### 7.5 手机调试 API / Web 页面

`carwith-ui.service` 启动后自动尝试在手机热点 IP 上开启只读调试接口/Web 页面（默认端口 `8787`）；热点未连接时等待，上线后自动监听；在应用“手机调试”页关闭后本次运行期间不再自动开启；可用 `--no-auto-debug` 禁用自动开启。同一手机热点内的手机/电脑直接访问：

```text
http://<车机热点IP>:8787/
```

- `GET /`：中文调试 Web 页面（实时状态、每 2 秒刷新调试数据、最近日志、下载调试数据包）；
- `GET /api/status`：服务、连接与热点状态；
- `GET /api/debug`：汇总 JSON（`status`/`transport`/`nav`/`media`/`vehicle` 等）；
- `GET /api/logs?lines=100`：最近 `carwith-*` 服务日志与最近 OAP 应用日志 `carwith-ui.log`（最多 300 行）；
- `GET /api/bundle`：下载 `carwith-debug-*.tgz`（状态快照、运行数据、媒体封面、`display.json`、应用日志 `carwith-ui.log`、最近日志等）。

端口被占用时不启用并提示“端口 X 已被占用，请更换端口”；接口只读、仅绑定手机热点 IP，并在 `inet mgu_uplink input` 与主机 `ip filter input` 各维护一条 `carwith-debug` 入站规则（关闭/断网/停止服务时清理）；服务每秒把接口状态写入 `/run/carwith/debug-api.json`。

### 7.6 仪表盘展示（中央屏 + BC 三页）

**中央屏（`map` target，1088×480 @ 416,120）**

- 音乐播放时显示媒体展示：封面模糊背景（上下羽化 64px）、无边框仅多层阴影的侧置封面、歌名/歌手/专辑（行距加大）、居中单句歌词（超宽均衡拆分为两行，无歌词下横线，不联网；无歌词“暂无歌词”）、光效进度条（6px 连续平滑渐变亮芯 + 柔和泛光，无圆点，16px 时间标签）、加高均衡条贴近文字下方分隔线（播放跳动/暂停静止）；已移除静态音乐符号及无封面占位音符；
- 媒体不活跃时隐藏并释放中央区域，恢复原厂中央地图；
- xView（`panel` target，默认 480×78 @ 720,600 底部中央）：极简单行 `[海拔图标] 45 m | [指南针图标] 南 184°`，28px 主读数 + 细线图标 + Comfort 橙指针；不显示日期/天气、不联网；缺失显示 `--` / `方向 --`；垂直位置可在应用显示设置微调（520–642）。

**右侧 BC 三页（`panel` target，392×338 @ 1268,186）**

- **BC1 车辆状态**：俯视车辆图 + 四轮胎压/胎温；底部 `蓄电池`（电压/电量上下垂直布局，`V`/`%` 小号单位参照其他数值）、`水温`、`机油`、`变速箱`；字号加大、无页点；
- **BC2 油耗里程**：`行程里程`、`总里程`、`瞬时油耗`、`行程平均油耗`；2×2 布局、字号加大、无页点；
- **BC3 性能数据**：半径 78 的 G-force 仪表（圆心 `196,122`）+ 左右外移 `纵向 G` / `横向 G` + 仪表上方留间距的 `Max G` + `功率`、`扭矩`、`涡轮压力`（`×0.01 bar`）；字号加大、无页点；
- 快速数据刷新：`vehicle_bridge` 200ms 写入 + `cluster_media` 120ms 轮询；
- `v0.8.0` 起取消自动切页；短按方向盘左侧 BC 按键按 `BC1 → BC2 → BC3 → BC1` 循环（长按不切页；信号来自 `de.bmw.body.Light` 的 `operationColumnStalks` bit `0x40`，`KombiIF.statusKombiSelection` 为后备）；
- 所有数值单位跟随车机单位设置自动换算；`panel 0x203` 显示时原厂 `0x200` BC 卡片会被隐藏（用于替换）；应用“显示设置”关闭统一的 panel 开关即可释放 `panel` 图层并恢复原厂 BC 卡片（顶部 xView 同时关闭）。

**数据来源与绘制**

- 媒体/歌词：`carwith-transport` 写入 `/run/carwith/media.json`、`/run/carwith/media-cover.bin`；
- 车辆数据：`carwith-vehicle.service` 读取 SOME/IP（TPMS、CDS、CDS2、FES、KombiIF、BasicDataSet、GPSData、Positioning 等）并通过只读 TASU/UDS 读取 12V 电压、DME 燃油流量、EGS 变速箱油温，写入 `/run/carwith/vehicle.json`（含 `odoKm`、`tripKm`、`coolantTempC`、`gLong`、`gLat`、`maxG`、`boostBar`、`altitudeM`、`altitudeSource`、`altitudeAt`、`units`、`unitsRaw`、`uds`、`udsError`、`torqueRawNm` 等）；`/run/carwith/vehicle-extra.json` 可补充 `v12`、`instFuelL100`；
- 海拔：主来源 `de.bmw.infotainment.GPSData` → `GPSPositionExtendedCAN.statusHeightGPSCAN`（`raw - 32768` 米，`65535` 无效），后备 `de.bmw.infotainment.navigation.positioning.Positioning`（`Main_Instance`）→ `currentLocation.height.rawLengthMeter`；即 xView 界面使用的 GPS 高度数据；
- 航向：主来源 `GPSPositionExtendedCAN.statusHeadingGPSCAN`（`360 - raw × 1.40625` 取整，`255` 无效），后备 `Positioning.currentLocation.heading`；`vehicle.json` 输出 `headingDeg`、`headingSource`、`headingAt`，顶栏按 45° 八方位显示方向与度数；
- 单位：`units.js` 解析 P18 实际英文枚举（含 `unitOfMeasurementSpeedometerDigital`/`unitOfMeasurementMileage`、`unitOfMeasurementConsumption`/`statusUnitOfMeasurementConsumptionBC`、`unitOfMeasurementPowerSportMode`、`unitOfMeasurementTorqueSportMode` 等）；
- 绘制：`carwith-cluster.service` 通过 `cluster-render >= 0.11.4` 输出 `map`/`panel` 图层；`panel 0x203` 显示时隐藏原厂 `0x200` BC 卡片；不再抓取天气或在线歌词。

### 7.7 高德导航与 HUD

- 抓取 `0x10030` 导航动作/距离/路名，接收 `0x10026` 导航模块状态，写入 `/run/carwith/nav.json`，并送入原厂 CarLife 桥接层；
- `0x10035` 为媒体/歌词记录，`0x10036` 为播放进度（毫秒）和可选歌词，均不是导航数据；
- **HUD 独立渲染尚未实现**：后续主要展示导航相关数据，具体内容、布局和视觉样式待确定。

### 7.8 断开、卸载与回滚

- 手机端断开 CarWith 或停止投屏后会话自动结束；
- 通过 MGU Store 卸载 `CarWith Bridge`，再卸载 `CarWith Receiver`；
- `install.js deactivate` 恢复或删除 `/etc/systemd/system/carlife.service.d/99-carwith-display.conf`，不再自动重启 `carlife.service`，需手动重启车机生效；
- 显示适配层安装前状态见 `/var/opt/carwith/display-state.json`，不要手工删除 drop-in 后再卸载；
- 卸载不会自动删除 `/var/opt/carwith/config.json` 和诊断文件，可按需手工清理 `/var/opt/carwith/`。

---

## 8. 诊断导出

`carwith-netd` 每 60 秒自动生成 `/var/opt/carwith/diagnostics/carwith-diag-latest.tgz`。需要立即生成时：

```sh
/var/opt/mgu-python/current/bin/python3 /var/opt/carwith-receiver/current/payload/diag/collect_diag.py --quiet
```

诊断包包含：`systemctl` 状态与 journal 日志（netd/navd/transport/mediasource/cluster/vehicle/ui/carlife）、网络/路由/nftables、`p2p-status`、wpa/bluetooth D-Bus 服务、`/run/carwith/` 下各运行时文件（`status.json`、`transport.json`、`nav.json`、`media.json`、`media-cover.bin`、`vehicle.json`、`vehicle-extra.json`、`debug-api.json`、`someip/generator.json` 等）、显示桥接 `trace.log`、`display-state.json`、drop-in、控制帧抓包、配置与 UID 文件。调试页面 `/api/bundle` 提供更小的 `carwith-debug-*.tgz` 数据包（含应用日志 `carwith-ui.log`）。分享前请脱敏。

---

## 9. 仓库结构与开发

```text
carwith-mgu/
├── packages/
│   ├── receiver-tool/
│   │   ├── component.json          # root 工具组件定义
│   │   ├── install.js              # 显示适配层/服务激活、校验、回滚
│   │   ├── units/                  # 7 个 systemd 服务定义
│   │   ├── payload/
│   │   │   ├── common/             # CarLife 帧/Protobuf
│   │   │   ├── netd/               # 状态机、配置、防火墙、发现
│   │   │   ├── navd/               # NavState 与 navd 服务
│   │   │   ├── transport/          # 发现、CarLife 会话、媒体/歌词解析、显示桥接客户端
│   │   │   ├── cluster/            # 仪表盘渲染(cluster_media.js)、车辆数据桥(vehicle_bridge.js)、
│   │   │   │                       #   units.js、car_schematic.js、tasu_diag.js、字体图集
│   │   │   ├── ui/                 # 控制桥、调试 Web/API/数据包、nft 入站规则、debug_page.html
│   │   │   ├── direct/             # P18 蓝牙/wpa_supplicant 直连辅助脚本（暂停调试）
│   │   │   ├── display/            # OEM CarLife 显示桥接适配层
│   │   │   ├── mediasource/        # 自动蓝牙媒体源选择
│   │   │   └── diag/               # 诊断收集
│   │   └── display/                # GPL 来源说明与适配层源码
│   ├── projection-app/             # OAP 应用（CarWith Bridge 四页界面、Speller、二维码）
│   └── lab-tools/                  # 抓包代理、回放、解码、脱敏
├── tests/
│   ├── python/                     # Python 单元测试
│   └── node/                       # Node 测试（含 units.test.js 等）
├── docs/                           # 设计、实现、修复记录、进度、风险说明
├── tools/                          # 检查与发布脚本（run-checks.py、build-release.py）
├── vendor/idrive-apps/             # cluster-render 上游原样后备副本
├── CHANGELOG.md
└── .github/workflows/              # Checks / Release
```

### 本地检查

```sh
python tools/run-checks.py
```

执行 Python compileall、Python unittest（85 个测试，含 UI 服务、显示开关持久化、配置校验接受 `display`、热点恢复重扫重连、调试 API/Web/数据包、双链 nft、应用 XML 组件类型、应用日志收集等）、Node 测试（8 个：自动蓝牙媒体源选择/路由状态不阻塞/名称后备、仪表盘顶部 xView 图标/两行歌词/光效进度条/播放状态、cluster 服务三页切换与独立显示开关、车辆数据桥/TASU/涡轮压力换算/GPS 高度与航向解码、P18 单位解码换算、应用 UI 模型/运行时）、JSON 校验和 JS 语法检查。

### 构建与发布

```sh
python tools/build-release.py --out dist --tag v0.10.3 --repo HinSIU/carwith-mgu
```

产物：

```text
dist/
├── carwith-receiver@0.10.3.tgz
├── carwith_projection@0.10.3.tgz
├── catalog.json
├── carwith-mgu-usb-0.10.3.zip       # 解压到 U盘根目录即可离线安装/更新
├── usb/mgu-repo/carwith-mgu/        # 直接复制到 U盘根目录的 mgu-repo
├── usb/mgu-repo/idrive-apps/        # cluster-render@0.11.4.tgz
└── receiver-fixture/
```

推送 `v*.*.*` tag 时，GitHub Actions 自动运行检查、构建并发布版本 Release 与 `catalog` Release（同时附带 `carwith-mgu-usb-<version>.zip`）。每次发布必须同步更新 `CHANGELOG.md` 和 Release 说明。

---

## 10. 后续计划

完整路线、里程碑与验收原则见 [docs/project-plan.md](docs/project-plan.md)。

- **主线 A：仪表盘展示**
  - 中央屏：当前已实现媒体展示（两行居中歌词、光效进度条、无边框阴影封面）+ 顶部 xView 图标/海拔/方向；继续实车验证 `panel 0x203` 兼容性、歌词/封面/字体/布局、xView 图标排版与航向更新，以及媒体不活跃/显示开关关闭时可靠恢复原厂中央区域。
  - BC 三页（v0.10.0）：实车验证字号/布局、加大 G-force 仪表、快速数据刷新、涡轮压力 `×0.01 bar`、BC1/BC2/BC3 数据完整性与单位切换。
  - 音频/连接：重点复测 v0.10.0 热点自动恢复重连与蓝牙媒体源自动切换（无需手动切换），并检查 `carwith-mediasource` 日志。
  - 应用：实车复测五页界面、初始化即刷新状态（不再显示“未连接”）、显示设置独立开关与二维码。
- **主线 B：HUD 展示**
  - 以 `/run/carwith/nav.json`、`0x10030` / `0x10026` 为基础补齐导航字段与超时清理；
  - 先验证车机 HUD 可用渲染通道/目标能力，展示内容、布局、字号/配色、优先级与刷新频率待确认后再设计实现；当前版本不使用 HUD 自绘。
- **支撑与维护**：保持手机热点连接、中控投屏、音频路由、诊断包、U 盘离线更新稳定；WLAN Direct 继续暂停；按实车反馈修正应用界面与稳定。

---

## 11. 许可与来源声明

项目整体采用 **GPL-3.0-only**。显示适配层源码/预编译 `.so`、媒体源选择逻辑、SOME/IP 配置及 P18 蓝牙/wpa_supplicant 直连辅助脚本参考/复用自 GPL-3.0-only 的 `JackieZ123430/mgu-carlife-plus`；OAP 平台接口元数据参考 `idrive7-apps`；仪表盘展示复用 MPL-2.0 的 cluster-render JS 客户端、Apache-2.0 的 jpeg-js 解码器，并使用 SIL OFL 1.1 的 Noto Sans CJK 字体图集；车辆信号解码、只读 TASU/UDS 实现、俯视车辆图 `car_schematic.js` 与单位解码逻辑参考/复用 GPL-3.0-only 的 `idrive7-cockpit-plus`；SOME/IP 配置生成器改写自 MIT 许可的 `idrive7-apps`；调试页面二维码使用 Project Nayuki qrcodegen（MIT）。详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)、[packages/receiver-tool/display/NOTICE.md](packages/receiver-tool/display/NOTICE.md)、[packages/receiver-tool/direct_source_notice.md](packages/receiver-tool/direct_source_notice.md) 以及 `packages/receiver-tool/payload/cluster/` 下的许可文件。
