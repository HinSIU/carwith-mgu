# CarWith MGU Bridge — 项目计划（v0.11.5-dev 基线）

- 更新日期：2027-01-02
- 当前基线：`v0.11.5-dev`（导航态 HUD 图标 / 中控视觉车道 / 仪表盘底部 ETA v6 对齐 xView；动态导航保持（动态 hold 默认启用、停止保持 5 分钟、消费者硬上限 300 s）、直道 modifier 1 不拆分 + full 纯路名副文案、navd 图标字节去重 + sha1、ETA 字宽模型/软字符两级门限/行分割/stale 20 s、车道多形态模板/单格弱容错/`coloredGuard` hue opt-in；基于 `v0.11.4-dev` 的卡顿优化（CarWith 前台画面门控 + 重复帧快路径 + AIMD 降频 2.5 s + ETA 每 2 帧 + held 不抓帧）、移除 HUD banner 并改用路名/动作文案、partial 上传修复、autoCalib 默认关、netd/navd 诊断降载；最近正式发布 `v0.10.7`）
- 目标车型：2023 BMW G32 630GT，MGU / iDrive 7，带 HUD
- 固件基线：`P18_23w44.2-1-3`
- 手机基线：小米 CarWith `4.0.25-20261125`，CarLife+ `8.8.5`
- 文档状态：生效中；取代 [phase1-implementation-plan.md](phase1-implementation-plan.md) 中第二阶段及以后的设想
- 仪表盘设计确认稿：[idrive7-cluster-design.md](idrive7-cluster-design.md)；实现与风险说明：[v0.6.0-cluster-overlay.md](v0.6.0-cluster-overlay.md)
- 应用界面设计与实现：[app-ui-design.md](app-ui-design.md)、[v0.7.0-app-ui.md](v0.7.0-app-ui.md)、[v0.8.0-bc-web.md](v0.8.0-bc-web.md)
- 实车问题修复说明：[v0.8.1-fixes.md](v0.8.1-fixes.md)
- 应用可打开与调试数据加固说明：[v0.8.2-ensure.md](v0.8.2-ensure.md)
- 实车日志修复说明：[v0.8.3-fixes.md](v0.8.3-fixes.md)
- 多功能 BC 三页设计与实现：[v0.9.0-bc3cards.md](v0.9.0-bc3cards.md)（设计示意图：[bc-three-cards-design.png](bc-three-cards-design.png)）
- 实车调试包修复说明：[v0.9.1-fixes.md](v0.9.1-fixes.md)（封面边框方案展示图旧稿：[cover-frame-design.png](cover-frame-design.png)）
- 自动蓝牙音频/顶部海拔/新设计说明：[v0.9.2-fixes.md](v0.9.2-fixes.md)（中央媒体 Apple 风格极简玻璃设计方案：[media-apple-glass-design.png](media-apple-glass-design.png)）
- 方案 C 实现/顶部字体说明：[v0.9.3-fixes.md](v0.9.3-fixes.md)（图标设计已被 v0.9.4 文字方案取代）
- 顶部文字指南针说明：[v0.9.4-fixes.md](v0.9.4-fixes.md)（历史预览：[top-bar-compass.png](top-bar-compass.png)）
- 实车问题修复/顶部 xView/媒体与 BC 优化/应用显示开关：[v0.10.0-fixes.md](v0.10.0-fixes.md)
- 切歌封面/背景滞后一首歌修复：[v0.10.1-fixes.md](v0.10.1-fixes.md)
- `display` 配置校验导致 CarWith/CarLife 无法连接修复：[v0.10.2-fixes.md](v0.10.2-fixes.md)
- v0.10.3 开发变更：[v0.10.3-changes.md](v0.10.3-changes.md)
- v0.10.6 顶部 ETA 删除/xView 旋钮/音频修复：[v0.10.6-changes.md](v0.10.6-changes.md)
- v0.10.7 首次开机无声修复/原生路由诊断：[v0.10.7-changes.md](v0.10.7-changes.md)
- v0.11.0-dev 导航态 HUD 图标/中控视觉车道/仪表盘底部 ETA：[v0.11.0-changes.md](v0.11.0-changes.md)、[hud-implementation-notes.md](hud-implementation-notes.md)、[v0.11.0-vehicle-verify.md](v0.11.0-vehicle-verify.md)、[hud-design-plan-v3.md](hud-design-plan-v3.md)
- v0.11.1-dev 底部 ETA 视觉对齐顶部 xView（v6 样式）：[v0.11.1-changes.md](v0.11.1-changes.md)、[hud-design-v6-cluster-eta.svg](hud-design-v6-cluster-eta.svg)（渲染 [PNG](hud-design-v6-cluster-eta.png)）
- v0.11.2-dev 实车调试包修复（HUD `status.txt` 结构化解析/车道内缩环双簇/ETA 诊断与噪声过滤/`vision_calib.py` 标定/调试包 10 服务补全）：[v0.11.2-changes.md](v0.11.2-changes.md)、[debug-20270101-rootcause.md](debug-20270101-rootcause.md)
- v0.11.3-dev 停车静默保持/车道与 ETA 识别及自动标定/长距离拆分与图标归档/重启诊断 A+B+C：[v0.11.3-changes.md](v0.11.3-changes.md)、[reboot-diagnostics.md](reboot-diagnostics.md)
- v0.11.4-dev 卡顿优化（CarWith 前台门控/重复帧快路径/降频）/去 HUD banner 与路名文案/partial 上传修复/autoCalib 默认关/诊断降载：[v0.11.4-changes.md](v0.11.4-changes.md)、[hud-design-plan.md](hud-design-plan.md)（§11）、[hud-implementation-notes.md](hud-implementation-notes.md)（§10）
- v0.11.5-dev 动态导航保持/直道不拆与纯路名副文案/图标内容去重/ETA 字宽与软字符/行分割/车道多形态模板与弱容错：[v0.11.5-changes.md](v0.11.5-changes.md)、[hud-design-plan.md](hud-design-plan.md)（§12）、[hud-implementation-notes.md](hud-implementation-notes.md)（§11）、[v0.11.0-vehicle-verify.md](v0.11.0-vehicle-verify.md)（第 13 节）

