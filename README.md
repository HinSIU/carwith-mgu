# CarWith MGU Bridge

BMW MGU / iDrive 7 的 CarWith / CarLife 无线接收、仪表盘扩展显示、车辆数据与手机调试项目，采用 **GPL-3.0-only**。不修改原厂固件或原厂二进制文件。

- 正式发布：**v0.10.7**（MGU Store catalog）
- 开发预发布：**v0.11.5-dev**（`dev` 分支，导航态 HUD 图标 / 中控视觉车道 / 仪表盘底部 ETA v6 对齐 xView；动态导航保持抑制停车/低速 HUD 还原（动态 hold 默认启用、停止保持 5 分钟、消费者硬上限 300 s）、直道 modifier 1 不拆分 + full 纯路名副文案、ETA 字宽模型/软字符两级门限/行分割与跨行块剔除/stale 20 s、车道多形态模板/单格弱容错/`coloredGuard` hue opt-in、navd 图标字节去重 + sha1（同图标距离变化只 partial），不进入 catalog；基于 `v0.11.4-dev` 的卡顿优化（CarWith 前台门控 + 重复帧快路径 + AIMD 降频 2.5 s + ETA 每 2 帧 + held 不抓帧）、移除 HUD banner 并改用路名/动作文案、partial 上传修复、autoCalib 默认关、netd/navd 诊断降载）
- 开发版 Release：<https://github.com/HinSIU/carwith-mgu/releases/tag/v0.11.5-dev>
- MGU Store 目录：<https://github.com/HinSIU/carwith-mgu/releases/tag/catalog>
- 测试 U 盘包：`dist/carwith-mgu-usb-0.11.5.zip`（Release 资产 10,279,637 字节，SHA256 `fe4d997e1de698a98b5267d4f524811847130129b1302179f169301b44fa5a51`）

## 最新设计图

![CarWith 仪表盘与扩展区当前实现](docs/cluster-v0.10.4-preview.png)

展示内容为当前实际渲染实现：中央媒体区 + 固定在仪表顶部的 xView（默认 y=22，可调 8-120）+ 右侧 BC 三页卡片；顶部 ETA 区已在 v0.10.6 删除。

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

### 2. xView（`panel` target，固定仪表顶部）

![顶部 xView 设计示意](docs/top-bar-xview-design.png)

- **位置**：`panel` target（slot `0x203`），`480×78 @ 720,xviewY`，层级 z20。xView 固定在仪表顶部，默认 `y=22`，可调 `8–120`；导航状态不再移动它。
- **样式**：透明无底卡极简单行 `[细线海拔图标] 45 m | [细线指南针] 南 184°`。
- **字号/配色**：主读数 32px 白色；单位 `m` 为 16px 蓝灰；方向 28px；细线山峰图标 31px + 橙色上升箭头；细线指南针环 + 橙色菱形指针随航向旋转；中间渐隐细竖线。
- **缺失状态**：海拔缺失显示 `--`；航向缺失显示 `方向 --`；不显示日期/天气、不联网。
- **调整方式**：应用“显示设置” → `xView 垂直位置` 进入旋钮调整模式（iDrive 旋钮左旋降低、右旋升高，每次 8px；再次按下旋钮或 10 秒无操作退出）；`xView 精确输入` 可用系统键盘直接输入 8–120。写入 `display.xviewY`。
- **旧导航布局**：v0.10.6 移除了顶部导航 ETA 区；`--nav` 参数仅为兼容老 unit 保留，`navd`/`nav.json` 仍供导航功能使用。

### 3. 右侧 BC 三页卡片（`panel` target）

![BC 三页卡片设计示意](docs/design-bc-cards.svg)

