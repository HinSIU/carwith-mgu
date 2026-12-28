# CarWith MGU Bridge — 项目计划（v0.9.0 后）

- 更新日期：2026-12-28
- 当前基线：`v0.9.0`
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

---

## 1. 项目定位与原则

在 MGU 端采集手机 CarWith/CarLife、车辆 SOME/IP 与天气数据，由 MGU 本地重绘仪表盘与 HUD 的展示内容；不把 CarLife 视频流直接投到仪表盘/HUD，不修改原厂固件、原厂二进制或原 `mgu-carlife-plus` 源码树。

固定原则：

- 许可证保持 GPL-3.0-only，第三方许可与来源声明写入 `THIRD_PARTY_NOTICES.md`；
- 运行环境保持车机 Node.js 8.16.2 / ES2017 与 `mgu-python` Python 3.12 标准库兼容；
- 默认网络模式保持 `mode: "phone_hotspot"`，WLAN Direct 继续暂停，不阻塞展示主线；
- 所有自绘展示保留关闭/回滚能力；数据缺失时优雅降级，不因单类数据失败拖垮连接、仪表或其它服务；
- 实车验证优先于继续堆叠未验证功能；涉及 `cluster-render`/HUD 目标冲突时，以原厂安全显示和可回退为前提。

## 2. v0.9.0 已交付基线

| 模块 | 当前状态 |
|---|---|
| 手机热点发现与 CarLife 会话 | 已实车验证 |
| 中控投屏、音频自动切换 | 已实车验证 |
| 媒体/歌词解析（`0x10035`/`0x10036`） | 已实现，随 v0.6.0 展示待实车验证 |
| 导航数据采集（`0x10030`/`0x10026` → `nav.json`） | 已实车抓包确认，已送入原厂桥接 guidance |
| 仪表盘中央媒体展示与顶部日期/天气 | v0.6.0 首次实现，待实车验证 |
| 右侧多功能 BC 三页 | v0.6.0 首次实现；v0.9.0 重构为 BC1 车辆状态 / BC2 油耗里程 / BC3 性能数据（G-force、Max G、单位跟随车机设置），待实车验证 |
| 车辆数据桥 `carwith-vehicle.service` | v0.6.0 首次实现，SOME/IP 字段/权限/单位待实车验证 |
| 天气抓取 `weather_fetch.py` | v0.6.0 首次实现，联网/DNS/TLS 待实车验证 |
| MGU 应用界面（CarWith 连接 / Wi-Fi / 忘记网络 / 手机调试） | v0.7.0 首次实现；v0.8.1 启动容错；v0.8.2 修复入口打开时序；v0.8.3 修正 oap-sdk `initialized` 生命周期与入口点注册，待实车验证 |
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
  ├── A1 中央屏（媒体展示 + 顶部日期/天气附加层）
  └── A2 BC 多功能卡（胎压/胎温/车辆数据 与 油耗/功率/扭矩）

主线 B：HUD 展示
  └── 导航相关数据；具体展示内容、布局待确定