---

## 1. 项目定位与原则

在 MGU 端采集手机 CarWith/CarLife、车辆 SOME/IP 与只读 TASU/UDS 数据，由 MGU 本地重绘仪表盘与 HUD 的展示内容；不把 CarLife 视频流直接投到仪表盘/HUD，不修改原厂固件、原厂二进制或原 `mgu-carlife-plus` 源码树。

固定原则：

- 许可证保持 GPL-3.0-only，第三方许可与来源声明写入 `THIRD_PARTY_NOTICES.md`；
- 运行环境保持车机 Node.js 8.16.2 / ES2017 与 `mgu-python` Python 3.12 标准库兼容；
- 默认网络模式保持 `mode: "phone_hotspot"`，WLAN Direct 继续暂停，不阻塞展示主线；
- 所有自绘展示保留关闭/回滚能力；数据缺失时优雅降级，不因单类数据失败拖垮连接、仪表或其它服务；
- 实车验证优先于继续堆叠未验证功能；涉及 `cluster-render`/HUD 目标冲突时，以原厂安全显示和可回退为前提。

## 2. v0.10.0 已交付基线

| 模块 | 当前状态 |
|---|---|
| 手机热点发现与 CarLife 会话 | 已实车验证 |
| 中控投屏、音频自动切换、热点恢复 | 投屏已实车验证；`v0.10.0` 修复 `nativeMusic` 粘滞/路由报告阻塞、30 分钟重试与手机名后备匹配；`v0.10.6` 增加源校验/抢源退避重选/用户让步/`flowing` 门控，待实车复测 |
| 媒体/歌词解析（`0x10035`/`0x10036`） | 已实现，随 v0.6.0 展示待实车验证 |
| 导航数据采集（`0x10030`/`0x10026` → `nav.json`） | 已实车抓包确认，已送入原厂桥接 guidance |
| 仪表盘中央媒体展示与顶部 xView | v0.6.0 首次实现；v0.9.1 删除天气/在线歌词并为单行歌词；v0.9.2 顶部海拔；v0.9.3 方案 C；v0.9.4 文字方向；v0.10.0 顶部改为 `[海拔图标] 10m  南184° [指南针图标]` 36px 同尺寸图标/去日期，中央媒体两行居中歌词/光效进度条/无边框阴影封面/均衡条随播放状态/背景羽化/行距加大；v0.10.6 删除顶部 ETA，xView 固定顶部 8–120（默认 22）并支持 iDrive 旋钮调整 |
| 右侧多功能 BC 三页 | v0.6.0 首次实现；v0.9.0 重构三页（G-force、Max G、单位跟随）；v0.9.1 TASU/单位修复；v0.10.0 字号放大、去页点、G 仪表半径 78、快速刷新 200ms/120ms、涡轮压力 `×0.01 bar`，待实车验证 |
| 车辆数据桥 `carwith-vehicle.service` | v0.6.0 首次实现；v0.9.1 修复 `getSomeip is not a function`（兼容 someip 模块对象），12V 电压/变速箱油温/燃油流量待实车验证；v0.9.2 新增 GPSData/Positioning 海拔（`altitudeM`）；v0.9.4 新增航向（`headingDeg/headingSource/headingAt`） |
| 天气抓取 | v0.9.1 按用户要求删除天气显示与 `weather_fetch.py` | 
| MGU 应用界面（CarWith 连接 / Wi-Fi / 忘记网络 / 手机调试 / 显示设置） | v0.7.0 首次实现；v0.8.3 `initialized` 生命周期；v0.9.1 修正 XML `label` 并落盘日志；v0.10.0 新增显示设置独立开关、初始化即轮询状态修复“未连接”、隐藏页不更新二维码，待实车验证 |
| 手动连接/断开与暂停自动连接 | v0.7.0 首次实现，待实车验证 |
| 手机调试只读 HTTP API（`/api/status`、`/api/debug`、`/api/logs`） | v0.7.0 首次实现；v0.8.2 随服务自动开启并落盘状态；v0.8.3 同时在 `mgu_uplink` 与 `ip filter input` 放行入站，待实车验证 |
| 调试 Web 页面、应用内二维码与调试数据包下载 | v0.8.0 首次实现，待实车验证 |
| BC 多功能卡 BC 按键切页（无自动切页） | v0.8.0 首次实现；v0.9.0 改为 3 页循环切换，待实车验证 |
| HUD 独立渲染 | 尚未实现 |

