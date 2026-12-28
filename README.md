# CarWith MGU Bridge

独立实现的 BMW MGU / iDrive 7 CarWith 无线接收与导航桥接项目。项目采用 GPL-3.0-only，不修改原 `mgu-carlife-plus` 的源码树，不修改原厂固件或原厂二进制文件。

## 项目简介

本项目面向 **2023 BMW G32 630GT / MGU（iDrive 7，固件 `P18_23w44.2-1-3`）**，让车机在不刷写原厂固件的前提下，通过手机热点接收小米 CarWith / CarLife+ 投屏，并在 MGU 本地重绘仪表盘中央媒体展示、日期天气与右侧多功能 BC 卡片，同时提供车机端控制界面和手机调试页面。

### 基本原理

核心思路是**“数据在 MGU 本地采集、重绘和桥接，不把 CarLife 视频流直接投到仪表盘/HUD”**：

```text
手机 CarWith / CarLife+
        │  手机热点（mgu-uplink，WLAN Direct 当前暂停）
        ▼
CarWith Receiver（root 工具组件，systemd 常驻服务）
  ├─ carwith-netd        网络与热点状态
  ├─ carwith-transport   AF_PACKET 发现 CarlifeHost → CarLife 7 通道握手
  │                      → 接收视频/音频/控制/触摸/按键 → 中控投屏桥接
  │                      → 解析媒体 0x10035/0x10036（歌名/歌手/封面/歌词/进度）
  │                      → 解析导航 0x10030/0x10026 → /run/carwith/nav.json
  ├─ carwith-mediasource 自动切换到已连接手机的蓝牙媒体源，让声音从车机播放
  ├─ carwith-vehicle     SOME/IP 车辆信号 + 只读 TASU/UDS（12V 电压/燃油流量/变速箱油温）
  ├─ carwith-cluster     读取媒体/导航/天气/车辆数据，经 cluster-render 本地绘制
  │                      → 仪表盘 map（中央媒体+歌词+进度）与 panel（日期天气、BC 两页）
  └─ carwith-ui          向 OAP 应用提供控制/状态桥（/run/carwith-ui.sock）
                         维护只读调试 HTTP/Web 页面与调试数据包（默认 8787）
        │
        ├─ cluster-render（独立工具组件，Store 依赖自动安装）
        │    通过 /dev/shm/cluster-render/render.sock 把图层画到仪表盘/HUD
        │
        └─ CarWith Bridge（OAP 应用，应用 UID，仅界面）
             四页中文 RHMI 原生界面：CarWith 连接 / Wi-Fi 设置 /
             忘记已保存网络 / 手机调试（含访问地址二维码）
```

- **不修改原厂固件/二进制**：通过 MGU Store 组件、systemd 服务、显示适配层 drop-in（`carlife.service` 加载 `factory-bridge.so`）、SOME/IP 订阅、只读 UDS 和 `cluster-render` 提供的图层接口工作。
- **Receiver 与 Bridge 分工**：Receiver 是 root 工具组件，负责所有后台服务、车辆/网络数据和仪表盘渲染；Bridge 是非 root 的 OAP 界面壳，只负责四页控制界面。Receiver 安装后即使不打开 Bridge 界面，CarWith 连接和仪表盘重绘也能工作。
- **一次点击安装**：Bridge 的 `requires` 声明 Receiver，MGU Store 只点击 CarWith Bridge 就会自动安装/更新 Receiver 及 `mgu-python`、`mgu-deploy`、`cluster-render` 依赖；安装不再自动重启车机，由用户按提示手动重启生效。
- **离线 U 盘包**：`dist/carwith-mgu-usb-<version>.zip` 解压到 U 盘根目录，包含 Receiver、Bridge 和上游原样的 `cluster-render@0.11.4.tgz`。

### 主要功能

1. **手机热点无线连接 CarWith**：默认 `phone_hotspot` 模式，自动发现并连接手机 CarLife 服务，支持手动连接/取消/断开与暂停自动连接。
2. **中控投屏与音频**：通过显示桥接适配层在原厂中控 CarLife 界面显示 CarWith 画面，自动切换蓝牙媒体源；手机断连或视频流停止 12 秒后自动清理会话（看门狗）。
3. **仪表盘中央媒体展示**：封面模糊背景、封面/标题/歌手/专辑、两行歌词（当前句高亮 + 下一句预览）、进度条、均衡条；媒体不活跃时隐藏并释放中央区域。
4. **顶部日期天气与多功能 BC**：日期与 Open-Meteo 天气；BC 第 1 页胎压/胎温/12V/机油/变速箱油温，第 2 页瞬时/平均油耗、功率/扭矩；方向盘左侧 BC 按键短按切换两页，不自动切页。
5. **MGU 应用界面**：四页中文 ID7 RHMI 界面（CarWith 连接、Wi-Fi 设置、忘记已保存网络、手机调试），支持系统输入键盘、Wi-Fi 扫描/连接/忘记网络。
6. **手机调试能力**：只读调试 HTTP API + 中文 Web 页面（状态、调试数据、最近日志、`carwith-debug-*.tgz` 数据包下载），应用内显示访问地址二维码；状态落盘 `/run/carwith/debug-api.json`。
7. **诊断与工具**：`carwith-netd` 每 60 秒生成诊断包，支持手动收集；仓库内提供协议解析、抓包回放、脱敏、离线测试和自动发布工具。

## 当前功能未完善与已知限制

> 本项目仍处于实车逐步验证和修正阶段，以下功能尚未完善或存在已知限制，更新前请先阅读：

- **HUD 独立渲染尚未实现**：目前只实现仪表盘中央媒体、日期天气与 BC 卡片重绘；HUD 仅保留后续规划，展示内容、布局和视觉样式均未确定。
- **WLAN Direct / P2P 直连暂停**：当前只保证手机热点模式（`phone_hotspot`）的验证和使用；WLAN Direct 相关代码保留但未继续调试，可能存在未修复问题。
- **CarWith Bridge 应用界面仍需实车复测**：`v0.8.3` 根据 MGU 日志把应用生命周期改为 oap-sdk 24.10 的 `initialized` 事件 + 入口点映射/`setAvailability('ENABLED')`，修复了此前“注册了 UID 但进程从未启动”的问题；能否在车机上稳定显示四页界面、二维码和 Speller 仍待实车确认。
- **应用界面功能范围有限**：仅提供四页中文界面（CarWith 连接 / Wi-Fi 设置 / 忘记已保存网络 / 手机调试），没有导航调试页、媒体控制页或更多设置页；界面只做原生列表/按钮，无自绘/动画/图片资源，布局受车机 HMI 模板约束。
- **BC 车辆数据依赖车型/固件信号**：SOME/IP 字段是否存在、单位和事件时序因车型/固件而异；12V 电压、DME 燃油流量（瞬时油耗）、EGS 变速箱油温依赖 `InternalTasu` 只读 UDS 在该车的 DME/EGS 是否应答，不应答时仍显示 `--`；瞬时油耗只在行驶（≥5 km/h）且燃油流量可用时显示，静止时显示 `--`；总里程/行程里程依赖 `KombiIF.statusRangeTankStatus.mileageKilometre` 与 `statusBordcomputerTravelData.wayPassed`；G-force 与 Max G 依赖 `CDS2` 纵/横向加速度字段，Max G 默认为最近 60 秒滚动最大值；某车机未提供功率/扭矩单位字段时保持 `kW`/`N·m`；功率/扭矩为带符号曲轴扭矩钳制非负后的数值，仅供参考；BC 按键依赖转向柱 `de.bmw.body.Light` 的 bit `0x40`，以 `KombiIF.statusKombiSelection` 为后备。
- **歌词协议本身没有下一句**：CarLife 只推送当前句；“第二行下一句”依赖切歌时以 UID 61010 通过手机热点访问网易云音乐公开接口拉取 LRC 并匹配。无网络、接口不可用、歌曲匹配失败或歌名/歌手缺失时，第二行留空（不会退回显示上一句）；歌词准确性取决于在线 LRC 与 CarLife 推送文本的匹配结果。
- **天气与歌词需要手机热点联网**：天气来自 Open-Meteo（默认上海坐标，可在 `/var/opt/carwith/weather.json` 配置），失败 60 秒后重试，仍失败显示 `--`；热点未连接或网络不可达时天气/下一句歌词不可用。
- **调试 API 默认自动开启且只读但不带 Token**：`v0.8.2` 起随 `carwith-ui.service` 启动并在手机热点上线后自动监听（默认端口 `8787`，可在应用内修改 `1024–65535`）；同一热点内的设备可直接访问状态/日志/调试数据包。只想在需要时开启时，请在应用“手机调试”页关闭，或在服务启动参数添加 `--no-auto-debug`；调试接口会临时修改 `inet mgu_uplink input` 与主机 `ip filter input` 的 nftables 规则，关闭/断网/停止服务时清理。
- **Receiver 与 Bridge 不能合并为单一 OAP 应用**：受 MGU 权限模型限制（OAP 应用不能安装 root systemd 服务、写 `/etc/systemd` drop-in 或使用 raw socket/nftables），必须保留两个组件；由 Store 依赖自动安装，用户只需点击 Bridge。
- **依赖与安装环境限制**：需要 MGU Store / `mgu-deploy >= 0.8.2`、`mgu-python 1.0.2`、`cluster-render 0.11.4`（来自上游 `robertnisipeanu/idrive-apps`，U盘包已内置原样 TGZ）；在线安装需要访问 GitHub Release，国内网络可能超时/失败；离线安装需 U 盘被车机识别。
- **实车验证基线有限**：当前仅以小米 CarWith `4.0.25-20261125` / CarLife+ `8.8.5` 和 G32 630GT / MGU P18 固件为基线；其他手机型号、CarWith/CarLife 版本、iDrive 7 车型或 iDrive 8 车机未验证，协议或字段可能不同；`v0.8.3` 与 `v0.9.0`（BC 三页、G-force、单位跟随）的多个修复/功能仍待实车复测（详见 [docs/v0.8.3-fixes.md](docs/v0.8.3-fixes.md)、[docs/v0.9.0-bc3cards.md](docs/v0.9.0-bc3cards.md)）。
- **性能与稳定性依赖车机运行环境**：已做底图缓存、小图层更新、静态 BC2、移除封面光环等优化，但车机负载、其他 OAP 应用、存储/内存和网络状况都会影响流畅度；媒体/歌词/导航数据缺失或延迟时可能显示 `--` 或保留上一状态。
- **诊断包包含敏感信息**：调试数据包/自动诊断包包含导航路名、媒体信息、封面、车辆数据、网络状态和最近日志；分享给他人前请自行检查并脱敏。

