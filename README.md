# CarWith MGU Bridge

BMW MGU / iDrive 7 的 CarWith / CarLife 无线接收、仪表盘扩展显示、车辆数据与手机调试项目，采用 **GPL-3.0-only**。不修改原厂固件或原厂二进制文件。

- 正式发布：**v0.10.2**（MGU Store catalog）
- 开发预发布：**v0.10.5-dev**（`dev` 分支，不进入 catalog）
- 开发版 Release：<https://github.com/HinSIU/carwith-mgu/releases/tag/v0.10.5-dev>
- MGU Store 目录：<https://github.com/HinSIU/carwith-mgu/releases/tag/catalog>
- 测试 U 盘包：`dist/carwith-mgu-usb-0.10.5.zip`（10,114,308 字节，SHA256 `8758b67e0be76c692d5a032b7e5d4d50ce3dad5aaa086a3b12a34d2931ae8bc2`）

## 最新设计图

![CarWith 仪表盘与扩展区当前实现](docs/cluster-v0.10.4-preview.png)

展示内容为当前实际渲染实现：中央媒体区 + 导航时顶部 ETA / 非导航顶部 xView + 右侧 BC 三页卡片；导航时 xView 回到底部。

## 展示设计详解

### 1. 中央媒体区（`map` target）

![中央媒体区设计示意](docs/design-central-media.svg)

- **位置**：`map` target（slot `0x100`），`1088×480 @ 416,120`，图层顺序：内容层 z0、均衡条 z2、进度/时间 z3。
- **背景**：封面按原厂中央大括号（透镜）轮廓清晰裁切（不再整体模糊），四周 46px 羽化并压暗，叠加暖/冷微光与暗色渐隐；不显示硬边框。
- **封面**：`184×184 @ (316,82)`，圆角 20，无描边/缝线，仅保留两层自适应柔和冷色阴影（亮背景自动减弱约 58%）。
- **文字**：歌名 42px 白色粗体，歌手 24px，专辑 18px；`y=226` 细分隔线。
- **歌词**：只显示 CarLife 最新推送的一句，34px 居中（超宽自动 28px 均衡拆成两行），不联网、不显示上一句/下一句。
- **进度与均衡**：6px 深色玻璃底轨 + 白蓝渐变亮芯与柔和泛光（无圆点，时间 16px）；24 根均衡条 `288×56`，播放时跳动、暂停时冻结。
- **显示/释放**：媒体不活跃时隐藏 `map` 三个图层并释放中央槽位，恢复原厂中央地图。

### 2. 顶部导航 ETA（`panel` target，仅导航中）

![顶部导航 ETA 设计示意](docs/design-top-eta.svg)

- **位置**：`panel` target（slot `0x203`），默认 `480×78 @ 720,22`，层级 z22；2× 预览见设计图。
- **样式**：透明无底卡，`[细线旗帜] 12.4 km  [细线时钟] 14:35  80 min`；无竖线。
- **字号/配色**：主读数 `12.4`、`14:35` 为 26px 白色粗体；单位 `km` 与剩余时长 `80 min` 为 16px 蓝灰 `#8EA6BF`；旗杆橙点 `#FF9A4A`；字体图集使用 Medium (500) 字重。
- **导航状态驱动布局**：`nav.json` 中 `active=true` 且 `stale!==true` 时显示顶部 ETA，同时 xView 回到底部；非导航时隐藏 ETA，xView 显示在顶部。`0x10030 action=3`、`0x10026` 导航停止或 stale 自动退出导航状态。
- **数据来源**：优先读取 `nav.json` 的全程字段 `remainingDistanceMeters`、`remainingTimeSeconds`、`etaEpochSeconds`。实测 CarWith `0x10030` 只提供当前路段 `totalDistance` 与 `distanceToManeuverMeters`（下一路口距离），没有全程时间/ETA；缺失全程字段时改用下一路口距离 + 实车车速估算到达时间与剩余分钟，从而实车导航时能显示顶部 ETA。距离 ≥1000m 显示 `km`，否则显示 `m`。
- **位置微调**：应用“显示设置” → `ETA 垂直位置`，默认 `22`，可调 `8–120`，写入 `display.etaY`。

### 3. xView（`panel` target：非导航顶部 / 导航底部）

![底部 xView 设计示意](docs/design-bottom-xview.svg)