当前展示设计图（均为 1920×720 原厂仪表基准上的确认稿）：

![仪表盘中央媒体展示 + BC 第 1 页](idrive7-cluster-media.png)

![BC 第 2 页](idrive7-cluster-media-bc2.png)

![右侧 BC 两页对比](idrive7-bc-pages.png)

## 3. 后续产品主线

后续产品内容只聚焦两条主线；其余工作均归入支撑与维护，不作为新的产品方向。

```text
主线 A：仪表盘展示
  ├── A1 中央屏（媒体展示 + 单行歌词 + 顶部日期/海拔附加层）
  └── A2 BC 多功能三页卡（车辆状态 / 油耗里程 / 性能数据）

主线 B：HUD 展示
  └── 导航相关数据；具体展示内容、布局待确定
```

### 3.1 主线 A：仪表盘展示

仪表盘只修改 **中央屏** 和 **BC 多功能卡** 两部分，不改动原厂左右表盘主体、底部状态行和其它原厂仪表元素。

#### A1 中央屏

**范围**

- 中央屏使用 `map` target（slot `0x100`，1088×480 @ world 416,120）；
- 媒体展示：放大模糊封面背景 + 两侧大括号轮廓羽化、左侧封面（`v0.9.3` 方案 C：1px 极细玻璃边 + 左上椭圆高光弧 + 多层柔和投影）、右侧标题/歌手/专辑、单行歌词（仅 CarLife 最新推送的一句，高亮 + 下划线，不联网）、底部进度条（`v0.9.3` 方案 C：4px 深色玻璃胶囊底轨 + 纯白→浅冰灰蓝渐变、无圆点无脉冲、弱化时间标签）；
- 小图层动效：均衡条、时间/进度填充小图层；
- 顶部 xView：`panel` target（slot `0x203`），480×78 @ world 720,xviewY（默认 22，可调 8–120），无底图/无边框/无竖线，`v0.10.0` 删除日期/“海拔”文字，居中显示 `[海拔图标] 10m  南184° [指南针图标]`（同 36px 尺寸矢量图标，缺失 `--` / `方向 --`）；`v0.10.6` 固定顶部并通过 iDrive 旋钮调整；
- 顶部实际渲染预览：[top-bar-compass.png](top-bar-compass.png)（文字方向 + 度数，v0.9.3 图标方案已取消）；xView 设计参考：[top-bar-xview-design.png](top-bar-xview-design.png)；
- 媒体不活跃或会话结束时隐藏媒体图层并释放中央区域，恢复原厂中央地图；
- 设计过程图：[media-apple-glass-design.png](media-apple-glass-design.png)（v0.9.2 方案对比，方案 C 已实现；旧稿 [cover-frame-design.png](cover-frame-design.png) 已被替代）。