## 免责声明与风险告知

> **重要：本项目为个人独立开发的开源实验性项目，使用前请完整阅读本节及下文“风险告知”。**

1. **非官方项目与商标声明**：本项目与 BMW、BMW Group、小米、Baidu/CarLife 及其关联公司无任何隶属、合作或背书关系；项目名称、车型名称、CarWith、CarLife、BMW、iDrive 等仅用于说明兼容对象，相关商标归其各自权利人所有。
2. **按“现状”提供，不提供任何担保**：本项目及发布物按 GPL-3.0-only 许可“按现状”提供，不附带任何明示或默示担保，包括但不限于适销性、特定用途适用性、准确性、不侵权、持续可用性或无错误。作者不保证任何功能在您的车辆、固件、手机或地区可用，也不保证数据（胎压、温度、油耗、功率、扭矩、导航、天气、歌词等）准确、完整或及时。
3. **使用风险由用户自行承担**：安装本项目需要通过 MGU Store/工具修改车机系统服务、写入 `carlife.service` drop-in、启用多个 root systemd 服务、使用 SOME/IP/只读 TASU-UDS、修改 nftables 入站规则、安装 OAP 应用并接入手机热点。上述操作可能导致车机显示/音频异常、原厂 CarLife 或车辆应用异常、启动/休眠/耗电问题、无线网络或防火墙配置被改变、升级失败、保养/保修争议、数据丢失或其他直接或间接损失。在法律允许的最大范围内，作者与贡献者不对因使用或无法使用本项目造成的任何直接、间接、附带、特殊、惩罚性或后果性损害承担责任。
4. **行车安全**：本项目会覆盖/重绘仪表盘中央媒体区域和右侧 BC 卡片，可能隐藏原厂 `0x200` BC 卡片，并在中控显示 CarWith 画面。请务必确认车速、挡位、转向灯、警告灯、故障提示、胎压报警等原厂安全信息仍正常显示；**驾驶过程中不要操作安装、调试、抓包或查看调试页面**，这些操作应在车辆安全停放且处于合适电源状态下进行。若发现仪表显示异常、警告缺失、卡顿、黑屏、重启或影响驾驶，请立即停止使用并卸载/回滚。本项目不能替代车辆仪表、胎压监测或任何安全/诊断设备，不得用于依赖其数据做出安全或维修决策。
5. **合规与授权**：请确保在您所在地区安装、使用、修改车机软件和访问网络服务符合法律法规、车辆使用条款及第三方许可（包括但不限于 GPL/MPL/Apache/OFL/MIT 等，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)）；因违反法律、法规、合同或第三方条款产生的责任由用户自行承担。部分司法辖区可能对车机软件修改、车辆保修或道路使用有额外限制，请自行确认。
6. **隐私与网络安全**：调试接口和调试 Web 页面会暴露车辆/导航/媒体/日志等只读数据，默认随手机热点自动开启且首版不带 Token；同一热点内的任何设备均可访问（默认端口 `8787`）。请在不可信网络环境中关闭调试开关、在服务启动参数加 `--no-auto-debug` 或停止 `carwith-ui.service`，并妥善保管调试数据包；在线天气/歌词查询会通过手机热点访问 Open-Meteo 和网易云音乐公开接口，受其可用性和隐私政策约束，作者不控制第三方服务。
7. **第三方组件与上游依赖**：`cluster-render`、`mgu-uplink`、`mgu-python`、`mgu-deploy` 等来自车机或上游项目，其许可、行为、接口变更和可用性不由本项目控制；U 盘包内 `vendor/idrive-apps/cluster-render@0.11.4.tgz` 仅为构建后备的原样上游副本，未做修改或重新打包。
8. **回滚与恢复能力**：更新/卸载前请确认可通过 MGU Store 卸载 CarWith Bridge / CarWith Receiver 并保留原厂状态或备份；本项目不承诺任何故障都能完全恢复原状。若您不了解 MGU Store 组件、root 权限或 systemd 恢复方式，请不要安装。
9. **接受条款**：下载、安装或使用本项目即表示您已理解并自愿承担上述全部风险；如不同意，请勿安装或使用。

## 版本与文档入口

当前最新版本：`v0.9.0`

- Release：<https://github.com/HinSIU/carwith-mgu/releases/tag/v0.9.0>
- MGU Store 目录：<https://github.com/HinSIU/carwith-mgu/releases/tag/catalog>
- 回滚与显示适配层风险说明：[docs/v0.3.0-display-adapter.md](docs/v0.3.0-display-adapter.md)
- WLAN Direct 风险与回滚说明：[docs/v0.4.0-wlan-direct.md](docs/v0.4.0-wlan-direct.md)
- 断连自动清理说明：[docs/v0.4.1-disconnect-fix.md](docs/v0.4.1-disconnect-fix.md)
- 仪表盘媒体卡片与需求方向（v0.5.0）：[docs/v0.5.0-cluster-media.md](docs/v0.5.0-cluster-media.md)
- 仪表盘媒体展示/日期天气/多功能 BC 实现与风险（v0.6.0）：[docs/v0.6.0-cluster-overlay.md](docs/v0.6.0-cluster-overlay.md)
- **项目计划与路线图（v0.9.0 后）：[docs/project-plan.md](docs/project-plan.md)**
- 应用界面与手机调试 API（v0.7.0）：[docs/v0.7.0-app-ui.md](docs/v0.7.0-app-ui.md)、[docs/app-ui-design.md](docs/app-ui-design.md)
- 调试 Web 页面/二维码与 BC 按键切页（v0.8.0）：[docs/v0.8.0-bc-web.md](docs/v0.8.0-bc-web.md)
- v0.8.1 实车问题修复说明（性能/安装/天气/车辆数据/歌词/媒体视觉）：[docs/v0.8.1-fixes.md](docs/v0.8.1-fixes.md)
- v0.8.2 应用可打开与调试数据获取加固：[docs/v0.8.2-ensure.md](docs/v0.8.2-ensure.md)
- v0.8.3 实车日志修复说明（应用生命周期/双链防火墙/UDS 数据/静态 BC2/背景/下一句歌词）：[docs/v0.8.3-fixes.md](docs/v0.8.3-fixes.md)
- **v0.9.0 多功能 BC 三页设计与实现（车辆状态 / 油耗里程 / 性能数据 + 单位跟随车机）：[docs/v0.9.0-bc3cards.md](docs/v0.9.0-bc3cards.md)**，设计示意图：[docs/bc-three-cards-design.png](docs/bc-three-cards-design.png)
- 设计确认稿：[docs/idrive7-cluster-design.md](docs/idrive7-cluster-design.md)
- 第一阶段实施方案（历史）：[docs/phase1-implementation-plan.md](docs/phase1-implementation-plan.md)
- 项目进度：[docs/progress.md](docs/progress.md)
- 版本变更记录：[CHANGELOG.md](CHANGELOG.md)

