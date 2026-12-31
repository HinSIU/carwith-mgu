# 项目进度与后续主线

更新时间：2026-12-31

当前版本：`v0.11.1-dev`（dev 分支预发布，tag `v0.11.1-dev`，不进入 Store catalog；最近正式发布 `v0.10.7`）

> 2026-12-31 `v0.11.1-dev`（预发布，不进入 catalog）：**底部 ETA 视觉对齐 xView（v6）**——`cluster_eta.js` 改用 `STYLE_REV='xview-v1'`（`KEY_VERSION=2`；28/16px、银灰图标+橙点缀、渐隐竖线、1px 描边有意差异、无底卡）、按真实字宽 A/B/C 回退（基准 A 387.78 / B 246.11 / C 107.67，C 仅时间修正旧旗帜错配）、估算态全 `C_UNIT`、`cluster-eta.json` 追加 `style/combo/width`；新增设计稿 `docs/hud-design-v6-cluster-eta.svg` / `.png` 与评审板 `docs/hud-design-v6-eta-preview.png`，`docs/hud-v0.11.0-cluster-eta.png` 按 v6 重新生成并改名为 `docs/hud-v0.11.1-cluster-eta.png`（与 `docs/hud-v0.11.0-cluster-eta-preview.png` 字节一致）；详见 `docs/v0.11.1-changes.md`、`docs/hud-design-plan-v3.md §5.10`；v0.11.0 历史见 `docs/v0.11.0-changes.md`。

完整路线、里程碑与验收原则见 [project-plan.md](project-plan.md)。v0.6.0 后产品主线只保留两块：**仪表盘展示（中央屏 + BC 多功能卡）** 和 **HUD 展示（导航相关数据，内容/布局待定）**。

## 基础与支撑能力