- **位置**：`panel` target（slot `0x203`），`392×338 @ 1268,186`，透明底、无边框、无标题行；`panel 0x203` 显示时替换原厂 `0x200` BC 卡片。
- **BC1 车辆状态**：俯视车辆图 + 四轮胎压/胎温；底部 `蓄电池`（电压/电量上下两行）、`水温`、`机油`、`变速箱`。
- **BC2 油耗里程**：2×2 布局：`行程里程`、`总里程`、`瞬时油耗`、`行程平均油耗`，油耗项带进度条。
- **BC3 性能数据**：G-force 圆形仪表（半径 78）+ 纵向/横向 G + `Max G`（60 秒滚动最大）+ 功率/扭矩/涡轮压力（`×0.01 bar`）进度条。
- **交互与刷新**：方向盘左侧 BC 键短按 `BC1 → BC2 → BC3 → BC1` 循环（不自动切页、无页点）；车辆数据 200ms 写入、绘制 120ms 轮询；单位跟随车机设置换算；缺失显示 `--`。

### 4. 显示开关与 target 占用

| 控制项 | 作用 | 说明 |
|---|---|---|
| `中央媒体区` | 控制 `map` target | 关闭隐藏媒体图层并释放 `map`，恢复原厂中央地图 |
| `扩展区` | 控制 `panel` target | 统一控制顶部 xView、右侧 BC 卡；关闭全部隐藏并释放 `panel 0x203`，约 3 秒后恢复原厂 `0x200` BC 卡片 |
| `xView 垂直位置` | 进入旋钮调整模式并显示当前 `y` | 默认 22，可调 8–120；调整时每 300ms 刷新状态 |
| `xView 精确输入` | 系统键盘输入 `y` | 范围 8–120，越界不发送 |
| `HUD 导航` | 控制 `hud` target | 默认关闭；仅导航态显示，关闭后恢复原厂 HUD |
| `HUD 车道` | HUD 车道条 | 默认开启（需 `HUD 导航` 开）；关闭后不抓帧、不显示车道 |
| `目标预告` | approach 副图标/`随后 …` | 默认开启；关闭后只显示主图标与当前文案 |
| `底部 ETA` | 仪表盘底部 ETA（C1 槽位） | 默认关闭；仅导航态且有通过 5 重校验的 OCR 结果时显示 |
| `ETA 估算` | 估算态样式 | 默认关闭；本期 OCR 恒输出 `estimate=false` |

- 旧配置 `display.top` / `display.bc` 自动兼容为统一 `panel` 开关（两者均开才视为扩展区开启，否则统一关闭）。
- 旧配置 `display.etaY` 会被忽略；旧底部坐标 `display.xviewY`（520–642）越界时回落到默认 22，不钳到 120。
- 配置保存到 `/var/opt/carwith/config.json` 的 `display`（`media` / `panel` / `xviewY` 及 HUD/ETA 7 个新键；`hudProfile` / `etaClusterY` 仅配置文件与本地标定），镜像到 `/run/carwith/display.json`。
- 旋钮事件由 `carwith-vehicle` 写入 `/run/carwith/knob.json`，`carwith-ui` 仅在 `xview-adjust {on:true}` 期间消费。

## 其他功能

- **CarWith / CarLife 连接**：手机热点模式自动发现连接、中控投屏；媒体源自动切换在唯一蓝牙行/唯一设备时放行（v0.10.7），并识别 CarLife 原生路由接管后停止重选/重试；断连或视频停止 12 秒自动清理会话。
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
4. 音频自动切换由 `carwith-mediasource` 处理：v0.10.7 在唯一 BT 行 + 唯一已连接 BT 设备且已有音乐焦点/announce 时放行自动切源，改用 `audioForwarded` 判断 `flowing`，并在 CarLife 原生路由已接管（`bridgeActive`）时停止重选与 `btRows=0` 重试；`media-config.json` 的 `uniqueRowFallback:false` 可恢复严格名称匹配；手动选择仍可兜底。

### 手机调试

应用“手机调试”页可开启/关闭只读调试接口、修改端口并显示访问地址二维码（需与车机同一手机热点）：

```text
http://<车机热点IP>:8787/
```