- **位置**：`panel` target（slot `0x203`），`480×78`，层级 z20。非导航时在顶部 `@ 720,22`；导航激活时回到底部 `@ 720,xviewY`（默认 `600`）。
- **样式**：透明无底卡极简单行 `[细线海拔图标] 45 m | [细线指南针] 南 184°`。
- **字号/配色**：主读数 32px 白色；单位 `m` 为 16px 蓝灰；方向 28px；细线山峰图标 31px + 橙色上升箭头；细线指南针环 + 橙色菱形指针随航向旋转；中间渐隐细竖线。
- **缺失状态**：海拔缺失显示 `--`；航向缺失显示 `方向 --`；不显示日期/天气、不联网。
- **位置微调**：应用“显示设置” → `xView 垂直位置`，调整导航时底部 xView 的 `y`，默认 `600`，可调 `520–642`，写入 `display.xviewY`。

### 4. 右侧 BC 三页卡片（`panel` target）

![BC 三页卡片设计示意](docs/design-bc-cards.svg)

- **位置**：`panel` target（slot `0x203`），`392×338 @ 1268,186`，透明底、无边框、无标题行；`panel 0x203` 显示时替换原厂 `0x200` BC 卡片。
- **BC1 车辆状态**：俯视车辆图 + 四轮胎压/胎温；底部 `蓄电池`（电压/电量上下两行）、`水温`、`机油`、`变速箱`。
- **BC2 油耗里程**：2×2 布局：`行程里程`、`总里程`、`瞬时油耗`、`行程平均油耗`，油耗项带进度条。
- **BC3 性能数据**：G-force 圆形仪表（半径 78）+ 纵向/横向 G + `Max G`（60 秒滚动最大）+ 功率/扭矩/涡轮压力（`×0.01 bar`）进度条。
- **交互与刷新**：方向盘左侧 BC 键短按 `BC1 → BC2 → BC3 → BC1` 循环（不自动切页、无页点）；车辆数据 200ms 写入、绘制 120ms 轮询；单位跟随车机设置换算；缺失显示 `--`。

### 5. 显示开关与 target 占用

| 控制项 | 作用 | 说明 |
|---|---|---|
| `中央媒体区` | 控制 `map` target | 关闭隐藏媒体图层并释放 `map`，恢复原厂中央地图 |
| `扩展区` | 控制 `panel` target | 统一控制顶部 ETA、xView、右侧 BC 卡；关闭全部隐藏并释放 `panel 0x203`，约 3 秒后恢复原厂 `0x200` BC 卡片 |
| `xView 垂直位置` | 调整导航时底部 xView 的 `y` | 默认 600，可调 520–642；非导航顶部固定 y=22 |
| `ETA 垂直位置` | 调整顶部 ETA 的 `y` | 默认 22，可调 8–120 |

- 旧配置 `display.top` / `display.bc` 自动兼容为统一 `panel` 开关（两者均开才视为扩展区开启，否则统一关闭）。
- 配置保存到 `/var/opt/carwith/config.json` 的 `display`（`media` / `panel` / `xviewY` / `etaY`），镜像到 `/run/carwith/display.json`。

## 其他功能

- **CarWith / CarLife 连接**：手机热点模式自动发现连接、中控投屏、蓝牙媒体源自动切换；断连或视频停止 12 秒自动清理会话。
- **应用界面**：五页中文 ID7 RHMI 原生界面（CarWith 连接 / Wi-Fi 设置 / 忘记已保存网络 / 手机调试 / 显示设置），支持系统输入键盘与离线二维码。
- **手机调试**：只读调试 Web/API（默认 8787）、状态快照、日志、调试数据包/诊断包；调试数据包新增 `system.json`（开机时长、内核/内存摘要、上次启动/内核告警与 failed units）与 `protocol.json`（控制服务字段摘要/图标元数据与 `nav-icon.*`），便于后续协议与导航功能开发。
- **车辆数据**：SOME/IP 车辆信号 + 只读 TASU/UDS，单位跟随车机设置自动换算。

## 安装与使用

**适用环境**：2023 BMW G32 630GT，MGU / iDrive 7，固件 `P18_23w44.2-1-3`；车机需有 MGU Store / updater。依赖 `mgu-deploy >= 0.8.2`、`mgu-python >= 1.0.2`、`mgu-uplink >= 0.7.34`、`cluster-render 0.11.4`。

### 方式 A：MGU Store 在线安装