| 工作包 | 状态 | 已完成 | 待完成 / 说明 |
|---|---|---|---|
| WP0 项目初始化与发布 | 完成 | 目录骨架、GPL-3.0-only 许可、README/CHANGELOG、CI、检查脚本、U盘离线包与 catalog 自动发布 | 持续维护文档 |
| WP1 实验工具与基线抓包 | 完成 | 帧/Protobuf 基础库、抓包代理、回放、导航解码、脱敏工具；确认 `0x10035` 媒体记录、`0x10036` 播放进度、`0x10030`/`0x10026` 导航数据 | 更多 CarWith 版本的兼容性抓包 |
| WP2 netd 与网络模式 | 进行中 | 配置、状态机、会话 nft 规则、发现解析、本地控制核心；手机热点上行模式已实车验证；默认 `phone_hotspot` | WLAN Direct 继续暂停；车机热点模式未作为主要验证模式 |
| WP3 transport 与中控投屏 | 进行中（手机热点已实车验证） | 自动发现、CarLife 7 通道握手、UID 61010 降权、视音频/触控/按键转发、原厂 CarLife 显示桥接、首帧/视频流看门狗、`MediaTracker` 媒体与歌词解析、`NavState` 导航输出 | 更多媒体/歌词来源兼容；按仪表盘实车结果修正 |
| WP3 音频路由 | v0.10.7 唯一行放行/原生路由识别，待实车复测 | `carwith-mediasource.service` 自动切换到蓝牙媒体源；v0.10.6 新增每 3s 源校验、桥接/投屏抢源按 3/8/20s 退避重选（每会话最多 3 次）、用户手动换源永久让步、`announceAt` 1.2s 静默、`flowing` 音频门控；v0.10.7 唯一 BT 行+唯一设备放行（`uniqueRowFallback` 开关）、非 manual 需 `focusReports>=1 || nativeMusic`、`flowing` 改用 `audioForwarded` 5s 增长、`bridgeActive` 原生路由接管后置 `sourceDone` 并暂停 `btRows=0` 重试、`nativeMusic` 改判 `musicAnnounced`、快照新增 menu/devices 摘要与 `previousSessions`；`docs/v0.10.7-changes.md` | 实车确认首次冷启动自动出声、`bridgeActive/audioForwarded` 判定、`btRows=0` 暂停后恢复与抢源类型 |
| WP5 应用与 MGU Store 打包 | 进行中 | 接收器工具/OAP 应用打包、GitHub Actions Release 与 catalog、U盘离线安装、诊断收集（含 vehicle/ui 与应用日志 `carwith-ui.log`，调试包新增 `system.json` 重启诊断） | 应用实车验证后按反馈修正；应用连接控制/导航调试等支撑界面按需完善 |
| WP6 导航态 HUD 图标（v0.11.0） | 已实现，待实车验证（M1-H） | `carwith-hud.service` + `payload/cluster/hud_{util,icons_simple,layout,stage,yield,render,nav}.js`、`hud_maneuver_map.json`；仅导航态触发（`active && !stale && actionCode∈{1,2}` 且 ≤7 s、2 次轮询确认），非导航隐藏并释放 claim；v5 简洁图标 19 kind（含 `fork_left`/`ramp_left` 镜像）、unknown L0 `nav-icon.png|jpg`/L1 `?`；F-C 双图标（主 96 + 副 48 去橙单色 + `随后 …`）、半屏 S-B（header + 主 84 + 5 格车道）、L2/L3 降级；阶段机 T=18s/MIN=300/MAX=800/回退 500/滞回 50/dwell 150；`status.txt`+claim 让出优先级；`/run/carwith/hud.json` v2（无 ETA）；`docs/hud-implementation-notes.md`、`docs/v0.11.0-changes.md` | 实车确认 `target hud` 通道/800×480 安全盒 `x132..676,y100..380`/半屏标称 `y228..384` 与 ≤20 px 溢出、`status.txt` 文本格式、claim 权限、48/84/96 px 风挡可读性、让出八级与 `hud.json` 字段 |
| WP6 中控视觉车道（v0.11.0） | 已实现，待实车验证（M1-V） | `carwith-vision.service`（Python 3.12 标准库）+ `payload/vision/*`：`winston-grabber -s center -n 1` 共享抓帧 1 次/2 s（与 ETA 同帧、不落帧文件）；仅 S1/S3 导航车道，ROI `laneFullCard`/`laneFullCardFallback`/`laneSplitTopCenter`/`laneSplitTopWide`；深/亮/彩色卡分类、相对亮度高亮、`info=LABEL`（`未划线`）不拒整条；严格接受条件与失败/低置信/关闭切 L2；非导航不抓帧只写一次 inactive；抓帧失败退避 3/10/30/60 s；`lanes.json` v2（`mapContext=null`、`profile=nav-only`）与 `vision.json`；`vision-config.json` ROI 覆盖 | 实车确认 `winston-grabber` root/Wayland 权限与输出尺寸格式、ROI 实拍标定与偏移、竖缝阈值、蓝底彩色卡、LABEL 格、抓帧时序与失败降级 |
| WP6 仪表盘底部 ETA（v0.11.0 → v0.11.1-dev v6） | 已实现，待实车验证（M1-C） | `carwith-cluster-eta.service` + `payload/cluster/cluster_eta.js`（`target panel` z=22，C1 槽位 `(470,etaClusterY,400,40)`，`etaClusterY` 600..690 默认 668）；`payload/vision/eta_ocr.py`+`eta_templates.json`（26 字符 16×24 由 Noto 字体图集离线生成，`tools/eta_templates_build.py --check`/`eta_templates_calib.py` 本车字模覆盖）；F-full/F-split ROI；5 重校验（present/format/range/continuity/cross）；`etaText={t}分钟 · {d}公里 · {HH:MM}到达`；失败/过期/导航结束立即隐藏不画 `--`；**v0.11.1-dev：底部 ETA 视觉对齐 xView（v6）**——三组 `[时钟] 13 分钟 │ [道路] 8.6 km │ [旗帜] 15:06`、28/16px、银灰线+橙点缀、渐隐竖线、无底卡、文字 1px 描边（有意差异）、A/B/C 真实字宽回退（C 仅时间，修旧旗帜错配）、估算态全 `C_UNIT`、`renderedKey` 版本 2、`cluster-eta.json` 追加 `style/combo/width`，设计稿 `docs/hud-design-v6-cluster-eta.svg`、`docs/v0.11.1-changes.md`；估算样式仅单测/离线 fixture 覆盖；`/run/carwith/eta.json` v1 与 `cluster-eta.json` | 实车确认 C1 槽位不遮挡 `23:41/COMFORT/D/+7.0°C`、全屏/非全屏 OCR 命中率与本车字体模板标定、反光/夜间/字号、导航结束隐藏时延、panel 双客户端（xView/BC 与 ETA）共存无闪烁残留、`etaClusterY` 避让状态行、v6 与顶部 xView 同风格观感与描边可读性 |
| WP5 应用界面与手机调试 | v0.7.0/v0.8.0/v0.8.2 已实现，待实车验证 | 四页中文原生 RHMI 界面（CarWith 连接 / Wi-Fi 设置 / 忘记已保存网络 / 手机调试）；手动连接/取消/断开并暂停自动连接；Wi-Fi 开关/5GHz/扫描/系统密码键盘/忘记网络；只读调试 HTTP API（仅绑定手机热点 IP、默认 8787、端口可改 1024–65535、占用提示）；`v0.8.0` 增加调试 Web 页面（实时数据/日志/下载调试数据包）与应用内二维码（Nayuki qrcodegen）；`v0.8.2` 起服务启动后随热点自动开启（`--no-auto-debug` 可关闭，应用内关闭开关后本次运行不再自动开启），状态写入 `/run/carwith/debug-api.json`；新增 `carwith-ui.service`、nft 入站规则与 `transportd` 手动控制 socket | 实车验证 `mgu-uplink` 控制转发、应用 UID 访问 `/run/carwith-ui.sock`、系统 Speller、热点 IP/调试 Web/二维码/数据包连通性、二维码显示；按实车结果修正 |