- `/api/status`：服务/连接/热点状态
- `/api/debug`：状态、transport/nav/media/vehicle/mediasource/protocol 等快照
- `/api/protocol`：当前会话控制服务协议摘要（`protocol.json`）
- `/api/logs?lines=100`：最近服务日志与应用日志
- `/api/bundle`：下载 `carwith-debug-*.tgz` 调试数据包（含 `protocol.json`、`mediasource.json`（含 `previousSessions`）、`nav-icon.*`、`knob.json`、`media-config.json`、`vision-config.json`、`hud-tuning.json`、`hud-maneuver-map.json`、`status.txt`（≤64 KiB 尾部）、`eta-templates.summary.json`（仅摘要）、脱敏 `config.json`、`trace.log` 尾部、`hud.json`/`lanes.json`/`eta.json`/`vision.json`/`cluster-eta.json`（不含原始抓帧、`calib/` 与 OCR 模板数据），`commands/` 覆盖 10 个 `carwith-*` 服务的 journal/systemctl 命令，`system.json.units` 与 `status.json.services` 给出服务状态摘要；v0.11.4 起 `vision.json` 含 `screenGate/framesRepeated/etaSkips/procHistogram`、`hud.json` 含 `upload` 诊断，标定材料默认不自动 dump，需要时显式 `/api/bundle?calib=1`；v0.11.5 起调试包还含 `nav.json.junctionImage.sha1` 与 `hud.json.iconL0.sha1`（图标内容去重诊断）、`vision.json.etaEveryFramesEffective`、`lanes.json.quality.weakCells/coloredGuard/coloredClusters`、`eta.json.diagnostics`（软字符 `softUsed/softPendingConfirmed`、`charModel/bandMeta`、`spanningComponents`））

`carwith-netd` 每 300 秒写一次 bootstate 心跳（v0.11.4 由 60 s 调整为 300 s；`/var/opt/carwith/diagnostics/bootstate/current.json`，内核尾优先 `dmesg`、受限时回退 `journalctl`，结果缓存 60 s；bootId 变化时把上一 boot 最后状态与内核尾归档到 `/var/opt/carwith/diagnostics/boots/<oldBootId>/`，保留最近 3 个/≤1 MiB），并默认每 5 分钟（首轮延迟 60 秒、轻量模式）在 `/var/opt/carwith/diagnostics/` 生成诊断包（写只读文件系统遇 `EROFS/EACCES/EPERM/ENOSPC` 时只记一条日志并按 300→3600 s 指数退避；`navd` 不再记录每帧 `observe/tick/status` 命令日志）；`/api/bundle` 的 `system.json` 追加上一 boot 状态/内核尾/关键行、pstore、watchdog、thermal、power、journalStorage、last 等重启证据（pstore 可能含内核内存片段，调试包整体按隐私处理）；重启排查见 [docs/reboot-diagnostics.md](docs/reboot-diagnostics.md)，分享前请脱敏。

## HUD 导航图标 / 车道 / 底部 ETA（v0.11.5-dev · 默认关闭）