## 目前已经实现的功能与验证状态

目标环境为 2023 BMW G32 630GT、MGU / iDrive 7、固件 `P18_23w44.2-1-3`，手机为小米 CarWith `4.0.25-20261125` / CarLife+ `8.8.5`。

目前已验证的完整链路是：

```text
车机连接手机热点（mgu-uplink）
  → 手机 CarWith 广播 CarlifeHost
  → raw AF_PACKET 自动发现
  → CarLife 7 通道握手
  → 视频/音频/控制消息接收
  → 原厂 CarLife 显示/音频桥接（中控投屏）
  → 自动切换车机蓝牙媒体源（音乐/导航语音）
  → 高德导航 0x10030 / 0x10026 数据进入桥接层
```

具体包括：

1. **独立 MGU Store 组件**
   - 接收器工具：`carwith-receiver@0.9.0`
   - OAP 应用：`carwith_projection@0.9.0`
   - 专用传输 UID：`61010`
   - 自动生成 `/var/opt/mgu-uplink/uids.d/carwith-receiver`，不依赖手工放行 `nobody`/`65534`
   - `CarWith Bridge` 声明 `requires.carwith-receiver`；只点击 `CarWith Bridge` 安装/更新时，MGU Store/updater 会自动安装或更新 `CarWith Receiver` 及其 `mgu-python`/`mgu-deploy`/`cluster-render` 依赖

2. **手机热点上行模式**
   - 车机通过 `mgu-uplink` 连接手机热点（`wlan0`）
   - 使用 raw AF_PACKET 抓取 `CarlifeHost` 广播，不依赖 UDP 7999 入站白名单
   - 自动连接 CarLife 的 7 个 TCP 通道并完成协议握手

3. **WLAN Direct / P2P 直连（已暂停调试）**
   - `carwith-transport` 已保留蓝牙 CarLife+ SPP 协商、wpa_supplicant P2P / 原厂 `wlan_bridge` 和直连辅助脚本
   - 目前暂停 WLAN Direct 开发调试，默认配置改为 `mode: "phone_hotspot"`，优先使用手机热点连接
   - 后续恢复调试时可通过 `/run/carwith/transport.json` 的 `source`、`transport` 和 `direct` 字段观察状态与错误码

4. **仪表盘中央媒体展示、顶部日期/天气与多功能 BC 卡片（v0.6.0，待实车验证）**
   - 需求方向：不把 CarLife 视频流直接投到仪表盘/HUD，改为在 MGU 端采集数据并重绘
   - 中央媒体展示（`map` target，1088×480）：封面放大模糊背景（`v0.8.3` 扩大为几乎铺满媒体区域并柔和羽化）；封面侧置、标题/歌手/专辑在右；第一行歌词当前高亮、第二行下一句淡色（`v0.8.3` 通过在线 LRC 预取下一句）；底部进度条（深色底轨 + 明亮填充/圆点/时间小图层）；动态均衡条独立小图层；无封面光环/音乐图标；媒体不活跃时隐藏并释放原厂中央区域
   - 顶部日期/天气（`panel` target，480×78 @ 720,22）：无底图、无边框、无竖线，单行天气图标 + 日期 + 天气；天气由 `weather_fetch.py` 以 UID 61010 通过 Open-Meteo 获取（默认上海坐标，可用 `/var/opt/carwith/weather.json` 配置，30 分钟刷新，失败 60 秒后重试，仍失败显示 `--`）
   - 右侧多功能 BC（`panel` target，392×338 @ 1268,186，全透明/无边框/无标题行）：`v0.9.0` 起为三个静态功能卡片，方向盘左侧 BC 按键短按按 `BC1 → BC2 → BC3 → BC1` 循环切换（3 个页点），取消自动切页、无动态光效：
     - **BC1 车辆状态**：cockpit 预烘焙俯视车辆图 + 四轮胎压/胎温（对齐前后轴轮胎条）；底部四列 `蓄电池`（电压/电量同字号白色，如 `12.4V / 77%`）、`水温`、`机油`、`变速箱`（只显示温度值）；
     - **BC2 油耗里程**：2×2 布局 `总里程`、`行程里程`、`瞬时油耗`、`行程平均油耗`（带进度条，无副标题小字）；
     - **BC3 性能数据**：圆形 G-force 仪表 + `纵向 G`/`横向 G` 数值（无单位）+ `Max G` 最近 60 秒滚动最大值，底部 `功率`/`扭矩`/`涡轮压力`；
     - 全部显示单位随车机单位设置自动换算（`units.js`：`°C/°F`、`bar/psi/kPa`、`km/mi`、`L/100km / MPG / MPG UK / km/L`、`kW/PS/hp`、`N·m/lb-ft`），详见 [docs/v0.9.0-bc3cards.md](docs/v0.9.0-bc3cards.md)
   - 新增 `carwith-vehicle.service`：通过 `/usr/lib/someip.node` 读取原厂 SOME/IP 车辆信号（TPMS、CDS、CDS2、FES、KombiIF、BasicDataSet 等），写入 `/run/carwith/vehicle.json`；首次启动使用车机自带生成器生成接口配置；不可用时数据项显示 `--`；`v0.8.3` 新增只读 TASU/UDS（`tasu_diag.js`）读取 SOME/IP 未提供的 12V 电压（DME `F442`）、DME 燃油流量（瞬时油耗，`5656`/OBD `5E`）与 EGS 变速箱油温（`6000`/`DA12`）；`v0.9.0` 增加水温、总里程、行程里程、纵/横向 G、`maxG`、`boostBar`、`units`/`unitsRaw` 输出
   - 注意：`panel 0x203` 显示时原厂 `0x200` BC 卡片会被隐藏（用于替换）；`carwith-vehicle`、天气和 BC 页面均需实车验证，详见 `docs/v0.6.0-cluster-overlay.md`
   - `v0.8.1`：去掉封面光环与封面音乐图标；歌词改为最新推送句高亮、上一句淡色；进度条改为深色底轨 + 明亮渐变填充（填充/圆点/时间在小图层更新）；底图缓存不再随播放进度重绘