```

### 3.1 主线 A：仪表盘展示

仪表盘只修改 **中央屏** 和 **BC 多功能卡** 两部分，不改动原厂左右表盘主体、底部状态行和其它原厂仪表元素。

#### A1 中央屏

**范围**

- 中央屏使用 `map` target（slot `0x100`，1088×480 @ world 416,120）；
- 媒体展示：放大模糊封面背景 + 两侧大括号轮廓羽化、左侧封面、右侧标题/歌手/专辑、两行歌词、底部进度条；
- 小图层动效：24 根均衡条、封面脉冲光环与旋转虚线环、进度圆点；
- 顶部日期/天气附加层：`panel` target（slot `0x203`），480×78 @ world 720,22，无底图/无边框/无竖线，单行显示天气图标 + 日期 + 天气文字，不显示温度；
- 媒体不活跃或会话结束时隐藏媒体图层并释放中央区域，恢复原厂中央地图。

**待办**

1. v0.6.0 实车验证：
   - 播放 CarWith 音乐时封面、歌名、歌手、专辑、两行歌词、时间和进度是否正确；
   - 确认 CarWith/CarLife 是否推送歌词行、`media.json` 更新频率是否足够驱动进度圆点；
   - 确认字体、字号、封面模糊背景与两侧羽化在真实仪表上的观感；
   - 确认媒体停止/断开后 `map` target 能恢复原厂地图；
2. 顶部日期/天气：
   - 实车确认手机热点外网、DNS 与 TLS 可访问 Open-Meteo；
   - 验证 30 分钟缓存刷新、失败保留缓存、`enabled: false` 显示 `--`；
   - 验证 `panel 0x203` 与原厂 HUD/其它 `panel` 应用不冲突，必要时提供 `--no-panel` 回退；
3. 根据实车结果修正布局、可读性、性能与异常处理。

**明确不做**

- 不把中央屏改为 CarLife 视频投屏或全屏地图；
- 不接管原厂左右表盘、指针与底部状态行。

#### A2 BC 多功能卡

**范围**

- 使用 `panel` target（slot `0x203`），392×338 @ world 1268,186，全透明底、无边框、无标题行，不遮挡右侧表盘刻度；
- 第 1 页：俯视车辆示意图、四轮胎压/胎温，底部 `12V`（电压/电量）、机油温度、变速箱油温度；
- 第 2 页：左列瞬时油耗 + 平均油耗，右列功率 + 扭矩；进度条扫光、端点脉冲、标签竖条脉冲、背景光晕呼吸；
- 数据来源：`carwith-vehicle.service` 通过 `/usr/lib/someip.node` 读取 TPMS、CDS、CDS2、Vehicle2、FES、KombiIF、BasicDataSet 等信号，写入 `/run/carwith/vehicle.json`；`/run/carwith/vehicle-extra.json` 用于补充暂无可靠来源的字段；
- 当前每 12 秒自动切页（`--bc-cycle-sec`），后续接入 BC 按键手动切页。

**待办**

1. 实车验证 SOME/IP 原生模块、运行时配置生成、接口可访问性与权限；
2. 校验各字段真实含义、单位与合理范围，重点是 TPMS 单位启发式、平均油耗单位换算、扭矩/转速/功率计算、变速箱油温；
3. 补齐 12V 电压与瞬时油耗的可靠来源；在来源确认前保持 `--`，不伪造数据；
4. 验证 `panel 0x203` 显示时原厂 `0x200` BC 卡片隐藏、停止服务后恢复；处理与其它 `panel` 应用的冲突；
5. 根据实车观感与数据情况调整两页布局/内容，并接入 BC 按键切页；
6. 评估是否需要在两页之外增加新页面；新增页面必须先确认数据来源与布局，不预先堆叠。

**明确不做**

- 不修改原厂表盘刻度、指针或车辆设置；
- 不执行任何 UDS 写操作；车辆数据桥只读。

#### A3 仪表盘共享数据与支撑

- 车辆数据桥：保持 `carwith-vehicle.service` 独立于 `carwith-cluster.service`，SOME/IP 失败时仍持续输出空值快照，展示层显示 `--`；
- 天气：`weather_fetch.py` 独立抓取，失败不影响日期与媒体；
- 字体图集：36px Noto Sans CJK（OFL 1.1），后续仅在实车确认缺字或清晰度问题时调整；
- 诊断包：包含 `weather.json`、`vehicle.json`、`vehicle-extra.json`、`media.json` 及 `carwith-vehicle` 日志，便于实车反馈。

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
| M0 仪表盘实车验证 | v0.6.0 中央屏、日期/天气、BC 两页、车辆数据桥、天气抓取 | 实车逐项验证并导出诊断包；明确问题清单 | 进行中（需车机） |
| M0b 应用界面实车验证 | v0.7.0/v0.8.0 四页界面、Wi-Fi 控制转发、手动连接/暂停自动连接、手机调试 API/Web 页面、二维码、BC 按键切页 | 实车完成 [v0.7.0-app-ui.md](v0.7.0-app-ui.md) 与 [v0.8.0-bc-web.md](v0.8.0-bc-web.md) 验证清单：页面操作、`ui.sock`、`mgu-uplink` 转发、热点直连 API/Web/二维码/端口占用/关闭、BC 按键短按/长按 | 待开始（需车机） |
| M1 仪表盘修正与稳定 | 根据 M0 修正媒体/歌词、天气、SOME/IP 字段/单位、布局与 `panel` 兼容 | 中央屏与 BC 两页在实车稳定显示/隐藏/回退；数据缺失显示 `--` | 待开始 |
| M2 BC 交互与数据补全 | BC 按键切页、12V 电压/瞬时油耗来源确认、必要的数据/布局调整 | 按键切页可用；无来源字段保持 `--` 或已接入可靠来源 | 待开始 |
| M3 HUD 通道验证与数据补齐 | 确认 HUD 可绘制通道、冲突让出；补齐导航字段映射 | 可安全绘制/隐藏并恢复原厂 HUD；`nav.json` 字段满足设计输入 | 待开始 |
| M4 HUD 设计确认 | 确认 HUD 展示字段、布局、样式与降级规则 | 输出 HUD 设计稿并评审确认 | 待定 |
| M5 HUD 实现与道路验证 | 实现 HUD 导航展示、离线/模拟测试、实车道路测试 | 无导航时让出原厂；导航时稳定显示；回滚可用 | 待开始 |

优先级：M0 / M0b 实车验证 → M1 → M2（可与 M3 并行准备）→ M3 → M4 → M5。

## 6. 验收与安全底线

- 不修改原厂固件/二进制；安装/卸载可恢复原厂 `carlife.service` drop-in；
- 媒体不活跃时 `map` target 恢复原厂中央区域；停止 `carwith-cluster`/`carwith-vehicle` 后 `panel` 与 `map` 图层释放；
- 数据缺失不崩溃：天气 `--`、车辆数据 `--`、无歌词显示“暂无歌词”；
- HUD 无导航或服务异常时必须让出/隐藏，不能遮挡原厂安全信息；
- 任何新展示层必须可在不卸载整个组件的情况下停止服务回退；
- 每次发布同步更新 `CHANGELOG.md` 与 Release 说明；实车风险与限制写入对应版本文档。

## 7. 待确认问题

1. `panel 0x203` 在目标车机上与原厂 HUD、其它 `panel` 应用是否存在冲突？停止服务后原厂 `0x200` 是否立即恢复？
2. `carwith-vehicle.service` 以独立 Node 进程访问 `/usr/lib/someip.node` 是否需要额外权限/ACL/环境变量？实车各字段是否可读、单位是否正确？
3. 12V 电压与瞬时油耗是否有可靠只读 SOME/IP 或 UDS 来源？若没有，是否接受继续显示 `--`？
4. BC 多功能卡是否需要 BC 按键切页？按键事件来源与优先级如何？
5. HUD 在 MGU 上有哪些可用渲染目标/API？可绘制区域、颜色、亮度、刷新率与冲突规则是什么？
6. HUD 导航展示最终包含哪些字段、如何布局、如何降级（无导航/导航结束/数据过期）？

## 8. 相关文档

- 仪表盘设计确认稿：[idrive7-cluster-design.md](idrive7-cluster-design.md)
- v0.6.0 实现、风险与实车验证清单：[v0.6.0-cluster-overlay.md](v0.6.0-cluster-overlay.md)
- 设计预览与 SVG 源文件：[idrive7-cluster-media.png](idrive7-cluster-media.png)、[idrive7-cluster-media-bc2.png](idrive7-cluster-media-bc2.png)、[idrive7-bc-pages.png](idrive7-bc-pages.png)、[idrive7-cluster-media-layout.png](idrive7-cluster-media-layout.png)、[idrive7-media-display.png](idrive7-media-display.png)
- 项目进度：[progress.md](progress.md)
- 第一阶段实施方案（历史）：[phase1-implementation-plan.md](phase1-implementation-plan.md)
- 版本变更记录：[../CHANGELOG.md](../CHANGELOG.md)