- 仅导航态生效（`nav.active && !nav.stale && actionCode∈{1,2}` 且时间戳新鲜，连续 2 次轮询确认）；非导航状态一律隐藏并释放 HUD claim，不抓帧。
- 默认开关：`display.hud=false`、`etaOnCluster=false`、`hudProfile="auto"`、`hudShowLanes=true`、`hudGoalHint=true`、`etaShowEstimate=false`、`etaClusterY=668`（600..690）；`hudProfile`/`etaClusterY` 仅走配置文件，UI 只提供 5 个布尔开关。
- 新服务：`carwith-hud.service`（HUD 图标/文案/车道条/让出）、`carwith-vision.service`（中控抓帧 + 车道识别 + 底部 ETA OCR，同帧共享；v0.11.4 起默认 ≥2.5 s/帧，慢 tick 自适应至 6 s，CarWith 前台门控 + 相同帧快路径 + ETA 每 2 帧 OCR）、`carwith-cluster-eta.service`（仪表盘底部 ETA）。实现说明、回滚与待实车项见 [docs/hud-implementation-notes.md](docs/hud-implementation-notes.md)，v0.11.0 变更与预览图见 [docs/v0.11.0-changes.md](docs/v0.11.0-changes.md)，v0.11.1 变更见 [docs/v0.11.1-changes.md](docs/v0.11.1-changes.md)，v0.11.2 修复见 [docs/v0.11.2-changes.md](docs/v0.11.2-changes.md) 与 [docs/debug-20270101-rootcause.md](docs/debug-20270101-rootcause.md)，v0.11.3 修复见 [docs/v0.11.3-changes.md](docs/v0.11.3-changes.md) 与 [docs/reboot-diagnostics.md](docs/reboot-diagnostics.md)，v0.11.4 变更（卡顿优化/前台门控/autoCalib 默认关/去 banner/路名文案/partial 上传修复/降载）见 [docs/v0.11.4-changes.md](docs/v0.11.4-changes.md)，**v0.11.5-dev 变更**（动态 hold/停止 5 分钟/硬上限 300 s、直道 modifier 1 不拆分 + 纯路名副文案、图标 sha1 去重、ETA 字宽模型/软字符/行分割、车道多形态模板/弱容错/coloredGuard）见 [docs/v0.11.5-changes.md](docs/v0.11.5-changes.md)，实车逐项验证见 [docs/v0.11.0-vehicle-verify.md](docs/v0.11.0-vehicle-verify.md)（第 12 节为 v0.11.4 复测/重新采集说明，第 13 节为 v0.11.5 复测项）。
- 离线预览图：预览总览板 [docs/hud-v0.11.4-preview-board.png](docs/hud-v0.11.4-preview-board.png)；`docs/hud-v0.11.4-*.png`（无 banner；fc-approach/fc-action/fc-unknown/half-approach/l2-no-lanes/l3-minimal/road-fallback/road-long）、`docs/hud-v0.11.5-straight-road.png`（v0.11.5 直道 + 纯路名副文案，fixture `straight-road.json`）+ `docs/hud-v0.11.1-cluster-eta.png`（底部 ETA v6 样式）；历史 `docs/hud-v0.11.0-*.png` 保留对照。
- v0.11.5 修复（`v0.11.5-dev` 生效，20270102 两调试包 095726/100259）：**动态 hold**（`--hold-mode dynamic` 默认，停止保持 300 s、行驶预算 `clamp(100/(max(v,5)/3.6)*1000*1.5+3000, 20s, 300s)`、`holdUntil` 单调不减，`--hold-mode static` 可回退；`navd` 新参 `--hold-safety/--hold-margin-ms/--hold-dynamic-max-ms`，`nav.json` 增 `holdBudgetMs/holdBaseMode`）；消费者硬上限统一 300 s；HUD `lanesMaxAgeMs` 默认 14000、cluster ETA stale 20000、有效抓帧间隔 ≥4.5 s 时 ETA 每帧（`etaEveryFramesEffective=1`）；**直道不拆**：`modifierCode=1` 内置直行（`hud_maneuver_map.json`/`DEFAULT_CODES`）+ full L1/L2 `subCopy` 纯路名副文案（`partialRects` 含 subCopy），`2/3/11` 仍 unknown_split；**图标内容去重**：`nav.json.junctionImage.sha1` + 同字节图标不重写 `nav-icon.*`（mtime 稳定）+ HUD `iconL0Sig='L0:'+sha1+'|'+bytes` 同 sha 复用/变化校验 size+sha1（同图标距离变化只 partial，旧 navd 无 sha1 回退 mtime）；**ETA**：字宽模型（`cjkW`/`digitW=0.58bh`、标点不并、`cw>1.05*cjkW` 才切）+ 软字符两级门限（`eta.softGlyph/softNccMin/softMarginMin/softMaxGlyphs/softRepeatFrames`，公里组软字 `soft_pending` 下一帧复现才发布）+ 行分割像素阈值与 spanning 跨行块剔除；**车道**：模板「原图/1px 腐蚀」多形态 + 单格弱容错（0.40/0.08/≤1 格/avg≥0.50/弱路径 confidence≥0.70）+ `lane.coloredGuard` 默认 `"count"`、`"hue"` opt-in。详见 [docs/v0.11.5-changes.md](docs/v0.11.5-changes.md)。
- 底部 ETA 视觉对齐 xView（v6 · `v0.11.1-dev` 生效，`v0.11.2-dev` 未改视觉）：三组 `[时钟] 13 分钟 │ [道路] 8.6 km │ [旗帜] 15:06`，28/16px、银灰图标+橙点缀、渐隐竖线、文字 1px 描边（有意差异）、无底卡；A/B/C 真实字宽回退（C 仅时间）；估算态全 `C_UNIT`；`cluster-eta.json` 追加 `style/combo/width`；设计稿 [hud-design-v6-cluster-eta.svg](docs/hud-design-v6-cluster-eta.svg) / [PNG](docs/hud-design-v6-cluster-eta.png)，方案见 [docs/hud-design-plan-v3.md §5.10](docs/hud-design-plan-v3.md) 与 [docs/v0.11.1-changes.md](docs/v0.11.1-changes.md)。
- 诊断与稳健性修复（`v0.11.2-dev` 生效）：`hud_yield.js` 改逐行结构化解析 `status.txt`（strict 默认，`hud-tuning.json.statusParse="legacy"` 可回退），仅同一行 `slot 0x3xx + content∈GUIDANCE_CODES + map 1..3 + state∈{1,2,shown,mapped,active}` 才让出 `stock_guidance`，popup/panelFallback 同规则收紧，不再被静态配置行或无上下文代码误伤；`hud.json` 追加 `status/ready/targets/hudSize/fontLoaded/stageEvaluated/iconL0` 诊断。车道边框改内缩环（`borderInset` 默认 4）+ 主色/次色双簇（`borderTop2Coverage≥0.80`），`lanes.json` 追加 `attempts/rejectStage/detail` 并保留真实 `quality`；`eta.json` 追加 `detail/diagnostics`，默认过滤拖拽条等贴边噪声与过矮行带，`vision-config.json` 支持 `lane.{perimeterMin,perimeterTol,borderInset}` 与 `eta.{exclude,textAreas,filterNoise,nccMin}`（非法项记 `configErrors`）；新增 `payload/vision/vision_calib.py` 本地标定工具（裁 PNG + `calib.json`）与 `carwith_vision.py --calib-dir` 一次性抓帧标定；诊断包补齐 10 个服务日志/状态、`status.txt`、`vision-config.json`、`hud-tuning.json`、`hud-maneuver-map.json`、`eta-templates.summary.json`（不含模板数据/原始帧/`calib/`），`DisplaySettings` 加 `RLock`、app `display-set` 超时放宽到 8000 ms。详见 [docs/v0.11.2-changes.md](docs/v0.11.2-changes.md)。
- 卡顿优化 / CarWith 前台门控 / 文案与 partial 修复（`v0.11.4-dev` 生效，20270102 两调试包）：01-02 两包 `calib/full-*.png` 实为 BMW 360 泊车/iDrive 应用列表（非 CarWith 中控画面），故 lanes/ETA 失败是错屏导致、未改 ROI/模板。新增 `vision_gate.py`（64×36 下采样特征：8/8 20261231 参考截图 `carwith_screen`、2/2 错屏 `not_nav_screen`、合成帧 `unknown` 放行）；门控失败不 vote seam/不跑 lane+ETA/不计 autoCalib，连续 2 帧清空为 `rejectReason:"not_nav_screen", rejectStage:"gate"`；相同帧快路径仅刷新时间戳；抓帧默认 2.5 s（慢 tick 自适应 3–6 s）、ETA 每 2 帧 OCR（`eta.everyFrames` 1..4）、`held` 期间不抓帧不识别（lanes 8 s / ETA 15 s 自然过期）；ETA `roi_not_text`/车道 `fg_guard` 早退护栏；autoCalib 默认 `autoDump=false`、`includeFullThumb=false`；HUD 移除 banner 层，`hud.json.upload` 增 `full/partial/partialFailed/none/byLayer/lastMode/lastReason` + per-layer `needFull` + 多矩形失败逐矩形重试；文案：未知动作主文案改有效路名（`无名道路`/`目的地` 不再显示，无有效路名回退“前方路口”），`随后` 副文案/半屏 header 路名有效时显示 `随后 {动作} {路名}`（无效回退距离），`hud.json.maneuverPlan` 增 `displayLabel/actionLabel/roadNameValid`；netd 心跳 300 s、诊断包只读文件系统指数退避 300→3600 s、`dmesg` 优先 + 缓存、navd 不记录每帧命令。详见 [docs/v0.11.4-changes.md](docs/v0.11.4-changes.md)。
- 停车静默保持 / 识别与拆分增强 / 重启诊断（`v0.11.3-dev` 生效）：`nav_state.py`/`navd.py` 改为周期 tick + `nav.json` fresh/held/cleared 三态（行驶 20 s / 停车 ≤5 km/h 60 s，硬上限 120 s），`carwith-navd.service` 追加 `--vehicle /run/carwith/vehicle.json --tick-ms 500`，`transportd` 会话结束调用 `nav_client.clear("session_ended", …)`；HUD/`cluster_eta`/`carwith_vision` 接受 held 并在 held 期间继续抓帧做车道/ETA（`hud.json.nav`、`cluster-eta.json.eta`、`vision.json` 增 held 字段）；视觉帧 `capturedAt/processedAt/procMs`，HUD `lanesMaxAgeMs` 默认 8000、`navHardMaxAgeMs` 默认 120000。车道 `rimMode="strip"`、`dualBg`、seam 裁剪与 `pane` ROI；ETA `segmentMode="components"`、全量字形诊断、`multiThreshold` 与 `textAreas`/`exclude` 的 `layout/pane`；合成 1920×720 单 tick lane+ETA 中位 ~218 ms。自动标定 dump（`vision-config.json.calib`，写 `calib.json` v2 与 PNG，本地轮转 6 个/≤12 MiB）、`/api/calib` 只读列表/文件、`/api/bundle?calib=1|<entry>` 显式附带；vision 配置热重载。`hud_stage` 增 `splitUnknown`/`unknownApproachText`/`speedCacheMs` 与 key 稳定化、`hud_render` approach 总按 straight 绘制并支持 L0 预告、`hud_yield` 解析 `slot 0xNNN status N: <hex>` 并新增 `statusFormat:"v2"` opt-in 与 `slotScenes/guidanceCandidates` 诊断、`navd` 图标归档 `/var/opt/carwith/nav-icons/`。重启诊断 A+B+C：`boot_state.py` 60 s 心跳与上一 boot 归档（3 个/≤1 MiB）、`system_diag.py` 向 `system.json` 追加 `previousBoot*/pstore/watchdog/thermal/power/journalStorage/last` 等证据、`netd` 自动诊断改 300 s/首轮延迟 60 s/light 模式；详见 [docs/v0.11.3-changes.md](docs/v0.11.3-changes.md) 与 [docs/reboot-diagnostics.md](docs/reboot-diagnostics.md)。