5. **MGU 应用界面：Wi-Fi 设置、手动连接与手机调试 API/Web 页面（v0.7.0/v0.8.0/v0.9.0，待实车验证）**
   - 原生 ID7 RHMI 四页中文界面：`CarWith 连接`（主页）、`Wi-Fi 设置`、`忘记已保存网络`、`手机调试`；只用原生列表/按钮/状态，无自绘、无动画、无图片资源；仅页面可见时每 1 秒刷新状态，页面隐藏停止轮询
   - 主页可手动连接/取消/断开 CarWith；手动断开后暂停自动连接，重新点击“连接 CarWith”或重启后恢复默认自动连接
   - Wi-Fi 设置支持 Wi-Fi 开关、允许 5 GHz、扫描网络、连接已保存/开放网络、系统密码键盘输入加密网络密码、忘记已保存网络；密码不保存、不写日志
   - `v0.8.2` 起调试 API/Web 页面随 `carwith-ui.service` 启动后自动开启，只在手机热点 IP 上监听、只读；热点未连上时等待、上线后自动监听；在应用“手机调试”页关闭后不再自动开启（直到重启服务/车机），也可用 `--no-auto-debug` 禁用；默认端口 `8787`，可在界面修改（`1024–65535`）；端口被占用时接口不启用并明确提示更换端口；同一手机热点下的电脑可直接访问，无需 adb；状态写入 `/run/carwith/debug-api.json`
   - `v0.8.0` 新增调试 Web 页面（`http://<车机热点IP>:<端口>/`）：手机扫描应用内二维码或同热点电脑打开后，可查看每 2 秒刷新的调试数据与最近日志，并一键下载 `carwith-debug-*.tgz` 调试数据包
   - 只读接口：`GET /`（Web 页面）、`GET /api/status`、`GET /api/debug`、`GET /api/logs?lines=100`（最多 300 行）、`GET /api/bundle`（调试数据包）
   - 新增 root 辅助服务 `carwith-ui.service`（`/run/carwith-ui.sock`）与 `transportd` 手动控制 socket（`/run/carwith/transport.sock`）；BC 按键通过 `vehicle_bridge.js` 读取 `de.bmw.body.Light` / `KombiIF.statusKombiSelection` 后递增 `vehicle.json` 的 `bcClicks`。详见 `docs/v0.7.0-app-ui.md`、`docs/v0.8.0-bc-web.md`
   - `v0.8.1`：`weather_fetch.py` 以 UID `61010` 抓取天气（修复天气 `--`）；`someip_gen.js` 增加直接读取 `/etc/oap/someip/someip-interfaces.json` 的 schema 后备并自动尝试多个 `someip.node` 路径（修复 BC 数据/BC 按键 `--`）；Receiver 安装不再自动重启 `carlife.service`，只提示重启车机；`cluster_media.js` 缓存背景/底图、移除封面光环与音乐图标、歌词改为最新一句高亮、进度条改为深色底轨 + 明亮填充
   - `v0.8.2`：修复 `entryPointExecute` 在入口 UUID/RHMI 就绪前到达导致应用不打开；调试 Web/接口默认在服务启动后随手机热点自动开启（`--no-auto-debug` 可关闭），状态写入 `/run/carwith/debug-api.json`；即使应用界面打不开，同一手机热点电脑访问 `http://<车机热点IP>:8787/` 即可查看实时数据/日志并下载 `carwith-debug-*.tgz`；诊断包加入 `debug-api.json` 与 `someip/generator.json`
   - `v0.8.3`：应用生命周期改为 oap-sdk 24.10 的 `initialized` 事件 + 入口映射/`setAvailability('ENABLED')`（修复界面打不开）；调试入站同时在 `inet mgu_uplink input` 与 `ip filter input` 放行（修复 `:8787` 被内核 `Blocking unknown connection` 拦截）；新增只读 TASU/UDS 读取 12V 电压、DME 燃油流量（瞬时油耗）与 EGS 变速箱油温；功率/扭矩钳制非负并保留 `torqueRawNm`；BC 第 2 页静态无光效；媒体虚化背景扩大；歌词第二行改为在线 LRC 下一句预览；天气失败 60 秒重试

6. **中控投屏与音频**
   - 原生显示桥接适配层把 CarWith 视频送到原厂 CarLife 显示平面
   - 中控可正常显示 CarWith 画面
   - `v0.4.1` 增加首帧/视频流看门狗：手机断连或视频流停止 12 秒后自动结束会话、关闭桥接并清理原厂 CarLife 状态，避免车机停留在“已连接”画面
   - 已实现 `carwith-mediasource.service` 自动选择已连接手机的蓝牙媒体源；实车已验证无需手动切换蓝牙音频即可出声
   - 如果自动切换未触发，仍可在车机媒体菜单中手动选择手机蓝牙音频作为回退

7. **高德导航数据采集**
   - 实车抓包已确认导航数据：
     - `0x10026` 模块状态中导航模块（module 2）激活
     - `0x10030` 包含转向类型、modifier、距离和中文路名等导航字段
     - `0x10035` 为媒体/歌词记录，`0x10036` 为播放进度（毫秒）和可选歌词，均不是导航数据
   - 导航数据已转发到原厂 CarLife 桥接层（`trace.log` 可见 `wireless guidance active` 与 `wireless turn ...`）
   - `v0.6.0` 已实现仪表盘中央媒体展示、顶部日期/天气和右侧多功能 BC（待实车验证）；HUD 独立渲染尚未实现，后续将主要展示导航相关数据，具体展示内容与布局待确认（见 [项目计划](docs/project-plan.md)）

8. **诊断收集**
   - `carwith-netd` 每 60 秒自动生成诊断包
   - 可手动立即收集
   - 诊断包包含服务日志（含 `carwith-ui`）、网络/防火墙状态、CarLife 桥接日志、`transport.json`、导航状态、`media.json`/媒体封面、`weather.json`、`vehicle.json`、应用界面/调试接口相关文件、控制帧抓包和媒体源服务日志

9. **实验与开发工具**
   - 协议帧/Protobuf 解析
   - 抓包代理、回放、脱敏、导航候选解码
   - 离线单元测试、Node 测试、GitHub Actions 检查和自动发布

## 展示设计

仪表盘展示均以原厂 iDrive 7 / 1920×720 仪表为基准叠加显示，当前版本（`v0.9.0`）包含：中央媒体展示（`map` target）、顶部日期/天气与右侧三页多功能 BC 卡片（`panel` target）。

### 多功能 BC 三页卡片（v0.9.0 当前设计）

![多功能 BC 三页设计示意](docs/bc-three-cards-design.png)

- 右侧 `panel` target（slot `0x203`，`392×338 @ 1268,186`，全透明/无边框/无标题行），方向盘左侧 BC 按键短按按 **BC1 → BC2 → BC3 → BC1** 循环切换，底部 3 个页点指示当前页；取消自动切页，三页均静态、无动态光效，仅数据或页面变化时重绘。
- **BC1 · 车辆状态**：
  - Cockpit 预烘焙俯视车辆图（`car_schematic.js`）居中显示，轮胎条位于前/后轴位置；四轮胎压/胎温文本与对应轮胎条垂直对齐；
  - 底部四列：`蓄电池`（`12.4V / 77%`，电压与电量同字号同为白色，斜杠分隔）、`水温`、`机油`、`变速箱`（只显示温度数值，无状态小字）。
- **BC2 · 油耗里程**：
  - 2×2 布局：`总里程`、`行程里程`、`瞬时油耗`、`行程平均油耗`，油耗项带进度条；不显示小字副标题。
- **BC3 · 性能数据**：
  - 圆形 G-force 仪表（同心圆 + 十字轴 + 刻度 + 当前点/轨迹点），左侧 `纵向 G`、右侧 `横向 G` 仅显示带符号数值（无单位）；
  - 仪表下方胶囊显示 `Max G 0.62`（车机实时 G 值计算的最近 60 秒滚动最大值）；
  - 底部三列：`功率`、`扭矩`、`涡轮压力`，各带进度条；负功率/扭矩按 0 显示。
- **单位跟随车机设置**：温度 `°C/°F`、压力 `bar/psi/kPa`、里程 `km/mi`、油耗 `L/100km / MPG (US) / MPG UK / km/L`、功率 `kW/PS/hp`、扭矩 `N·m/lb-ft` 自动换算；G 值 / Max G 无单位，蓄电池固定 `V`/`%`；单位信号变化后 BC 自动重绘。
- 设计说明、数据来源、坐标与验证要点：[docs/v0.9.0-bc3cards.md](docs/v0.9.0-bc3cards.md)；设计示意图源文件：[docs/bc-three-cards-design.png](docs/bc-three-cards-design.png)。

### 仪表盘中央媒体与顶部日期/天气

下图中央媒体叠加布局源自 `v0.6.0` 设计确认稿；其中旧的两页 BC 卡片布局已由 `v0.9.0` 三页设计替代，中央媒体部分在 `v0.8.x` 中做了以下调整：

![中央媒体展示区与叠加层标注布局](docs/idrive7-cluster-media-layout.png)

![中央媒体展示独立图层（1088×480）](docs/idrive7-media-display.png)

| 中央媒体展示（v0.6.0 设计稿） | 历史 BC 第 2 页（v0.6.0 两页设计，已由 v0.9.0 三页替代） |
|---|---|
| ![仪表盘中央媒体展示与 BC 第 1 页](docs/idrive7-cluster-media.png) | ![仪表盘 BC 第 2 页](docs/idrive7-cluster-media-bc2.png) |