1. MGU Store → Sources/来源 → Add source → 输入 `HinSIU/carwith-mgu`，选择 Releases 并刷新。
2. 只点击安装/更新 **CarWith Bridge**，Store 会自动安装/更新 **CarWith Receiver** 及依赖。
3. 安装完成后**手动重启一次车机**使服务与显示适配层生效。

### 方式 B：U 盘离线安装

1. 解压 `carwith-mgu-usb-<version>.zip` 到 U 盘根目录，得到 `mgu-repo/carwith-mgu/` 与 `mgu-repo/idrive-apps/`。
2. 插入车机 USB，在 MGU Store 中选择 **CarWith Bridge** 安装/更新。
3. 按提示手动重启车机。

### 使用流程

1. 手机开启个人热点，车机连接该热点（应用“Wi-Fi 设置”或 `mgu-uplink`）。
2. 手机打开 CarWith 并开始无线连接；车机自动建立 CarLife 会话并投屏。
3. 需要时在应用“CarWith 连接”页手动连接/取消/断开；在“显示设置”页控制显示区域与位置。
4. 音频自动切换由 `carwith-mediasource` 尝试选择蓝牙媒体源，手动选择仍可兜底。

### 手机调试

应用“手机调试”页可开启/关闭只读调试接口、修改端口并显示访问地址二维码（需与车机同一手机热点）：

```text
http://<车机热点IP>:8787/
```

- `/api/status`：服务/连接/热点状态
- `/api/debug`：状态、transport/nav/media/vehicle/protocol 等快照
- `/api/protocol`：当前会话控制服务协议摘要（`protocol.json`）
- `/api/logs?lines=100`：最近服务日志与应用日志
- `/api/bundle`：下载 `carwith-debug-*.tgz` 调试数据包（含 `protocol.json`、`nav-icon.*`）

`carwith-netd` 每 60 秒还会在 `/var/opt/carwith/diagnostics/` 生成诊断包；分享前请脱敏。

## 开发与发布

```sh
# 离线检查（85 Python + 8 Node）
python tools/run-checks.py

# 本地构建
python tools/build-release.py --out dist --tag v0.10.5-dev --repo HinSIU/carwith-mgu
```

- `dev` 推送自动运行 Checks；开发测试使用 `v*-dev` tag（预发布，不更新 Store catalog）。
- 测试通过后合并 `dev → main`，打正式 `v*.*.*` tag 并推送，触发 Release workflow：自动检查、构建、发布 GitHub Release、`catalog` 与 U 盘包。
- 每次发布同步更新 `CHANGELOG.md`、Release 说明、README 版本与 U 盘包记录。

## 已知限制

- HUD 独立渲染尚未实现；当前仅规划导航数据接入。
- WLAN Direct / P2P 直连暂停调试，默认使用手机热点模式。
- 应用界面仍需更多实车验证；调试接口默认自动开启且只读但不带 Token，注意网络环境。
- 顶部 ETA 在 CarWith `0x10030` 不提供全程里程/时间/ETA 时，按下一路口距离与当前车速估算，可能随车速/路况变化并在停车时使用保守默认速度；仅作为参考，不替代导航原界面。
- BC 数值依赖车型/固件 SOME/IP 与 TASU/UDS 应答，缺失时显示 `--`；G-force、功率、扭矩等为只读参考数据。
- 字体图集覆盖 GBK 与常用符号，Emoji 及极生僻 Ext-B 字符仍可能回退为 `?`。
- 调试数据包/诊断包含路名、媒体、车辆与网络等隐私信息，分享前请自行脱敏。

## 文档与许可

- [CHANGELOG.md](CHANGELOG.md) · [docs/v0.10.5-changes.md](docs/v0.10.5-changes.md) · [docs/v0.10.2-fixes.md](docs/v0.10.2-fixes.md)
- [docs/project-plan.md](docs/project-plan.md) · [docs/progress.md](docs/progress.md)
- [docs/v0.10.2-fixes.md](docs/v0.10.2-fixes.md) · [docs/v0.10.0-fixes.md](docs/v0.10.0-fixes.md)
- [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)

项目整体采用 **GPL-3.0-only**，按“现状”提供，不附带任何明示或默示担保。安装会修改车机 systemd 服务和显示适配层 drop-in，存在系统修改、行车安全与保修风险；**驾驶过程中请勿操作、调试或查看调试页面**，确认原厂车速/挡位/警告灯等安全信息正常显示，如出现异常立即停止使用并卸载回滚。详细声明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 及上述文档。