![HUD v0.11.4 预览总览板](docs/hud-v0.11.4-preview-board.png)

![HUD F-C approach 预览](docs/hud-v0.11.4-fc-approach.png)

![HUD 半屏 S-B 预览](docs/hud-v0.11.4-half-approach.png)

![HUD 长路名副文案预览](docs/hud-v0.11.4-road-long.png)

![HUD v0.11.5 直道 + 纯路名副文案预览](docs/hud-v0.11.5-straight-road.png)

![仪表盘底部 ETA 预览](docs/hud-v0.11.1-cluster-eta.png)

设计稿：[v5 图标主评审板](docs/hud-design-v5-icons-simple.png) · [v5 上下文合成板](docs/hud-design-v5-icons-context.png) · [v6 底部 ETA 设计稿](docs/hud-design-v6-cluster-eta.png)（[SVG](docs/hud-design-v6-cluster-eta.svg)）· [规划 v3](docs/hud-design-plan-v3.md)

## 开发与发布

```sh
# 离线检查（全部 Python + Node 测试）
python tools/run-checks.py

# 本地构建
python tools/build-release.py --out dist --tag v0.11.5-dev --repo HinSIU/carwith-mgu
```

- `dev` 推送自动运行 Checks；开发测试使用 `v*-dev` tag（预发布，不更新 Store catalog）。
- 测试通过后合并 `dev → main`，打正式 `v*.*.*` tag 并推送，触发 Release workflow：自动检查、构建、发布 GitHub Release、`catalog` 与 U 盘包。
- 每次发布同步更新 `CHANGELOG.md`、Release 说明、README 版本与 U 盘包记录。