- 中央屏替换 `map` target（slot `0x100`，1088×480 @ 416,120）：封面放大模糊背景（`v0.8.3` 扩大为几乎铺满媒体区域并柔和羽化）、侧置封面、标题/歌手/专辑、两行歌词（第一行当前句高亮，第二行下一句预览）、底部进度条（深色底轨 + 明亮填充/圆点/时间小图层）、均衡条独立小图层；已移除封面光环与音乐图标；媒体不活跃时隐藏并释放中央区域。
- 顶部日期/天气（`panel` target，`480×78 @ 720,22`）：无底图/无边框/无竖线，单行天气图标 + 日期 + 天气，数据来自 Open-Meteo（需手机热点联网）。
- `v0.6.0` 设计说明、坐标与动效规格：[docs/idrive7-cluster-design.md](docs/idrive7-cluster-design.md)；历史 SVG 源文件：[docs/idrive7-cluster-media.svg](docs/idrive7-cluster-media.svg)、[docs/idrive7-cluster-media-bc2.svg](docs/idrive7-cluster-media-bc2.svg)、[docs/idrive7-cluster-media-layout.svg](docs/idrive7-cluster-media-layout.svg)、[docs/idrive7-media-display.svg](docs/idrive7-media-display.svg)、[docs/idrive7-cluster-factory.svg](docs/idrive7-cluster-factory.svg)；旧两页 BC 对比图（历史）：[docs/idrive7-bc-pages.png](docs/idrive7-bc-pages.png)。

> HUD 展示尚未出设计稿：后续主要展示导航相关数据，具体展示内容、布局与视觉样式待确认后补充。

## 适用范围与当前限制

### 适用车型与固件

当前只验证并允许：

- 2023 BMW G32 630GT，MGU / iDrive 7
- 固件 `P18_23w44.2-1-3`
- 原厂文件指纹匹配：
  - `/usr/bin/carlife`
  - `/usr/lib/libCarLife.so`
  - `/usr/lib/libCarLifeMedia.so`

`install.js` 会在激活前校验这些文件的 SHA-256；不匹配时会拒绝安装，不会覆盖原厂文件。

尚未验证/不支持：

- iDrive 8 / MGU21
- 其他 MGU 固件版本
- 除小米 CarWith 4.0.25 / CarLife+ 8.8.5 外的手机版本（可尝试，但未验证）

### 当前网络模式限制

**已实车验证：手机热点上行模式。**

实验性/未实车验证：

- **WLAN Direct / Wi-Fi Direct / P2P**：`v0.4.0` 已接入蓝牙协商、wpa_supplicant P2P / 原厂 `wlan_bridge` 和直连辅助脚本，但实车验证失败，`v0.5.0` 起暂停调试；默认配置改为 `mode: "phone_hotspot"`，优先使用手机热点。已有配置如需手动关闭直连，可设置 `"mode": "phone_hotspot"` 或 `"direct": {"enabled": false}`
- **车机热点模式**（`wlan_bridge`）：代码保留了发现和会话级出站规则路径，但当前版本未作为主要验证模式
- 多手机并发、复杂投影抢占等场景未完整验证

### 其他限制

- `carwith_projection` 应用已实现四页中文界面（Wi-Fi、手动连接、手机调试），但尚未实车验证；手机调试 API 返回的数据与 weather/vehicle 等字段仍需实车核对；
- 安装/更新 Receiver 不再自动重启 `carlife.service` 或车机，只写入 drop-in 并提示用户重启车机；重启前旧显示适配层/旧服务继续运行，重启后生效；
- 仪表盘媒体展示、顶部日期/天气和多功能 BC 依赖 `cluster-render >= 0.11.4`（来自 `robertnisipeanu/idrive-apps` 源）；歌词是否出现取决于手机 CarWith/CarLife 是否推送歌词行，缺失时显示“暂无歌词”；顶部/BC 使用 `panel 0x203` 时会隐藏原厂 `0x200` BC 卡片，需实车验证；
- Receiver 与 Bridge 受 MGU 权限模型限制无法合并为单一 OAP 应用（OAP 应用不能安装 root 服务/drop-in）；仍需两个组件，但安装/更新 Receiver 不再自动重启，由用户按 Store 提示手动重启；
- 天气以 UID `61010` 抓取（需组件 UID 在 `mgu-uplink` 允许列表中）；车辆数据/BC 按键依赖运行时生成或直接转换的 SOME/IP 配置与 `someip.node`，字段/权限仍需实车确认；
- 中控显示依赖 OEM CarLife 显示桥接适配层，会通过 drop-in 修改 `carlife.service` 启动参数，详见风险说明；
- 自动切换音频只适用于“单一已连接蓝牙手机 + 前排菜单只有单一蓝牙音源且无其他投影占用”的场景；
- 目标车辆必须保留原厂 CarLife 运行环境，不能同时安装冲突的 CarLife 适配器。

## 依赖与前置条件

- MGU Store / `mgu-deploy >= 0.8.2`
- `mgu-python >= 1.0.2`（实车验证为 1.0.4）
- `mgu-uplink >= 0.7.34`（实车验证为 0.7.34；手机热点上行、应用 Wi-Fi 设置与调试 API 地址来源，通过其 `/run/mgu-uplink/ctl.sock` 控制）
- `cluster-render >= 0.11.4`（仪表盘展示依赖，MGU Store 自动安装）。**来源确认**：`cluster-render@0.11.4.tgz` 来自 `https://github.com/robertnisipeanu/idrive-apps` 的 Release（不是本仓库自行打包）；U盘离线包把它放在 `mgu-repo/idrive-apps/` 并附 `mgu-copy.json`（`copyOf: github:robertnisipeanu/idrive-apps`）与 SHA-256 校验。`build-release.py` 优先使用本地缓存，其次校验仓库内原样保存的上游 TGZ 副本 `vendor/idrive-apps/cluster-render@0.11.4.tgz`（SHA-256 与上游一致，仅作构建后备，未重新打包），最后才联网下载；因此 U盘离线包始终包含 `mgu-repo/idrive-apps/cluster-render@0.11.4.tgz`
- 车机 Node.js `8.16.2`（ES2017）
- 原厂 CarLife 文件处于 `P18_23w44.2-1-3` 基线
- 原厂 `carlife.service` 用户为 UID `13005`，并存在 `/usr/lib/libschedconfig.so.1`
- 不需要安装 Cockpit+；只需 `cluster-render` 服务即可绘制仪表盘中央展示、顶部日期/天气和多功能 BC

## 安装步骤

### 1. 清理旧调试放通（如存在）

```sh
cat /var/opt/mgu-uplink/uids.d/jackiez-carlife-receiver 2>/dev/null
rm -f /var/opt/mgu-uplink/uids.d/jackiez-carlife-receiver
nft list table inet mgu_uplink | grep 65534 || echo "65534 cleaned"
```

### 2. 处理旧的 `mgu-carlife-plus`（建议）

新项目有自己的 `99-carwith-display.conf`，会覆盖旧项目 drop-in 的启动命令，但为避免两套接收器/drop-in 同时存在，建议先通过 MGU Store 卸载：

1. 先卸载旧 `jackiez_carlife_review` 应用；
2. 再卸载旧 `jackiez-carlife-receiver` 工具；
3. 不要手工删除旧项目文件，让 MGU Store 正常恢复原厂配置。

### 3. 安装/更新方式

#### 方式 A：车机联网（MGU Store 在线来源）

1. 打开车机 MGU Store；
2. 进入 **Sources / 来源 → Add source**；
3. 输入：
   ```text
   HinSIU/carwith-mgu
   ```
4. 选择 **Releases**；
5. 刷新商店；
6. 只点击 **CarWith Bridge** 的安装/更新即可：MGU Store/updater 会按 `requires` 自动先安装或更新 **CarWith Receiver** 以及 `mgu-python`/`mgu-deploy`/`cluster-render` 依赖，不需要手动先点 Receiver；
7. 新增 `carwith-mediasource.service`、`carwith-cluster.service`、`carwith-vehicle.service` 等 systemd 服务后，按 Store 提示重启一次车机。

#### 方式 B：U盘离线安装/更新（直接复制生成文件）

适用于车机没有网络或希望离线安装/更新。后续每次更改由构建脚本直接生成 U盘目录，**不需要在电脑上执行安装，也不需要再运行 `mgu-install.js usb-repo`**。