**待办**

1. 实车验证：
   - 播放 CarWith 音乐时封面、歌名、歌手、专辑、单行歌词、时间和进度是否正确；
   - 确认 CarWith/CarLife 推送歌词行与 `media.json` 更新频率是否足够驱动进度圆点；
   - 确认字体、字号、封面模糊背景与两侧羽化在真实仪表上的观感；
   - 确认媒体停止/断开后 `map` target 能恢复原厂地图；
2. 顶部日期/海拔/方向：
   - 确认无天气图标/文字且不再发起网络请求，显示 `12月28日 周一  海拔 45 m  西北 293°`（无点分隔）；
   - 检查 `vehicle.json` 的 `altitudeM/altitudeSource/altitudeAt`、`headingDeg/headingSource/headingAt` 与 `watchErrors`，确认 GPSData/Positioning 可读；
   - 验证 `panel 0x203` 与原厂 HUD/其它 `panel` 应用不冲突，必要时提供 `--no-panel` 回退；
3. 方案 C 实车观感：验证 1px 极细玻璃封面边、左上高光弧、4px 纯白进度条与弱化时间标签；
4. 根据实车结果修正布局、可读性、性能与异常处理。

**明确不做**

- 不把中央屏改为 CarLife 视频投屏或全屏地图；
- 不接管原厂左右表盘、指针与底部状态行。

#### A2 BC 多功能卡

**范围**

- 使用 `panel` target（slot `0x203`），392×338 @ world 1268,186，全透明底、无边框、无标题行，不遮挡右侧表盘刻度；
- 三页固定布局（`v0.9.0` 确认，`v0.9.1` 实车修复）：
  - BC1 车辆状态：cockpit 俯视车辆图、四轮胎压/胎温，底部 `蓄电池`（电压/电量）、`水温`、`机油`、`变速箱` 温度；
  - BC2 油耗里程：`总里程`、`行程里程`、`瞬时油耗`、`行程平均油耗`；
  - BC3 性能数据：G-force 仪表、`纵向 G`/`横向 G`（无单位）、`Max G`（最近 60 秒滚动最大值）、`功率`、`扭矩`、`涡轮压力`；
- 方向盘左侧 BC 按键短按 `BC1 → BC2 → BC3 → BC1` 循环；三页静态无光效，仅数据或页面变化时重绘；
- 数据来源：`carwith-vehicle.service` 通过 `/usr/lib/someip.node` 读取 TPMS、CDS、CDS2、Vehicle2、FES、KombiIF、BasicDataSet 等信号，并通过只读 TASU/UDS 读取 12V 电压（DME `F442`）、DME 燃油流量（瞬时油耗）、EGS 变速箱油温（`6000`/`DA12`），写入 `/run/carwith/vehicle.json`；`/run/carwith/vehicle-extra.json` 可补充字段；
- 单位：`units.js` 解码车机真实字段/英文枚举并换算所有显示值（`°C/°F`、`bar/psi/kPa`、`km/mi`、`L/100km/MPG US/MPG UK/km/L`、`kW/PS/hp`、`N·m/lb-ft`）。