## 已知限制

- HUD 导航图标/车道与底部 ETA 仅实现导航态（默认关闭），非导航状态不实现；HUD 通道/半屏/视觉 ROI/OCR 模板仍需实车确认，详见 `docs/hud-implementation-notes.md` 与 `docs/v0.11.0-vehicle-verify.md`；v0.11.2 待实车项（真实帧 `vision-config.json` 标定、`status.txt` 运行态两态固化、`modifierCode` 映射、`0x10030` 断更观察）见 `docs/v0.11.2-changes.md`；v0.11.3 待实车项（停车保持体感与 5 km/h 阈值、`statusFormat` 切 v2 前回传 `slotScenes`、自动 calib 材料回报、下次实际重启后回传重启诊断证据）见 `docs/v0.11.3-changes.md` 与 `docs/reboot-diagnostics.md`；**v0.11.4-dev 待实车项**（CarWith 前台门控阈值与 `screenGate.features`、held 期间不抓帧后 lanes 8 s/ETA 15 s 自然过期体感、ETA 每 2 帧约 5 s 刷新迟滞、重复帧快路径在实车抓帧下命中率、真实 CarWith 导航前台重新采集 calib、未知动作显示路名/回退“前方路口”可读性）见 `docs/v0.11.4-changes.md` 与 `docs/v0.11.0-vehicle-verify.md` 第 12 节；**v0.11.5-dev 待实车项**（动态 hold 5 分钟/低速预算体感、直道 modifier 1 与 1↔3 切换、ETA `soft_pending` 首帧隐藏体感、车道弱容错与 `coloredGuard` 切 `hue` 的实车 split 彩色帧、同图标 upload partial 统计、CarWith 导航前台 calib 再采集）见 `docs/v0.11.5-changes.md` 与 `docs/v0.11.0-vehicle-verify.md` 第 13 节。
- WLAN Direct / P2P 直连暂停调试，默认使用手机热点模式。
- 应用界面仍需更多实车验证；调试接口默认自动开启且只读但不带 Token，注意网络环境。
- xView 旋钮 SOME/IP FrontCCU 字段、首次开机唯一蓝牙行放行、CarLife 原生路由 `bridgeActive`/`audioForwarded` 判定需实车确认，详见 `docs/v0.10.7-changes.md` 与 `docs/v0.10.6-changes.md`。
- BC 数值依赖车型/固件 SOME/IP 与 TASU/UDS 应答，缺失时显示 `--`；G-force、功率、扭矩等为只读参考数据。
- 字体图集覆盖 GBK 与常用符号，Emoji 及极生僻 Ext-B 字符仍可能回退为 `?`。
- 调试数据包/诊断包含路名、媒体、车辆与网络等隐私信息，分享前请自行脱敏。