1. 构建/发布时自动生成 U盘目录（本地构建命令只生成文件，不安装到任何设备）：
   ```sh
   python tools/build-release.py --out dist --tag v0.9.0 --repo HinSIU/carwith-mgu
   ```
   生成：
   ```text
   dist/usb/mgu-repo/carwith-mgu/
   ├── catalog.json
   ├── mgu-copy.json
   ├── carwith_projection@<version>.tgz
   └── carwith-receiver@<version>.tgz
   ```
   同时生成带版本号的压缩包 `dist/carwith-mgu-usb-<version>.zip`（当前为 `dist/carwith-mgu-usb-0.9.0.zip`）；U盘目录和压缩包始终包含 `mgu-repo/idrive-apps/`（`cluster-render@0.11.4.tgz` 来自 `robertnisipeanu/idrive-apps`，构建时优先使用校验过的本地/仓库内原样副本，离线安装时自动满足仪表盘展示依赖）。
   - `mgu-copy.json` 自动写入 `{"copyOf":"github:HinSIU/carwith-mgu"}`，与在线来源保持一致，因此之前通过在线来源安装的组件可以直接从 U盘更新；
   - `catalog.json` 中的 `artifact.url` 使用同目录相对文件名，产物大小和 sha256 与发布包一致；
   - U盘内目录名保持 `mgu-repo/carwith-mgu/` 不带版本号，避免升级后新旧目录并存；版本号只体现在发布压缩包文件名和内部 `catalog.json` 的组件版本中。
2. 将 U盘插到电脑，把 `dist/usb/` 下的 `mgu-repo` 整个文件夹复制到 U盘根目录（或把 `dist/carwith-mgu-usb-<version>.zip` 解压到 U盘根目录），使 U盘包含：
   ```text
   <U盘>/mgu-repo/carwith-mgu/
   <U盘>/mgu-repo/idrive-apps/   # 可选：cluster-render 依赖
   ```
   - 更新时用新生成的 `mgu-repo/carwith-mgu/` 覆盖旧文件夹即可；
   - 不要只替换 `catalog.json`，`.tgz` 产物必须一起更新。
3. 将 U盘插到车机 USB 接口，打开 MGU Store：
   - 等待 Store 识别 U盘；在 **Sources / 来源** 中应出现 USB 来源（如 `USB: <U盘标签>`）；
   - 在 **Store** 或该 USB 来源中只选择 **CarWith Bridge**，点击安装/更新；
   - Store/updater 会按 `requires` 自动从同一个 U盘安装或更新 **CarWith Receiver** 以及所需依赖；
   - 新增/更新 systemd 服务后，按 Store 提示重启一次车机。
4. 安装完成后可拔掉 U盘；以后更新直接复制新生成的文件到 U盘即可。

> 说明：`CarWith Receiver` 在商店中仍单独列出，便于查看状态或排查依赖；正常安装/更新只需要操作 `CarWith Bridge`。
>
> U盘方式前提是车机已安装 MGU Store/updater（含依赖解析）。如果车机还没有 MGU Store，需要先按 MGU Store 官方说明完成首次安装；本项目只提供组件包，不在电脑上执行安装。
>
> 如果之前不是从 `github:HinSIU/carwith-mgu` 来源安装的（例如手工 `mgu-deploy` 或其它来源），U盘来源可能不会被视为同一来源；建议先按在线方式添加来源，或卸载旧来源后安装。
>
> 安装/更新仍会触发显示适配层 drop-in 写入与 `carlife.service` 重启，风险与回滚见 [docs/v0.3.0-display-adapter.md](docs/v0.3.0-display-adapter.md) 和 [docs/v0.4.0-wlan-direct.md](docs/v0.4.0-wlan-direct.md)。

首次安装/更新后可以检查：

```sh
cat /var/opt/mgu-uplink/uids.d/carwith-receiver
# 应为 61010

systemctl status carwith-netd carwith-navd carwith-transport carwith-mediasource carwith-cluster carwith-vehicle carwith-ui carlife.service --no-pager
```

## 使用步骤

### 1. 建立手机热点上行

在车机 MGU Store / `mgu-uplink` 中将车机 Wi-Fi 连接到手机热点（也可在 **CarWith Bridge** 应用的“Wi-Fi 设置”页操作），确认：

```sh
cat /run/mgu-uplink/status.json
```

状态为 `online`，且 `mgu-uplink` 的允许 UID 包含 `61010`。

### 2. 手机连接 CarWith

1. 手机打开 CarWith；
2. 手机连接到同一手机热点网络环境；
3. 在 CarWith 中开始无线连接；
4. 稍等片刻，车机自动发现手机并发起 CarLife 会话；
5. 中控屏幕应出现 CarWith 投屏画面。

### 2b. WLAN Direct（已暂停调试）

`v0.5.0` 起默认配置改为 `mode: "phone_hotspot"`，WLAN Direct 暂停开发调试；代码和配置项保留，后续再恢复实车验证。

- 如果旧配置仍是 `mode: "auto"` 且发现直连干扰，可将 `/var/opt/carwith/config.json` 的 `mode` 改为 `"phone_hotspot"` 或设置 `direct.enabled: false`，然后执行 `systemctl restart carwith-transport.service`；
- 历史说明见 [docs/v0.4.0-wlan-direct.md](docs/v0.4.0-wlan-direct.md)。

### 3. 应用界面（CarWith Bridge）

在 MGU Store 中打开 **CarWith Bridge** 应用，界面提供三块功能：

- **CarWith 连接**：主页显示当前 CarWith 与手机热点状态；主按钮按状态显示“连接 CarWith / 取消连接 / 断开 CarWith”。手动断开后暂停自动连接，重新点击“连接 CarWith”或重启后恢复自动连接。
- **Wi-Fi 设置**：可开关 Wi-Fi、允许 5 GHz、扫描网络并连接手机热点；加密新网络通过 ID7 系统输入键盘输入密码；进入“忘记已保存网络”可移除已保存配置。
- **手机调试**：开启后显示 `http://<车机热点IP>:<端口>` 及访问地址二维码；手机关闭 CarWith 后扫描二维码即可打开调试 Web 页面，同一手机热点下的电脑也可直接访问（无需 adb）。页面显示实时状态、每 2 秒刷新的调试数据与日志，并支持“下载调试数据包”（`carwith-debug-*.tgz`）：
  - `GET /`：中文调试 Web 页面；
  - `GET /api/status`：服务、连接与热点状态；
  - `GET /api/debug`：调试数据汇总 JSON（`status`/`transport`/`nav`/`media`/`weather`/`vehicle` 等）；
  - `GET /api/logs?lines=100`：最近 `carwith-*` 服务日志（`lines` 上限 300）；
  - `GET /api/bundle`：下载调试数据包（状态快照、运行数据、媒体封面、最近 300 行日志）。
  - `v0.8.2` 起服务启动后自动开启（`--no-auto-debug` 可关闭）；可在页面修改端口 `1024–65535`；端口被占用时接口不启用并提示“端口 X 已被占用，请更换端口”；关闭开关后本次运行期间不再自动开启；接口只读、只绑定手机热点 IP；状态文件 `/run/carwith/debug-api.json`。

> 以上应用界面为 `v0.7.0` 首次实现、`v0.8.0` 增加二维码与调试 Web 页面，待实车验证；设计与接口说明见 [docs/v0.7.0-app-ui.md](docs/v0.7.0-app-ui.md)、[docs/app-ui-design.md](docs/app-ui-design.md)、[docs/v0.8.0-bc-web.md](docs/v0.8.0-bc-web.md)。

### 4. 音频

- 播放音乐或导航语音后，`carwith-mediasource.service` 会尝试自动切换到已连接手机的蓝牙音频源；
- 通常等待约 5–10 秒即可有声音；
- 如果自动切换没有触发，可在车机媒体菜单中手动切换到手机蓝牙音频。

### 5. 仪表盘展示（中央屏 + BC 多功能卡）

当前仪表盘修改集中在两块：**中央屏** 和 **右侧 BC 多功能卡**；顶部日期/天气作为中央展示区上方的附加信息层。

**中央屏（`map` target，1088×480 @ 416,120）**

- 播放音乐时显示沉浸式媒体展示：歌曲封面放大模糊背景、沿两侧大括号轮廓羽化；左侧封面、右侧歌名/歌手/专辑；两行歌词（第一行当前高亮、第二行下一句淡色；手机未推送歌词时显示“暂无歌词”）；底部进度条；
- 均衡条、封面光环、旋转虚线环和进度圆点使用小尺寸独立图层动效；媒体不活跃时隐藏并释放中央区域，恢复原厂中央地图；
- 顶部日期/天气（`panel` target，480×78 @ 720,22）：无底图、无边框、无竖线，单行显示天气图标 + 日期 + 天气；天气由 `weather_fetch.py` 通过 Open-Meteo 获取，默认上海坐标，30 分钟刷新，缺失显示 `--`。