| WP5 实车问题修复（v0.8.1） | 已实现，待实车复测 | 媒体底图缓存/进度小图层、去掉封面光环与音乐图标、歌词最新句高亮、深色底轨+明亮填充；应用启动容错；安装不再自动重启仅提示重启；天气以 UID 61010 抓取；SOME/IP 直接 schema 后备与多模块路径；`docs/v0.8.1-fixes.md` | 实车确认卡顿/应用打开、天气、车辆数据/BC 按键、歌词/进度条与安装重启提示 |
| WP5 应用可打开与调试数据（v0.8.2） | 已实现，待实车复测 | 修复 `entryPointExecute` 提前到达导致不打开；调试 Web/API 随服务自动开启（`--no-auto-debug` 可关闭）并落盘 `/run/carwith/debug-api.json`；调试包加入 `debug-api.json`/`someip-generator.json`；`docs/v0.8.2-ensure.md` | 实车确认应用打开、热点内电脑访问 `:8787` 与调试包下载 |
| WP5 实车日志问题修复（v0.8.3） | 已实现，待实车复测 | 应用改为 oap-sdk `initialized` 生命周期 + 入口映射/`setAvailability('ENABLED')`；调试入站同时维护 `inet mgu_uplink input` 与 `ip filter input`；TASU/UDS 只读 12V 电压、DME 燃油流量、EGS 变速箱油温；功率/扭矩钳制非负；BC2 静态无光效；虚化背景扩大；在线 LRC 下一句歌词预览；天气失败 60 秒重试；`docs/v0.8.3-fixes.md` | 实车确认应用图标可打开、`:8787` 可访问、`vehicle.json` 的 UDS 数值与无 `udsError`、行驶瞬时油耗、下一句歌词 |
| 主线 A2 BC 三页重构（v0.9.0） | 已实现，待实车复测 | BC1 车辆状态（cockpit 俯视车辆图 + 胎压胎温 + 蓄电池 `12.4V / 77%` + 水温/机油/变速箱温度）；BC2 油耗里程（总里程/行程里程/瞬时油耗/行程平均油耗）；BC3 性能数据（G-force 仪表 + 纵向/横向 G 数值 + Max G 60 秒滚动最大值 + 功率/扭矩/涡轮压力）；BC 键三页循环；`units.js` 解码车机单位并换算所有显示值；`docs/v0.9.0-bc3cards.md`、`docs/bc-three-cards-design.png` | 实车确认三页切换、数据对齐、G-force/Max G、单位切换（英制/公制）与全部字段可用性 |
| 实车调试包修复（v0.9.1） | 已实现，待实车复测 | 应用 `application.xml` 文字组件 `type="text"`→`type="label"` 并重新生成 `wireless.xml`；应用日志写入 `oap_<uid>/data/carwith-ui.log` 并纳入 `/api/logs` 与调试包；修复 TASU `getSomeip is not a function`（兼容 someip 模块对象）；`units.js` 适配 P18 实际单位字段/字符串；删除天气显示与 `weather_fetch.py`；删除在线歌词 `lyrics_fetch.py`，只显示 CarLife 最新单行歌词；删除中央媒体两个静态音乐符号 `♪`/`♫`；封面边框高级感设计图 `docs/cover-frame-design.png`（旧稿）；`docs/v0.9.1-fixes.md` | 实车确认应用界面打开（仍需时查看调试包 `carwith-ui.log`）、`vehicle.json` 的 `uds=true`/`v12`/`gearboxOilC`/`fuelLh`、单位切换、单行歌词 |
| 自动蓝牙音频/顶部海拔/新设计（v0.9.2） | 已实现，待实车复测 | 自动切换蓝牙音频加入 3500 ms 菜单/设备读取超时、3000 ms `selectMenuEntry` 与 1800 ms 周期重试；`vehicle_bridge.js` 订阅 `GPSData.GPSPositionExtendedCAN.statusHeightGPSCAN` 与后备 `Positioning.currentLocation.height`，`vehicle.json` 输出 `altitudeM/altitudeSource/altitudeAt`；顶部 `renderTopCard` 显示 `日期 · 海拔 xx m`；移除无封面占位音符；新增 `docs/media-apple-glass-design.png`（当前/A 极简玻璃推荐/B 通透玻璃板/C 克制无圆点）与 `docs/v0.9.2-fixes.md` | 实车确认热点自动连接后无需手动切换蓝牙音频；顶部显示 `海拔 xx m`（缺失 `海拔 --` 时看 `vehicle.json.altitudeM` 与 `watchErrors`） |
| 中央媒体方案 C/顶部字体/指南针设计（v0.9.3） | 已实现，待实车复测 | 按确认实现方案 C：封面深色底座 + 多层柔和投影 + 1px 极细玻璃边 + 内侧深色缝线 + 左上椭圆高光弧；进度条 4px 深色玻璃胶囊底轨 + 纯白→浅冰灰蓝渐变填充，删除脉冲光环与圆点，时间标签 12px 弱化浅灰上移；顶部日期/分隔点/海拔统一 30px，海拔改为与日期相同白色；`docs/v0.9.3-fixes.md`（图标设计已被 v0.9.4 文字方案取代） | 实车确认方案 C 封面/进度条视觉与顶部同字体海拔效果 |
| 顶部去点/文字指南针（v0.9.4） | 已实现，历史方案 | 顶部去掉 `·` 分隔点，文字方向/度数 `西北 293°`；`vehicle_bridge.js` 解析 GPS 航向与后备；新增 `docs/v0.9.4-fixes.md` | v0.10.0 已改为 xView 图标样式 |
| 实车连接/音频、xView 顶部、媒体/BC 优化、应用显示开关（v0.10.0） | 已实现，待实车复测 | 热点自动重扫/重连（`HotspotRecovery`）与应用 Wi-Fi 命令超时 10s；蓝牙媒体源修复 `nativeMusic` 粘滞、30 分钟重试、手机名后备匹配；顶部去日期/中文改为 `[海拔图标] 10m  南184° [指南针图标]` 36px 同尺寸矢量图标；封面缓存含封面文件/曲目令牌并重试解码、均衡条随播放状态、歌词居中两行、光效进度条无圆点、时间 16px、三行间距加大、背景 64px 羽化、封面去边框仅阴影；BC 字号放大、刷新 200ms/120ms、G 仪表半径 78、去页点、涡轮压力 `×0.01 bar`；应用第 5 页显示设置独立开关（持久化+`display.json`）、状态 `connected/bridge` 与初始化即轮询修复“未连接”、隐藏页不更新二维码；`docs/v0.10.0-fixes.md` | 实车确认热点恢复、自动蓝牙出声、顶部图标排版、媒体/BC 新视觉与刷新、涡轮压力、应用显示开关/状态显示 |
| 首次开机无声修复/原生路由诊断（v0.10.7） | 已实现，待实车复测 | 唯一 BT 行+唯一设备放行且要求 focusReports/nativeMusic；`bridgeActive` 原生 CarLife 路由接管停止重选与 `btRows=0` 重试；`flowing` 用 `audioForwarded`；`nativeMusic` 用 `musicAnnounced`；快照摘要与 `previousSessions`；Web bundle 新增 mediasource 命令/config/knob/trace 尾部并过滤旧日期 app 日志；bridge 新增 `musicOemRouteState` 等诊断字段并重编 `.so`；`docs/v0.10.7-changes.md` | 实车确认首次冷启动自动出声、`bridgeActive`/`audioForwarded` 判据、暂停重试恢复与诊断包完整性 |
| 顶部 ETA 删除/旋钮 xView/音频修复（v0.10.6） | 已实现，待实车复测 | 删除顶部 ETA 与 `layer.eta`/`refreshEta`/`eta-y`；xView 固定顶部 8–120（默认 22），旧 `xviewY:600` 回落 22；`FrontCCU` 订阅写入 `/run/carwith/knob.json`，OAP 显示页 `xview-adjust` 旋钮模式（100ms 消费、10Hz 落盘、按压/10s 退出）；音频源校验/抢源重选/用户让步/`flowing` 门控/唯一 CARLIFE 无名称匹配，新增 `mediasource.json` 与 `media-config.json`；诊断包新增 mediasource 日志与状态；`docs/v0.10.6-changes.md` | 实车确认 FrontCCU 字段/方向、旋钮步进、`audioPackets` 流动判定与抢源重选；确认旧配置迁移与无声问题消失 |
| 协议调试/navd 修复（v0.10.5） | 已实现，待实车复测 | `navd` 将 `0x10030` 转向图标 bytes 改为 JSON 安全元数据并写入 `/run/carwith/nav-icon.png|jpg`，修复每次导航更新 `TypeError: bytes is not JSON serializable`；`cluster` 增加 nav.json 7 秒新鲜度兜底；`transportd` 输出 `/run/carwith/protocol.json`（服务计数/长度/protobuf 安全字段摘要/0x10030 语义/样本），新增 `/api/protocol`、调试包 `protocol.json` 与 `nav-icon.*`；确认车道选择来自中控抓帧视觉识别（非 0x10030），ETA 视频识别方案见 `docs/v0.10.5-changes.md` | 实车确认 `nav.json` 持续更新、顶部 ETA 恢复、`protocol.json` 能观察到完整导航/卡片服务字段；下载新调试包分析 |
| 实车调试包修复（v0.10.4） | 已实现，待实车复测 | 字体图集改为 Noto Sans SC Medium (500) 修复 Thin 过细；xView 32/16px、ETA 26/16px；导航激活时 xView 回到底部并显示顶部 ETA，非导航 xView 顶部且无 ETA；`0x10030` 解析路段 totalDistance/remainDistance 与 action=3 清除；ETA 缺失全程字段时用路口距离+车速估算；中央媒体背景改为清晰封面按原厂大括号轮廓裁切、四周羽化压暗；调试包新增 `system.json` 重启诊断；`docs/v0.10.4-changes.md` | 实车确认字体可读性、ETA 显示、导航/非导航布局切换、媒体背景观感与重启诊断数据 |