## 文档与许可

- [CHANGELOG.md](CHANGELOG.md) · [docs/v0.11.5-changes.md](docs/v0.11.5-changes.md) · [docs/v0.11.4-changes.md](docs/v0.11.4-changes.md) · [docs/v0.11.3-changes.md](docs/v0.11.3-changes.md) · [docs/reboot-diagnostics.md](docs/reboot-diagnostics.md) · [docs/v0.11.2-changes.md](docs/v0.11.2-changes.md) · [docs/v0.11.1-changes.md](docs/v0.11.1-changes.md) · [docs/v0.11.0-changes.md](docs/v0.11.0-changes.md) · [docs/v0.11.0-vehicle-verify.md](docs/v0.11.0-vehicle-verify.md) · [docs/v0.10.7-changes.md](docs/v0.10.7-changes.md) · [docs/v0.10.6-changes.md](docs/v0.10.6-changes.md) · [docs/v0.10.5-changes.md](docs/v0.10.5-changes.md)
- [docs/project-plan.md](docs/project-plan.md) · [docs/progress.md](docs/progress.md)
- [docs/v0.10.2-fixes.md](docs/v0.10.2-fixes.md) · [docs/v0.10.0-fixes.md](docs/v0.10.0-fixes.md)
- [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)

项目整体采用 **GPL-3.0-only**，按“现状”提供，不附带任何明示或默示担保。安装会修改车机 systemd 服务和显示适配层 drop-in，存在系统修改、行车安全与保修风险；**驾驶过程中请勿操作、调试或查看调试页面**，确认原厂车速/挡位/警告灯等安全信息正常显示，如出现异常立即停止使用并卸载回滚。详细声明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 及上述文档。
### 视觉/ETA 调参与标定材料（v0.11.3-dev 生效）