**右侧 BC 多功能卡（`panel` target，392×338 @ 1268,186）**

- 全透明底、无边框、无标题行，不遮挡右侧表盘刻度；
- 第 1 页：俯视车辆、四轮胎压/胎温，底部 `12V`、机油温度、变速箱油温度；
- 第 2 页：左列瞬时油耗 + 平均油耗，右列功率 + 扭矩，带进度条扫光、端点脉冲、标签竖条脉冲和背景光晕呼吸；
- `v0.8.0` 起不自动切页；短按方向盘左侧 BC 按键切换第 1/2 页（长按不切页，按键信号来自 `de.bmw.body.Light` 的 `operationColumnStalks` bit `0x40`，`KombiIF.statusKombiSelection` 作为后备）。

数据来源与绘制：

- 媒体/歌词：`carwith-transport` 写入 `/run/carwith/media.json`、`/run/carwith/media-cover.bin`；
- 车辆数据：`carwith-vehicle.service` 读取 SOME/IP 信号并可选通过只读 TASU/UDS 读取 12V/燃油流量/变速箱油温，写入 `/run/carwith/vehicle.json`（含 `uds`、`udsError`、`torqueRawNm` 等诊断字段），`/run/carwith/vehicle-extra.json` 可补充 `v12`、`instFuelL100`；
- 天气：`carwith-cluster.service` 定时调用 `weather_fetch.py`，缓存到 `/run/carwith/weather.json`（失败 60 秒后重试）；
- 歌词下一句：`carwith-cluster.service` 切歌时以 UID 61010 调用 `lyrics_fetch.py` 获取在线 LRC，缓存到 `/run/carwith/lyrics-lrc.json`（需手机热点联网；离线时第二行留空）；
- 绘制：`carwith-cluster.service` 通过 `cluster-render >= 0.11.4` 输出到 `map` 和 `panel` 图层。`panel 0x203` 显示时原厂 `0x200` BC 卡片会被隐藏，用于替换为多功能 BC。

> 以上仪表盘展示均为 `v0.6.0` 首次实现，待实车验证；风险、回滚与验证清单见 [docs/v0.6.0-cluster-overlay.md](docs/v0.6.0-cluster-overlay.md)。

### 6. 高德导航与 HUD

在 CarWith 投屏中打开高德地图并开始导航。当前版本会：

- 抓取到 `0x10030` 导航动作/距离/路名；
- 接收 `0x10026` 导航模块状态；
- 将导航 turn/guidance 信息送入原厂 CarLife 桥接层。

导航信息写入：

```text
/run/carwith/nav.json
```

> 注意：HUD 独立渲染尚未实现，当前也不会向 HUD 直接投 CarLife 视频流。按 [项目计划](docs/project-plan.md)，HUD 是后续两条产品主线之一，主要展示导航相关数据；**具体展示内容、布局和视觉样式待确定**，确认后再补充 HUD 设计稿与实现说明。

### 7. 断开与卸载/回滚

- 手机端断开 CarWith 或停止投屏后，会话自动结束；
- 通过 MGU Store 卸载 `CarWith Bridge`，再卸载 `CarWith Receiver`；
- `install.js deactivate` 会恢复或删除 `/etc/systemd/system/carlife.service.d/99-carwith-display.conf`，不再自动重启 `carlife.service`，需手动重启车机生效；
- 如果需要查看显示适配层安装前状态，可查看 `/var/opt/carwith/display-state.json`，不要手工删除 drop-in 后再卸载；
- 卸载不会自动删除 `/var/opt/carwith/config.json` 和诊断文件，可按需手工清理 `/var/opt/carwith/`。

## 风险告知

`v0.5.x` / `v0.6.x` / `v0.7.x` / `v0.8.x` 包含原厂 CarLife 显示/音频适配层、仪表盘展示、多功能 BC、MGU 应用界面、手机调试 API/Web 页面与 BC 按键切页：

- 安装/激活时会校验原厂 CarLife 文件指纹、写入独立的 systemd drop-in `99-carwith-display.conf`、重启原厂 `carlife.service`；
- 仪表盘展示依赖 `cluster-render >= 0.11.4`：中央屏占用 `map` target（slot 0x100），媒体活跃时接管原厂中央地图区域，媒体不活跃/会话结束后释放；顶部日期/天气和右侧多功能 BC 使用 `panel` target（slot 0x203），显示时会隐藏原厂 `0x200` BC 卡片；
- 媒体内容来自手机 CarWith/CarLife 推送，可能出现延迟、缺失或与车机蓝牙媒体源不一致；车辆数据来自 SOME/IP 与只读 TASU/UDS（字段/单位/该车型 ECU 是否应答待实车验证），天气来自 Open-Meteo、歌词下一句来自网易云音乐公开接口（均需车机通过手机热点访问外网）；
- 若旧配置仍是 `mode: "auto"`，车机可能尝试 WLAN Direct 蓝牙连接；默认已改为 `phone_hotspot`，也可手动设置 `mode: "phone_hotspot"` 或 `direct.enabled: false`；
- 适配层异常可能影响原厂 CarLife 的显示、音频或启动；
- 安装/回滚期间原厂 CarLife 界面会短暂中断；
- 自动切换蓝牙音源会改变车机当前媒体源（仅在满足单一蓝牙手机/单一音源且无其他投影占用时执行）；
- BC 按键采集依赖 `de.bmw.body.Light` 的 `operationColumnStalks` bit `0x40`（`KombiIF.statusKombiSelection` 后备），需实车验证字段/时序；BC 卡片不再自动切页；
- 应用内 Wi-Fi 控制通过 `carwith-ui` root 服务转发到 `mgu-uplink`；修改 Wi-Fi 会影响车机手机热点上行与依赖它的 CarWith/天气/调试功能；
- 手机调试 API 开启后会在手机热点内暴露只读调试数据（路名、媒体、车辆数据等），并临时向 `inet mgu_uplink` 的 input 链和主机 `ip filter input` 链各添加一条仅放行调试接口的 `carwith-debug` 规则（`v0.8.3` 起两条链同时维护；只加 `mgu_uplink` 会被 `ip filter input` 以 `Blocking unknown connection` 丢弃）；`v0.8.2` 默认自动开启以便应用打不开时仍可获取调试数据；如热点内有不可信设备，可在应用内关闭开关、重启后加 `--no-auto-debug`，或停止 `carwith-ui.service`；关闭接口/热点断开/停止服务时自动移除规则；
- 诊断包可能包含路名、设备地址、蓝牙地址、媒体元数据和封面等隐私信息，调试结束后请删除。

完整风险与回滚步骤见：
- [docs/v0.3.0-display-adapter.md](docs/v0.3.0-display-adapter.md)
- [docs/v0.4.0-wlan-direct.md](docs/v0.4.0-wlan-direct.md)
- [docs/v0.5.0-cluster-media.md](docs/v0.5.0-cluster-media.md)
- [docs/v0.6.0-cluster-overlay.md](docs/v0.6.0-cluster-overlay.md)
- [docs/v0.7.0-app-ui.md](docs/v0.7.0-app-ui.md)
- [docs/v0.8.0-bc-web.md](docs/v0.8.0-bc-web.md)

## 诊断包导出

`carwith-netd` 每 60 秒自动生成：

```text
/var/opt/carwith/diagnostics/carwith-diag-latest.tgz
```

需要立即生成时：

```sh
/var/opt/mgu-python/current/bin/python3 /var/opt/carwith-receiver/current/payload/diag/collect_diag.py --quiet
```

诊断包包含：

- `systemctl` 状态和 journal 日志（carwith-netd / navd / transport / mediasource / cluster / vehicle / ui / carlife.service）
- `ip` 地址/路由/邻居/规则、`ip -d link`、`wlan_bridge` bridge port、`/tmp/spp` 端点、nftables 规则
- `p2p-status`：只读读取 wpa_supplicant 接口、P2P role/group/peers、bridge port
- `wpa-bus` / `bluetooth-bus`：wpa_supplicant 与原厂 connectivity D-Bus 服务列表
- `/run/carwith/` 下的 `status.json`、`transport.json`、`nav.json`、`media.json`、`media-cover.bin`、`weather.json`、`vehicle.json`、`vehicle-extra.json`、发现快照；应用界面/调试 API 相关状态与服务日志
- 显示桥接 `trace.log`、`display-state.json`、`carlife.service` drop-in
- 控制帧抓包 `captures/transport-latest.ndjson`
- 配置和 UID 文件