## 主线 A：仪表盘展示

| 工作包 | 状态 | 已完成 | 待完成 |
|---|---|---|---|
| A1 中央屏（媒体展示 + 顶部日期/海拔/方向） | v0.6.0 首次实现、v0.9.1 单行歌词/去天气/去音符、v0.9.2 顶部海拔、v0.9.3 方案 C、v0.9.4 文字指南针，待实车验证 | `map` target 沉浸式媒体展示：封面模糊背景 + 两侧大括号渐变、侧置封面（v0.9.3 方案 C 极细玻璃边/高光弧）、标题/歌手/专辑、单行歌词（仅 CarLife 最新句）、底部进度条（v0.9.3 方案 C 4px 纯白填充无圆点）；均衡条/时间小图层；`v0.9.1` 删除天气显示与联网抓取、删除在线 LRC 与第二行、删除两个静态音乐符号 `♪`/`♫`；`v0.9.2` 顶部显示海拔、移除无封面占位音符；`v0.9.4` 去掉点分隔，顶部居中显示 `日期  海拔 xx m  西北 293°`（统一 26px 白色同字体，航向来自 GPSData/Positioning）；媒体不活跃隐藏并释放中央区域 | 实车验证方案 C 封面/进度条观感、单行歌词/字体/布局、顶部三段排版与航向更新、无音乐符号；确认 `map` 恢复原厂地图 |
| A2 BC 多功能卡 | v0.6.0 首次实现、v0.8.0 BC 按键切页、v0.8.1 数据修复、v0.9.0 三页重构，待实车验证 | `panel` 右侧 392×338 透明无边框两页：第 1 页四轮胎压/胎温 + 12V/机油/变速箱油温；第 2 页瞬时油耗/平均油耗 + 功率/扭矩，带扫光/端点脉冲/竖条脉冲/背景呼吸；`v0.8.0` 取消自动切页，`vehicle_bridge.js` 读取 `de.bmw.body.Light` 的 `operationColumnStalks` bit `0x40`（`KombiIF.statusKombiSelection` 后备）短按切页，`cluster_media.js` 按 `bcClicks` 增量切换；`carwith-vehicle.service` 通过 SOME/IP 读取车辆数据，失败显示 `--` | 实车验证 Light/KombiIF 字段与按键时序、SOME/IP 权限/单位；补齐 12V 电压与瞬时油耗来源；验证 `panel 0x203` 隐藏原厂 `0x200` 与回退；按实车观感调整布局/内容 |
| A3 仪表盘共享数据 | 进行中 | `carwith-vehicle.service`（含只读 TASU/UDS、GPSData/Positioning 海拔与航向）、`units.js`、36px 字体图集、独立诊断文件、SOME/IP 配置生成器与离线测试；`v0.9.1` 移除 `weather_fetch.py`/`lyrics_fetch.py`，不再联网抓取 | 实车验证后修正字段/单位/降级策略，重点验证 `altitudeM` 与 `headingDeg` |