- `carwith-vision` 在导航中 lane/eta 连续 2 次拒绝且距上次 ≥ `minIntervalMs` 时，可自动把标定裁剪/掩膜/`calib.json`（v2，不含路名）写到 `/var/opt/carwith/calib/<时间>-<layout>-<reason>/`，本地轮转保留最近 6 个目录且总量 ≤12MB。**v0.11.4 起默认关闭（`calib.autoDump=false`、`includeFullThumb=false`，门控失败/`roi_not_text` 不计数不触发）**；需要时在 `vision-config.json` 的 `calib` 段显式打开（`includeFullHd=true` 可临时写 1920×720 全帧，仅本地分析用）；`--calib-dir` 手动路径仍保留缩略图。重新采集须保证中控为 CarWith 导航前台 + `?calib=1`，步骤见 [docs/v0.11.0-vehicle-verify.md](docs/v0.11.0-vehicle-verify.md) 第 12 节。
- 调试页面新增“标定材料（隐私）”区块：`GET /api/calib` 列出本地 dump，`GET /api/calib/<entry>/<file>` 只读下载（仅 `calib.json` 与 `*.png`，≤2MB；禁路径穿越/符号链接）；`/api/bundle` 默认**不含**标定材料，只有显式 `?calib=1`（最新）或 `?calib=<entry>` 才附带并在 README 顶部加隐私警告。
- `vision-config.json` 支持 `lane.rimMode/dualBg/clipToSeam/pane`、`eta.segmentMode/charGapMergePx/valleyRatio/multiThreshold/textAreas.layout|pane` 等键并热重载（非法值保留旧值并写入 `vision.json.configErrors`）；`hud-tuning.json` 支持 `navHardMaxAgeMs`、`lanesMaxAgeMs`、`splitUnknown`、`unknownApproachText`、`speedCacheMs`、`statusFormat`。详见 [docs/v0.11.3-changes.md](docs/v0.11.3-changes.md) 与 [docs/v0.11.0-vehicle-verify.md](docs/v0.11.0-vehicle-verify.md) 第 10 节。