**待办**

1. 实车验证 SOME/IP 原生模块、运行时配置生成、接口可访问性与权限；
2. 校验各字段真实含义、单位与合理范围，重点是 TPMS、平均油耗/瞬时油耗、功率/扭矩、变速箱油温；
3. 复测 `v0.9.1` TASU 修复后 12V 电压、变速箱油温与燃油流量；无数据时保持 `--`，不伪造数据；
4. 验证 `panel 0x203` 显示时原厂 `0x200` BC 卡片隐藏、停止服务后恢复；处理与其它 `panel` 应用的冲突；
5. 根据实车观感与数据情况微调三页布局/内容，不预先堆叠未经确认的新页面。

**明确不做**

- 不修改原厂表盘刻度、指针或车辆设置；
- 不执行任何 UDS 写操作；车辆数据桥只读。

#### A3 仪表盘共享数据与支撑

- 车辆数据桥：保持 `carwith-vehicle.service` 独立于 `carwith-cluster.service`，SOME/IP 失败时仍持续输出空值快照，展示层显示 `--`；
- 网络：仪表盘不再抓取天气或在线歌词（`v0.9.1` 已删除 `weather_fetch.py`/`lyrics_fetch.py`）；`v0.9.2` 海拔来自本地 SOME/IP（GPSData / Positioning），不新增网络请求；
- 字体图集：36px Noto Sans CJK（OFL 1.1），后续仅在实车确认缺字或清晰度问题时调整；
- 诊断包：包含 `vehicle.json`、`vehicle-extra.json`、`media.json`、应用日志 `carwith-ui.log` 及 `carwith-vehicle` 日志，便于实车反馈。

### 3.2 主线 B：HUD 展示

HUD 后续只做 **导航相关数据展示**，不投放 CarLife 视频流、不做娱乐媒体卡片。

#### B1 导航数据基础

- 继续使用 `/run/carwith/nav.json` 作为统一导航状态输出；
- 基于实车已确认的 `0x10030` 转向/距离/路名与 `0x10026` 导航模块状态，补齐字段映射、单位、超时与失效清理；
- 无导航或导航结束时必须清除/隐藏自绘 HUD，保持原厂 HUD 内容或空白，不与原厂导航/其它 HUD 应用抢占；
- 如需车道、ETA、剩余距离等更多字段，先以实车抓包与 `NavState` 扩展为准，不凭猜测实现。

#### B2 HUD 展示内容与布局（待确定）

当前只确认方向，不确认最终方案：

- 展示载体：需先实车确认 MGU 上可用的 HUD 渲染通道/目标/API（`cluster-render` 或平台接口），以及可绘制区域、分辨率、颜色/亮度与刷新能力；
- 展示内容：以导航相关数据为主；转向箭头/转向类型、距离、路名、车道、ETA、剩余距离等均为候选，**具体展示哪些字段、优先级与降级规则待定**；
- 布局与视觉：位置、尺寸、字号、配色、动效、白天/夜间与刷新频率均待定；确认后单独输出 HUD 设计稿再实现；
- 冲突让出：与原厂导航 HUD、Cockpit+ 或其它 HUD 应用冲突时的让出/回退策略，需在 HUD 通道验证阶段一起确认。

**待办顺序**

1. HUD 渲染通道能力验证（先证明可绘制、可隐藏、可恢复原厂）；
2. 导航字段与 `NavState` 对照实车数据补齐；
3. 确认 HUD 展示内容、布局与视觉设计稿；
4. 实现、离线测试与实车道路验证。

## 4. 支撑与维护（非产品主线）