设计图与说明：[idrive7-cluster-design.md](idrive7-cluster-design.md)、[idrive7-cluster-media.png](idrive7-cluster-media.png)、[idrive7-cluster-media-bc2.png](idrive7-cluster-media-bc2.png)、[idrive7-bc-pages.png](idrive7-bc-pages.png)；v0.6.0 实现与风险：[v0.6.0-cluster-overlay.md](v0.6.0-cluster-overlay.md)。

## 主线 B：HUD 展示

| 工作包 | 状态 | 已完成 | 待完成 |
|---|---|---|---|
| B1 导航数据基础 | 进行中 | 实车确认 `0x10030` 转向/距离/路名与 `0x10026` 导航模块状态；输出 `/run/carwith/nav.json` 并送入原厂桥接 guidance | 按 HUD 设计输入补齐字段映射、单位、超时与失效清理；扩展更多导航字段前先实车抓包 |
| B2 HUD 渲染通道能力验证 | 待开始 | 无 | 实车确认可用 HUD 渲染目标/API、可绘制区域、刷新/颜色能力、隐藏/恢复与冲突让出 |
| B3 HUD 展示设计与实现 | 待定 | 无 | **展示内容、布局、字号/配色、字段优先级与刷新频率待确认**；确认后出 HUD 设计稿，再实现与道路验证 |