导出到电脑后可以用于问题分析；分享前请注意隐私脱敏。

## 仓库结构

```text
carwith-mgu/
├── packages/
│   ├── receiver-tool/
│   │   ├── component.json
│   │   ├── install.js
│   │   ├── units/                 # netd / navd / vehicle / transport / mediasource / cluster / ui
│   │   ├── payload/
│   │   │   ├── common/            # CarLife 帧/Protobuf
│   │   │   ├── netd/              # 状态机、配置、防火墙、发现
│   │   │   ├── navd/              # NavState 与 navd 服务
│   │   │   ├── transport/         # 发现、WLAN Direct 调度、CarLife 会话、媒体/歌词解析、显示桥接客户端
│   │   │   ├── cluster/           # 仪表盘中央媒体/日期天气/BC 渲染、车辆数据桥、天气抓取、cluster-render 客户端、字体图集、封面解码
│   │   │   ├── ui/                # 应用 UI 控制桥接、调试 Web 页面/数据包、手机调试 API、nft 入站规则
│   │   │   ├── direct/            # P18 蓝牙/wpa_supplicant 直连辅助脚本与只读探针
│   │   │   ├── display/           # OEM CarLife 显示桥接适配层
│   │   │   ├── mediasource/       # 自动蓝牙媒体源选择
│   │   │   └── diag/              # 诊断收集
│   │   └── display/               # GPL 来源说明与适配层源码
│   ├── projection-app/            # OAP 应用（CarWith Bridge：四页中文 RHMI 界面、系统输入键盘、调试地址二维码）
│   └── lab-tools/                 # 抓包代理、回放、解码、脱敏
├── tests/
│   ├── python/                    # Python 单元测试
│   └── node/                      # Node 测试
├── docs/                          # 实施方案、协议笔记、进度、风险说明
├── tools/                         # 检查与发布脚本
├── CHANGELOG.md
├── catalog.json                    # 发布产物清单（由 build-release 生成）
└── .github/workflows/              # Checks / Release
```

## 本地开发与检查

```sh
python tools/run-checks.py
```

会执行：

- Python compileall
- Python unittest（当前 86 个测试，含 UI 服务、调试 API/Web 页面/数据包、双链 nft 规则、手动连接状态机、应用界面构造、天气 stdout 模式、调试自动开启与端口占用恢复、在线歌词 LRC 解析）
- Node 测试（当前 8 个：媒体源选择、仪表盘渲染、cluster 服务三页切换、车辆数据桥/服务、单位解码换算、应用 UI 模型与运行时模拟）
- JSON 校验
- JS 语法检查

生成发布包：

```sh
python tools/build-release.py --out dist --tag v0.9.0 --repo HinSIU/carwith-mgu
```

产物：

```text
dist/
├── carwith-receiver@0.9.0.tgz
├── carwith_projection@0.9.0.tgz
├── catalog.json
├── carwith-mgu-usb-0.9.0.zip        # 解压到 U盘根目录即可离线安装/更新
├── usb/mgu-repo/carwith-mgu/        # 直接复制到 U盘根目录的 mgu-repo
└── receiver-fixture/
```

推送 `v*.*.*` tag 时，GitHub Actions 会自动运行检查、构建并发布版本 Release 以及 `catalog` Release（Release 同时附带带版本号的 `carwith-mgu-usb-<version>.zip`）：

```sh
git tag v0.9.0
git push origin v0.9.0
```

> 每次发布新版本都必须同步更新 `CHANGELOG.md` 和 Release 说明，明确记录改动内容。

## 后续计划

后续产品主线调整为两块：**仪表盘展示** 和 **HUD 展示**。完整路线、里程碑与验收原则见 [docs/project-plan.md](docs/project-plan.md)。

### 主线 A：仪表盘展示

仪表盘只修改 **中央屏** 和 **BC 多功能卡** 两块：

1. **中央屏**
   - 当前：`map` target 媒体展示（封面模糊背景、大括号渐变、侧置封面、标题/歌手/专辑、两行歌词、底部进度条、均衡条/光环/进度圆点动效）+ 顶部 `panel` 日期/天气；
   - 待办：`v0.6.0` 实车验证与回退验证（`panel 0x203` 兼容性、歌词推送、封面解码、字体/布局、天气联网）；根据实车结果修正数据/布局，媒体不活跃时可靠恢复原厂中央区域。
2. **BC 多功能卡**
   - 当前：`panel` target 两页布局（第 1 页胎压/胎温/12V/机油/变速箱油温；第 2 页瞬时油耗/平均油耗/功率/扭矩），`carwith-vehicle.service` 通过 SOME/IP 提供车辆数据；
   - 待办：实车验证 SOME/IP 接口、权限、字段与单位；补齐 12V 电压和瞬时油耗可靠来源（无来源时保持 `--`）；完善两页数据/布局，后续接入 BC 按键切换并保持原厂表盘刻度可见。

### 主线 B：HUD 展示

HUD 后续主要展示 **导航相关数据**，不直接投放 CarLife 视频流：

1. **导航数据基础**
   - 以 `/run/carwith/nav.json`、`0x10030` / `0x10026` 为基础，补齐转向类型、距离、路名、车道等字段映射与超时清理；
   - 无导航数据时保持 HUD 原厂内容或隐藏自绘图层，并处理与原厂导航/其它 HUD 应用的冲突让出。
2. **HUD 展示内容与布局（待确定）**
   - 先完成车机 HUD 可用渲染通道/目标能力验证；
   - **具体展示内容、布局、字号/配色、字段优先级和刷新频率均未确定**，待实车能力确认与设计稿评审后再进入实现，不在当前版本预设最终方案。

### 支撑与维护

- 保持手机热点连接、中控投屏、音频路由、诊断包、U盘离线安装/更新的稳定；
- WLAN Direct 继续暂停，不作为当前主线；
- `carwith_projection` 应用界面（Wi-Fi 设置、手动连接/断开、手机调试 API/Web 页面/二维码）已在 `v0.7.0/v0.8.0` 实现；BC 卡片已取消自动切页并接入 BC 按键；`v0.8.1` 修复性能、安装流程、天气/车辆数据、歌词与媒体视觉问题；`v0.8.2` 修复入口打开时序并默认自动开启调试 Web、落盘调试状态；`v0.8.3` 修复 oap-sdk 生命周期、`:8787` 双链放行、UDS 12V/变速箱油温/瞬时油耗、功率扭矩钳制、BC2 静态化、虚化背景与下一句歌词；`v0.9.0` 重构为 BC1 车辆状态 / BC2 油耗里程 / BC3 性能数据三页，增加 G-force/Max G、cockpit 俯视车辆图与单位跟随车机设置，仍需实车复测；后续按实车结果修正，不改变两条展示主线。

## 许可与来源声明

项目整体采用 **GPL-3.0-only**。显示适配层源码/预编译 `.so`、媒体源选择逻辑、SOME/IP 配置以及 P18 蓝牙/wpa_supplicant 直连辅助脚本参考/复用自 GPL-3.0-only 的 `JackieZ123430/mgu-carlife-plus`；OAP 平台接口元数据参考 `idrive7-apps`；仪表盘展示复用 MPL-2.0 的 cluster-render JS 客户端、Apache-2.0 的 jpeg-js 解码器，并使用 SIL OFL 1.1 的 Noto Sans CJK 字体图集；车辆信号解码参考 GPL-3.0-only 的 `idrive7-cockpit-plus`，SOME/IP 配置生成器改写自 MIT 许可的 `idrive7-apps`，天气数据来自 Open-Meteo（CC BY 4.0）；调试页面二维码使用 Project Nayuki qrcodegen（MIT）。详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)、[packages/receiver-tool/display/NOTICE.md](packages/receiver-tool/display/NOTICE.md)、[packages/receiver-tool/direct_source_notice.md](packages/receiver-tool/direct_source_notice.md) 以及 `packages/receiver-tool/payload/cluster/` 下的许可文件。