- 保持手机热点发现、CarLife 会话、中控投屏、音频自动切换稳定；
- 保持诊断收集、U盘离线包、GitHub Actions 检查与 Release 流程正常；
- `carwith_projection` 应用界面（CarWith 手动连接/断开、车机 Wi-Fi 设置、忘记网络、手机调试 API）已在 `v0.7.0` 实现，待实车验证；实现与接口见 [v0.7.0-app-ui.md](v0.7.0-app-ui.md)，后续按实车反馈修正；
- WLAN Direct 继续暂停，待两条展示主线稳定后再评估是否恢复；
- 不新增与仪表盘展示、HUD 展示无关的大型功能。

## 5. 里程碑与优先级

| 里程碑 | 内容 | 退出条件 | 状态 |
|---|---|---|---|
| M0 仪表盘实车验证 | 中央屏（单行歌词/无天气/无音符）、BC 三页、车辆数据桥与 TASU 只读数据、P18 单位解码 | 实车逐项验证并导出诊断包；明确问题清单 | 进行中（需车机） |
| M0b 应用界面实车验证 | v0.7.0/v0.8.0 四页界面、Wi-Fi 控制转发、手动连接/暂停自动连接、手机调试 API/Web 页面、二维码、BC 按键切页 | 实车完成 [v0.7.0-app-ui.md](v0.7.0-app-ui.md) 与 [v0.8.0-bc-web.md](v0.8.0-bc-web.md) 验证清单：页面操作、`ui.sock`、`mgu-uplink` 转发、热点直连 API/Web/二维码/端口占用/关闭、BC 按键短按/长按 | 待开始（需车机） |
| M1 仪表盘修正与稳定 | 根据 M0 修正媒体/单行歌词、方案 C 进度条/封面观感、顶部海拔与文字方向/度数、SOME/IP 字段/单位、布局与 `panel` 兼容 | 中央屏与 BC 三页在实车稳定显示/隐藏/回退；数据缺失显示 `--` | 待开始 |
| M2 BC 数据补全 | 复测 TASU 12V 电压/变速箱油温/瞬时油耗、BC 按键切页、必要的数据/布局调整 | 按键切页可用；TASU 字段有值或缺失保持 `--` | 待开始 |
| M3 HUD 通道验证与数据补齐 | 确认 HUD 可绘制通道、冲突让出；补齐导航字段映射 | 可安全绘制/隐藏并恢复原厂 HUD；`nav.json` 字段满足设计输入 | 待开始 |
| M4 HUD 设计确认 | 确认 HUD 展示字段、布局、样式与降级规则 | 输出 HUD 设计稿并评审确认 | 待定 |
| M5 HUD 实现与道路验证 | 实现 HUD 导航展示、离线/模拟测试、实车道路测试 | 无导航时让出原厂；导航时稳定显示；回滚可用 | 待开始 |

优先级：M0 / M0b 实车验证 → M1 → M2（可与 M3 并行准备）→ M3 → M4 → M5。

## 6. 验收与安全底线

- 不修改原厂固件/二进制；安装/卸载可恢复原厂 `carlife.service` drop-in；
- 媒体不活跃时 `map` target 恢复原厂中央区域；停止 `carwith-cluster`/`carwith-vehicle` 后 `panel` 与 `map` 图层释放；
- 数据缺失不崩溃：车辆数据/海拔 `--`、无歌词显示“暂无歌词”；顶部日期/海拔不依赖网络；
- HUD 无导航或服务异常时必须让出/隐藏，不能遮挡原厂安全信息；
- 任何新展示层必须可在不卸载整个组件的情况下停止服务回退；
- 每次发布同步更新 `CHANGELOG.md` 与 Release 说明；实车风险与限制写入对应版本文档。

## 7. 待确认问题