> HUD 自 v0.11.0-dev 起已有导航态独立渲染（`carwith-hud`，默认关闭、仅导航态）；v0.11.1-dev 修订底部 ETA 视觉（v6 对齐 xView）；不向 HUD 直接投放 CarLife 视频流。非导航 L-lane/半屏与 `reserved.oemSpeedCluster` 未实现，待 M1-H 实车标定；逐项验证见 [v0.11.0-vehicle-verify.md](v0.11.0-vehicle-verify.md)，v0.11.1 变更见 [v0.11.1-changes.md](v0.11.1-changes.md)。

## 当前可运行检查

```sh
python tools/run-checks.py
```

当前包含 164 个 Python 测试、15 个 Node 测试、JSON 校验与 JS 语法检查（以 `python tools/run-checks.py` 实际输出为准）。

## 当前限制与待确认

1. **仪表盘展示待实车验证**：v0.10.0 已改为顶部 xView 图标/海拔/方向、中央媒体两行居中歌词/光效进度条/无边框阴影封面、均衡条随播放状态、BC 字号/仪表/刷新/涡轮压力修正，并增加显示区域独立开关；仍需实车确认 `panel 0x203` 兼容性、SOME/IP 权限/字段/单位、TASU 读取、海拔/航向、热点恢复、自动蓝牙音频出声、显示开关恢复原厂与字体/布局观感。仍有字段/数据缺失时显示 `--`。
2. **HUD 方案待定**：HUD 可用渲染通道、导航展示内容与布局均需后续确认，确认前不预设最终方案。
3. **WLAN Direct / P2P 已暂停调试**：代码保留，默认使用手机热点；不作为当前主线。
4. **应用界面与手机调试 API/Web 页面（v0.7.0/v0.8.0，待实车验证）**：四页中文界面、Wi-Fi 控制转发、手动连接/暂停自动连接、系统输入键盘、二维码显示、调试 Web 页面/数据包、nft 入站规则与 BC 按键切页均需实车验证；调试 API/Web 页面首版无 Token，仅绑定手机热点 IP，使用后请关闭。详见 [v0.7.0-app-ui.md](v0.7.0-app-ui.md)、[v0.8.0-bc-web.md](v0.8.0-bc-web.md)。
5. **固件限制**：仅允许 `P18_23w44.2-1-3`，固件文件指纹不匹配时拒绝安装。
6. **发布规则**：每次新版本必须同步更新 `CHANGELOG.md` 和 GitHub Release 说明。