1. `panel 0x203` 在目标车机上与原厂 HUD、其它 `panel` 应用是否存在冲突？停止服务后原厂 `0x200` 是否立即恢复？
2. `carwith-vehicle.service` 以独立 Node 进程访问 `/usr/lib/someip.node` 是否需要额外权限/ACL/环境变量？实车各字段是否可读、单位是否正确？
3. `v0.9.1` 修复 TASU 注入后，12V 电压、变速箱油温、燃油流量在目标车 DME/EGS 是否应答？若仍无应答是否接受继续显示 `--`？
4. `v0.10.6` 音频源校验后，热点自动连接是否可直接出声？`bridge.audioPackets` 是否随 PCM 增长？用户手动换源后不抢回是否符合预期？
5. `FrontCCU.statusRotaryEncoderState` 在目标车上的实际字段形状与旋钮步进是否与实现一致？
6. HUD 在 MGU 上有哪些可用渲染目标/API？可绘制区域、颜色、亮度、刷新率与冲突规则是什么？
7. HUD 导航展示最终包含哪些字段、如何布局、如何降级（无导航/导航结束/数据过期）？

## 8. 相关文档

- 仪表盘设计确认稿：[idrive7-cluster-design.md](idrive7-cluster-design.md)
- v0.6.0 实现、风险与实车验证清单：[v0.6.0-cluster-overlay.md](v0.6.0-cluster-overlay.md)
- 设计预览与 SVG 源文件：[idrive7-cluster-media.png](idrive7-cluster-media.png)、[idrive7-cluster-media-bc2.png](idrive7-cluster-media-bc2.png)、[idrive7-bc-pages.png](idrive7-bc-pages.png)、[idrive7-cluster-media-layout.png](idrive7-cluster-media-layout.png)、[idrive7-media-display.png](idrive7-media-display.png)
- v0.9.1 实车调试包修复说明：[v0.9.1-fixes.md](v0.9.1-fixes.md)
- v0.9.2 自动蓝牙音频/顶部海拔/新设计说明：[v0.9.2-fixes.md](v0.9.2-fixes.md)
- 中央媒体 Apple 风格极简玻璃设计方案展示图：[media-apple-glass-design.png](media-apple-glass-design.png)
- v0.9.3 方案 C 实现/顶部字体说明：[v0.9.3-fixes.md](v0.9.3-fixes.md)
- v0.9.4 顶部去点/文字指南针说明（历史）：[v0.9.4-fixes.md](v0.9.4-fixes.md)
- v0.10.0 实车问题修复/顶部 xView/媒体与 BC 优化/应用显示开关：[v0.10.0-fixes.md](v0.10.0-fixes.md)
- v0.10.1 切歌封面/背景滞后修复：[v0.10.1-fixes.md](v0.10.1-fixes.md)
- v0.10.2 `display` 配置校验修复：[v0.10.2-fixes.md](v0.10.2-fixes.md)
- v0.10.3 开发变更：[v0.10.3-changes.md](v0.10.3-changes.md)
- v0.10.6 顶部 ETA 删除/xView 旋钮/音频修复：[v0.10.6-changes.md](v0.10.6-changes.md)
- v0.11.0 HUD/车道/底部 ETA、v0.11.1 底部 ETA v6 改版、v0.11.2 实车调试包修复、v0.11.3 停车静默保持/识别标定/长距离拆分/重启诊断、v0.11.4 卡顿优化/前台门控/去 banner 路名文案与 v0.11.5 动态保持/直道不拆/图标去重/ETA 与车道修复：[v0.11.0-changes.md](v0.11.0-changes.md)、[v0.11.1-changes.md](v0.11.1-changes.md)、[v0.11.2-changes.md](v0.11.2-changes.md)、[v0.11.3-changes.md](v0.11.3-changes.md)、[v0.11.4-changes.md](v0.11.4-changes.md)、[v0.11.5-changes.md](v0.11.5-changes.md)、[debug-20270101-rootcause.md](debug-20270101-rootcause.md)、[reboot-diagnostics.md](reboot-diagnostics.md)
- 顶部实际渲染预览：[top-bar-compass.png](top-bar-compass.png)
- 项目进度：[progress.md](progress.md)
- 第一阶段实施方案（历史）：[phase1-implementation-plan.md](phase1-implementation-plan.md)
- 版本变更记录：[../CHANGELOG.md](../CHANGELOG.md)
