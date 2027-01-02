# HUD 导航展示设计规划（设计评审稿）

- 文档日期：2026-12-31（v2.2，设计评审修正）
- 适用项目：`carwith-mgu`（CarWith MGU Bridge），基线 `v0.10.7-dev`
- 目标车型：2023 BMW G32 630GT，MGU / iDrive 7，固件 `P18_23w44.2-1-3`，带 HUD
- 文档状态：**设计评审稿 v2.2（在 v2.1 已确认决策基础上，设计稿评审修正落地）**。本文只做规划与契约定义，不改动任何实现代码；实施前须先通过 M1-H（HUD 通道/尺寸）与 M1-V（中控视觉）实车验证；已确认决策见 §8.2「已确认决策记录（2026-12-31）」
- 关联文档：[project-plan.md](project-plan.md) 主线 B、[v0.10.5-changes.md](v0.10.5-changes.md)、[carlife-protocol-notes.md](carlife-protocol-notes.md)、[idrive7-cluster-design.md](idrive7-cluster-design.md)、[v0.6.0-cluster-overlay.md](v0.6.0-cluster-overlay.md)、[README.md](../README.md)
- 上游参考：`Hyperionism/idrive7-cockpit-plus`（`apps/id7_cockpit_plus/hud_nav_renderer.js`、`overlay_renderer.js`、`main.js`、`cid_vision_client.js`、`nav_tracker.js`、`native/cockpit-cid-vision/*`、`tools/cockpit-fullview/files/*`、`vendor/.../apps/redline/nav.js`、`kit/runtime/hud_claim.js`）、`robertnisipeanu/idrive-apps` 的 `cluster-render` 0.11.4 本地包 `.cache/cluster-render@0.11.4.tgz`

### v2 变更记录（相对 v1）

用户评审 v1 后提出 4 条新要求；v2 逐条研究并改写，全文以 v2 为准，与 v2 冲突的 v1 段落已在原处改写或标注"v2 改写"：

| # | 新要求 | v2 落点 | 关键结论 |
|---:|---|---|---|
| 1 | 车道选择改由**中控屏视觉识别**；按（全屏/非全屏导航）×（导航/非导航）4 状态分别设 ROI | §1.7、§1.8（可行性）、§3.4.0（4 状态 ROI）、§3.4.1/§5.3（`lanes.json` v2 契约）、§5.1/§5.2（`carwith-vision.service`）、§6 M1-V | 上游 Cockpit+ 用 `/usr/bin/winston-grabber -s center -n 1` 抓 1920×720 原始帧到 tmpfs → C++ 颜色/连通域/投影/几何规则识别 → `/dev/shm/cockpit-vision/state.json` + `lane.rgba`。本仓库现有链路只有 H.264 转发，无解码帧；推荐**复用 winston-grabber 新增独立 `carwith-vision` 服务写 `/run/carwith/lanes.json`**，失败即 L2 隐藏车道条 |
| 2 | 导航图标改为**带透视特征的 AR 导航图形** | §3.3.2 全量改写（v2） | 固定视点（消失点 `(56,20)`、地平线、透视路面梯形）+ 图层：地面/投影 → 透视网格 → 白色远段路径带 → 橙色当前段路径带 → 3D 挤出箭头（主面+暗侧面+高光）→ 目标点/高光；给 17 类 maneuver 的原语配方、3 个完整坐标示例与新增渐变/暗面令牌 |
| 3 | 导航数据**分解为阶段**（如 2 km 左转拆"直行 + 左转"） | §3.3.3（元素规格联动）、§3.3.6（v2 新增：状态机/阈值/防抖/伪代码/单测表）、§3.3.2 映射表加 `split` 字段、§5.6 配置键 | approach（直行透视路面 + 远处目标提示）→ action（实际动作图标放大加强）；阈值 `clamp(v*T, MIN, MAX)`，默认 `T=18 s, MIN=300 m, MAX=800 m`（100 km/h 约 500 m）；距离源约 1 Hz/100 m 量化，用单向锁存 + 50 m 滞回 + 新样本防抖；默认硬切，可选 180 ms 两帧淡入 |
| 4 | HUD 原厂**全高/半屏**两种都要适配 | §2.6（证据）、§3.2 改写（v2：`hudViewport.full/half` + L1h/L2h/L3h）、§5.4/§5.6（单层紧凑布局/配置）、§6 M1-H、§7 风险 | 本地 `cluster-render.conf` 只有固定 `hud_size=800x480`，无半高字段；上游只有 `hudLayoutProfile: standard/reduced`（缩小排版）与 `hudNudgeX/Y`。iDrive 7 用户手册的"Reduced height"是"信息显示在 HUD 下部"，具体像素边界必须 M1-H 实拍标定。v2 定义 `hudViewport={full,half}`：全高沿用 L1/L2/L3；半屏 L1h 单层 208×170（图标 84、距离 44、5 格车道）允许向上超出标称半屏 ≤20 px，永不进入左下原厂区、底带、左/右/顶保留带 |
| — | 联动更新 | §0、§3.1/§3.5、§4.4、§5、§6、§7、§8、§9 | 颜色令牌、布局几何、架构/配置/`hud.json`、里程碑、风险、待实车项、证据索引同步；新增证据行号见 §9.5-§9.7 |

### v2.1 变更记录（2026-12-31，用户 4 项决策落地）

用户已对 v2 §8.2 的 4 个决策点拍板；v2.1 把决策写入正文并重写受影响章节，全文以 v2.1 为准：

| # | 已确认决策 | v2.1 变更 | 落点 |
|---:|---|---|---|
| 1 | 视觉取帧路线 = **复用系统 `winston-grabber` + 独立 `carwith-vision.service`**（推荐 A 采纳） | 从"推荐"改为"**已定**"；B 路线（H.264 tee + 原生解码）保留为备选/风险说明，不再作为待拍板选项 | §1.8、§3.4.0、§5.1、§5.2、§8.2、§0 |
| 2 | **非导航状态也显示车道**（推翻 v2 中 S2/S4 `displayable=false` 不展示的推荐） | 新增完整「非导航车道显示 L-lane/L-laneh」设计（条件、地图上下文、抗误判、几何自检、高亮采纳规则、布局/坐标、导航↔非导航切换、5 s 新鲜度、保留策略、`lanes.json` 增 `displayReason/rejectReason/stableFrames/mapContext/highlightAdopted`、20 条单测场景表 N1–N20）；同步改写 §4 状态机（非导航不再一律 HIDDEN）、§5/§6/§7/§8/§9.7 所有"S2/S4 不上屏"旧表述 | 新增 §3.4.5、§3.4.0、§3.2、§3.7、§4.1/4.2/4.4、§5.2-5.8、§6、§7、§8、§9.7、§0 |
| 3 | 阶段分解采纳推荐默认：`T=18 s / MIN=300 m / MAX=800 m / 回退 500 m / 滞回 50 m / 硬切默认` | 标注"**已定**"；阈值/切换逻辑/22 条单测保持 | §3.3.6、§0.3、§5.6、§8.2 |
| 4 | 全高/半屏采纳推荐：`hudProfile='auto'` 当前解析 `full` + UI 手动选 `half`，M1-H 实拍后固化 | 标注"**已定**"；半屏 `hudViewport.half` 假设与溢出规则保持，实拍标定项保留 | §2.6、§3.2、§5.6、§6 M1-H、§8.2 |
| 5 | 文档同步 | 顶部变更记录加 v2.1；§0 摘要、§8.2 改为「已确认决策记录（2026-12-31）」表；刷新行数与自洽核对 | 顶部、§0、§8.2、§9.7、文末 |

### v2.2 变更记录（2026-12-31，设计稿评审修正）

设计稿评审发现 5 处修正/自洽点，v2.2 逐条应用（不改变 v2.1 已确认的 D1–D4 决策结论）：

| # | 评审修正项 | v2.2 变更 | 落点 |
|---:|---|---|---|
| 1 | **环岛方向措辞与弧长** | 统一右侧通行出口几何：从 6 点钟入口向 **东(e=1,90°)→北(e=2,180°)→西(e=3,270°)→南(e=4,360°整圈)** 绕行（屏幕逆时针，`-y` 向上，`x=56+26*sinφ, y=60+11*cosφ`）；各出口弧长 1/4、1/2、3/4、整圈；`roundaboutExit>4`/缺失/非整数按 unknown（只画灰环+入口箭头，中心不写数字、不写 `?`） | §3.3.2 表 #12、§3.3.3 环岛出口号、§3.3.5、§3.3.6 表/单测 13-14、§3.6 示例 C、§5.3 `nav.json` 字段、§9.7 |
| 2 | **图标档位阈值统一** | 常量 `HUD_ICON_GRID_MIN_PX=88`（`size<88` 去除透视网格 rungs、**保留细护栏 11% 亮 1px**）；`HUD_ICON_RAIL_MIN_PX=48`（`size<48`，then 36px 档 **网格+护栏全关**，仅路面+路径带+立体箭头+目标点）；L1h 84 档为无网格有细护栏、L2h/L3h 92/96 有细网格 | §3.2、§3.3.2 A/B/E、§3.3.3 阶段行、§3.5 表、§7 #17 |
| 3 | **新增 `goalHint` 字段（与 `then` 区分）** | 派生字段 `goalHint={kind,actionCode,modifierCode,text,distanceMeters}`（仅 approach 且 kind 已知且 `hudGoalHint!==false` 时非空；action/single/unknown 为 null；不来自 `nav.json`）；`then` 仍只表示下一 maneuver；槽位优先级 **`then` > `goalHint` > 压缩路名**（全高 `then` 槽与半屏 `header` 共用）；文案 `随后 {动作} {距离}`（统一 `formatDistance`）；新增 `display.hudGoalHint=true` 开关；伪代码 `buildGoalHint/resolveHintSlot/hintDisplayText` 与单测 23-28；示例 D（G 帧）`随后 左转 2.0 km` 明确为 goalHint 非 then；`hud.json` 增 `goalHint/goalHintEnabled/hintSource` | §3.2、§3.3.3、§3.3.4、§3.3.6（联动表/契约/伪代码/单测 23-28）、§3.5、§3.6 示例 D、§5.2、§5.3、§5.4、§5.5、§5.6、§5.8、§8.2、§0.3、§9.7 |
| 4 | **回填设计稿图标坐标** | 回填 `keep_left/right` 底/尖 `(47,48)→(33,28)`（右镜像 `(65,48)→(79,28)`，未选支蓝灰 `k=0.28`/常量 `HUD_ICON_UNSELECTED_BAND_K=0.28`）；`fork` 橙支带 `(±0.72,46)`、右箭头 `(65,48)→(82,28)`（左镜像 `(47,48)→(30,28)`）；`sharp/hard_left` 底 `(36,82)` 尖 `(24,98)`（右镜像 `(76,82)→(88,98)`）；`uturn` 底 `(42,72)` 尖 `(42,98)`（右镜像 `(70,72)→(70,98)`）；`unknown` 白箭头底 `(56,68)` 尖 `(56,43)`；所有箭头改为「路径带端点 `P_end` + 法向底宽 + 切向头长」推导；注明为 `drawManeuverIcon` 单测基准（112/84/36 三档 ×17 类 ×4× 快照） | §3.3.2 表 #4/#5/#10/#11/#15/#17、新增 §3.3.2-F、§3.5、§5.5、§6 M2、§7 #17、§9.7 |
| 5 | **决策与结论同步** | §0/§8.2 补「`goalHint` 与 `then` 分离（v2.2）」；§9.7 自洽表加本轮检查行；文末版本声明更新为 v2.2 | §0.3、§8.2、§9.7、文末 |

> 阅读提示：文中"上游行号"指 2026-12-31 从 `Hyperionism/idrive7-cockpit-plus` `main` 取回的原始文件行号；"本地行号"指本仓库 v0.10.7 工作树。外部网页（BMW 手册/FAQ/论坛）只作现象线索，不等同于 G32 实车测量。

---

## 目录

- [0. 结论摘要](#0-结论摘要)
- [1. 现状与数据可用性](#1-现状与数据可用性)
- [2. HUD 渲染通道可行性](#2-hud-渲染通道可行性)
- [3. 设计规范](#3-设计规范)
- [4. 状态机与让出规则](#4-状态机与让出规则)
- [5. 实现架构与契约](#5-实现架构与契约)
- [6. 里程碑与验证](#6-里程碑与验证)
- [7. 风险清单](#7-风险清单)
- [8. 待实车验证清单与已确认决策记录](#8-待实车验证清单与已确认决策记录)
- [9. 附录：证据与文件索引](#9-附录证据与文件索引)

---

## 0. 结论摘要

### 0.1 数据可用性（详见 §1）

| 能力 | 当前实际可得 | 结论 |
|---|---|---|
| 路口/领航提示 | `actionCode`(1 开始/2 更新/3 停止)、`modifierCode`、`distanceToManeuverMeters`、`segmentTotalMeters`、`roadName`、`turnIconData`(PNG 字节)、`0x10026` module 2 导航激活、6 s stale 清理 | **够做"图标 + 距离 + 路名"的领航提示板**；但 `modifierCode→动作类型` 语义尚未标定（实车只见 `3`、`11`，单测另有 `4`），必须做成可配置映射 + 未知兜底 |
| 路口扩展字段 | `exitNumber`/`roundaboutExit`/`then`/`nextRoadName`/`speedLimit`/`remainingDistanceMeters`/`etaEpochSeconds` 在 `NavState` 里**只有键、恒为空**；`extract_turn_candidate` 只读 0x10030 的字段 1–7，实车只出现 1–6 | 环岛出口号、高速出口牌、下一动作 `then`、限速**当前拿不到**，设计须支持"无该字段即隐藏对应元素" |
| 车道选择 | `nav.json.lanes` 恒为 `[]`；仓库中**不存在** `0x10200` / `LaneResult` 协议实现；实车两包 `protocol.json` 中也没有 `0x10200` 或任何车道服务；`0x10030` 无车道字段 | **CarWith 协议拿不到车道；v2.1 已定改走中控屏视觉识别**（§1.7/§1.8/§3.4）：复用 `winston-grabber` + 独立 `carwith-vision` 服务，按 S1–S4 四状态 ROI 识别并写 `/run/carwith/lanes.json`。**S1/S3 导航中显示车道条（L1/L1h），S2/S4 非导航满足高置信+地图上下文条件时以 L-lane/L-laneh 仅显示车道条**（§3.4.5）；识别不可用/低置信/非地图画面时隐藏（导航中切 L2/L2h、非导航整层 HIDDEN），绝不按 modifier 猜测 |

### 0.2 HUD 渲染通道（详见 §2）

- **本地 `cluster-render@0.11.4` 支持 `target: 'hud'`**：解包后 `files/cluster-render.conf` 第 84 行 `targets = map,panel,hud`；HUD 使用 slot `auto`（标准 HUD `0x323`，F 系列 `0x373/480×240`）、scene `0x01000400`、标称 `800×480`、`hud_linger_ms = 3000`、`hud_take_over_stock = 0`（**永不抢原厂槽位，包含宝马原厂 HUD 导航**）、`hud_yield_slots = 0x321,0x322`、`hud_yield_ms = 1500`。服务端对普通 `image` 图层没有 target 白名单，直接按 `target:'hud'` 建层即可；本地 `cluster_render_client.js` 头注释已写明 "layers on the instrument cluster and the HUD"。
- **几何**：标称 HUD 画布 `800×480`（本地 conf 第 129 行自注 "its 800×480 size is a guess"）。Cockpit+ 实车经验的安全内容区为 `x=132..676, y=100..372`（宽 544、高 272；其"SAFE BOTTOM 384"、lane 底 `HUD_OPTICAL_BOTTOM = 394`）。推荐把全高主内容约束在 **`x∈[132,676], y∈[100,380]`（544×280）**，并避开左下 ACC/车速区（`x≤404 && y≥202`）、底带（`y≥384`）、顶带（`y<100`）、左侧窄条（`x<132`）。**v2 半屏**：本地 conf 无半高字段（§2.6），先假设 Reduced height 有效区为下半 `x∈[132,676], y∈[228,384]`（可配置 `hudViewport.half`，允许向上溢出至 y≥208、≤20px），**真实视场与原厂元素位置必须 M1-H 实车拍照标定。**
- **做法（v2.1 已定）**：新增**独立** Node 8 进程 `carwith-hud.service`（`payload/cluster/hud_nav.js`），通过 `ClusterRender('carwith_hud')` 在 `target:'hud'` 上用全高 **3 个 RGBA `image` 图层**（横幅 / 右侧主提示列 / 左上 `then`）或半屏 **1 个 `main_h` 层（208×170）**，以及非导航 **L-lane/L-laneh（复用 `main`/`main_h` 只画车道条）** 输出透明底亮色像素；**不改 `cluster_media.js` 的 `panel`/`map` 逻辑**，与仪表盘显示解耦，可单独停止回退。车道数据由独立 `carwith-vision.service` 写 `lanes.json`（v2，已定复用 `winston-grabber`），HUD 只读不抓帧。
- **让出**：HUD 服务自身做三重门控：① 无导航且没有可显示的非导航车道（未识别/低置信/非地图/超过 5 s 保留期）/ nav stale 且无非导航车道 → 隐藏并释放 claim（**v2.1：非导航地图上满足条件时以 L-lane 显示车道条，不再"无导航一律隐藏"**，§3.4.5/§4.1）；② 原厂 HUD 导航（`/run/cluster-render/status.txt` 中 `0x01000200/0x01000201` 等处于 mapped/shown 或 `target hud` 被他人持有）→ 隐藏让出；③ `/dev/shm/mgu-hud` 有其它应用的 fresh claim（Redline/Cockpit+ 等约定）→ 隐藏不抢。`cluster-render` 本身会在原厂 HUD 列表/弹窗（`0x321/0x322`）时自动让出，并在告警/开门时锁槽暂停。
- **关键风险**：`panel_scene_id = 0x010004f8`，其回退 `panel_fallback_scene_id = 0x01000400` 正是 HUD 的 scene id；一旦某车 KOMBI 不认 `0x010004f8`，`panel`（我们的 xView/BC）与 `hud` 同 scene **永不同时显示**。必须在 M1 核对 `carwith-cluster` 的 panel 是否处于 fallback（`status.txt`），并在检测到 fallback 时自动让出 HUD。

### 0.3 设计要点（详见 §3）

- **主布局 L1（全高 + 有车道）**：顶部 544×38 道路横幅（出口徽章 + 路名）；右列 268×240 @ `(408,140)` 放 112×112 **透视 AR 图标** + 56px 距离 + 22px 单位 + 22px 动作文案 + 120×4 进度条 + 底部最多 6 车道条（40×50/格）；左上 272×60 @ `(132,140)` 放 `then` 预告（有才显示）。左下 `x≤404, y≥202` 永远留空给原厂 ACC/车速。
- **降级 L2（全高无车道）**：隐藏车道条，右列主体放大（图标 124×124、距离 64px）并在右列垂直居中；`then` 仍在左上；横幅照旧。
- **降级 L3（全高仅转向）**：无路名/无 `then`/无车道时只画箭头 + 距离，右列居中，无横幅。
- **半屏紧凑布局 L1h/L2h/L3h（v2 新增）**：`display.hudProfile='half'` 时只用一个 `main_h` 层，按 `hudViewport.half` 标称区排版并允许有限溢出；L1h 208×170 @ `(440,212)`（图标 84、距离 44、5 格车道 34×50、header 单行优先级 `then > goalHint > 压缩路名`，v2.2），L2h 208×150、L3h 180×140；永久不进入左下原厂区/底带/左顶右保留带（§3.2）。
- **图标体系（v2 改写）**：全套**透视 AR 导航向量图标**（§3.3.2 表 17 类，含左右镜像）：固定消失点 `(56,20)` 的透视路面梯形 + 透视网格 + 路径带 + 立体挤出箭头（双色调主面+暗侧面+高光）+ 远处目标点。**主路径白 `#F2F6FB`、当前段橙 `#FF9A4A`（高光 `#FFC078`、暗面 `#C96A1F`）、次路/备选蓝灰 `#8EA6BF` 65%**，外描边 `#02060C` 保证风挡可读性；高速出口牌为绿底 `#15803D` + 浅绿边 `#DCFCE7` + 白字。
- **阶段分解（v2 新增，v2.1 已定）**：需要判断的动作拆 `approach`（直行透视路面 + 远处目标提示）→ `action`（实际转弯图标放大/加强）；阈值 `clamp(v*T, MIN, MAX)`，**已定默认 `T=18 s, MIN=300 m, MAX=800 m`、速度无效回退 500 m、滞回 50 m、默认硬切（可选 180 ms 淡入关闭）**（§3.3.6/§8.2）。**`goalHint` 与 `then` 分离（v2.2）**：approach 且无 `then` 时在提示槽/半屏 header 显示 `goalHint`（`随后 左转 2.0 km`，当前 maneuver 目标动作预告）；`then` 只表示下一 maneuver 且优先于 `goalHint`；action 阶段/unknown 无 `goalHint`（§3.3.2-F、§3.3.6、§3.3.3）。
- **图标细节档（v2.2 统一）**：`HUD_ICON_GRID_MIN_PX=88`（`size<88` 去网格 rungs、保留 11% 亮细护栏）；`HUD_ICON_RAIL_MIN_PX=48`（`size<48` 网格/护栏全关，then 36px 档仅路面+路径带+立体箭头+目标点）；环岛按右侧通行出口几何：6 点入口→东(e=1,90°)→北(2,180°)→西(3,270°)→南(4,360°整圈) 逆时针绕行，`e>4`/缺失按 unknown 不写数字；箭头统一由路径带端点+法向底宽推导（§3.3.2）。
- **车道规则（v2 改写，v2.1 增非导航显示）**：数据源 = 中控视觉 `lanes.json`（`source:'vision'`，4 状态 S1–S4）；全高最多 6 格窗口（L-lane 6 格放大 44×54）、半屏最多 5 格；超过窗口时以高亮（推荐）车道为中心取窗并画截断省略点；推荐 = 白箭头 + 橙 `#FF9A4A` 3px 圆角胶囊描边 + 12% 橙填充；可选 = `#8EA6BF`；不可用 = 35% 亮度 + 虚线胶囊；导航中无有效车道（识别失败/低置信/过期）→ 隐藏车道条并切 L2/L2h。
- **非导航车道显示 L-lane / L-laneh（v2.1 已定新增）**：S2/S4 非导航时**也显示车道**：须同时满足 `display.hud && hudShowLanes && hudNonNavLanes`、无让出/冲突、`state∈{S2,S4}`、`displayable=true`、`confidence≥0.85`、连续 3 帧稳定、**地图上下文 `mapContext.ok`**、车道条几何自检通过、`age≤5000 ms`；HUD 不画转向/横幅/距离/`then`/标题，只画居中放大的车道条：全高 **L-lane（L4）** 复用 `main` 层，6 格内 44×54、行中心在世界 `(542,260)`（局部 y=93..147，x=2..266）；半屏 **L-laneh（L4h）** 复用 `main_h`，5 格内 34×50 居中局部 y=60..110。非导航推荐高亮仅在"高亮本身强 + 置信度≥0.90 + 地图上下文"时采纳，否则降级为普通车道（不画橙胶囊）或隐藏；导航结束→L-lane **最多保留 5 s**，期间 vision 须刷新为非导航识别，超过 5 s/明确拒绝/低置信/非地图立即清空（§3.4.5）。
- **刷新**：事件驱动，轮询 100–125 ms，仅当渲染 key 变化才重绘；距离数字按脏矩形上传（约 41 KB/次），源数据 1 Hz 时实际约 1 次/秒；上限 10 Hz；无闪烁/脉冲动画；`alpha=0` 即透明让原厂内容透出，不画大面底色块（透视图标的路面填充是低 alpha 小面积，见 §3.3.2）。

### 0.4 实施前置

1. **M1-H**：实车验证 HUD 通道、安全区、**全高/半屏（iDrive "Reduced height"）投影边界**、原厂占用、`panel`/`hud` scene 冲突、让出路径（未通过则不进入实现）。
2. **M1-V**：实车验证 `/usr/bin/winston-grabber` 可抓中控帧、权限/耗时/帧格式；拍齐 S1–S4 四状态样本并标定 ROI 与**非导航地图上下文/抗误判阈值**（§6）；未通过则车道条按 L2 交付（非导航 L-lane 同样不启用）、其余 HUD 功能不阻塞。
3. 标定 `modifierCode` 语义表（当前只实车见 `3`/`11`，不得凭猜写死）；阶段分解依赖该映射，未映射一律不拆（单阶段 `unknown`）。
4. **4 项决策已确认（2026-12-31，§8.2）**：① 视觉取帧 = `winston-grabber` + `carwith-vision`；② 非导航显示车道（L-lane）；③ 阶段默认阈值 `T=18/MIN=300/MAX=800/回退 500/滞回 50/硬切`；④ `hudProfile='auto'` 解析 full + UI 手动 half + M1-H 固化。无需再拍板；按 M1-H/M1-V/M2-M4 推进。

---

## 1. 现状与数据可用性

### 1.1 `0x10030`：`extract_turn_candidate` 的真实字段

代码：`packages/receiver-tool/payload/navd/nav_state.py:107-152`（`extract_turn_candidate`）、`:16-20`（常量 `NAV_CANDIDATE_SERVICES=(0x10026,0x10030)`、`MAPPING_VERSION="candidate-v0"`、`STALE_MS=6000`、`MAX_STRING=256`、`MAX_DISTANCE=10000000`）。

| 字段号 | wire | 代码语义（`nav_state.py:110-117`） | 实际读取（行号） | 输出到 NavState（行号） | 实车样本观测 |
|---:|---|---|---|---|---|
| 1 | varint | action code：1 开始、2 更新、3 停止/隐藏 | `_last_varint(fields,1)` :125 | `maneuver.actionCode` :273；action==3 走清空 :264-269 | 两包见 `1`、`2`；未在包内见到 `3`（逻辑有单测） |
| 2 | varint | nextTurn / modifier code | `_last_varint(fields,2)` :126 | `maneuver.modifierCode` :274 | 只观察到 **`3`、`11`**；语义未确认 |
| 3 | bytes UTF-8 | 道路名 | `_last_string(fields,3)` :142, :155-164 | `roadName` :279 | `湖畔北路`、`东平大道`、`惠州大道` |
| 4 | varint | 当前路段总长（米） | `_last_varint(fields,4)` :132-134 | `segmentTotalMeters` + `raw.field4/totalDistanceMeters` :276, :288-295 | `41`、`88`、`3700` |
| 5 | varint | 到下一动作距离（米） | `_last_varint(fields,5)` :129-131 | `distanceToManeuverMeters` :275 | `41`、`88→0`、`3700→3300` |
| 6 (bytes) | bytes | `turnIconData`（新版 CarWith 的 PNG/JPEG） | `_image_bytes(fields,6)` :141（经 `image_mime` :89-97 校验 PNG/JPEG magic） | `junctionImage={mime,bytes}` 元数据 :280-287；原始字节存 `tracker.junction_image` :209, :283，由 navd 落盘到 `/run/carwith/nav-icon.png|jpg`（`navd.py:70-83`） | **PNG 320×320、RGBA 8-bit（color type 6）**；7801 B 或 13751 B |
| 6 (varint) | varint | 旧协议 `int32 time`（秒） | `_last_varint(fields,6)` :138-140，仅 0..7 天视为合法 | `remainingTimeSeconds` :277-278（None 不覆盖） | 实车字段 6 全是图片字节，`remainingTimeSeconds=null` |
| 7 | bytes | 旧候选中的可选 PNG/JPEG 路口图 | `_image_bytes(fields,7)` :141 作为 field6 的兜底 | 同上 | **两包实车样本均未出现字段 7**（只有 1–6） |

> 说明：字段 6 在 `extract_turn_candidate` 里同时尝试 varint（旧时间）与 image bytes；两包实车都是 `wire=2` 的 PNG，所以 `remainingTimeSeconds` 一直为 `null`。

### 1.2 `0x10026` 模块状态

- 解码：`nav_state.py:23-70` `decode_module_states`。线上结构：field 1 = 期望条目数，field 2（repeated）= 嵌套 `{field 1: module_id, field 2: 0|1}`；要求 `expected == count` 且 module_id 不重复，否则整帧丢弃。
- 语义：`nav_state.py:239-256` 只关心 **module 2 = 导航模块**：`modules[2]==1` → `active=true, stale=false, timestamp=now, raw.modules={...}`；`modules[2]==0` → `_clear_fields(now, stale=False)`，若之前 active 则发出 `clear reason=nav_stopped`。
- 实车：bundle `132101` 初始帧 `modules={1:0,2:0,3:0,4:0,6:0}`；进入导航时出现 `{2:1}`（t=1798636790830），之后 0x10030 到达；`100220` 同样有 `{2:1}` 帧。其它 module 3/4 在样本里反复开关（推测为音乐/电话投影模块，不影响导航）。

### 1.3 生命周期、stale 与 `/run/carwith/nav.json`

- `observe` / 清理：`nav_state.py:236-305`；`tick`：`:307-312`——`active && now - last_update_ms > stale_ms(6000)` 时 `_clear_fields(now, stale=True)` 并返回 `clear reason=stale`；`session_ended`：`:314-319` 返回 `clear reason=session_ended`。
- `_clear_fields`（`:214-234`）把 `active=false`、`timestamp=now`、`maneuver` 重置为 `_empty_state()["maneuver"]`、距离/路名/`lanes`/`then`/`speedLimit`/`junctionImage`/`raw` 全部清空，并清 `tracker.junction_image`。
- `navd.py`：`NavStateService._write_locked`（`:85-93`）把快照 JSON 原子写到 `/run/carwith/nav.json`（`separators=(',',':')`，`ensure_ascii=False`，末尾换行）；`_write_icon_locked`（`:70-83`）写 `nav-icon.png/jpg` 并删除另一种/旧文件；`observe/tick/clear`（`:99-118`）只在事件发生时写盘（并执行 `tick`）；socket 命令 `status/observe/clear/tick`（`:120-146`）。
- `nav.json` 完整结构（键来自 `nav_state.py:167-196`，实测 `bundle-20261230-100220/nav.json` 一致）：

```json
{
  "version": 1, "active": true, "stale": false,
  "source": "carwith-amap", "mappingVersion": "candidate-v0", "timestamp": 1798624927033,
  "maneuver": {"type": null, "actionCode": 2, "modifier": null, "modifierCode": 11,
               "roundaboutExit": 0, "exitNumber": ""},
  "distanceToManeuverMeters": 3300, "segmentTotalMeters": 3700,
  "remainingDistanceMeters": null, "remainingTimeSeconds": null, "etaEpochSeconds": null,
  "roadName": "东平大道", "nextRoadName": "", "exitName": "",
  "lanes": [], "then": null, "speedLimit": null,
  "junctionImage": {"mime": "image/png", "bytes": 13751},
  "raw": {"service": 65584, "field4": 3700, "totalDistanceMeters": 3700,
          "imagePresent": true, "imageMime": "image/png", "imageBytes": 13751}
}
```

- stale 实车证据：`bundle-20261230-132101/nav.json` 为 `active:false, stale:true, timestamp:1798636817394`（最后一条 0x10030 在 1798636797979，约 19 s 后快照已清理）。`100220/nav.json` 为 `active:true, stale:false`、`modifierCode:11`、`distanceToManeuverMeters:3300`、`segmentTotalMeters:3700`。

### 1.4 有键无值的占位字段（`_empty_state` / `_clear_fields`）

| 字段 | 位置 | 当前值 | 说明 |
|---|---|---|---|
| `maneuver.type` | `nav_state.py:176` | `null` | 从未赋值（没有 modifier→type 映射） |
| `maneuver.modifier` | `:178` | `null` | 从未赋值（符号名，如 `"left"`） |
| `maneuver.roundaboutExit` | `:180`（清空 `:219`） | `0` | 从未解析 |
| `maneuver.exitNumber` | `:181` | `""` | 从未解析 |
| `remainingDistanceMeters` / `etaEpochSeconds` | `:185,187` | `null` | `0x10030` 无此数据（v0.10.5 §4 明确"无全程剩余距离/时间/ETA"） |
| `remainingTimeSeconds` | `:186` | 实车 `null` | 仅旧协议 varint 字段 6 可能给 |
| `nextRoadName` / `exitName` | `:189-190` | `""` | 从未解析 |
| `lanes` | `:191,228` | `[]` | **从未解析；仓库内无任何写入点**（`grep lanes` 仅命中这两行） |
| `then` | `:192,229` | `null` | 从未解析 |
| `speedLimit` | `:193,230` | `null` | 从未解析 |

### 1.5 `0x10200` / `LaneResult` 在本仓库与实车样本中的情况

| 检查项 | 结果 | 证据 |
|---|---|---|
| `0x10200` 服务 | 仓库中**不存在**（任何 `.py/.js/.md/.json` 均无命中） | 全局 `grep 0x10200` 无结果；`carlife_protocol.py:32-69` `SERVICE_NAMES` 无 0x10200；`protocol_debug.py:37-60` `_decode_known` 只解码 `0x10026`/`0x10030`；`decode_nav.py:42-61` 同 |
| `LaneResult` 协议 | 仓库中仅存在于 `docs/v0.10.5-changes.md:32-38` 的说明：Cockpit+ 的车道**不是**从 CarLife `0x10030` 拿的，而是中控屏视觉识别（`winston-grabber -s center -n 1` → `vision_core` → 每车道 `hi`、`follows`/`others`、`glyphX/glyphW` 的 `lanes`）；`0x10030` 只提供 action/nextTurn/路段总长/到下一动作距离/路名/转向图标 | `v0.10.5-changes.md:34-38` |
| 实车包 `bundle-20261230-132101`（30 帧控制服务） | 服务集合：`0x10002, 0x10004, 0x10008, 0x10018, 0x1001b, 0x10022, 0x10026, 0x10030, 0x10031, 0x1004b, 0x10051`；**没有 0x10200**；没有车道类未知服务 | `protocol.json.services`（11 项） |
| 实车包 `bundle-20261230-100220`（60 帧） | 服务集合同上 11 项；**没有 0x10200**；`0x10030` 共 36 帧 | 同上 |
| 协议调试的发现能力 | `ProtocolTracker` 会记录**所有**控制服务（最多 `MAX_SERVICES=64`、`MAX_SAMPLES=32`）：未知服务也有 `fields`（protobuf 摘要）和 `payloadHexPreview`；因此"没记录"只说明这两次捕获没出现，不能证明 CarWith 永远不发车道服务 | `protocol_debug.py:23-27, 93-159`；`carlife-protocol-notes.md:52-69` 仍标注候选 |
| 相关外部线索 | `fw867/hypercar` 的 `docs/NAVIGATION.md` 描述 CarWith 0x10030 仍为字段 1–6，同时提到 CarWith 另有"原始车道报文、5 秒有效期"但未给出服务号/字段；这属于外部项目文档，不能当作本仓库协议事实 | 外部文档（见 §9），优先级低于实车抓包 |

**`lanes` 的结构目前只有目标契约（v2 更新）**：上游有两路车道数据——① 视觉 `LaneResult`（`vision_core.h:62-79`、`main.cpp:257-281`：每车道 `hi`/`follows`/`others`/`glyphX`/`glyphW`，**Cockpit+ HUD 走这路**）；② 原生 SOME/IP `currentLaneGuiding` 解码（`nav_tracker.js:505-541`：`follows/others/hi/info/markers/recommendedCarPositionLaneIndex`，与视觉无关）。本仓库 v2 选定视觉路线，`lanes.json` 使用视觉 `hi/follows/others` 并归一化方向/补 `info`，完整契约与 JSON 示例见 §3.4.0/§5.3。

### 1.6 实车样本整理：可得的 maneuver 值域、车道字段、exit/roadName 样例

**样本 1：`bundle-20261230-132101`（30 帧，导航 1 次短提示后 stale）**

| 帧（at ms） | 服务 | 负载 |
|---|---|---|
| 1798636790830 | 0x10026 | `{2:1}` 导航模块开 |
| 1798636794816 | 0x10030 | action=1, modifier=3, roadName=`湖畔北路`, total=41, distance=41, field6=PNG 7801 B（320×320 RGBA） |
| 1798636794866 / 795928 / 797979 | 0x10030 | action=2, modifier=3, 其余同上（distance 恒 41，约 1 s 重复 1 次） |
| 1798636817394 | (navd tick) | `nav.json`: active=false, stale=true（6 s 超时） |

**样本 2：`bundle-20261230-100220`（60 帧，完整一段：先短距离路口，再跳下一路段）**

- `modifier=3`，`roadName=惠州大道`，`total=88`：`distance` 从 84 开始约每 **1.00–1.07 s** 更新一次（84→83→81→78→74→69→64→60→56→52→48→43→40→39→35→32→29→28→26→24→20→17→12→0），共 25 帧；图标 PNG 7801 B。
- 约 5 s 后 `modifier=3`，`roadName=东平大道`，`total` 跳为 `3700`，`distance` `3700`（先有一帧 total=88、distance=3700 的过渡帧）；约 0.9 s 后变为 `modifier=11`，图标 PNG 13751 B；随后 `distance` 以约 **9–11 s** 一步、按 100 m 递减：3700→3600→3500→3400→3300。
- 结论：**短距离（<100 m）约 1 Hz 逐米更新；长距离按 100 m 量化、约 0.1 Hz**。距离源本身不连续，HUD 不应做假插值。
- 图标 PNG 观测（`100220/nav-icon.png`，320×320 RGBA）：白色（均值 254,254,254）透明底，形状为主干箭头上段偏左 + 右侧细支路；`modifier=3` 对应 7801 B 图标、`modifier=11` 对应 13751 B 图标（两包一致）——**只能说明不同 modifier 有不同图标，不能据此确定左/右含义**，需实车与手机屏对照标定。

**"缺什么"与补齐建议**

| 缺口 | 影响 | 补齐建议 | 风险 |
|---|---|---|---|
| `modifierCode` 语义表 | 图标画错转向是最严重的可用性/安全问题 | **P0**：实车导航时同步拍手机 CarWith 屏 + 保存 `protocol.json`/`nav-icon.png`（二者不是同一张图：`nav-icon.png` 只保留最后一帧且会被覆盖，需在 `observe` 侧按 action/更新时间分桶另存）；建立 `hud_maneuver_map.json`（`modifierCode→kind`，附样本哈希/截图），未知值走兜底 | 只见到 3/11，短时间难覆盖全部 17 类；地图 App/版本可能变码值；映射表必须可热更新/可回退 |
| `exitNumber` / `roundaboutExit` / `exitName` | 出口绿牌、环岛中心出口号无数据 | 先查明 CarWith/CarLife SDK 是否有扩展字段或新车载服务（新服务会被 `protocol.json.samples` 以未知服务记录，查 `fields`）；没有则设计隐藏徽章/圆环仅画入口，不用路名猜 | 误把路名"出口"当出口号 |
| `then` / `nextRoadName` | 拉力领航的"先…后…"预告、左上 `then` 区块无数据 | 同上，先抓包找服务/字段；CarWith 单 `0x10030` 无 then 时，用"路段切换"事件（`total` 变化）只做进度条，不伪造 then | 旧 `then` 残留会误导 |
| `lanes`（车道选择） | 需求 ② 无数据，只能隐藏 | 见下方三条路线 | 高 |
| `speedLimit` | 不在 HUD 重绘（原厂限速牌已由 KOMBI 画在左下） | 不补；HUD 不画限速，避免重复/错误 | — |
| 全程剩余/ETA | HUD 本期不显示（原厂/仪表已有；`0x10030` 无） | 不补 | — |

**车道补齐路线（v2 改写：中控视觉为选定主路线）**

1. **中控屏视觉识别（v2 选定、v2.1 已定路线，对应要求 1）**：独立 `carwith-vision` 服务按需抓中控帧 → 按 S1–S4 四状态 ROI 识别车道箭头 → 写 `/run/carwith/lanes.json`（`source:'vision'`，字段/置信度/时间戳/state/roi/staleness 见 §3.4.0/§3.4.5/§5.3）。取帧已定复用系统 `winston-grabber`（§1.8 路线 A）；导航中（S1/S3）显示 L1/L1h，非导航（S2/S4）满足地图上下文+高置信条件显示 **L-lane/L-laneh**（§3.4.5）。上游实现、本仓库取帧可行性与预算见 §1.7/§1.8；需 M1-V 实车标定 4 状态 ROI 与日夜间/非导航阈值。
2. **CarWith 协议抓包（并行保留的低成本线索）**：多车道/高速路口导航时抓控制通道（`debug.logRawFrames`/`transport-latest.ndjson` + `decode_nav.py --all-services`），看是否出现新服务或 `0x10030` 新字段；外部 `hypercar` 文档提示 CarWith 存在"原始车道报文、5 秒有效期"但未给协议号——**仅作为抓包线索**。若未来确认协议，`lanes.json` 的 `source` 可为 `carwith`，HUD 消费逻辑不变。
3. **不使用 / 降级**：视觉不可用、低置信度、非地图画面、几何自检失败或过期 → 导航中隐藏车道条走 L2/L2h；非导航则整层 HIDDEN（导航结束保留期外）；任何情况下不推断、不伪造车道。

> 安全取舍：**任何"推断出的车道"（如按 modifierCode 猜）都不做**；车道只接受带来源、状态与时间戳的显式数据。

### 1.7 上游中控视觉实现拆解（v2 新增，对应要求 1）

上游 `Hyperionism/idrive7-cockpit-plus` 的 `native/cockpit-cid-vision` 是一个 **常驻按需 C++14 守护进程**（`cockpit-cid-vision.service`，`User=hmi_5000`、`SupplementaryGroups=tm_oap_app`、`Nice=10`，`/dev/shm/cockpit-vision` 0777 清理重建）；另配 `cockpit_vision_web.js` 手机 Wi-Fi 标定页与 `cockpit_lane_inject.js`（仅 Amap 的 OEM 原生车道注入，走 SOME/IP `ProjectedModeGuiding/Guidance`，`User=cia_13002`，与 CarWith 无关，不作为本仓库路线）。

| 研究项 | 上游事实（文件:行） | 对本仓库的含义 |
|---|---|---|
| **图像帧从哪来** | `native/cockpit-cid-vision/main.cpp:5-7, 471-555`：**按需 `posix_spawn` 调 `/usr/bin/winston-grabber -s center -n 1 <shm>/center.rgb`**（首选参数）；失败回退 `--screen=center --geometry=1920x720 --num-frames=1 --pipeline=rgb,file <shm>/center.rgb`；环境强制 `XDG_RUNTIME_DIR=/run/wayland`、`WAYLAND_DISPLAY=wayland-0`（:376-387）；每次抓帧前 unlink，超时 2500 ms（:41,444-447,461-462），读入后删除 `center.rgb`（:547）。**不是投影视频流裁剪、不是共享内存直播帧**；是直接抓中控合成画面的单帧原始文件。 | 抓的是**中控实际显示**（CarPlay/CarWith/原厂界面皆可），不依赖 CarLife 协议解码；单帧 1920×720 写到 tmpfs，无长期占用。 |
| **帧格式/尺寸** | `main.cpp:67-88` 按字节数匹配 `1920×720`/`1440×540`/`1280×480` × `BGRA32(bpp=4)`/`RGB24(bpp=3)`；默认按 1920×720 BGRA32（:71,881-882）；1920×720 BGRA = 5,529,600 B（约 5.27 MiB），RGB24 = 4,147,200 B（约 3.96 MiB）。`1632×720` 并非 winston CID 帧：它是 `tools/cockpit-fullview/files/cockpit_fullview.js:5` 所述 waze FullView H.264 CarPlay 地图的裁剪尺寸，在标定页作为另一个 tab 的 CarPlay 路口裁剪（`cockpit_vision_web.js:392`）。 | 我们的 ROI 一律存归一化百分比（`x,y,w,h` 为 %，`roiToPx` 换算，`vision_core.cpp:120-135`），天然兼容 1920×720 / 1632×720 / 其它分辨率；实际 G32 抓帧尺寸 M1-V 固化。 |
| **ROI 怎么给** | `vision_core.h:41-53` 默认百分比 ROI（1920×720 LHD 高德/Baidu 标定，RHD 自动水平镜像 `mirrorRoiX`，`vision_core.cpp:120-122`）：`laneUpper={9.5,32.0,31.5,10.8}`（常规转弯卡片车道条，卡片分隔线下方）、`laneUpperShifted={9.5,45.0,31.5,10.8}`（CarPlay 顶部按钮栏弹出卡片下移；实际代码把旧默认 45/10.8 修正为 y=49.7，:2024-2029,2056-2058）、`laneLower={9.5,84.0,31.5,12.0}`（高德 3D/示意路口卡底部）、`laneLowerMid={9.5,66.0,31.5,11.0}`（Baidu/分屏下部回退）、`laneDashboard={65.0,37.5,32.0,11.0}`（分屏 Dashboard 右侧卡片，卡片区 `{62.5,1.5,37.0,48.0}`，:1258）；`junction3d` 等另行。ROI 可由 `/var/opt/cockpit-fullview/vision_config.json` 覆盖（`main.cpp:233-255` `reloadConfigIfChanged`，只重载 mtime 变化的文件）。 | 上游默认只有"全屏导航卡片 + Dashboard 分屏"的 ROI，**没有显式 4 状态模型，也没有非导航识别**；我们的 4 状态 ROI 需在复用其默认值基础上扩展（§3.4.0）。 |
| **搜索顺序/动态锚点** | `vision_core.cpp:1902-2063` `extractLaneCutout`：① Dashboard 分屏走固定 `laneDashboard` + 纵向 ±8/16 px 探测（注意注释 `:1971` "Never widen the search into the lyrics row"）；② 先检 3D 路口图，以其底边 `jBot` 锚定下方子路口车道条（`laneSubJunction`）；③ 以检测到的导航卡片底边 `botPct` 锚定卡片底部/卡片下方 ROI（`laneCardBottom`/`laneSubCard`）；④ 最后才回退配置 ROI（`laneUpper`/`laneUpperShifted`/`laneLower`/`laneLowerMid`）。 | "动态锚点优先 + 配置 ROI 兜底"的启发式值得沿用；我们的 4 状态中也要把卡片/分屏检测结果作为 ROI 上下文。 |
| **识别算法类型** | **纯规则/统计的像素算法，不是模板匹配也不是 OCR/CNN**：`tryExtractLaneRoi`（`vision_core.cpp:258-795`）依次做：卡片背景色中位数 + 边界一致性（:268-324，深卡 luma≤62 / 亮卡 luma≥176，Dashboard 用局部背景/列参考 :354-415）、顶部向下逐行中值检查防跨入媒体/歌词卡（:326-352）、前景距离图（深卡 L1 色差，亮卡亮度降落）、从边界 4 邻域 flood-fill 背景（:443-478）、剔除横向 rim/分隔线行（前景跨度 >32% ROI 宽，:480-504）、前景比例 0.25%–55% 与居中/去饱和/亮像素下限（抗歌词/封面，:506-548）、按列投影切 span（:550-580）、区分分隔线/标签/箭头 span 并验证 "窄茎 + 箭头头 + 上尖/斜线/回折钩" 等几何特征（:587-726，能分 STRAIGHT_ON/SLIGHT/LEFT/UTURN 及组合车道）、提取透明 RGBA 前景（:728-795）。分类 `classifyLaneSpans`（:1572-1847）：按列投影切 1–8 条车道，底部 1/4 连续竖干定 stem，左右侧墨量/对角线/回折等定方向，按中性亮像素比例 `hi` 定推荐 `follows` 或 `others`。输出前还有 `isValidLaneCutout` 护栏（:1849-1895，拒绝彩色 POI/大面积实心白/过宽条）。 | 可移植为独立 C++/C 核心或 Node 8 纯 JS（ROI 仅约 600×78 px，采样后更小）；关键是**卡背景一致性、前景连通域、抗歌词/封面/文字护栏**。上游只允许高德做视觉车道（`vision_core.cpp:2283-2289`：`allowLane = needLane && appName=="amap"`，Baidu/Google/Apple 靠原生 SOME/IP 车道，本仓库无该协议）；我们若要支持高德之外的 App，必须单独标定（§3.4.0）。 |
| **状态/确认/节流** | `main.cpp:36-41,972-984` 抓帧间隔：确认/桥接 150 ms、变化 350 ms、静态 700 ms、无卡片 700 ms、Google 3000 ms；失败退避 3/10/30/60 s（:890-893）；每帧区域指纹（:43-65,906-908）在像素不变时跳重算；`VisionPipeline` 2 帧确认/2 帧缺失才翻转（`vision_core.h:136-171`、`vision_core.cpp:2231-2405`），并做 LHD/RHD 侧锁定（3 次确认/12 次反向）与卡片布局切换桥接（`laneDeadline=现在+1500ms` 保留旧行，`main.cpp:929-939`）；每帧写入 `lane.rgba`（≤264×64）与 `state.json`（变化即写，活跃至少 3 s 心跳，`main.cpp:312-365,950-958,998-1002`）；空闲时 inotify 休眠 0% CPU（:867-868）。 | 我们的服务同样应：仅在需要显示车道（导航中 S1/S3 或非导航 L-lane 候选 S2/S4）或标定时抓帧、像素指纹去重、导航 2 帧/非导航 3 帧确认、1500 ms 桥接、失败退避、休眠不轮询。 |
| **结果如何注入 HUD/导航** | 上游**不是写 `lanes.json`**：`main.cpp:312-365` 写 `/dev/shm/cockpit-vision/state.json`（`lane.lanes` 每项 `hi/glyphX/glyphW/follows/others`，串行化 :257-281）和 `lane.rgba` 透明裁图；`CidVisionClient.pollState` 每 250 ms 读 `state.json`、按 hash 读双缓冲 `lane.rgba`（`cid_vision_client.js:435-582`，图像池最多 264×64×4 字节 :516）、`updateControl` 每 3 s 心跳写 `control.json`（:333-394，含 `active/needLane/needJunction/laneEpoch/screenSeq`）；`main.js:599-643` 决定 `wantCidLane`（仅投影导航活跃、非休眠、非菜单、非 yield_route、HUD 需要车道等）、`laneOutputMode`（集群 OEM 注入或 HUD cutout），`cidVision` 进入 model（:644-699）；`overlay_renderer.js:3759-3865,5507-5593` 在 `target:'hud'` 直接贴 `lane.rgba` 裁图（`showHudCidLane`）或重绘原生车道；`nav_tracker.js:505-541,561-580` 的 `decodeLaneRow/decodeLanes` 解析 **SOME/IP 原生** `currentLaneGuiding`（`follows/others/hi/info/markers/recommendedCarPositionLaneIndex`），与视觉结果并存但互相去重。 | 我们不复刻共享内存 RGBA/裁图：**视觉服务输出结构化 `/run/carwith/lanes.json`（v2 契约，§5.3），HUD 用自己的向量车道渲染**，风格统一且无需 Node 侧读大 Buffer。上游 `redline/nav.js:21-35,230-258` 的 lane 对象形状（`follows/others/hi/info/rec/markers`）与 `hud_nav_renderer.js:432-490` 的窗口/裁图绘制思路只作参考。 |
| **cover_decode.cpp 是什么** | `cover_decode.h:1-6,49-63`、`cover_decode.cpp:3-30,129-160`：用 stb_image 在内存里解码 JPEG/PNG **媒体封面**、中心裁剪方图与主色（绑定 `cover.sock`，`main.cpp:557-745`）；与车道识别无关，也不从视频流取帧。 | 不纳入我们的视觉服务首期范围（封面已有 `media-cover.bin` 链路）。 |

### 1.8 本仓库视频链路与中控视觉可行路径（v2 新增）

**现有链路事实（只读分析）**

| 环节 | 现状 | 证据（本仓库） |
|---|---|---|
| CarLife 视频接收 | `CarLifeSession` 在通道 index 1 收到 `service==0x20001` 的负载，**原样**（H.264 字节）调用 `bridge.send_video(payload, ts)`；只计数 `videoFrames/videoBytes`，不落盘、不解码、不截帧。首帧/12 s 看门狗见 `carlife_session.py:235-246` 等 | `payload/transport/carlife_session.py:452-485`；视频配置默认 1920×720@30（:112-127,143），`0x10008` 初始化后 `bridge.begin(width,height)`（:358-374）；`transportd.py:801-808` 只记计数日志 |
| OEM 显示桥 | Python 侧 wire format command 2 = "video frame (payload H.264 bytes)"，`send_video` 直接 `send_command(2,data,ts)`；无缓存/无文件 | `payload/transport/display_bridge.py:1-12,368-374` |
| 工厂桥 `factory-bridge.c` | command 2 → `push_video(payload,size,ts)`：在 `native_ready` 后调用原厂 `VideoChannelStub::OnPacket` 送进原厂解码器（未就绪时只排队 SPS/PPS/关键帧缓存）；`observe_video` 钩子只统计 `video_accepted/video_dropped`；无任何解码像素导出、无 shm/文件/截屏接口。状态 JSON 只有 `videoPackets/accepted/dropped` | `packages/receiver-tool/display/factory-bridge.c:622-655,870-898,906-908` |
| 解码能力 | 仓库内唯一解码器是纯 JS JPEG（`jpeg_decoder.js`，Apache-2.0 jpeg-js），只被 `cluster_media.js:21,500` 用于媒体封面；**没有 H.264/HEVC 解码器、没有 ffmpeg/OpenCV/GStreamer 依赖**；`packages/lab-tools` 只是控制通道抓包/回放/解码 NavState（`carlife_proxy.py`/`decode_nav.py`） | `payload/cluster/jpeg_decoder.js:1-27,1101-1129`；`payload/cluster/cluster_media.js:21,500`；`packages/lab-tools/README.md` |
| 投屏/视频的产品约束 | "不再把 CarLife 视频流直接投到仪表盘/HUD"，在 MGU 侧重绘；HUD 不投放 CarLife 视频流 | `docs/v0.5.0-cluster-media.md:6`；`docs/project-plan.md:29,149`；`docs/progress.md:53` |
| 系统抓帧能力线索 | `v0.10.5` 已确认 Cockpit+ 使用 `/usr/bin/winston-grabber -s center -n 1` 抓 1920×720，并记录 `captureMs` 百毫秒级；**本仓库尚无调用/验证**；系统是否预装该二进制、当前服务用户（unit 默认 root，`carwith-*.service` 未设 User）是否有 Wayland 权限需 M1-V 实测 | `docs/v0.10.5-changes.md:32-38,40-49`；`packages/receiver-tool/units/*.service` 现状（`carwith-cluster.service` 等）；上游 `main.cpp:367-469,475-495` |
| 车辆速度（阶段阈值用） | `/run/carwith/vehicle.json` 已有 `speedKmh`（SOME/IP `speedVehicleCentreOfGravity*0.015625`，实车样本 `speedKmh:0`），HUD 可读 | `payload/cluster/vehicle_bridge.js:91,726-727`；实车包 `vehicle.json` |

**取帧路径对比（v2.1：路线 A 已定）**

| 路线 | 做法 | 优点 | 代价/风险 | 结论 |
|---|---|---|---|---|
| **A. 复用系统 `winston-grabber` + 独立 `carwith-vision.service`** | 新服务 `carwith-vision` 在需要时 `posix_spawn` 抓 `/run/carwith/vision/center.rgb`（tmpfs）→ 只读解析 → 删除；与上游相同参数 + 回退参数 | 上游已在同平台实车验证；抓的是中控合成画面，**不限 CarWith/CarPlay/原厂地图**；不改现有 transport/bridge；不引入视频解码器；4 状态（含非导航 L-lane）都能抓 | 依赖系统二进制与 Wayland/用户组权限（M1-V 验）；每帧写 ~5.3 MB tmpfs + 进程启动；captureMs 百毫秒级、CPU 短时脉冲；需节流 | **已定（用户 2026-12-31 拍板，§8.2-D1）**；grabber 不存在/权限失败则车道功能降级 L2/HIDDEN，不影响主 HUD |
| B. 在 `carlife_session` tee H.264 | 每帧旁路到环形缓冲，用软件 H.264 解码器（自带/ffmpeg）定期解一帧 | 不依赖 winston；只走已有链路 | 需引入并维护解码器/依赖；720p 解码 CPU 与内存显著；必须等关键帧，断流/花屏处理复杂；只能得到 CarWith 视频（中控原厂画面/其它源抓不到）；可能影响投屏时延 | **保留为备选/风险说明**（仅在 A 经 M1-V 证实不可用、且用户另行批准时才评估）；首期不做、不实现 |
| C. 改 `factory-bridge.c` 导出解码帧 | 在原厂解码器输出处挂钩 / GStreamer sink 截屏 | 理论上帧最新 | 原厂解码在闭源 `carlife` 进程内，未发现可读的回调/像素接口；改 `.so` 风险高、需重编与合规检查 | 不推荐；不作为可行性前提 |
| D. `packages/lab-tools` 代理抓包 | 全量录 H.264 离线解码 | 仅实验 | 不能用于车机实时 HUD；带宽/隐私风险 | 仅用于离线样本采集与算法回归 |

> **决策记录 D1（2026-12-31）**：视觉取帧路线确定为 **A：复用系统 `winston-grabber` + 独立 `carwith-vision.service`**。B 路线仅作为风险备选记录，不排期、不预先引入解码器；若 M1-V 发现 `winston-grabber` 不可用/权限无法解决，按失败降级（导航 L2、非导航 HIDDEN）处理并把情况回报用户，不擅自转 B。

**已定方案：新增 `carwith-vision.service`（独立于 `carwith-hud`）**

- 进程职责：读 `/run/carwith/nav.json`（导航状态）与 `/run/carwith/display.json`（`hud`、`hudShowLanes`、`hudNonNavLanes`、标定模式）→ 按需控制抓帧（`nav.active && !stale` 导航中；或 `display.hud && hudShowLanes && hudNonNavLanes` 且最近画面为地图/未知的新导航外采样——非导航 L-lane 是一等显示功能，不再只是标定）→ 抓帧 → 4 状态分类 + ROI → 识别/地图上下文/几何自检 → 原子写 `/run/carwith/lanes.json`（v2 契约）与 `/run/carwith/vision.json`（调试/计数）。
- 实现语言：建议 **C++14 小原生程序**（复用上游已验证的 ROI/连通域思路，按 GPL-3.0 兼容自行实现；GPL 许可不冲突但**不直接复制上游代码**，按 clean-room 重写）或 Python（现有 `/var/opt/mgu-python/current/bin/python3` 可跑，但 1920×720×5MB 逐像素 Python 太慢，除非 numpy 可用——未见依赖，不推荐）。Node 8 纯 JS 解析 60k 像素 ROI 可行但逐像素循环与 5MB Buffer 读取不如 C++；**推荐 C++ 原生 helper + Node/Python 小守护** 或单 C++ 守护直接写 JSON；由架构阶段定。
- 与 HUD 解耦：`hud_nav.js` 只读 `lanes.json`，不嵌入抓帧；`carwith-vision` 停掉/崩溃只导致车道条隐藏（L2），不影响转向/距离/路名。

**预算估算（M1-V 实测校准；用于评审可行性）**

| 项 | 估算 | 依据/备注 |
|---|---|---|
| 抓帧频率 | 导航稳态 **1–2 次/s**（临近路口/确认期 4–6 次/s、150–350 ms 间隔）；**非导航 L-lane 采样 0.5–1 次/s**（350–700 ms，满足 3 帧确认约 1.1–2.1 s）；静态画面可降 0.5–1 次/s | 上游 150/350/700/3000 ms 间隔与 2 帧确认（`main.cpp:36-41,972-984`）；车道 UI 本身约 1 Hz 变化，无需 30 fps；非导航需 3 帧稳定故不能低于 ~0.7 次/s 才能 5 s 内确认 |
| 单次抓帧耗时/CPU | 百毫秒级（如 80–300 ms，含 spawn + Wayland 合成抓取 + 写 5.3 MB tmpfs + 读回）；CPU 短脉冲约 10–25% 单核 | `v0.10.5:48` "captureMs 实测在百毫秒级"；M1-V 记录 `captureMs` p50/p95 |
| 识别 CPU | 每帧只处理候选 ROI（约 600×80 px 及少量探针），估算 10–40 ms 单核；2 次/s → 平均 <5% 单核；4 次/s 峰值 10–15% | 上游用选区扫描而非全帧 CNN；M1-V 实测 |
| 内存 | 抓帧缓冲峰值约 5.3 MiB（BGRA32，活跃时分配，休眠可释放）+ 预处理/输出 <2 MiB；常驻 <15 MiB | 上游 `main.cpp:769-771,845-851` 活跃分配/休眠释放；每帧读后 unlink |
| tmpfs 写入 | 1 次/s ≈ 5.3 MB/s，峰值 4 次/s ≈ 21 MB/s（`/run` 或 `/run/carwith/vision`，尽量不用更大 shm 权限）；帧读完即删，不常驻 | 实际抓帧文件可写 `/run/carwith`（由 navd RuntimeDirectory 创建）或 `/dev/shm/carwith-vision`（自建 0700） |
| 休眠/驻留 | `display.hud=false`/`hudShowLanes=false`/标定关闭且无导航需求 → 0 次/s、~0% CPU；非导航 L-lane 开启且 HUD 可用时按 0.5–1 次/s 轻量采样（画面无变化时指纹跳过识别，可降到 0.25–0.5 次/s）；用控制文件 mtime/inotify 等待 | 上游 inotify 休眠 0 wakeups（`main.cpp:867-868`）；非导航采样仅在 `display.hud && hudShowLanes && hudNonNavLanes` 时唤醒 |
| 对主链路影响 | 不占 cluster-render 上传预算（不画层）；不阻塞 CarWith 投屏；但抓帧会与 Wayland 合成器抢少量 CPU/内存带宽，需 M1-V 观察是否影响 HUD/视频 | 独立服务、Nice=10（与上游一致） |
| 失败/降级 | grabber 缺失/超时/尺寸不符/权限失败 → 退避 3/10/30/60 s，`lanes.json.active=false, rejectReason=capture_failed/...`；导航中 HUD 隐藏车道条切 L2（非导航 HIDDEN，保留期外）；**不重试风暴、不影响转向** | 上游 `main.cpp:890-893`；`hud_nav` 新鲜度导航 3 s / 非导航 5 s（§3.4.5） |

> 若 M1-V 证实系统既无 `winston-grabber` 又无法低风险引入解码器：按已定路线 A 的降级处理——导航中 HUD 按 L2 交付（与 v1 相同）、非导航不显示 L-lane（HIDDEN），新要求 1 的 ROI/非导航设计稿保留为待验证契约；不擅自改走 B 路线。

---

## 2. HUD 渲染通道可行性

### 2.1 本地 `cluster-render@0.11.4.tgz` 对 `target:'hud'` 的支持

解包 `.cache/cluster-render@0.11.4.tgz` 到临时目录后，包内文件只有 `files/cluster-render`、`files/cluster-render-idrive7`、`files/cluster-render-idrive8`、`files/cluster-render.conf`、`files/cluster_render_client.js`、`files/cluster_render_text.js`、`units/cluster-render.service|socket`、`component.json`（**不含 README/PROTOCOL**）。`files/cluster-render.conf` 关键行：

| 配置（`files/cluster-render.conf` 行号） | 值 | 含义 |
|---|---|---|
| `targets`（:84） | `map,panel,hud` | HUD target 已编译启用 |
| `scene_ids_allowed`（:92） | `0x010004f0,0x01000400,0x010004f1,0x010004f8` | HUD scene id `0x01000400` |
| `hud_slot`（:152） | `auto` | 标准 HUD `0x323`；F 系列 `0x373`（`480×240`，yield 槽 `0x371,0x372`），按 KOMBI 槽表自动决定（:138-151） |
| `hud_content_class` / `hud_scene_id`（:153-154） | `0` / `0x01000400` | iDrive 7 的 DCSM content 类/场景 id |
| `hud_size`（:155，:128-129） | `800x480` | 注释自述 "its 800x480 size is a guess"（在 G80/G05 上验证过 HUD 可出图，但尺寸是推测） |
| `hud_linger_ms`（:156） | `3000` | 最后一个层不再要 HUD 后再保留 3 s 才释放槽位 |
| `hud_take_over_stock`（:157） | `0` | **不抢原厂 HMI 槽位（含宝马原厂 HUD 导航）**；改成其它值会使 HUD target 被禁用（:128-131） |
| `hud_yield_slots` / `hud_yield_ms`（:170-171） | `0x321,0x322` / `1500` | 原厂 HUD 列表/弹窗出现时自动让出，消失 1.5 s 后恢复 |
| `hud_scene_files`（:180） | `0` | 不允许自定义 RAMSES 场景文件（0.11.4 无此能力） |
| `map_size` / `panel_size`（:100, :125） | `1088x480` / `1920x720` | 仅参考 |
| `panel_scene_id` / `panel_fallback_scene_id`（:123-124） | `0x010004f8` / `0x01000400` | **panel 回退会占用 HUD 的 scene id**（:116-120） |
| `upload_kb_per_s` / `upload_floor_kb_per_s` / `upload_step_kb_per_s`（:402-404） | `5500` / `2000` / `500` | 全部客户端共享上传预算（实测 8000 时 KOMBI 曾闪黑并移除地图） |
| `loss_guard_*`（:444-447） | 窗口 10 s、strikes 2、span 600 s、ignition 120 s | 某 app 层反复导致显示服务掉线会被隔离到下次点火 |
| `fps`（:452） / `fade_ms`（:456） | `30` / `250` | 渲染循环帧率；image/video 图层显示/释放淡入淡出 250 ms |
| `socket_path` / `socket_mode` / `socket_group`（:17-19） | `/dev/shm/cluster-render/render.sock` / `0660` | 服务用 systemd socket 激活，`RuntimeDirectory=cluster-render`（`units/cluster-render.service:21-22`）；OAP app 同组可连（注释 :15-16） |

上游 `cluster-render` README（`robertnisipeanu/idrive-apps` main，版本比 0.11.4 新，用于理解行为）补充：

- target 表：`map 0x100 1088x480`、`panel 0x203 1920x720`、`hud 0x323/0x373 800x480/480x240`（README "Targets" 表）。
- 仲裁：所有 client 的层画在同一 target 的同一 scene，按 class（ambient/content/overlay/alert）→ client `z` → 最新优先；`exclusive` 可压住下层；HUD 在 `0x321/0x322` 原厂列表/弹窗时让出（**从不为路线引导让出**）；告警/开门锁槽时 HUD 槽被整体拿下，解锁后放回已加载场景；panel 回退到 `0x01000400` 时 **hud 与 panel 永不同时显示**（"Arbitration" 节）。
- 上传预算：`upload_kb_per_s=5500` 封顶、拥堵时每步降 500 到 2000；**HUD 层最多可用一半预算，用多少算多少，不用还给仪表**；HUD 写入不计拥堵点；HUD 上动视频帧在链路丢失判定里算整屏丢失（"Upload budget" 节）。
- 链接丢失/隔离：10 s 窗口内 2 次掉线 → 该 app 到下次点火或 `cluster-render` 重启前不能再画，其它 app 不受影响（"Loss guard" 节）。iDrive 7 上 KOMBI 渲染循环单次阻塞 >1.2 s 会重启 cluster/HUD，故有 shader pacing（0.11.4 conf :410-424）。**我们只用 image 层，不引入新 shader/视频，正因如此风险最低。**

### 2.2 客户端 API 与限制（本地 `payload/cluster/cluster_render_client.js`）

- 连接：`new ClusterRender(appId, socketPath)` → `cr.connect()`；默认 socket `/dev/shm/cluster-render/render.sock`（`cluster_render_client.js:59`）。自动重连、重放全部层；`'ready'` 后需要重新 `pixels` 整帧。
- 建层：`cr.image({ target:'hud', klass:'overlay'|'content', z, x, y, w, h, iw, ih, visible, contend:false, ... })`（`image()` 见 :578；参数字段见 :33-41 与 :566-576）。`image` 约束：`iw,ih > 0` 且 **`iw<=1920, ih<=720`**（:534），固定 RGBA 4 bpp（:537），`w/h` 为屏幕目标矩形（可缩放，不锐利，建议 `w==iw, h==ih`）。
- 像素格式：RGBA8888，4 字节/像素，行优先；`cr.pixels(ref, null, buf)` 整帧或 `cr.pixels(ref, [{x,y,w,h}...], packedBuf)` 脏矩形（`cluster_render_client.js:1064-1107`）；单次脏矩形最多 `MAX_DIRTY=16` 个（:64），累计脏字节超整帧则自动退回整帧；**rect 的像素按 rect 顺序逐行打包**。`alpha=0` 即完全透明。
- 其他图层类型（0.11.4 客户端具备，但需服务 `hello` 能力位）：`video/effect/mesh/asset/canvas/font/text/scene`（:577-580 及 :593-711）；asset 支持 `rgba8/r8/etc2rgba/etc2rgb`，最大 2048×2048（:581-592）；`set(ref,{visible,x,y,...})`（:841）；`drop(ref)`（:1025）；`quarantine`/`budget`/`target`/`layer`/`refused` 事件（:365-393）。
- **推荐只用 `image` 层 + 软件 Canvas（与 `cluster_media.js` 相同路线）**：避免 shader pacing/编译停顿、避免 video/effect 带来的预算与遮挡复杂度；`cluster_media.js` 已证明 `cr.image`+`cr.pixels`+`cr.set` 在本项目 Node 8.16.2 上可用（`cluster_media.js:1563-1571, 1647-1658`）。

### 2.3 HUD 几何、原厂占用与安全区

**已知（有出处）**

- 标称 HUD 画布 **800×480**（`cluster-render.conf:155`，并自注是猜测；上游 README Targets 表同）。client `hello` 会带 targets 描述（`cluster_render_client.js:334-336` `this.targets = ev.targets`），若 `hud_slot=auto` 误切到 F 系列会是 `480×240`（README "The HUD"），脚本必须按实际大小降级或禁用。
- Cockpit+ 在 800×480 上经实车使用的坐标（上游 `overlay_renderer.js:4-11, 421-431, 5507-5597`）：
  - `hud_road` 544×38 @ `(132,100)` → `x 132..676, y 100..138`；
  - `hud_main` 268×100 @ `(136,100)` → 左上加宽到 `(404,200)`，注释明确 `y=100..200` 必须 **≤ 202（避让 Assisted Driving / ACC 设定车速与绿色前车）**（:420-421）；
  - `hud_nav` 264×232 @ `(412,140)` → `x 412..676, y 140..372`；
  - `hud_headway` 120×41 @ `(284,139)`（在 ACC 绿车 x 284..404 上方）；
  - `HUD_CID_LANE_BASE = {x:426,y:342,w:248,h:52}`、`HUD_OPTICAL_BOTTOM = 394`、调试叠字 "SAFE BOTTOM 384"（:429-431, 8732）。
  - Cockpit+ 的 HUD v2 地图预设置注释："right x=408..696, y=100..388 (clear of OEM ACC/speed <=395)"（:446-447）；说明 **OEM ACC/speed 占左下/下侧，内容底部应在 ≤384 左右**；左边界 132 给原厂左下角车速/限速牌留位（`x<132`）。
  - Cockpit+ 让出触发：原厂 HUD 弹窗（`0x321/0x322`）、电话、Sport 模式、原厂 HUD 路口小地图/原厂全景（`miniMapActive`）、原厂车道（`yield_route/yield_lanes`）时不画自绘层（`overlay_renderer.js:3785-3809`）；`parseHudStatusText` 从 `/run/cluster-render/status.txt` 解析 `slot 0x3xx` 行：`0x01000200/0x01000201` 处于 map 1..3 且 slot 状态 1/2 → 原厂 HUD 引导占用（`nav_tracker.js:591-632`）。

**尚未证实（必须 M1 实车标定）**

- "800×480" 是服务端自注的猜测，G32 上实际物理 HUD 的 FOV/裁切/偏移可能不同（例如有效内容区偏移数十像素、上下被风挡裁掉）。**不能假设 800×480 的 (132,100)-(676,384) 就是 G32 实际可见安全区**，M1 要用标尺图层实测。
- **原厂 Arc 弧线**：本次可得的源码、conf、README、Cockpit+ 代码中**没有任何关于 HUD "Arc" 弧线的坐标/形状记录**（全仓/上游检索无 `arc` 相关 HUD 段落）。它属于 KOMBI 原厂 HUD 的绘制内容（可能与原厂导航/路口/ACC 同现），**M1 需在实车上拍摄 HUD 各工况（巡航、ACC、原厂导航路口、路口小地图、弹窗）照片来标定其区域**。在标定前，本设计的防御策略是：**原厂 HUD 引导/路口图处于显示状态时整块让出**（不与其同屏），并对左下/下带/顶带/左条永久留空。

**设计安全区（本稿采用）**

```
HUD target 标称 800×480（M1 实测校验）
X: 0        132                                              676      800
Y=0    ┌──────────────────────────────────────────────────────────┐
       │                顶带保留 y<100（不画）                      │
Y=100  │        ┌─────────────────────────────────────────┐        │
       │ 左条   │ 道路横幅 544×38 @ (132,100)             │ 右条   │
       │ x<132  ├───────────────────┬─────────────────────┤ x>676  │
Y=140  │ 留白   │ then 预告 272×60  │ 右列主提示 268×240  │ 留白   │
       │        │ @ (132,140)       │ @ (408,140)         │        │
Y=202  │        │                   │ [图标] [距离+单位]  │        │
       │        ├───────────────────┤ [动作文案] [进度条] │        │
       │        │ 左下保留区         │                     │        │
       │        │ x≤404,y≥202       │ [车道条 ≤6 格]      │        │
       │        │ 原厂 ACC/车速/    │                     │        │
Y=380  │        │ 限速牌/Arc 等      └─────────────────────┘        │
Y=384  │        └─────────────────────────────────────────┘        │
       │            底带保留 y≥384（原厂安全信息/告警）              │
Y=480  └──────────────────────────────────────────────────────────┘
```

- **安全内容盒 S**：`x∈[132,676], y∈[100,384]`，实际绘制底边取 `380`（比 384 再留 4 px 余量）。宽 544、高 280。
- **永久避让**：`x<132`（左条，原厂限速/车速牌等）、`y<100`（顶带）、`x>676`（右条）、`y≥384`（底带，ACC/车速/告警/原厂 Arc 出现区需 M1 拍照确认）。
- **条件避让**：左下块 `x∈[132,404], y∈[202,384]`（ACC 设定车速/绿色前车/原厂车速 —— 依据 Cockpit+ 实车注释，M1 复核）；原厂 HUD 列表/弹窗（`0x321/0x322`，cluster-render 自动 yield，但仍需监听状态）；原厂 HUD 导航/路口图（`0x01000200/0x01000201`，自己让出）；原厂 Arc 若在安全区 S 内出现则修订 S。
- **弹窗/告警**：cluster-render 在告警/开门锁槽时把 HUD 取下，解锁后把已加载场景放回；我们不要在此期间放弃状态，只停止写入（除非数据已 stale）。
- **v2 备注（全高/半屏）**：上述坐标是"全高"标称安全区；`display.hudProfile='half'`（对应 iDrive "Reduced height"）时另行使用 `hudViewport.half` 与紧凑布局 L1h/L2h/L3h（§3.2），不改变本节的让出规则；半屏的真实可见边界与"原厂车速/限速/Arc 在 reduced-height 下的位置是否随之下移"属 M1-H 实拍标定项（§2.6）。

### 2.4 谁在占用 HUD、如何让出

| 占用者 | 机制/证据 | 我们的策略 |
|---|---|---|
| 原厂 HUD 列表/弹窗（媒体源列表、通话、App 弹窗） | `cluster-render` 检测 `0x321/0x322` 并让出，消失 1.5 s 后恢复（`conf:158-171`；README "The HUD and giving way"）；层可设 `yield` 0/1（`cluster_render_client.js:66-67` SET_KEYS 含 `yield`） | 默认让 cluster-render 处理（不设 `yield:0`）；同时监听 `target hud` 事件与 `status.txt`，处于 `suspended/waiting` 时视为让出，不重绘 |
| 原厂 HUD 导航/路口小地图（含 BMW 自身引导、可能含 Arc） | `hud_take_over_stock=0` 不抢原厂槽；Cockpit+ 用 `status.txt` 的 `0x01000200/0x01000201` map 状态判定 `miniMapScene` 并整体让出（`nav_tracker.js:591-632`，`overlay_renderer.js:3802-3804`）；`hud_state` 字段来自 `/run/cluster-render/status.txt`（`nav_tracker.js:634-644` 解析 waze 风格 JSON；cluster-render status 原文需 M1 核对字段名） | **主动隐藏**：解析 `status.txt`，若 HUD 槽（`0x3xx`）出现 `0x01000200/0x01000201/0x01000210/0x01000211` 等原厂引导 content 且处于 mapped/shown/parked 状态 → `yieldReason='stock_guidance'`，隐藏层并释放 claim；状态文件缺失时采用"无法确认即保守让出？"需 M1 决定（建议可配置，默认继续显示但记录 missing） |
| Cockpit+ / Redline / 其它 HUD app（`hud_claim.js` 约定） | 上游 `hud_claim.js:3-23,34-35`：持有者在 `/dev/shm/mgu-hud/<id>` 每 **2 s** touch 一次 `{"held":true,"at":...}`；**6 s** 未 touch 视为失效；固定 app 写 `/dev/shm/mgu-hud/<id>.standing` `{"on":true}`；`HudClaim.others(id)` 返回其它 fresh 持有者；取走 HUD 的 app 在车辆熄火/车机下次启动（`thisBoot()`）时归还固定 app。**这是应用间自愿约定，不是 cluster-render 强制仲裁** | 我们以 id `carwith_hud` 写 claim（仅在实际显示时 touch 2 s）；显示前检查 `others('carwith_hud')` 非空或 `standingOn('carwith_hud')===true` → 不抢、隐藏；`claim.hold(false)` 释放。绝不写 `.standing`。反向：其它 app 会在我们 fresh 时让出——但它们只认遵守同一约定的 app；不依赖它们一定让出 |
| 我方仪表盘 `panel 0x203`（xView + BC） | `panel_scene_id=0x010004f8`；若 KOMBI 拒绝该 id，panel 回退到 `0x01000400`（HUD 的 scene id）直到服务重启；**此时 panel 与 hud 永不同时显示**（README "Arbitration"、`conf:111-124`） | 解析 `status.txt` 判断 panel 是否在 fallback（M1 确认行格式）；检测到 fallback/`target hud` 因 scene 被占而等待 → 让出 HUD（`yieldReason='panel_fallback'`）；因为 G32 已知 panel 0x203 在现网可显示（README §2），正常不会触发，但必须防御 |
| 我方 `map` 中央媒体（0x100） | 不共享 scene id；HUD 在 `0x323`，无直接冲突；但共享上传预算（README "Upload budget"） | HUD 层小、低频、脏矩形上传，预算控制在 <250 KB/s |
| 告警/开门锁槽 | cluster-render 锁 HUD 槽组，取下线但保 scene，解锁放回（README "Arbitration/Warnings"） | 只监听 `target`/`layer` 事件，不重复建房；不在锁槽期间频繁 sent 整帧 |

**项目原则（`docs/project-plan.md`）**：`:37`"涉及 cluster-render/HUD 目标冲突时，以原厂安全显示和可回退为前提"；`:155`"无导航或导航结束时必须清除/隐藏自绘 HUD，保持原厂 HUD 内容或空白，不与原厂导航/其它 HUD 应用抢占"；`:156`"如需车道、ETA、剩余距离等更多字段，先以实车抓包与 NavState 扩展为准"；`:162-165` 通道/冲突/布局待 M3/M4 确认；`:200-202` 验收：HUD 无导航或异常必须让出/隐藏，可单独停服务回退。

> **v2.1 与项目原则的关系（决策 D2）**：用户 2026-12-31 已确认**非导航状态也显示车道（仅 L-lane/L-laneh 车道条，高置信+地图上下文+3 帧，导航结束保留 ≤5 s，异常/非地图/低置信立即隐藏并让出原厂）**。这是对 `project-plan.md:155/200-202` "无导航即隐藏自绘 HUD"总体原则的**明确限定例外**——非导航时仅在没有有效可靠车道或发生任何冲突/拒绝时隐藏，绝不显示转向/横幅/距离等导航元素；出于安全与可回退前提不变（停服务/关 `hudNonNavLanes` 立即回退）。本文件不改 `project-plan.md`；进入实现阶段时应同步在项目计划/发布说明中记录该例外并保留决策记录（§8.2-D2）。

### 2.5 通道结论

1. **可独立渲染**：本地 0.11.4 已确认 `target:'hud'` 存在且配置启用了 slot `0x323`/scene `0x01000400`；独立 app id（`carwith_hud`）的 `image` 层可在 HUD scene 中与 `panel`/`map` 并存（除非 panel fallback）。
2. **推荐 target/几何**：`target:'hud'`，`klass:'overlay'`，`contend:false`，`z:20..22`；固定三块图层：横幅 `(132,100,544,38)`、主列 `(408,140,268,240)`、左上前置 `(132,140,272,60)`；`w==iw, h==ih`，RGBA8888，透明底。
3. **必须先实车验证的项**（未过不进实现）：G32 是否 `hud` 在 `0x323` 且 800×480；实际 FOV/裁切与安全区；`hud` 出图时原厂车速/限速/Arc 是否仍正常显示在投影上层/是否被遮挡；`panel` 是否落在 `0x01000400`（fallback）导致与 hud 冲突；原厂 HUD 导航/路口小地图/弹窗时 `status.txt` 行格式与自动让出效果；显示/隐藏延迟与整屏恢复；`quarantine`/`budget` 事件；`/dev/shm/mgu-hud` 写入权限（`cluster-render` 以 `hmi_5000` 运行而我们的服务用户需实测）。
4. **0.11.4 包内没有 README/PROTOCOL**，`status.txt` 具体文本格式来自 Cockpit+ 正则解析（`nav_tracker.js:591-632`）与本地 conf 注释；M1 直接实读 `/run/cluster-render/status.txt` 固化解析器。

### 2.6 HUD 全高/半屏（"Reduced height"）的事实、证据与未决项（v2 新增，对应要求 4）

**先给结论：本地 `cluster-render@0.11.4` 与上游 Cockpit+ 都**没有**"HUD 半高/半屏"的 target 尺寸或渲染字段；它是 iDrive 7 车辆侧的 HUD 高度/显示模式设置（用户手册写作 "Reduced height"）。`target:'hud'` 的 DCSM 场景仍固定 800×480。因此"半屏"在我们侧只能表现为：**按更小的可用视口重新排版（紧凑布局），具体投影边界必须实车标定**。**

> **v2.1 决策 D4（已定）**：采纳推荐——`display.hudProfile='auto'` 当前保守解析为 `full`，半屏由用户在 UI 显示设置手动选择 `half`（提示对应 iDrive "Reduced height"），M1-H 实拍后固化 `hudViewport.half` 与 `reserved`。不再作为待拍板项。

| 检查项 | 事实/证据 | 结论 |
|---|---|---|
| 本地 `cluster-render.conf` 是否有 HUD 高度/半屏/档位字段 | `files/cluster-render.conf:84` `targets=map,panel,hud`；`:128-157` HUD 全部配置仅 `hud_slot=auto`、`hud_content_class=0`、`hud_scene_id=0x01000400`、`hud_size=800x480`（注释自述 "its 800x480 size is a guess"）、`hud_linger_ms=3000`、`hud_take_over_stock=0`；`:170-171` `hud_yield_slots`/`hud_yield_ms`；`:180` `hud_scene_files=0`。全文 grep `half|height|profile|fov|reduce` 无任何 HUD 高度字段（"half" 仅指上传预算一半，:134-135）。 | 服务端无半屏/全高配置；800×480 是 target 场景尺寸，不是用户高度档位。 |
| 上游 `hud_nav_renderer.js` / `main.js` / `overlay_renderer.js` 的"档位"是什么 | `overlay_renderer.js:3866-3868` `hudLayoutProfile = s.hudLayoutProfile === 'reduced' ? 'reduced' : 'standard'`；`reduced` 仅表示"缩小排版"（`smallTurn`，导航块 224×90 @ x≈436、y=232 或 186，`hudNavStripMode` 仍 268×72/100；:5514-5571）；`:3746-3747,3897-3898` 的 `hudNudgeX` clamp `[-40,40]`、`hudNudgeY` clamp `[-40,80]`（`main.js:1026-1029` 只读校准）；`main.js:1518` 仅显示 `hudNavMode / hudLayoutProfile`。上游没有 `half` 高度或视口参数，`reduced` 也不是车辆 "Reduced height"。 | 可借鉴"缩小排版 + 可调 nudge"的设计，但不是半屏方案；我们需自建 `hudViewport.full/half`。 |
| 上游 HUD 校准如何做 | `overlay_renderer.js:3723,5761-5766,8712-8733`：`hudCalibActive` 时画 `HUD` 框 + `SAFE BOTTOM 384` 标尺；`main.js:1523-1533` 进入 30 s 校准；`cockpit_vision_web.js:403-413` 手机页可调 `hudJunction`/`hudLane` 百分比/像素。 | 我们用同思路做 M1-H：全幅标尺层 + 分档拍照 + 可调 `hudViewport` 参数。 |
| 车辆侧 "全高/半屏" 是什么 | iDrive 7 用户手册（G20/G05 等）在 `CAR > Settings > Displays > Head-up display` 有 `Height` 与 `Reduced height`：原文 "if not all of the information is in the driver's field of vision, the information can be displayed in the lower section of the Head-up Display"；BMW 论坛车主描述 "when REDUCED, you only use the lower half, which still displays all the info"。来源见 §9.7（外部资料，非 G32 实测）。 | 半屏=信息压到 HUD 下部，可能伴随原厂内容重新排布/光学下移；**我们不能假设 800×480 的 y<240 被简单裁掉，也不能假设原厂区位置不变**。 |
| 对 G32 实际投影边界 | 未知：`hud_size=800x480` 是猜测；full 与 Reduced height 各档位的实际可视上下边界、原厂车速/限速/ACC/Arc 在新模式下的像素位置无任何现有资料。 | **待 M1-H 实拍标定**：标尺层分别在 iDrive HUD Height 各档 + Reduced height 开/关下拍照，记录可见 y 范围与各原厂元素位置，回填 `hudViewport` 与避让区（§3.2、§6 M1-H、§8.1）。 |

---

## 3. 设计规范

### 3.1 坐标系与视觉令牌

- **全局坐标**：HUD target 像素，左上角为原点，x 向右、y 向下，标称 800×480（M1 实测后如有缩放，用统一 `scale/offset` 换算表更新）。图层内坐标为 `local = world - layer.origin`。
- **颜色**（沿用 README §2 xView 与 `design-top-eta.svg` 的既有风格：白主读数、蓝灰单位、橙强调）：

| 令牌 | Hex / RGBA | 用途 |
|---|---|---|
| `C_WHITE` | `#F2F6FB` | 主读数、主路径近端、推荐车道主箭头、动作文案 |
| `C_ACCENT` | `#FF9A4A` | 当前段高亮、推荐车道胶囊描边/填充、进度条、环岛出口弧、出口号 |
| `C_BLUE` | `#8EA6BF` | 单位、次路/备选箭头、可选车道、then 辅助文字、分隔线 |
| `C_BLUE_DIM` | `#8EA6BF` @ 65% (A0) | 次路分支、未截断侧省略点、进度条底轨 @50% |
| `C_OFF` | `#8EA6BF` @ 35% (59) | 不可用车道箭头/虚线胶囊 |
| `C_OUTLINE` | `#02060C` @ 94% (EE) | 文字与图标的 1–2px 暗描边（风挡可读性） |
| `C_EXIT_BG` | `#15803D` | 高速出口绿牌底 |
| `C_EXIT_BORDER` | `#DCFCE7` | 出口牌内描边（1.5px）与文字 |
| **v2 新增（透视 AR 图层用）** | | |
| `C_ORANGE_HI` | `#FFC078` | 橙色当前段/箭头主面的顶部高光、路径带中心亮线 |
| `C_ORANGE_LO` | `#C96A1F` | 橙色箭头/路径带的挤出暗侧面（右/下偏移面） |
| `C_ORANGE_DEEP` | `#8F4410` @ 85% | 深色接触边/最暗侧面、橙色目标点外圈 |
| `C_WHITE_HI` | `#FFFFFF` | 白色路径/箭头主面高光条（仅小面积） |
| `C_WHITE_LO` | `#C9D6E6` | 白色路径远段（透视渐弱）/白色箭头暗侧面 |
| `C_ROAD_FILL` | `#8EA6BF` @ 14% (0x24) | 透视路面梯形底面（低 alpha，面积 ≤ 图标框 45%，禁止大面灰底） |
| `C_ROAD_RAIL` | `#8EA6BF` @ 55% (0x8C) | 透视路面左右护栏/纵向透视线（1.5–2px） |
| `C_GRID` | `#8EA6BF` @ 30% (0x4D) | 透视横向网格线（1px，随距离衰减） |
| `C_TARGET` | `#FF9A4A` / 外圈 `#FFC078` @ 90% | 远处目标点/目标菱形（approach 阶段方向提示） |
| `C_ARROW_SIDE` | `#02060C` @ 55% (0x8C) | 箭头/路面暗侧挤出与接触边（替代纯黑投影；投影 HUD 不放光处自然变暗） |
| `C_GLOW` | `#FF9A4A` @ 18% (0x2E) | 当前动作最高优先级的轻微外晕（仅箭头外 2px，禁止大面模糊） |
| 透明 | alpha = 0 | 完全不输出；原厂内容透出。**不画底卡、不画半透明黑底**；仅 §3.3.2 的小面积透视路面填充（≤14% alpha）例外 |

- **字体**：现有 Noto Sans CJK 36px（weight 500）R8 图集 `font-meta.json` + `font-atlas.bin.gz`（`font-meta.json`: `size:36, width:4096, height:7269, glyphs:21914`，覆盖 ASCII/标点/GBK；`tools/generate_cluster_font.py` 生成；`cluster_media.js:76-142` 加载、缩放、`fitText` 省略、`drawText` 双 pass 伪粗体）。字重：主读数与箭头文案用**双 pass 伪粗体**（偏移 1px×0.65），单位/辅助文字单 pass。

### 3.2 布局体系（v2 改写：全高 3 档 + 半屏 3 档，对应要求 4）

**两套视口（`hudViewport`，可配置，M1-H 实拍校准后回填）**

```json
"hudViewport": {
  "full":  { "x": 132, "y": 100, "w": 544, "h": 280, "safeBottom": 380 },
  "half":  { "x": 132, "y": 228, "w": 544, "h": 156, "safeBottom": 384,
             "overflow": { "x": 132, "y": 208, "w": 544, "h": 176 } },
  "reserved": {
    "leftLower": { "x": 132, "y": 202, "w": 272, "h": 178 },
    "bottomBandY": 384, "topBandY": 100, "leftBandX": 132, "rightBandX": 676
  }
}
```

- **全高 `full`**：沿用 v1 安全盒 `x∈[132,676], y∈[100,380]`（544×280），三块层：`banner` 544×38 @ (132,100)、`then` 272×60 @ (132,140)、`main` 268×240 @ (408,140)。左下 `x≤404, y≥202` 留空给原厂 ACC/车速。
- **半屏 `half`（v2 新增假设）**：iDrive "Reduced height" 时假设有效光学区缩到全高安全带的下半部 → 标称盒 `x∈[132,676], y∈[228,384]`（544×156，约为全高 544×280 的 55.7%）。M1-H 需验证真实可见区并回填 `hudViewport.half`。**溢出允许规则**：半屏紧凑布局允许内容超出标称 `half` 盒，但必须位于 `half.overflow`（`x∈[132,676], y∈[208,384]`）内：**最多向上超出 20 px、左右不出 132/676、向下绝不越过 384**，且**永不进入**左下原厂区 `x≤404 && y≥202`、底带 `y≥384`、顶带 `y<100`、左右保留条；即半屏所有内容实际落在右列 `x∈[408,676], y∈[208,384]`（268×176）。若 M1-H 证明 reduced-height 下原厂元素位置变化或上方/下方还有可用区，只改 `hudViewport` 数值与 reserved，不改布局公式。
- **为什么半屏只占右列**：保留区在两种模式下都按最保守处理（原厂车速/限速/ACC/Arc 位置未知）；半屏精简后主体只需 ~208×170，右列 268×176 刚好容纳且重心居中于右列（右列中心 x=542；L1h 中心 x=544），视觉均衡。任何"向左扩展到 `then` 区"的方案在 M1-H 确认安全前不启用。

**全高布局（v2 与 v1 一致）**

| 布局 | 触发条件 | 横幅 `banner` | 右列 `main` 268×240 @ (408,140) | 左上提示槽 `then`/`goalHint`（v2.2） | 车道条 |
|---|---|---|---|---|---|
| **L1 完整版（主）** | 有提示 且 有新鲜有效车道 | 显示 | 112 图标 + 56px 距离 + 22px 单位 + 22px 文案 + 120×4 进度条；底部车道条 | **`then` 优先；无 `then` 且有 `goalHint` 时显示 goalHint；都无才隐藏**（同一 `then` 层/槽） | 最多 6 格窗口 |
| **L2 无车道版（降级 A）** | 有提示但无有效车道（视觉未通过/降级默认） | 有路名/出口才显示 | 124 图标 + 64px 距离 + 26px 单位 + 26px 文案 + 126×4 进度条，整体在右列垂直居中 | 同上：`then` → `goalHint` → 隐藏 | 隐藏 |
| **L3 仅转向版（降级 B）** | 无路名、无 `then`、无 `goalHint`、无车道 | 隐藏 | 只有图标 + 距离，右列居中，图标 128×128、距离 64px | 隐藏 | 隐藏 |

**半屏紧凑布局（v2 新增；只用一个 `main_h` 层，无独立 `banner`/`then` 层）**

半屏时 `banner`/`then` 层不建（或 `visible:false`），所有内容画在 `main_h` 单层（局部坐标原点左上；世界矩形见下表；§5.4 层名 `main_h`），`main_h` 内顶部保留一个 18px 高的"单行头"槽位 `header`：**优先级 `then`（下一 maneuver）→ `goalHint`（当前目标动作预告，仅 approach）→ 压缩路名**（三者不并存；都无则省略并将图标块上移 0–8px）。这满足"then 与 goalHint/横幅互斥 / 路名横幅压缩或省略"。

| 布局 | 触发条件 | 内容块世界矩形 (x,y,w,h)（都画在固定层 `main_h (440,212,208,170)` 内） | 图标 | 距离/单位/文案 | 进度条 | 车道条 | 头槽 `header` |
|---|---|---|---|---|---|---|---|
| **L1h 半屏完整** | 有新鲜有效车道 | `(440,212,208,170)`（超出标称 228 上沿 16px，≤20px 限额） | 84×84 @ 局部 `(4,20)` | 距离 44px 右对齐 x=204 基线 y=62；单位 18px；文案 20px 粗体 @ x=96 基线 y=88 | 100×4 @ `(96,96)` | **5 格窗口**，单格 34×50，总宽 170 居中 x=19..189，y=112..162 | 16px 粗体单行 @ 局部 `(4,4)`；优先级 **then → goalHint → 压缩路名**；格式 `随后 {动作}[ {距离}]`（内联距离，超宽先省距离再省略号，可缩 14px） |
| **L2h 半屏无车道** | 有提示但无有效车道 | `(440,228,208,150)`（在标称盒内，居中右列） | 92×92 @ `(8,34)` | 距离 48px 右对齐 x=204 基线 y=76；单位 20px；文案 22px @ x=104 基线 y=104 | 100×4 @ `(104,112)` | 隐藏 | 16px 单行 @ `(4,4)`；then → goalHint → 压缩路名 |
| **L3h 半屏仅转向** | 无路名、无 `then`、无 `goalHint`、无车道 | `(454,236,180,140)`（基准居中） | 96×96 @ `(8,40)` | 距离 48px 右对齐 x=196 基线 y=76；单位 20px；无文案 | 无 | 隐藏 | 无 |

- 半屏图标实际绘制时按 84（L1h）/92（L2h）/96（L3h）缩放 §3.3.2 的 112 基准几何（比例 0.75/0.821/0.857）；**图标细节档位统一（v2.2）**：`HUD_ICON_GRID_MIN_PX=88` → `size<88` **去除透视网格 rungs、但保留细护栏**（`C_ROAD_RAIL` 亮度 11%、1px）；`HUD_ICON_RAIL_MIN_PX=48` → `size<48`（then 36px 档）**网格与护栏全关**，仅保留路面梯形 + 路径带 + 立体箭头 + 目标点。因此 L1h 84 档为"无网格、有细护栏"，L2h/L3h 92/96 档有细网格，then 36 档全关。
- 半屏 `lanes` 只取 5 格窗口：`lanesWindowMax=5`（全高 6），窗口/高亮跟随/省略点规则不变（§3.4.2）；单格尺寸 34×50（格内箭头按 34×44 缩放，胶囊 30×46）。
- 半屏 L1h 内容块（相对标称 half 盒 y=228..384）溢出量：向上 16px（y 212..228）；水平 0；向下 0（内容底 382≤384；固定层底 382 亦≤384）。L2h/L3h 内容块均在标称盒内不溢出。`hud.json` 记录 `profile:'half'`、`overflow:{up:16,down:0,left:0,right:0,clamped:false}`；若标定后 `half.y` 改变，渲染器按 `half.overflow` 对内容块/l1h 做 clamp 并写 `clamped`。
- 半屏 `then`/`goalHint` 文案示例（v2.2）：`随后 左转 2.0 km`（goalHint 在 approach 且无 then 时）或 `随后 直行 350 m`（then 存在时）；动作来自映射表，距离按统一分级格式内联；12–16px 自适应，超宽先省略距离再 `…`，不滚动；不再单独设右对齐距离列（v2.1"半屏不显示距离"改为"单行内联、超宽优先省距离"）。

**全高/半屏模式判定与配置（`display.hudProfile`）**

- 配置键 `display.hudProfile`：`'auto' | 'full' | 'half'`，默认 `'auto'`；运行时镜像进 `/run/carwith/display.json`（`DisplaySettings` 保存，参见 §5.6）。
- **`auto` 的判定能力**：目前**没有可靠自动检测信号**——`cluster-render` 的 `hello`/`targets` 只报告 `hud:800x480`（或 F 系列 `480x240`），`/run/cluster-render/status.txt` 只有 slot/scene 状态，不含 BMW 用户 HUD 高度/Reduced height 设置；iDrive 的高度设置保存在车辆/座椅记忆配置中，OAP 侧未发现可读接口（§2.6）。因此 v2.1 已定（§8.2-D4）：**`auto` 保守解析为 `full`**（`profileSource:'auto-default-full'`），并在 UI 提示"若在 iDrive 开启 HUD '降低高度/Reduced height'，请选择半屏"；半屏由 UI 手动选择；若未来实测发现可用信号（如 KOMBI DID/状态位），在 `resolveHudProfile()` 单点扩展，布局代码不改。
- **`half`**：用户在 UI 显示设置选择"半屏"后持久化；`carwith-hud` 每 100–125 ms 轮询 `display.json`，模式变化立即整层重绘：**建两套预置层（full `banner/main/then` 与 half `main_h`），切换时 drop 旧模式层、按新模式建层一次并整帧上传**（§5.4）；层数少，无闪烁。
- **`full`**：强制全高。非法值按 `auto`→`full`。
- 实车标定流程：M1-H 停车 → 在 iDrive `CAR > Settings > Displays > Head-up display` 调高度到常用档位，再分别关/开 `Reduced height` → 投 `hud-probe` 全幅标尺 → 手机/相机固定机位拍照 → 记录实际可见 x/y 边界、原厂车速/限速/ACC/Arc 像素区 → 回填 `hudViewport.full/half` 与 `reserved`（可先用 JSON 覆盖文件 `/var/opt/carwith/hud-viewport.json` 调参，验证后固化进版本默认）。

**降级/升级判定**：导航中 `lanesValid`（`lanes.json` 新鲜、active、高置信、与当前导航状态一致）→ L1/L1h；否则有 `roadName`/出口或 `then` 或 `goalHint` → L2/L2h；否则 → L3/L3h。**非导航（v2.1 新增）**：满足 §3.4.5 非导航显示条件 → **L-lane（全高 L4）/ L-laneh（半屏 L4h）仅车道条**，否则 HIDDEN（导航结束 5 s 保留期内按 L-lane/L-laneh 保留）。导航中任意时刻 `active=false || stale(>7s) || 超时` 且无非导航可显示车道 → **hidden**（§4）。布局切换只做整层重绘，不做位移补间；半屏/全高切换走整层重建。

**为什么"居中"只在右列（x 408..676）而不是整个 544 安全盒**：左下 `x≤404, y≥202` 是原厂 ACC/车速保留区（Cockpit+ 实车经验），任何高度 >100px 的主体无法在 544×280 中真正居中而不侵入左下方；半屏同样只占右列。若 M1-H 证明左下保留区并不存在/更小，可在 M4 后再评估放宽到整个安全盒。

### 3.3 ① 路口/领航提示板

#### 3.3.1 道路横幅（`banner` 层，544×38 @ (132,100)，z=20）

- 内容：`[出口徽章] + 路名`。无出口徽章时路名在 544 内居中；有徽章时徽章从 `x=6` 起，间隔 8px 后接路名，整体在 544 内居中（参考 Cockpit+ `drawHudRoadBanner` 居中于 `cx=412` 的做法，`hud_nav_renderer.js:697-745`）。
- 出口徽章（仅 `maneuver.exitNumber` 非空时）：胶囊高 30、宽 = `max(36, 19px 文本宽 + 16)`、圆角 6、底 `#15803D`、内描边 1.5px `#DCFCE7`（内缩 1px）、外描边 1px `#02060C`；文字 19px 粗体 `#DCFCE7`（例 `出口 3`；超过 4 个字符截断省略）。不得由路名猜出口号。
- 路名：25px 粗体 `#F2F6FB` + 1px 暗描边；若宽度 > 可用宽度 → 22px → 19px → 截断加 `…`；基线 y=28（横幅局部）。空则横幅整层隐藏。
- 环岛出口号**不放在横幅徽章**，放在环岛图标中心（§3.3.2）。

#### 3.3.2 转向/领航图标体系（v2 改写：透视 AR 导航图形，全部向量重绘，对应要求 2）

> **设计目标**：不再是"平面粗线 + 三角头"的纯 2D 图标；每个主图标都是一块**有纵深、向远处收束的透视路面**，带透视网格、路面高亮带、当前段橙色路径沿透视延伸、以及有倒角/高光/暗侧面的立体箭头；远处有目标点。全部由**确定性矢量几何**在 Canvas 上绘制（无 3D 引擎、无 shader、无位图资源），Node 8 纯 JS 可离线复现。

**A. 固定视点参数（112×112 基准画布）**

| 参数 | 值 | 说明 |
|---|---|---|
| 画布/原点 | 112×112，左上 `(0,0)`，x→右、y→下；可绘制区域 `x∈[4,108], y∈[6,108]` | 缩放 `s = size/112`（then 36、L1h 84、L2h 92、L3h 96 等）统一乘所有坐标/线宽 |
| 灭点 `VP` | `(56, 20)` | 道路/护栏/网格纵线向此收束；箭头不能越过 `y=12` |
| 地平线 `HORIZON_Y` | `20` | `y<20` 不画路面；`y=20..32` 为远景气隙/目标点区 |
| 路面近端 `ROAD_Y_NEAR` | `102` | 近端半宽 `HW_NEAR=34`（x 22..90） |
| 路面远端 `ROAD_Y_FAR` | `34` | 由公式得半宽 ≈ 5.8（x 50.2..61.8） |
| 透视半宽函数 | `hw(y) = 34 * (y - 20) / (102 - 20)`（`20≤y≤102`） | 任意地面点 `(u,y)` 映射为 `x = 56 + u * hw(y)`，`u∈[-1,1]` 为路面横向归一坐标；`u=0` 为中线 |
| 路径带半宽 | `pathHalf(y) = 0.42 * hw(y)`（当前段）/ `0.34 * hw(y)`（远段白路） | 近端约 14px、远端约 2.4px，自然近大远小 |
| 箭头平面底座 | 箭头也投在透视地面：底边在 `yB`（默认 `66`）、尖在 `yT`（默认 `34`），底宽 `awB=2*0.42*hw(yB)`（≈17px），尖宽 2px | 箭头随透视"躺"在路面上，不是贴在屏幕上的平面三角 |
| 挤出向量 `EXTRUDE` | `(+2.5, +3.0)`（112 基准；按 s 缩放并取整） | 箭头/高光带/路缘的暗侧面偏移；先画暗面/暗描边，再画主面 |
| 线宽规范 | 路面外缘/护栏 `1.5–2.0`，网格 `1.0`，路径带边 `1.5`，箭头暗描边 `2.0`（外扩 1px 双侧），高光条 `1.5` | 全圆头/圆角；**细节档常量（v2.2 统一）**：`HUD_ICON_GRID_MIN_PX=88`（`size<88px`：**仅去除透视网格 rungs**，保留左右细护栏 `C_ROAD_RAIL` 11% 亮、1px——L1h 84 档适用）；`HUD_ICON_RAIL_MIN_PX=48`（`size<48px`：**网格与护栏全关**，then 36px 档仅路面+路径带+立体箭头+目标点）；`size≥88px`（112/92/96）网格 30% 亮、护栏 55% 亮 1.5px 正常绘制 |
| 远段白色路径 `y` 范围 | `y∈[34,102]`；当前橙色段覆盖 `y∈[30..66]`（动作方向）/ 整段（直行动作） | 当前段沿透视延伸到箭头；目标点在 `y=24..30` 的 `u_target` 处 |
| 目标点 | 菱形/圆点：中心 `(56 + u_target*hw(28), 28)`，半径 `2.6` 橙 `C_TARGET` + 外圈 `#FFC078` 1px；approach 阶段用，action 阶段保留但不放大 | 方向提示：`u_target` 由目标 maneuver 方向给（左 `-0.55`、右 `+0.55`、掉头 `0` 加小回旋弧） |

**B. 图层顺序（每层独立函数，先画底层；全部按 alpha-over 合成）**

1. **地面层/接触边**：路缘暗接触带 `C_ARROW_SIDE`——沿路面近端外侧 2px 的暗边（alpha 55%），不画大面积椭圆阴影（投影 HUD 黑色不放光即可）；可选近端底边 1px 暗线。
2. **透视路面**：路面梯形多边形 `(22,102)-(50.2,34)-(61.8,34)-(90,102)` 填 `C_ROAD_FILL`（`#8EA6BF` 14%），可做成上暗下亮：远端 alpha 8%，近端 16%。
3. **透视网格/护栏（按尺寸档位，常数 `HUD_ICON_GRID_MIN_PX=88` / `HUD_ICON_RAIL_MIN_PX=48`）**：
   - 左右护栏沿 `u=±0.82` 从 `y=102` 到 `y=34`：`size≥88px` 画 `C_ROAD_RAIL` 55% 亮 1.5px；`48≤size<88px`（如 L1h 84 档）**只保留细护栏（`C_ROAD_RAIL` 11% 亮、1px）**；`size<48px`（then 36）**护栏关闭**。
   - 横向网格 rungs 取 `y=[40,48,57,68,80,94]`（越远越密），每根从 `-hw(y)` 到 `+hw(y)`，`C_GRID` 1px，越远 alpha 乘 0.5→1.0 渐变；**仅 `size≥88px` 绘制**；`size<88px`（含 L1h 84）不画 rungs；`size<48px` 与护栏一起全关。纵向中心虚线可选（直行时用路径带代替，转弯时不画以免抢路径）；`size<48px` 同样不画。
4. **路径带（远段白/当前段橙）**：
   - 远段（未被当前段覆盖的 `y` 区间）：中心带 `u∈[-0.34,0.34]` 填 `C_WHITE_LO`→`C_WHITE`（近端亮、远端暗，可用两段叠色），两侧 1.5px `C_OUTLINE` 暗描边；表示"道路延续/待行驶"。
   - 当前段：中心带 `u∈[-0.42,0.42]` 填 `C_ACCENT`（`#FF9A4A`），其左侧 1/3 叠 `C_ORANGE_HI`（`#FFC078`）亮带，右边缘 + `EXTRUDE` 叠 `C_ORANGE_LO`（`#C96A1F`）暗侧面（形成路面高亮带 + 轻微厚度）；再沿弯道方向从 `y=66` 弯到动作出口。
5. **立体箭头（挤出）**：按"箭头地面轮廓"画三件套：先画 `C_ORANGE_LO` 侧面 = 主面轮廓平移 `(+2.5,+3)`（只在主面未覆盖处露出右/下暗边）；再画 `C_OUTLINE` 外描边（轮廓外扩 2px，alpha 94%）；再填主面 `C_ACCENT`（直行 approach 小箭头用 `C_WHITE`）；主面左上 40% 叠一条 `C_ORANGE_HI` 高光（沿箭头左缘/上缘内缩 2px，alpha 75%）；action 阶段可选 `C_GLOW` 外晕 2px（`#FF9A4A`@18%），approach 阶段不用。
6. **目标点/方向提示**：`C_TARGET` 菱形/点 + 左右侧小斜线（指向 `u_target`）；直行目标点在正前 `(56,26)`。
7. **文字/徽章层**：环岛中心出口数字（30px 粗体 `C_WHITE` + 2px 暗描边）、`?` 未知徽章、出口牌（仅横幅层，不在图标内）；这些永远在最上。

**C. 17 类 maneuver 的 AR 透视图配方（`u` 为横向归一坐标；镜像 = `u → -u` 且 `x → 112-x`）**

| # | kind | 中文文案 | 路面/路径带几何（112 基准，视点/公式同上） | 立体箭头（底中心→尖）与朝向 | 阶段/备注 |
|---:|---|---|---|---|---|
| 1 | `straight` | 直行 | 标准梯形；动作时当前段橙带 `u∈[-0.42,0.42]` 从 `y=102→66`；approach 时全段白 `u∈[-0.34,0.34]` 从 `y=102→38` + 橙目标点 `(56,26)` | 动作：底 `(56,66)` 底宽 17、尖 `(56,34)`；approach：小号白头底宽 12、尖 `(56,40)` 或省略只留目标点 | approach 主视觉 = 白色透视路面延续 + 远处目标点；action 直行 = 橙路径带 + 立体直行箭头 |
| 2 | `slight_left` | 稍左 | 标准路面；当前段 `(0,96)→(-0.22,74)→(-0.58,52)`；远段白路到 `y=38` | 底 `(46,60)`、尖 `(32,36)`（朝左上），底宽 15 | 镜像 `slight_right` |
| 3 | `left` | 左转 | 当前段 `(0,98)→(0,78)→(-0.35,68)→(-0.82,66)` 沿 `y=66` 向左；远段白路到 `y=38` | 底中心 `(36,66)`、尖 `(14,62)` 水平向左，底宽 18、长 22 | 镜像 `right` |
| 4 | `sharp_left`（`HARD_LEFT/SHARP_LEFT`） | 急左 | 当前段 `(0,100)→(0,80)→(-0.30,76)→(-0.62,88)` 向回折 | 底 `(36,82)`、尖 `(24,98)` 朝左下（v2.2 回填），底宽 16；镜像 `sharp_right` 底 `(76,82)` 尖 `(88,98)` | 镜像 `sharp_right`；比 left 更"甩" |
| 5 | `uturn_left` | 掉头 | 当前段 `(u=+0.45,y=100)` 上行到 `(+0.45,62)`，经透视上半椭圆回到 `u=-0.45,y=58` 下行至 `y=72`（箭头底中心） | 底 `(42,72)`、尖 `(42,98)` 朝下（v2.2 回填），底宽 15；上半圈橙带沿椭圆透视弧；镜像 `uturn_right` 底 `(70,72)` 尖 `(70,98)` | 镜像 `uturn_right`；未分左右时用 `uturn_left` |
| 6 | `slight_right` | 稍右 | #2 镜像 | #2 镜像 |  |
| 7 | `right` | 右转 | #3 镜像 | #3 镜像 |  |
| 8 | `sharp_right` | 急右 | #4 镜像 | #4 镜像 |  |
| 9 | `uturn_right` | 掉头(右) | #5 镜像 | #5 镜像 | 仅 modifier 明确区分左右掉头时 |
| 10 | `keep_left` | 靠左 | 主路梯形；`y≈64` 分叉：选中左支橙带 `(0,100)→(0,72)→(-0.42,58)→(-0.78,48)`（末端 x≈47，接箭头底中心）；未选右支蓝灰带半宽系数 **`k=0.28`**（`HUD_ICON_UNSELECTED_BAND_K=0.28`，`±0.28*hw(y)`，中心 `u=+0.60`）到 `y=42`（无橙无箭头，`C_BLUE` 65%） | 橙支底 **`(47,48)`**、尖 **`(33,28)`** 朝左上（v2.2 回填），底宽 13；镜像 `keep_right` 底 `(65,48)` 尖 `(79,28)`；未选支无箭头 | 单阶段不拆；镜像 `keep_right`；箭头由路径带末端 `P_end=(47,48)` + 法向底宽推导 |
| 11 | `keep_right` | 靠右 | #10 镜像（未选左支蓝灰 `k=0.28`） | #10 镜像：底 `(65,48)`、尖 `(79,28)` |  |
| 12 | `roundabout` | `环岛 第{e}出口`/未知 `环岛` | 入口干 `u∈[-0.40,0.40]` `y=102→70`；**透视椭圆环**：中心 `(56,60)`、外 `rx=26, ry=11`、环宽 7（内 `rx=19, ry=6.5`）填 `C_BLUE` 75%。**右侧通行出口几何（v2.2 统一）**：从 6 点钟入口出发，屏幕方向**逆时针**（6 点→东/右→北/上→西/左→南/下，因 y 轴向下/-y 向上），参数 `φ` 以 6 点钟为 0：坐标 `x=56+26*sin φ, y=60+11*cos φ`；**e=1 东 90°（1/4 圈）→ e=2 北 180°（1/2 圈）→ e=3 西 270°（3/4 圈）→ e=4 南 360°（整圈）**；橙弧从 6 点钟沿环画到 `φ=e*90°`（弧长占比 `e/4`，e=4 为整圈闭环不能画成 0 长度）；出口处径向短带 12px + 立体箭头向外；`e` 非法/缺失（0、>4、非整数）按 unknown：**只画灰环+入口箭头，中心不写数字（也不写 `?`，`?` 仅用于 unknown kind），文案"环岛"** | 入口箭头底 `(56,102)` 尖 `(56,74)`；`e` 合法时出口箭头沿径向外指（`e=1→(82,60)`、`2→(56,49)`、`3→(30,60)`、`4→(56,71)` 方向向外）为主、入口箭头缩 0.7；底宽 12、长 16 | 单动作阶段；不伪造 `e`；有效范围仅 `1..4`；M2 夹具 `roundaboutExit=3` 时橙弧 270° 到西出口，中心 30px 粗体 `C_WHITE` `3` @ `(56,60)` |
| 13 | `ramp_right` | 驶出匝道/`出口{n}` | 主线灰路 `u∈[-0.80,-0.18]` `y=102→38`（细蓝灰 0.30*hw 无箭头）；白主路 `u∈[-0.10,0.30]` 到 `y=74`；橙匝道 `(0.10,74)→(0.42,60)→(0.86,44)` | 匝道箭头底 `(64,48)`、尖 `(80,28)` 朝 `(0.35,-0.94)`，底宽 14；外缘 `C_ORANGE_LO` 暗侧 | 镜像 `ramp_left`；出口号在横幅徽章 |
| 14 | `merge` | 合流 | 主路白/橙路径 `u=-0.55` 从 `y=102→72` 向中心汇到 `u=0,y=42`；支路蓝灰 `u=+0.62` `y=102→76` 汇到 `(0.12,50)`；汇后单一橙带到 `y=38` | 主路箭头底 `(56,52)`、尖 `(56,24)`，底宽 16 | 拆 approach→action（§3.3.6） |
| 15 | `fork` | 靠左/靠右/分流 | 主路白 `u∈[-0.34,0.34]` `y=102→68`；分两叉：选中支橙带收到 **`(u=±0.72,y=46)`**（右支 `(0.72,46)`，左支镜像 `(-0.72,46)`；v2.2 回填），未选支蓝灰 65% 到另一侧 `y=42`（无箭头） | 右支箭头底 **`(65,48)`**、尖 **`(82,28)`**；左支镜像底 `(47,48)`、尖 `(30,28)`（v2.2 回填），底宽 13 | 侧别不明默认右支 + 文案"分流"；箭头由橙支带末端 `(0.72,46)` 沿切线延伸至 `P_end=(65,48)` + 法向底宽推导 |
| 16 | `destination` | 到达目的地 | 标准路面（蓝灰 50%）+ 中心细橙路径到 `y=54`；前景定位针：圆 `(56,44) r=14` + 尾 `(47,56)-(56,88)-(65,56)` 填 `C_ACCENT`，左高光 `C_ORANGE_HI`、右暗侧 `C_ORANGE_LO`；内白圆 `r=4.5`；底部地面椭圆 `rx=16,ry=4` @ `y=94` `C_WHITE_LO` 55% | 无箭头；定位针自身立体挤出 | 单阶段不拆 |
| 17 | `unknown` | 前方路口 | 标准路面梯形 + 网格（无橙路径带，`size<88` 按 §3.3.2 档位去网格）；远段白路到 `y=43`；右上角 24px 橙圆 `?`（r=12 @ `(88,20)`，15px 白字） | 白色小号箭头底 **`(56,68)`**、尖 **`(56,43)`**（v2.2 回填），底宽 12；无橙高亮、无 glow | **映射表缺失/未标定唯一出口**；不猜左右；箭头由白路末端 + 法向底宽推导 |

**D. 三个完整几何示例（可直接照此写渲染单测）**

**示例 I：`left`（action 阶段；112×112，颜色用 §3.1 令牌）**

```
1) 地面/路缘暗边：沿路面梯形左右外缘画 1px 折线 (22,102)-(50.2,34) 与 (90,102)-(61.8,34)，C_ARROW_SIDE@55%
2) 透视路面：polygon [(22,102),(50.2,34),(61.8,34),(90,102)] 填 C_ROAD_FILL；上段 y<62 用 alpha 8%，下段 16%
3) 网格/护栏：
   护栏：u=-0.82 与 +0.82 两线，y=34→102，C_ROAD_RAIL 1.5px
   rungs：y=40 (x 48.3..63.7), 48 (44.4..67.6), 57 (40.2..71.8), 68 (36.1..75.9), 80 (31.4..80.6), 94 (26.6..85.4)，C_GRID 1px，alpha 12/16/20/26/32/38%
4) 路径带：
   远段白带 u∈[-0.34,0.34]：y=34→66 填 C_WHITE_LO→C_WHITE，暗描边 1.5px
   当前橙带：中心线 (u,y)=(0,102)→(0,84)→(-0.35,72)→(-0.82,66)，带宽 ±0.42*hw；
     在 y=66 处 u=-0.82 → x=56-0.82*19.07=40.4；近端 y=102 半宽 14.3 → x 41.7..70.3
     内填 C_ACCENT；左缘亮带 C_ORANGE_HI 1.5px；右/下缘 +EXTRUDE 叠 C_ORANGE_LO 2px
5) 立体箭头（水平向左）：
   箭身四边形：底 (32,74)-(34,58) → 头底 (24,62)-(24,70) → 尖 (10,66)
   先画 C_ORANGE_LO 同形状平移 (+2.5,+3)：底(34.5,77)-(36.5,61) 尖(12.5,69)
   再画 C_OUTLINE 外扩 2px；主面 C_ACCENT；上缘高光 C_ORANGE_HI 1.5px；可选 C_GLOW 外晕 2px
6) 目标提示：无（动作已是左转）
```

**示例 II：`straight` approach 阶段（直行 + 2 km 后目标提示，尚未到切换阈值）**

```
1) 地面：同示例 I 的路面梯形（C_ROAD_FILL 8%→16%）+ 路缘暗边
2) 网格：rungs y=40,48,57,68,80,94（C_GRID 渐变）；护栏 u=±0.82
3) 路径带：全段白色"道路延续"带 u∈[-0.34,0.34]，y=102→38；近端 C_WHITE_HI→C_WHITE，远端 C_WHITE_LO；
   右/下缘 +EXTRUDE 叠 C_WHITE_LO 1.5px 作为暗侧面（不用橙色！当前没有动作）
4) 箭头：小号白箭头在近端：底 (50,88)-(62,88) 尖 (56,72)，填 C_WHITE，暗描边 2px（可选省略，留下目标点）
5) 目标提示：目标点在 y=28、u_target=-0.55（目标左转）→ x=56-0.55*hw(28)=50.3，菱形 r=2.6 C_TARGET + 外圈 #FFC078；
   向左下画 2px 短斜线到 (44,36) 表示"目标向左"（C_TARGET@80%），不要画完整左转箭头（避免提前误导演示）
6) 文案/距离由主列负责：动作文案"直行"，距离仍显示到目标 maneuver 的距离（例 2.0 km）
```

**示例 III：`ramp_right`（驶出匝道；含主线与匝道）**

```
1) 路面：主线灰路 polygon (u∈[-0.80,-0.18]) 由 (30.6,102),(45.6,37.8)... 映射；铺 C_ROAD_FILL 12% + 护栏
2) 白主路：路径带 u∈[-0.10,0.30]，y=102→74，填 C_WHITE，暗描边；末端不画箭头（继续直行的旁路）
3) 橙色匝道：中心线 (u,y)=(0.10,74)→(0.42,60)→(0.86,44)，带宽 ±0.42*hw；在 y=44 处 u=0.86 → x=56+0.86*9.95=64.6；
   填 C_ACCENT + 亮缘 C_ORANGE_HI + 右下 C_ORANGE_LO
4) 箭头：底中心 (64,48)，底宽 14（沿匝道法向），尖 (80,28)，朝 (0.35,-0.94)；C_ORANGE_LO 侧面平移 (+2.5,+3) → C_OUTLINE → C_ACCENT → 高光线
5) 网格 rungs 在 y=40,50,62,76,92（只在主路面范围内，不画到匝道上）；目标点/出口牌不在此层（出口牌在横幅）
```

**E. 缩放与复用**

- `then` 36×36 小图标：按 `s=0.32` 缩放并启用简化档（`HUD_ICON_RAIL_MIN_PX=48`：`size<48` → 网格与护栏全关，仅路面填色 12% + 单色路径带 + 立体箭头 + 目标点；箭头暗描边最少 1.5px）；颜色仍白/橙/蓝灰。
- **车道格内小箭头保持 2D 扁平样式**（§3.4.3；40×50/34×50 格内可读性优先，不加透视网格/渐变），风格联系通过白/橙/蓝灰与同款暗描边维持；这是有意的例外。
- 未知兜底 `unknown` 不画橙色路径；其余所有有动作的 kind 的动作段/箭头一律橙色（与 v1 令牌一致）。
- 透视图标与图标内文字（环岛数字、`?`）必须经 `C_OUTLINE` 2px 暗描边；M2 需产出 17 类 @4× 大图与 112/84/36 三档清晰度检查（`HUD_ICON_GRID_MIN_PX=88`：84 档去掉 rungs、保留 11% 亮细护栏；`HUD_ICON_RAIL_MIN_PX=48`：36 档网格+护栏全关，否则小尺寸变成噪点）；三档快照为 `drawManeuverIcon` 单测基准（§3.3.2-F）。
- 性能：每图标为固定多边形/线段序列（≤30 图元），脏矩形只在图标变化时重绘整 `main`，无逐帧动画；导出 `drawManeuverIcon(ctx, kind, x, y, size, opts)` 纯函数供离线 dump 与单测。

**F. 箭头推导规则与设计稿坐标回填（v2.2，所有箭头统一由路径带推导）**

- **统一推导规则（取代手工坐标）**：每条动作路径带/选中支在透视地面上的**末端点 = 箭头底中心 `P_end`**；取末段单位切向量 `t=(dx,dy)/|(dx,dy)|`（指向行进方向），法向量 `n=(-t.y, t.x)`；**底角** `= P_end ± n * (baseWidth/2)`；**尖** `= P_end + t * headLen`（`headLen` 默认 22，按 kind 表内值；弯曲末端按最后两采样点切线）；再由外轮廓生成 `C_ORANGE_LO` 暗侧面（平移 `(+2.5,+3)`）、`C_OUTLINE` 外扩 2px 暗描边、主面与高光条（§3.3.2 B）。表中"底/尖"坐标是**该推导的输出金值**，不是独立手填参数——改路径带端点/底宽/头长时箭头自动跟随。
- **设计稿修正后回填值（v2.2 金值；左支列出，右支按镜像 `x→112-x`）**：

| kind | 路径带/支末端与推导输入 | 箭头底中心 `P_end` → 尖 | 备注 |
|---|---|---|---|
| `keep_left` / `keep_right` | 选中支橙带末端 `(-0.78,48)`（x≈47）；经切线 + 法向底宽 13 推导；镜像 `(+0.78,48)`（x≈65） | 左 `(47,48)→(33,28)`；右镜像 `(65,48)→(79,28)` | 未选支蓝灰带半宽系数 **`k=0.28`**（`HUD_ICON_UNSELECTED_BAND_K=0.28`，`±0.28*hw(y)`，`C_BLUE` 65%） |
| `fork` | 右支橙带收到 `(0.72,46)`，沿切线延伸至底中心；底宽 13；镜像左支 `(-0.72,46)` | 右 `(65,48)→(82,28)`；左镜像 `(47,48)→(30,28)` | 侧别不明默认右支 |
| `sharp_left`（`HARD_LEFT/SHARP_LEFT`） / `sharp_right`（`HARD_RIGHT/SHARP_RIGHT`） | 回折末端；底宽 16 | 左 `(36,82)→(24,98)`；右镜像 `(76,82)→(88,98)` | v2.2 从旧 `(34,80)→(22,98)` 修正 |
| `uturn_left` / `uturn_right` | 下行末端；底宽 15 | 左底 `(42,72)`、尖 `(42,98)`（沿同 x 向下）；右镜像 `(70,72)→(70,98)` | v2.2 从旧底 `(38,78)` 修正 |
| `unknown` | 远段白路末端 y=43；底宽 12；白头 | 底 `(56,68)`、尖 `(56,43)` | v2.2 从旧底宽 12/尖 `(56,40)` 修正；无橙高亮/glow |

- **单测基准（v2.2）**：以上坐标作为 `drawManeuverIcon(ctx, kind, x, y, size, opts)` 的**黄金坐标/快照基准**——`tests/node/hud-icons-ar.test.js` 对 **112/84/36 三档 × 17 类 × 4× 超采样**（输出 448×448 / 336×336 / 144×144）生成像素 hash 快照（另含 `straight` approach 版）；同时断言表内 `P_end`/尖/底角推导坐标（±0.5px）与 `HUD_ICON_UNSELECTED_BAND_K=0.28`。任何图标几何改动必须同步更新本表与快照，禁止只改代码不改文档/快照。

**`modifierCode` 映射策略（v2 增补 `split` 与阶段属性）**

- 实车已见：`modifierCode=3`（图标 7801 B PNG）与 `modifierCode=11`（13751 B PNG）；单测用到 `4`（合成数据，`tests/python/test_nav_state.py:49`）。**仓库/docs 中没有权威值表，本稿不填猜测值。**
- 实现：`payload/cluster/hud_maneuver_map.json`，v2 结构升级为 `{"version":2,"source":"real-capture-YYYYMMDD","map":{"3":{"kind":"unknown","split":false},"11":{"kind":"unknown","split":false}},"aliases":{...}}`；兼容 v1 字符串值（缺省 `split` 按 kind 默认规则，§3.3.6）。`kind` 缺省/未知 → `unknown`，`split:false`。
- `split` 语义：仅对需要拆的动作显式为 `true`；**未标定/`unknown` 即使默认规则为可拆也强制 `split:false`**（不知道动作是什么就无法画 action 阶段，先单阶段 `unknown`；approach 可显示直行透视路面但切换后仍是 `unknown`，无意义，故不拆）。
- 标定流程写进 M1/M4：实车导航时同步保存 `(modifierCode, actionCode, roadName, distance, 图标字节哈希)` + 手机屏截图，人工标注 kind 后写入映射表并加回归用例。`actionCode` 1/2 均视为有效显示，3 触发隐藏（见 §4）。映射表可热更新（文件 mtime 变化重载，不重启服务）；加载失败保留上一版并记 `mapError`。

#### 3.3.3 数据元素规格

| 元素 | 位置/尺寸 | 规则 |
|---|---|---|
| 距离主读数 | 全高右列局部 `x=124..260`（L1）/ `x=134..264`（L2/L3），基线 y=72（L1，56px）/ y=118（L2/L3，64px）；半屏 `main_h` 局部：L1h 44px 右对齐 x=204 基线 y=62、L2h/L3h 48px 基线 y=76 | 数字 56/64px（半屏 44/48px）粗体 `#F2F6FB`，对齐右侧/左对齐数字块；**格式化见下表**；`distanceToManeuverMeters==null` → 不画数字和单位（只留图标+路名/文案），不写 `--`；阶段切换不改距离 |
| 单位 | 数字后 4px，基线同数字，22px（L1）/26px（L2/L3）`#8EA6BF` 单 pass | `km` / `m`，小写；不画斜杠/括号 |
| 动作文案 | 数字下方，22px（L1）/26px（L2/L3），粗体 `#F2F6FB`，基线 L1 y=102、L2/L3 y=152；半屏 L1h 20px 基线局部 y=88、L2h 22px y=104 | 来自映射表中文文案；`unknown` → `前方路口`；优先 ≤4 字，超出省略。**v2 阶段联动**：`stage='approach'` 时写"直行"（或"沿路直行"优先取 ≤4 字"直行"），`stage='action'` 时写映射表动作文案；`then` 不写入本文案 |
| 阶段（stage）附加语义 | 图标区（见 §3.3.2/§3.3.6）：`approach` 内缩 96%，`action` 满框 100% + 可选 2px `C_GLOW`；`single` 直接画实际动作；细节档按 `HUD_ICON_GRID_MIN_PX=88`/`HUD_ICON_RAIL_MIN_PX=48` | `stage ∈ {approach, action, single}`；`approach` 图标=白色透视路面延续 + 远处目标方向点（无橙路径带/无 glow）；`action` 图标=实际动作（橙路径带+立体箭头）满框 + 可选 glow；`single`（straight/keep/destination/unknown/未拆）直接画实际动作。**距离始终是到 maneuver 的距离**，不因阶段改变 |
| 距离进度条 | 数字下方，`126×4`（L2/L3）/`120×4`（L1）、圆角 2；L1 y=112、L2/L3 y=166；半屏 L1h/L2h `100×4` @ 局部 `(96,96)`/`(104,112)` | 仅当 `segmentTotalMeters>0 && distance!=null`；`frac = clamp(distance/segmentTotal, 0, 1)`，橙色 `#FF9A4A` 从左填充，底轨 `#8EA6BF` 50%；按 1/64 量化避免每米重绘。**不是**全程进度（无全程数据），是"距本路段起点剩余比例"，拉力领航式逼近感；阶段切换不改变进度条语义 |
| 路名 | 横幅 544×38 内 25px 粗体 `#F2F6FB` + 1px 暗描边 | 见 §3.3.1；`roadName` 空 → 横幅隐藏 |
| 出口徽章 | 横幅左端，高 30，圆角 6 | 仅 `exitNumber` 非空；样式见 §3.3.1 |
| `then` 预告（**下一 maneuver**） | 全高：左上 272×60 @ `(132,140)` 的 `then` 层/槽：小箭头 36×36 @ `(4,12)`（§3.3.2 简化档 s=0.32）、"随后" 20px `#8EA6BF` @ x=46 基线 38、动作 24px 粗体 `#F2F6FB` @ x=88 基线 38、距离（若有）右对齐至 x=268 的 20px `#8EA6BF` `350 m`；半屏：折叠进 `main_h` 顶部 18px `header` 槽（§3.2），`随后 {动作}[ {距离}]` 16px 内联 | 仅当 `then != null` 且可解析；**`then` 语义只指"下一 maneuver"**（真正下一个动作，数据有才有）；无 `then` 时全高 `then` 槽回退显示 `goalHint`（再无可隐藏），半屏 header 回退 `goalHint` 再回退路名；`then` 过期/不匹配由 navd 负责清除，HUD 再校验新鲜度≤6 s；**阶段推进不消费/不清除 `then`**，`then` 永远优先于 `goalHint` |
| `goalHint` 目标动作预告（**当前 maneuver 自身**，v2.2 新增） | 复用 `then` 槽/`header` 槽：全高与 `then` 同 272×60 @ `(132,140)`（`then` 层，小箭头 kind = 目标动作如左转），半屏 `main_h` header 16px；文案 `随后 {动作} {距离}`（距离用统一 `formatDistance`，如 `随后 左转 2.0 km`；`distanceMeters==null` 时仅 `随后 左转`） | 派生字段 `goalHint` 由 HUD 状态机从当前 maneuver 生成：`{kind, actionCode, modifierCode, text, distanceMeters}`（`text`=映射动作中文，`distanceMeters`=当前 `distanceToManeuverMeters`）；**仅 `stage='approach'` 且 kind 已知（≠unknown）且 `display.hudGoalHint!==false` 时有值**；`stage='action'`、`single`、`unknown`/未映射、`hudGoalHint=false` 时为 `null` → 不显示；**`unknown` 不显示 goalHint**（不写"随后 前方路口"）；不来自 `nav.json`，不参与 `lanes`/`then` 新鲜度 |
| 环岛出口号 | 透视椭圆环中心 `(56,60)` 30px 粗体 `#F2F6FB` + 2px 暗描边（随图标尺寸缩放：84px 档约 22px） | `roundaboutExit` **仅 ∈ 1..4** 显示数字（e=1 东 90°/e=2 北 180°/e=3 西 270°/e=4 南 360°整圈，屏幕逆时针）；中文 `环岛 第N出口` 进动作文案；**0/缺失/>4/非整数一律按 unknown：省略数字、只画灰环+入口箭头、文案"环岛"**（不写 `?`） |
| 急缓可视化 | 由图标弯角（稍左 45°→左 90°→急左 135°）与动作文案（稍左/左/急左）承担 | 不另画角度刻度仪；保持图标+文案 1:1 |

**距离格式化规则**（`formatDistance(m)` 纯函数，单测覆盖）

| 输入原始距离 `d`（m，整数） | 显示数字 | 单位 | 示例 | 说明 |
|---|---|---|---|---|
| `null`/非数/`<0` | （不显示） | — | — | 不伪造 0 |
| `d ≥ 10000` | 四舍五入整数 km | `km` | `12 km` | 极远距离不显示小数 |
| `1000 ≤ d < 10000` | `round(d/100)/10`，保留 1 位小数 | `km` | `1250→1.3 km`、`1000→1.0 km`、`3300→3.3 km` | 10 km 边界进位到 `10 km` 走上一档 |
| `100 ≤ d < 1000` | `round(d/10)*10` | `m` | `450 m`、`84→80 m`（但 <100 走下行） | 10 m 粒度，避免个位跳动 |
| `1 ≤ d < 100` | `round(d)` 整米 | `m` | `84 m`、`12 m`、`0 m` | 源约 1 Hz 逐米更新，低俗/低速时每米都有意义；不插值 |
| `d = 0` | `0` | `m` | `0 m` | 到达动作点瞬间；不做闪烁 |
| 阈值抖动 | 显示状态缓存上一次档位 | — | 999↔1000 | 仅在 `d≥1000` 进 km；从 km 回落到 `d<990` 才回 m；避免 500 帧在阈值来回切换单位/宽度 |

> 依据：源数据在 `<100 m` 段约 1 Hz 逐米推送（84,83,81…0），在长距离段约 10 s/步、100 m 量化（3700→3600…），所以 `≥100 m` 用 10 m/0.1 km 粒度不会丢失有效信息；`<100 m` 保留整米既符合"精确到 10m 或整米"的二选一，也让最后一秒的距离读数有意义。若 M4 实车认为个位闪动，可在不改协议的前提下把 `<100 m` 档降为 5 m 粒度（`formatDistance` 参数化）。

**刷新/平滑**：显示值只取源值，不插值；`nav.json` 轮询 100–125 ms，仅当格式化后的字符串（`numText+unit`）变化才重绘右列脏矩形；数值变化在 1 s 内自然更新；不做数字滚动动画（HUD 上滚动会增加视觉噪声）。

#### 3.3.4 领航感的强化元素（"拉力 pace note"）

- **顺序节奏**：`图标 + 动作文案 + 距离`（现在） + 左上 `随后 · 动作 · 距离` = "现在做什么 → 接着做什么" 的领航员口吻；**v2.2 明确分离**：`then` 仅指下一 maneuver（数据有才有，最高优先）；approach 且无 `then` 时同槽显示 **`goalHint`（当前 maneuver 的目标动作预告，如 `随后 左转 2.0 km`）**；action 阶段无 `goalHint`；
- **两段节奏（v2）**：远处先给 `approach`（直行透视路面 + 目标方向点），进入阈值后切 `action`（实际转弯立体图标 + 文案），把"沿路直行"与"即将转弯"分开（§3.3.6）；
- **逼近进度条**：120×4 / 126×4 橙条只表达"本路段剩余比例"（用 `segmentTotalMeters`），比纯数字更直观地感到接近路口；按 1/64 量化，不随每米重绘；
- **弯角可视化**：三档弯角（稍/直/急）通过图标几何角度（45°/90°/135°）与文案同步体现，不引入额外仪表；
- **动作文案**：即使图标清楚，也写出"左转/急左/靠右/环岛 第3出口/驶出匝道"这类领航词（尤其环岛/靠左靠右有歧义时）。

#### 3.3.5 出口徽章与环岛出口号的数据依赖（当前无）

- 当前 `exitNumber=""`、`roundaboutExit=0`，故横幅徽章不显示、环岛中心无数字。**禁止**从 `roadName` 文本匹配"出口"来伪造；M2 有模拟数据夹具（`exitNumber:"3"`, `roundaboutExit:3`）做视觉稿，M1/M4 若协议补上字段再启用真实数据。**v2.2**：`roundaboutExit` 仅接受整数 1..4（东 90°/北 180°/西 270°/南 360°，屏幕逆时针）；`>4`/0/缺失按 unknown（灰环+入口箭头，无中心数字，文案"环岛"）。

#### 3.3.6 导航阶段分解状态机（v2 新增，对应要求 3；v2.1 决策 D3 已定默认）

> **v2.1 决策 D3（2026-12-31，已定）**：采纳推荐默认——`hudSplitManeuver=true`、`T=18 s`、`MIN=300 m`、`MAX=800 m`、速度无效回退 `500 m`、滞回 `50 m`、默认硬切（`hudStageTransitionMs=0`）；可拆 set = 左右/稍/急/掉头/环岛/匝道/合流/分流；`straight/keep_left/right/destination/unknown/未映射` 不拆。参数仍可配置，但默认值冻结；后续偏离需按 §8.2 新增决策记录。

**目标**：把"2 km 后左转"这类一次 maneuver 拆成两个显示阶段——`approach`（道路延续/直行透视路面 + 远处目标方向点 + 距离）→ `action`（实际左转透视图标放大加强 + "左转"文案）；到达阈值距离后切换，避免 2 km 全程一直显示转弯大图标造成的"已经要转"错觉。分解只改变**显示 kind/文案/图标强调**，不改 `nav.json` 原始数据，不改距离/进度条/横幅/`then`。

**1. 哪些动作拆、哪些不拆**

| maneuver kind（映射表归一化） | 拆？ | approach 显示 | action 显示 | 说明 |
|---|---|---|---|---|
| `straight` | 否（single） | — | 直行（动作版橙带） | 本身无"先直行再…" |
| `slight_left/right`、`left/right`、`sharp_left/right` | **是** | 直行透视路面 + 目标点（左/右） | 对应稍左/左/急左… | 用户例：2 km 左转 |
| `uturn_left/right` | **是** | 直行透视路面 + 掉头目标点（中线回旋符号） | 掉头图标 | 高速/路口掉头提前预警 |
| `roundabout` | **是**（两阶段） | 直行透视路面 + 环岛目标点 | 环岛图标（`e∈1..4` 时橙弧按 e 的 90°/180°/270°/360° 逆时针到出口+中心数字；`e` 缺失/0/>4 按 unknown：只画灰环+入口+文案"环岛"，不写数字/不写 `?`） | v2 不实现"进入环岛→出口 n"第三阶段：协议目前无"已进入环岛/当前出口序号/环内剩余距离"字段；将来有则可在 `action` 内细分 `enter/exit` 子阶段（本状态机预留 `subStage`）；v2.2 统一右侧通行出口几何：6 点→东(1)→北(2)→西(3)→南(4 整圈)，屏幕逆时针 |
| `ramp_left/ramp_right` | **是** | 直行透视路面 + 侧向目标点 | 驶出匝道图标（出口号仍只在横幅徽章） | 高速出口提前播报 |
| `merge`、`fork` | **是** | 直行透视路面 + 目标点（fork 按侧别/默认右） | 合流 / 靠左靠右或分流 | fork 侧别来自 modifier/映射，缺失则默认右支+文案"分流" |
| `keep_left`、`keep_right` | **否**（single） | — | 靠左/靠右 | 本身是"保持/沿主路"的近场动作，拆成"直行+靠左"收益低且易与直行混淆（与上游 redline 把 `keep` 独立于 `turn` 的分类一致） |
| `destination` | 否（single） | — | 目的地 | 终点 |
| `unknown` / modifier 缺失 / 未映射 | **否**（single） | — | unknown 兜底"前方路口" | **不知道目标动作就不拆**；不猜左右、不伪造 approach→action |

- `split` 最终判定：`map[kind].split === true` 且 `kind !== 'unknown'` 且配置 `display.hudSplitManeuver !== false`。映射表 v2 可显式给 `keep_left` 等设 `split:false`；默认规则表在 `hud_render.js` 常量 `SPLIT_KINDS = {slight_left,left,sharp_left,slight_right,right,sharp_right,uturn_left,uturn_right,roundabout,ramp_left,ramp_right,merge,fork}`。
- `modifierCode` 未知时 `kind='unknown', split=false`：即使 `approach` 可显示直行路面，也**不进入两阶段**，因为切到 action 后仍是 unknown 无增量信息且抖动风险高。

**2. 距离阈值与车速自适应**

```text
speedKmh   = vehicle.speedKmh（有效且 freshness ≤ 3000 ms）或上次有效值（≤10 s）
T          = display.hudSplitBaseSeconds（默认 18 s）
MIN        = display.hudSplitMinMeters（默认 300 m）
MAX        = display.hudSplitMaxMeters（默认 800 m）
thresholdRaw = clamp(v_ms * T, MIN, MAX)   // v_ms = speedKmh / 3.6
thresholdDisplay = round(thresholdRaw / 10) * 10   // 10 m 步长，避免阈值抖动
```

| 车速 | 阈值（T=18 s，MIN=300，MAX=800） | 说明 |
|---:|---:|---|
| 0–50 km/h（含停车/拥堵） | 300 m（MIN 下限） | 低速时 18 s 仅 0–250 m；设 300 m 下限保证提前量，且不被停车/蠕行导致阈值归零 |
| 60 km/h | 300 m（16.7 m/s×18=300） | 等价 18 s |
| 80 km/h | 400 m | 等价 18 s |
| 100 km/h | 500 m | 与用户示例 500 m 对齐 |
| 120 km/h | 600 m | 等价 18 s |
| 160 km/h | 800 m（MAX 上限） | 超过 ~160 km/h 封顶 800 m；配合 100 m 量化源，最迟在 800→700 m 步进时切换 |
| 车速缺失/过期 >3000 ms | 固定回退 **500 m**（`hudSplitFallbackMeters=500`） | 不拿 0 当速度；`hud.json` 记 `speedSource='fallback'`，阈值不随噪声变 |

- **默认值理由**：18 s 是"看到转弯图标→完成减速/变道/并线"的舒适提前量（100 km/h 约 500 m 与要求示例一致）；MIN 300 m 防止低速蠕行阈值过小导致图标几乎到路口才变；MAX 800 m 防止高速时提前 1 km 以上一直显示转弯动作；且 100 m 量化源最远 800 m 只跨 8 个量化步，避免 long-range 抖动。`T/MIN/MAX` 可配置，M4 实车按驾驶体验微调。
- **阈值平滑**：`speedSmooth = EMA(speedKmh, α=0.25)`，每 250 ms 最多更新一次（避免 1 Hz 距离采样与 10 Hz 轮询造成阈值跳动）；实际 `threshold` 仍按上式量化到 10 m。距离本身**不插值、不按车速推算递减**（v1 原则，源 1 Hz/100 m 量化）。

**3. 滞回、锁存与防抖（关键：距离源约 1 Hz/100 m 一步）**

- **maneuverKey**：`(actionCode, modifierCode, roadName, segmentTotalMeters, 首次到达的 action=1 时刻)`；key 变化（新 maneuver、reroute、action=1）→ `stage='approach'`（若需拆）并清空锁存，`stageChangedAt=now`。仅 `distanceToManeuverMeters` 变化不换 key。
- **新样本判定**：只在 `nav.timestamp` 变化（新 0x10030 帧）时评估阶段切换；轮询 100–125 ms 不得重复评估，避免同一距离在阈值边界反复。
- **approach → action（单向锁存）**：新样本 `d <= thresholdDisplay` 且 `stage==='approach'` → `stage='action'`，锁存到本 maneuver 结束/key 变化；`d` 回升（GPS 抖动）不自动回退，除非 `d > thresholdDisplay + H`（H=`hudSplitHysteresisMeters` 默认 50 m）**并且**连续 2 个新样本满足（或 ≥3 s）→ 回 `approach`。`H=50 m` 覆盖 100 m 量化步与 10 m 阈值步；实际距离单调递减时锁存只触发一次。
- **抖动源处理**：低速停车时 `speedSmooth` 可能变化 ±10–20 m 阈值，已由单向锁存 + 滞回消除；远端 100 m 量化一步跨越阈值时正好一次切换，不需要额外延时；近端 1 Hz 逐米更新经过阈值也只切一次。
- **防抖窗口**：两次阶段切换最小间隔固定 **150 ms**（伪代码 `dwellMs=150`，不经用户配置；因新样本间隔 ≥~0.9 s，正常不触发，仅防止异常高频帧/手动注入）。所有输入缺失/`distance=null`：保持当前 stage 不切（除非 key 变化）。
- **超时/恢复**：nav stale/hidden 后重新显示时，按同一 maneuverKey 若曾切过 action 且 `d<=threshold+H` 仍保持 action；key 不同则重新从 approach 开始（不跨 maneuver 缓存阶段）。
- **`action` 阶段的视觉强化**：图标以满框 100%（approach 为 96%）绘制 + 允许 `C_GLOW` 2px 外晕；`approach` 不用橙路径带/glow，用白色延续路径 + 橙色目标点；文案由"直行"切到动作文案；**`goalHint` 仅在 approach 有值，进入 action 置 `null`**（v2.2）。**不改变布局、不改距离格式、不改进度条、不改 `then`**（半屏下也不触发溢出变化：同一矩形内重绘）。

**4. 与 `then`、`roadName`、距离、进度条、半屏溢出的联动**

| 元素 | approach 阶段 | action 阶段 | 说明/规则 |
|---|---|---|---|
| 主图标 | 直行透视路面（白路 + 网格，96% 内缩）+ 远处目标方向点 | 实际 maneuver 透视 AR 图标（橙路径带 + 立体箭头，100% + 可选 glow） | 目标点方向由 action kind 推得（左 -0.55/右 +0.55/掉头中线回旋/环岛圆点/匝道侧向） |
| 动作文案 | `直行`（固定 2 字；不写"前方路口"等模糊词） | 映射表动作文案（如`左转`/`环岛 第3出口`/`驶出匝道`） | `unknown`/未拆不进入此表 |
| 距离/单位 | 不变：`distanceToManeuverMeters` 到目标 maneuver 的距离（2.0 km） | 不变（500 m→…） | 距离格式/滞回/1/64 进度条完全沿用 §3.3.3 |
| `roadName` 横幅 | 不变（当前所在道路；全高横幅 / 半屏 header 第三优先压缩路名） | 不变 | 阶段不换横幅；不从 `then`/路名猜阶段 |
| `then` 左上（全高）/ header（半屏） | **不变且最高优先**：`随后 {下一动作}[ {距离}]`（仅 `then != null` 时显示） | 不变 | `then` 永远是当前 maneuver 之后的下一个动作，数据有才有；**只要 `then` 存在就不显示 `goalHint`** |
| `goalHint`（v2.2 新增；复用 `then` 槽/header） | **有值**（仅 approach 且 kind 已知且 `hudGoalHint!==false`）：`随后 {当前动作} {距离}`（如 `随后 左转 2.0 km`，距离用统一分级格式）；全高占 `then` 槽 272×60 @ `(132,140)`，半屏占 `header` 16px | **`null`（不显示）** | 优先级（全高与半屏一致）：**`then` > `goalHint` > 压缩路名**；`then` 存在时即使 approach 也不显示 `goalHint`（避免两个"随后"挤占）；`action/single/unknown/未映射/hudGoalHint=false` 一律 `goalHint=null`；不来自 `nav.json` |
| 半屏溢出 | L1h/L2h/L3h 矩形与溢出预算**不变**；approach→action 仅同矩形重绘（goalHint→then/路名只在 header 槽内换字，不溢出新行） | 同左 | 不存在"approach 放得下、action 放不下"；header 始终单行，超宽先省距离再省略号 |
| 进度条 | 不变 `distance / segmentTotalMeters` | 不变 | 不把阈值/阶段画成第二条进度条，避免与路段进度混淆 |
| 隐藏/让出 | 与 §4 一致（导航 active SHOW；非导航按 L-lane/HIDDEN） | 同左 | 阶段机只在导航 HUD 显示时评估；导航非 active 时不评估阶段（切非导航 L-lane 或 HIDDEN，不做"approach 常驻"） |

**5. 切换过渡（硬切 vs 150–300 ms 淡入）**

- **默认硬切（`hudStageTransitionMs=0`）**：在检测到新样本后的下一轮询（≤125 ms）内单帧重绘图标区+文案区，无中间帧；理由：① 源数据约 1 Hz，切换本身是单次事件，加淡入反而产生 2–3 帧额外整列脏矩形上传/闪烁；② HUD 投影亮度波动对驾驶者是干扰；③ 与 v1 "HUD 无闪烁/脉冲/滚动"原则一致；④ 图标切换瞬间信息语义已明确（直行→左转），硬切最不易误读。
- **可选 180 ms 淡入（`hudStageTransitionMs=180`，默认关）**：若用户 M4 实车认为硬切突兀，可在 `hud_render.js` 用两帧混合实现：新帧 = `alphaOld*0.45 + alphaNew*0.55`（t≈90 ms）→ 新帧全量（t≈180 ms），只更新 `main` 的图标+文案脏矩形（约 136×112 → ~60 KB ×2），不改变布局/不新增层；`hud.json` 记 `stageTransition='fade'`。150–300 ms 范围内取 180 ms；不允许更长或循环动画。
- 层显示/隐藏仍由 cluster-render `fade_ms=250` 处理（§3.7），与阶段切换无关。

**6. 状态字段与输出契约（`hud.json` / 派生 `maneuverPlan`，不改 `nav.json`）**

```json
"maneuverPlan": {
  "kind": "left", "split": true, "stage": "approach", "stageIndex": 0, "stageCount": 2,
  "displayKind": "straight", "displayLabel": "直行",
  "decomposedFrom": "left", "approachKind": "straight", "actionKind": "left",
  "stageThresholdM": 500, "stageThresholdRawM": 499.8, "hysteresisM": 50,
  "speedKmh": 99.2, "speedSource": "vehicle", "thresholdT": 18, "thresholdMin": 300, "thresholdMax": 800,
  "distanceAtSwitchM": 500, "stageChangedAt": 1798636800123, "stageReason": "distance<=threshold",
  "maneuverKey": "2:11:东平大道:3700:1798636800000", "locked": true,
  "subStage": null, "thenPresent": false,
  "goalHint": {"kind": "left", "actionCode": 2, "modifierCode": 11, "text": "左转", "distanceMeters": 2000},
  "goalHintEnabled": true, "hintSource": "goalHint"
}
```

> `goalHint`（v2.2）由 HUD 状态机从当前 maneuver 派生，**仅 approach 阶段且 kind 已知且 `hudGoalHint!==false` 时非空**；action 阶段为 `null`；`unknown`/未映射为 `null`（不显示"随后 前方路口"）；`hintSource ∈ {'then','goalHint','roadName',''}` 表示当前 `then` 槽/`header` 实际显示来源（优先级 `then > goalHint > 压缩路名`）；`then` 数据只表示下一 maneuver，二者不可混用。

| 字段 | 类型 | 说明 |
|---|---|---|
| `kind` / `displayKind` | string | 映射后的动作 kind / 当前实际绘制的 kind（approach 时为 `straight`） |
| `split` / `stage` / `stageIndex` / `stageCount` | bool / `approach\|action\|single` / int / int | 未拆时 `stage='single'`，index 0，count 1 |
| `decomposedFrom` | string | 被分解的原始 kind（如 `left`）；未拆为 `null` |
| `stageThresholdM` | int | 当前生效阈值（10 m 量化）；`stageThresholdRawM` 为浮点原值 |
| `stageChangedAt`（别名 `phaseChangedAt`） | epoch ms | 阶段最近切换时间（用于诊断/淡入计时/防抖）；对外字段统一 `stageChangedAt`，兼容读取 `phaseChangedAt` |
| `stageReason` | string | `init`/`distance<=threshold`/`hysteresis_back`/`maneuver_changed`/`config_disabled`/`unknown_no_split` |
| `locked` | bool | 是否处于 action 单向锁存 |
| `distanceAtSwitchM` | int/null | 切入 action 时的距离样本（实车校对阈值） |
| `speedKmh` / `speedSource` | number/null / `vehicle\|cache\|fallback` | 用于阈值计算的速度与来源 |
| `thresholdT/Min/Max` | number | 当时配置（热更新可见） |
| `maneuverKey` | string | 阶段状态绑定键；仅调试展示（不含手机号等隐私） |
| `goalHint` | object/null | **v2.2**：目标动作预告 `{kind, actionCode, modifierCode, text, distanceMeters}`；仅 `stage==='approach' && kind!=='unknown' && hudGoalHint!==false` 时非空；`action`/`single`/`unknown` 为 `null`；`text`=映射动作中文，`distanceMeters`=当前 `distanceToManeuverMeters`（可 null），显示层拼 `随后 ${text}[ ${formatDistance(distanceMeters)}]`；**不来自 `nav.json`，与 `then` 无关** |
| `goalHintEnabled` | bool | 当前 `display.hudGoalHint` 配置值（默认 true） |
| `hintSource` | string | `then` / `goalHint` / `roadName` / `""`：当前全高 `then` 槽或半屏 `header` 实际显示内容（优先级 `then > goalHint > 压缩路名`） |

**7. 配置键（`/var/opt/carwith/config.json` → `display.*`，运行时镜像 `display.json`；校验见 §5.6）**

| 配置键 | 默认 | 范围/类型 | 说明 |
|---|---|---|---|
| `display.hudSplitManeuver` | `true` | bool | 总开关；false 时全部单阶段直接画动作图标（保留 `hud_maneuver_map` kind） |
| `display.hudSplitBaseSeconds` | `18` | int/float 8..30 | 阈值公式 `T`（秒） |
| `display.hudSplitMinMeters` | `300` | int 100..1000 | `MIN` 下限 |
| `display.hudSplitMaxMeters` | `800` | int 300..1500 | `MAX` 上限；校验必满足 `MIN ≤ MAX` |
| `display.hudSplitFallbackMeters` | `500` | int 100..1500 | 速度无效时的固定阈值 |
| `display.hudSplitHysteresisMeters` | `50` | int 0..150 | 回退/防抖滞回 `H` |
| `display.hudStageTransitionMs` | `0` | int `0` 或 150..300 | 0=硬切（默认）；180=两帧淡入 |
| `display.hudSpeedFreshMs` | `3000` | int 1000..10000 | 车辆速度新鲜度窗口（`vehicle.json.updatedAt` 或字段 age） |
| **`display.hudGoalHint`**（v2.2 新增） | `true` | bool | 目标动作预告开关：false 时 `goalHint=null`（无 `then` 时全高 `then` 槽隐藏、半屏 header 回退压缩路名）；不影响 `then` |

**8. JS 状态机伪代码（ES2017/Node 8 可直接实现；纯函数，输入 state + 样本 + now + config）**

```js
// hud_stage.js（纯逻辑，无 IO；便于单测）
function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

function makeInitialStage(now) {
  return { key: '', kind: 'unknown', stage: 'single', locked: false,
           changedAt: now, reason: 'init', distanceAtSwitchM: null, thresholdM: 0 };
}

function maneuverKey(nav) {
  var m = nav.maneuver || {};
  return [m.actionCode, m.modifierCode, nav.roadName || '',
          nav.segmentTotalMeters == null ? '' : nav.segmentTotalMeters].join(':');
}

function splitEnabled(kind, mapEntry, cfg) {
  if (cfg.hudSplitManeuver === false) return false;
  if (!kind || kind === 'unknown' || !mapEntry) return false;
  return mapEntry.split === true; // 映射表显式；默认规则已在加载时合并
}

function computeThreshold(speedKmh, cfg, speedFresh) {
  if (speedFresh && typeof speedKmh === 'number' && isFinite(speedKmh) && speedKmh >= 0) {
    var raw = clamp((speedKmh / 3.6) * cfg.hudSplitBaseSeconds, cfg.hudSplitMinMeters, cfg.hudSplitMaxMeters);
    return { raw: raw, m: Math.round(raw / 10) * 10, source: 'vehicle' };
  }
  return { raw: cfg.hudSplitFallbackMeters, m: cfg.hudSplitFallbackMeters, source: 'fallback' };
}

// 仅在 nav.sampleId（= nav.timestamp）变化时调用 evaluate；轮询不得重复调用
function evaluateStage(prev, nav, ctx) {
  // ctx: { now, entry, cfg, speedKmh, speedFresh, sampleChanged }
  var key = maneuverKey(nav);
  var kind = ctx.entry ? ctx.entry.kind : 'unknown';
  var now = ctx.now;
  var thr = computeThreshold(ctx.speedKmh, ctx.cfg, ctx.speedFresh);
  var d = typeof nav.distanceToManeuverMeters === 'number' ? nav.distanceToManeuverMeters : null;

  if (key !== prev.key) {
    var split = splitEnabled(kind, ctx.entry, ctx.cfg);
    return { key: key, kind: kind, stage: split ? 'approach' : 'single', locked: false,
             changedAt: now, reason: split ? 'maneuver_changed' : (kind === 'unknown' ? 'unknown_no_split' : 'maneuver_changed'),
             distanceAtSwitchM: null, thresholdM: thr.m };
  }
  if (!ctx.sampleChanged) {
    return Object.assign({}, prev, { thresholdM: thr.m }); // 阈值可更新，但阶段只在样本变化时判
  }
  var out = Object.assign({}, prev, { thresholdM: thr.m, kind: kind });
  if (out.stage === 'single' || d === null) return out;

  var H = ctx.cfg.hudSplitHysteresisMeters;
  var dwellMs = 150; // 固定防抖：阶段两次切换最小间隔 150 ms（非用户配置）
  if (out.stage === 'approach') {
    if (d <= thr.m && (now - out.changedAt) >= dwellMs) {
      out.stage = 'action'; out.locked = true; out.changedAt = now;
      out.reason = 'distance<=threshold'; out.distanceAtSwitchM = d;
    }
  } else if (out.stage === 'action' && out.locked) {
    // 只有距离明显回升 + 连续 2 个新样本才回退（正常单调递减永不回退）
    if (d > thr.m + H) {
      out.backStreak = (prev.backStreak || 0) + 1;
      if (out.backStreak >= 2) {
        out.stage = 'approach'; out.locked = false; out.changedAt = now;
        out.reason = 'hysteresis_back'; out.backStreak = 0;
      }
    } else out.backStreak = 0;
  }
  return out;
}

// v2.2：goalHint 由当前 maneuver 派生（仅 approach + kind 已知 + 开关开）；与 nav.then 完全分离
var GOAL_TEXT = { straight: '直行', slight_left: '稍左', left: '左转', sharp_left: '急左',
  uturn_left: '掉头', uturn_right: '掉头', slight_right: '稍右', right: '右转', sharp_right: '急右',
  roundabout: '环岛', ramp_left: '驶出匝道', ramp_right: '驶出匝道', merge: '合流', fork: '分流' };

function buildGoalHint(plan, nav, mapEntry, cfg) {
  if (cfg.hudGoalHint === false) return null;
  if (!plan || plan.stage !== 'approach') return null;          // action / single 无 goalHint
  if (!mapEntry || !mapEntry.kind || mapEntry.kind === 'unknown') return null; // unknown 不显示
  var kind = mapEntry.kind;
  var text = (mapEntry.label && String(mapEntry.label)) || GOAL_TEXT[kind] || '';
  if (!text) return null;                                      // 无文案的 kind 不显示（如 destination 不拆）
  var m = nav.maneuver || {};
  var d = (typeof nav.distanceToManeuverMeters === 'number' && isFinite(nav.distanceToManeuverMeters) && nav.distanceToManeuverMeters >= 0)
    ? nav.distanceToManeuverMeters : null;
  return { kind: kind, actionCode: (typeof m.actionCode === 'number' ? m.actionCode : 0),
           modifierCode: (m.modifierCode == null ? null : m.modifierCode),
           text: text, distanceMeters: d };
}

// 槽位优先级（全高 then 槽与半屏 header 共用）：then（下一 maneuver）> goalHint（当前目标动作）> 压缩路名
function resolveHintSlot(then, goalHint, roadName) {
  if (then && (then.kind || then.label)) return { source: 'then', payload: then };
  if (goalHint) return { source: 'goalHint', payload: goalHint };
  if (roadName) return { source: 'roadName', text: roadName, payload: null };
  return { source: '', payload: null };
}

// 显示文案：then → `随后 {label} [distance]`；goalHint → `随后 {text} [formatDistance(distanceMeters)]`
function hintDisplayText(slot, formatDistance) {
  if (slot.source === 'then') {
    var t = slot.payload || {};
    var td = (typeof t.distanceMeters === 'number') ? formatDistance(t.distanceMeters) : null;
    return '随后 ' + (t.label || '') + (td ? ' ' + td : '');
  }
  if (slot.source === 'goalHint') {
    var g = slot.payload || {};
    var gd = (typeof g.distanceMeters === 'number') ? formatDistance(g.distanceMeters) : null;
    return '随后 ' + g.text + (gd ? ' ' + gd : '');
  }
  return slot.source === 'roadName' ? String(slot.text || '') : '';
}

module.exports = { makeInitialStage, maneuverKey, splitEnabled, computeThreshold, evaluateStage,
                   buildGoalHint, resolveHintSlot, hintDisplayText };
```

- 渲染侧只消费 `evaluateStage` 返回的 `{stage, kind, changedAt}` 与 `buildGoalHint/resolveHintSlot`：`displayKind = stage==='approach' ? 'straight' : kind`；`approach` 用简化/内缩参数，`action` 满框 + glow；**`goalHint` 仅在 approach + kind 已知 + `hudGoalHint!==false` 时非空，进入 action 自动置 null；`then` 一旦存在则 `resolveHintSlot` 返回 `source='then'`，`goalHint` 不上屏**；`visualKey` 增补 `stage|displayKind|thresholdM|hintSource|goalHintSig`（`goalHint` 距离变化只在 header/`then` 槽内重绘，不触发布局/溢出变化）。
- 速度输入：`vehicle.json` 读取 `speedKmh` + 文件 mtime/`updatedAt` 判新鲜（>3 s 用缓存 ≤10 s，再超时用 fallback 500 m）；新车速每轮询可更新 `speedSmooth` EMA，但阶段判定仍只在 `nav.timestamp` 变化时执行。

**9. 单测用例场景表（`tests/node/hud-stage.test.js`，纯函数回放）**

| # | 场景 | 输入（关键） | 期望 |
|---:|---|---|---|
| 1 | 基本拆分（左转 2 km→500 m） | kind=left split, v=100 km/h，d=2000→…→600→500（1 Hz/100 m 步） | 600 时 approach；500 时切 action（`distanceAtSwitchM=510/500`，阈值 500）且只切一次 |
| 2 | 低速下限 | v=20 km/h，d 400→300→290 | 阈值 300；300 时仍 approach（`<=` 成立则 300 切 action）；验证边界 `d==threshold` |
| 3 | 中速公式 | v=80 km/h，T=18 | 阈值 400；d=410 approach、d=400 action |
| 4 | 高速上限 | v=180 km/h | 阈值 clamp 800；d=810 approach、800 action |
| 5 | 速度缺失 | speedFresh=false，d=600→500→490 | fallback 500；600 approach、500 action；`speedSource=fallback` |
| 6 | 速度变化/E MA | v 在 90↔110 抖动，d=520 | 阈值 450↔550 抖动但单一锁存；不因阈值抖动产生握手 |
| 7 | 滞回/回退 | 已 action locked，新样本 d 从 480 回升 560（阈值 500+H50=550）连续 2 个样本 | 第一次 560 不切、第 2 次回 approach（`hysteresis_back`）；只回升一次 560 不回退 |
| 8 | 同距离重复轮询 | nav.timestamp 不变，轮询 10 次 | 阶段不重评、不切换、`paused` |
| 9 | maneuver 更换 | 新 roadName/total/modifier（key 变），d=300 | 重新初始化：若是可拆 kind → approach（即使旧状态是 action） |
| 10 | straight | kind=straight，d=200 | single，displayKind=straight，不拆 |
| 11 | keep_left/right | kind=keep_left | single，displayKind=keep_left，不拆 |
| 12 | unknown/缺失 modifier | entry.kind=unknown 或 map 未命中，d=300 | single，displayKind=unknown，`reason=unknown_no_split` |
| 13 | 环岛未知/非法出口 | kind=roundabout，roundaboutExit=0（或 5/>4/缺失/非整数），d 400→阈值 | approach→action（灰环+入口+文案"环岛"，中心不写数字、不写 `?`），不发明出口号 |
| 14 | 环岛已知出口 3 | roundaboutExit=3 | action 橙弧从 6 点钟逆时针 270° 到西出口，中心数字 3，文案"环岛 第3出口"；并补单测 e=1/2/4 弧长 90°/180°/360°（e=4 整圈） |
| 15 | ramp/fork/merge | 各 kind，d 过阈值 | 拆两阶段；fork 无侧别默认右支文案"分流" |
| 16 | 配置关闭 | hudSplitManeuver=false，kind=left | single，displayKind=left（直接动作） |
| 17 | 阈值边界/量化 | 阈值 499.8→500；距离 100 m 步 600→500；H=50 | 500 时切；阈值按 10 m 量化；`thresholdRawM` 记录原始值 |
| 18 | 距离为 null | d=null，stage=approach | 保持 approach 不切；不画距离（§3.3.3） |
| 19 | 阶段与 then 独立 | then={kind:straight,distance:350}，切阶段 | `then` 不变、不被消费；visualKey 中 stage 变而 thenSig 不变 |
| 20 | 淡入配置 | stageTransitionMs=180 | 渲染层生成 2 帧混合（45/55→100%），60 KB×2，最终帧与硬切结果相同 |
| 21 | 非导航/stale | nav.active=false 或 stale | 不评估阶段；恢复后按当前 maneuverKey 决定是否 action |
| 22 | 阈值公式边界 | MIN>MAX 配置被校验拒绝；v=0 | 配置校验失败拒绝保存（§5.6）；v=0 阈值=MIN |
| **23** | **v2.2：approach + 无 then → goalHint** | kind=left、stage=approach、`then=null`、`hudGoalHint=true`、d=2000 m | `buildGoalHint` 返回 `{kind:'left',actionCode:2,modifierCode:11,text:'左转',distanceMeters:2000}`；`resolveHintSlot(null,goalHint,'东平大道')→source='goalHint'`；全高 `then` 槽/半屏 header 显示 `随后 左转 2.0 km`；`hud.json.hintSource='goalHint'` |
| **24** | **v2.2：approach + 有 then → then 优先，不显示 goalHint** | 同上 + `then={kind:'straight',label:'直行',distanceMeters:350}` | `resolveHintSlot(then,goalHint,'东平大道')→source='then'`；显示 `随后 直行 350 m`；`goalHint` 仍可在 `maneuverPlan.goalHint` 存在但**不上屏**；`hintSource='then'`；无第二个"随后"行 |
| **25** | **v2.2：action 阶段 → goalHint=null** | kind=left、stage 从 approach 切到 action、`then=null` | `buildGoalHint` 返回 `null`；全高 `then` 槽隐藏；半屏 header 回退压缩路名（`hintSource='roadName'`）；图标+文案承担动作信息 |
| **26** | **v2.2：unknown approach → 不显示 goalHint** | `stage='approach'`（异常/强制注入）、entry.kind=unknown 或未映射、`then=null` | `buildGoalHint` 返回 `null`（不写"随后 前方路口"）；`hintSource='roadName'` 或 `''`；不显示预告 |
| **27** | **v2.2：hudGoalHint 配置关闭** | approach、kind=left、`then=null`、`hudGoalHint=false` | `buildGoalHint` 返回 `null`；`hintSource` 回退路名/空；不影响 `then`（有 `then` 仍显示） |
| **28** | **v2.2：goalHint 距离格式/缺失** | goalHint d=2000→`2.0 km`；d=500→`500 m`；d=88→`88 m`；d=null | 文案分别 `随后 左转 2.0 km`、`随后 左转 500 m`、`随后 左转 88 m`、`随后 左转`；与 `formatDistance` 分级/滞回一致；半屏 header 超宽先省距离再 `…` |

### 3.4 ② 车道选择提示（v2 改写：中控视觉 + 4 状态 ROI）

#### 3.4.0 四状态中控视觉 ROI 设计（v2 新增，对应要求 1）

**"(全屏导航 + 非全屏导航) × (导航状态 + 非导航状态)" 4 状态定义**

先定义"全屏导航"：指**地图/导航画面占据中控内容区**（无持久分屏/卡片/媒体并排，CarPlay 只有窄 Dock；CarWith 为全屏投影导航视图）。"非全屏导航"指分屏/卡片/窗口化布局（如 CarPlay Dashboard 地图占一侧 + 导航卡片/媒体卡占另一侧，或 CarWith 应用内分屏/浮窗）。导航状态来自 CarLife 协议：`nav.active===true && !stale && actionCode∈{1,2}`（`0x10026 module2=1` + `0x10030`；§1.2/1.3）。

| 状态 | 布局 × 导航 | 典型画面 | 是否识别 | 是否允许 HUD 展示 | 备注 |
|---|---|---|---|---|---|
| **S1** | 全屏导航 + 导航中 | CarWith/CarPlay 全屏高德/百度/Apple Maps 路线导航；顶部/左上导航卡片 + 车道条；地图占满内容区 | **是（主目标）** | **是**（`lanes.json.active=true && navActive=true && displayable=true` 且新鲜） | 主用 ROI：`laneUpper`/`laneUpperShifted`/`laneCardBottom`/`laneLower`/`laneSubJunction` |
| **S2** | 全屏导航 + 非导航 | 全屏地图未规划路线/自由驾驶（可能显示车道/推荐车道）、或全屏媒体/主页/播放器（非地图，拒显） | **是（L-lane 候选）** | **是（v2.1 已定：满足非导航显示条件时以 L-lane 显示车道条；否则整层 HIDDEN）**，规则见 §3.4.5 | 同 S1 搜索 ROI 候选，`navActive=false`；门槛更高：`confidence≥0.85`、连续 3 帧一致、**必须 `mapContext.ok`（地图上下文）**、车道几何自检、高亮需额外高置信才采纳；全屏播放器/媒体封面/主页/菜单/倒车 → `rejectReason='not_map'` 拒显 |
| **S3** | 非全屏导航 + 导航中 | 分屏 Dashboard（CarPlay：地图块 + 导航卡/媒体卡并排）或 CarWith 应用内分屏/浮窗导航；导航卡内有车道条 | **是** | **是**（同 S1 条件，`displayable=true` 且新鲜 ≤3 s） | 主用 ROI：`laneDashboard`（CarPlay LHD 右侧卡）/`laneCardBottom` 分屏卡片底边动态锚点/`laneSplit*` 模板（待标定） |
| **S4** | 非全屏导航 + 非导航 | 分屏但未导航（一侧地图/一侧媒体，或全媒体卡片），或窗口化 CarWith 非导航界面 | **是（L-laneh 候选）** | **是（v2.1 已定：满足非导航显示条件时以 L-laneh 显示车道条；否则 HIDDEN）**，规则见 §3.4.5 | 同 S3 搜索 ROI；需地图上下文（分屏地图侧）+ 高置信 + 3 帧稳定；排除媒体卡封面/歌词/全媒体卡片/菜单 → `not_map` |

**ROI 模板（归一化 `x,y,w,h` 为全中控帧百分比；括号给 1920×720 像素，`px = pct * [19.2, 7.2]`；RHD 水平镜像 `x'=100-x-w`）**

| ROI 名称 | 适用状态 | 归一化 {x,y,w,h} (%) | 1920×720 像素 (x0..x1, y0..y1) | 锚点/来源 |
|---|---|---|---|---|
| `laneUpper` | S1、S2（Amap 风格全屏卡） | `{9.5, 32.0, 31.5, 10.8}` | x 182..787, y 230..308 | 上游 `vision_core.h:43` 全屏转弯卡分隔线下方；卡片顶部/左侧 UI 稳定时首选 |
| `laneUpperShifted` | S1、S2（顶部工具栏弹出/卡片下移） | `{9.5, 49.7, 31.5, 10.8}`（上游旧默认 y=45，代码修正为 49.7，`vision_core.cpp:2024-2029,2056-2058`） | x 182..787, y 358..436 | 卡片整体下移约 18% 屏高时；上游仅在卡片 `pct.y∈[16,23]` 等条件下探测 |
| `laneCardBottom`（动态） | S1/S3 通用 | `x=card.x+2.0, w=max(12, card.w-4.0), y=clamp(card.y+14, card.y+card.h-13.0), h=min(...)` 两档（紧/松），底边内缩 1.2% | 随卡片检测结果 | 上游 `vision_core.cpp:2022-2047`；卡片 `CardBox.pct` 动态锚定（10.25"/12.3"、LHD/RHD、卡片移动都自适应）；**首选** |
| `laneSubCard` | S1（卡片下方独立车道条） | `x=card.x+2, w=card.w-4, y=cardBottom+0.5%, h≤11.5%` | 动态 | 上游 :2043-2046；卡片底边下方、需卡背景匹配 |
| `laneLower` | S1、S2（Amap 3D/示意路口卡底部） | `{9.5, 84.0, 31.5, 12.0}` | x 182..787, y 605..691 | 上游 `vision_core.h:45`；接近底部，注意 96% 上限 |
| `laneSubJunction`（动态） | S1（路口大字图下方车道条） | 以 `junc.box` 底边 `jBot+0.6%..`，`h≤12%`，x=`junc.x+1%..`，宽 `junc.w-2%`；`jBot≥86%` 时下探到 99.2% | 动态 | 上游 `vision_core.cpp:1998-2020`；先检 3D 路口图，底部车道条跟其底边 |
| `laneLowerMid` | S2/S3 回退（Baidu/分屏下部，**仅作初始搜索**） | `{9.5, 66.0, 31.5, 11.0}` | x 182..787, y 475..554 | 上游 `vision_core.h:46` 定义为 Baidu/分屏下部回退，但上游 `allowLane` 只对 Amap 启用（:2288-2289）→ 对 Baidu/Apple 未验证，M1-V 需单独抓样 |
| `laneDashboard` | S3、S4（CarPlay Dashboard 分屏 LHD） | `{65.0, 37.5, 32.0, 11.0}`；RHD 镜像 `{3.0, 37.5, 32.0, 11.0}` | x 1248..1862, y 270..349 | 上游 `vision_core.h:47` + `vision_core.cpp:1963-1996`；卡片块 `pct {62.5,1.5,37.0,48.0}`（px 1200..1910, y 10.8..356.4），纵向只在卡内 `±8/16 px` 探（防读到下方歌词行） |
| `laneSplitLeftCard` / `laneSplitRightCard`（**待标定占位**） | S3、S4（CarWith 分屏/浮窗） | 搜索包络建议：左卡 `{3, 24, 36, 16}`、右卡 `{61, 24, 36, 16}`、底部条 `{8, 80, 40, 12}` | 左 x58..749 y173..288；右 x1171..1862；底 x154..922 y576..662 | 无上游数据支持 CarWith 非全屏布局；M1-V 对 CarWith 实际分屏抓样后替换为精确 ROI，**标定前不启用** |
| `laneTopBanner`（**待标定占位**） | S1/S2（Apple Maps/Baidu 等全屏顶部横幅） | 搜索包络 `{20, 6, 60, 22}`，车道条可能在横幅下方 y 16–28% | 仅作标定参考，不上线 | 上游对 Baidu/Apple/Google 明确走原生 SOME/IP 不识别（:2283-2289）；CarWith 无原生车道，若需支持必须 M1-V 拍样自建 ROI/分类器 |

> **初始上线范围（诚实边界）**：M1-V 第一阶段只启用 **Amap（高德）风格** 已验证的 ROI（`laneCardBottom`/`laneUpper`/`laneUpperShifted`/`laneLower`/`laneSubJunction`/`laneDashboard` + 镜像）；CarWith 全屏 Amap 实际布局未必与 CarPlay Amap 完全一致（CarWith 是手机投屏协议），**M1-V 必须用 CarWith 实车截图核对/微调上述 ROI 后写入 `vision-config.json` 才可设 `enabledApps:['amap']`**；Baidu/Apple/分屏模板在各自拿到 ≥1 组实车标定样本前保持禁用。禁用 App 不输出车道（HUD 走 L2），不猜。

**状态自动判别（不新增协议依赖；图像 + 协议融合）**

1. **导航状态 `navActive`（优先协议）**：读 `nav.json` `active && !stale && actionCode∈{1,2}`（§4.1 同源）。图像交叉校验：`detectGuidanceHeader` / `detectGuidanceCard.valid`（上游 `vision_core.cpp:1177-1478,1568-1569`）存在导航卡则支持 `navActive=true`；两者冲突连续 ≥2 帧/1.5 s 时以协议为准（避免卡片动画/菜单误判），`stateConfidence` 降 0.2 并记录 `stateReason`。**不使用** `0x10026` 其它 module 位（未标定）推断布局。
2. **全屏/非全屏 `layout`（图像）**：
   - **分屏判定**（满足其一，连续 2 帧）：(a) CarPlay Dashboard 证据链：同侧 CarPlay Dock（`hasCarplayDock`，`vision_core.cpp:58-100`）+ 蓝地图徽章（`hasBlueMapBadge`，:173-188）+ 垂直缝 x≈61.8%（LHD 右边卡）/38.2%（RHD 左边卡）在中心 80% 高度上对比 `L1>50` 行占比 ≥75%（双亮卡回退：两侧亮度≥170 + 水平缝 y≈48.5–52.5% 对比 ≥22 占 3/5 行，:1196-1263）；该证据直接给出 `CardBox.dashboard=true, pct={62.5,1.5,37,48}` 或镜像。(b) 通用分屏缝检测（CarWith 应用内分屏/浮窗）：在 x∈[34,42]% 或 [58,66]%（或 y∈[44,56]%）扫描候选缝，要求缝两侧 4px 采样 `colorDistL1≥24` 的采样行/列占比 ≥60%，且左右/上下两块区域中位亮度差 ≥20 或纹理方差显著不同，并持续 2 帧（约 300–700 ms）→ `layout='split'`；同时记录缝位置 `seamX/seamY` 供 `laneSplit*` ROI 自动收缩。
   - **全屏判定**：不存在持续分屏缝，且导航卡/内容宽度 ≤44% 或地图区域占内容 ≥70% → `layout='full'`；CarWith 投影主屏/媒体全屏也归 `full`（配合 `navActive=false` 即 S2）。
   - **兜底**：无法判定布局时沿用上一状态最多 1500 ms（`stateHoldMs=1500`，类似上游 `laneDeadline` 桥接），超时清空 `layout='unknown'`、`active=false`，HUD 隐藏车道条切 L2；卡片/布局变化不刷新旧车道 TTL（`main.cpp:925-939` 防桥接刷 TTL 的思路）。
3. **四状态合成**：`state = (layout==='full' ? (navActive?'S1':'S2') : (navActive?'S3':'S4'))`；`layout==='unknown'` 时 `state=null`。状态切换需 2 帧确认，切换时 `lanes=[]` 重新获取（`laneEpoch++` 语义，客户端/自身清缓存）。
4. **非导航状态识别与显示规则（S2/S4，v2.1 已定：识别到有效车道要上 HUD，完整设计见 §3.4.5）**：
   - **抓帧与识别**：`display.hud && hudShowLanes && hudNonNavLanes` 时按 0.5–1 次/s 抓帧识别（非导航是一等显示功能，不再只是标定）；`display.hud=false` 时仅标定模式开启；
   - **上屏条件（全部满足才 `displayable=true`）**：`state∈{S2,S4}`、`active=true`、`confidence≥0.85`（导航中 0.65）、连续 **3 帧**结果一致（同 ROI/同车道签名）、`mapContext.ok=true`（地图底图/自车箭头/比例尺等上下文，§3.4.5）、车道条几何自检通过（2–8 条、水平等宽/基线一致/方向合法）、`age≤5000 ms`、`stale=false`，且 HUD 侧 `hudNonNavLanes` 开启、无让出/claim/告警；
   - **拒绝上屏（写 `rejectReason`，整层 HIDDEN）**：`not_map`（全屏播放器/媒体封面/歌词/列表/菜单/设置/主页/倒车影像等非地图画面）、`low_confidence`、`unstable`（<3 帧）、`no_lanes`、`geometry_reject`、`roi_rejected`、`layout_unknown`、`app_disabled`、`stale`（>5 s）、`capture_failed`；
   - **推荐高亮采纳**：非导航时**仅采纳"有高亮且高置信 + 地图上下文"的推荐**（`confidence≥0.90` 且高亮对比达到强高亮阈值），否则不画橙胶囊——降级为普通可选车道（`hi=false, highlightAdopted=false`，`displayable` 仍可为 true）；若车道本身低置信则隐藏；
   - 置信门槛提高细节：非导航额外要求 `perimeterMatch≥0.65`、`fgRatio∈[0.004,0.35]`、`arrowCount∈[2,8]`、`mapContext` 子分达标；`lanes.json` 增 `displayReason/rejectReason/stableFrames/mapContext/highlightAdopted` 字段（见下表）。

**ROI 自动搜索与抗误识别（移植上游已验证的像素启发式，按状态选择候选顺序）**

- 候选顺序：**S1/S2**：`laneSubJunction`（先跑路口图检测）→ `laneCardBottom` 二档 → `laneSubCard` → 卡片下移特判 `laneUpperShifted` → `laneSubJunction wide` → `laneUpper` → `laneLower` → `laneLowerMid`（仅标定启用 App）。**S3/S4**：`laneDashboard` 主 ROI（卡内 ±8/16 px 纵探）→ 分屏 `laneCardBottom` → 标定启用的 `laneSplit*` 模板；对 Dashboard 还做"音量弹窗遮挡时以已确认卡片再验证"（`vision_core.cpp:2241-2251`）。
- 候选 ROI 必须通过：① 卡片背景一致性（外围 2px 采样中位色、`perimeterMatch≥58%` 深卡 luma≤62 / 亮卡 luma≥176；Dashboard 允许局部背景与半透明纹理，`vision_core.cpp:268-415`）；② 顶部向下行中值防跨入媒体/歌词卡（连续 4 行离开卡片背景即截断，`validRows≥18`，:326-352）；③ 前景定义（深卡色差 L1；亮卡亮度降落；Dashboard 列参考）→ 从边界 flood-fill 背景，前景 = 非背景；④ 剔除横向 rim/分隔行（前景最长连续 >32% ROI 宽记 rim；>30% 前景行被剔则判文字/菜单拒绝，:480-504）；⑤ 前景包围盒居中（`|fgCenterX-roiCenterX| ≤ max(72px, roiW*22%)`）、`fgRatio∈[0.25%,55%]`、彩色像素 ≤1/6（抗彩色 POI/封面）、亮前景 ≥20（:506-548）；⑥ 列投影切 1–8 个箭头 span + 分隔线 span + 文字标签 span 的几何校验（箭头须有底部窄茎/箭头头/上尖/斜线/回折钩等；拒绝 T 形文字、方形中文标签、孤立限速圆盘，:550-726）；⑦ `classifyLaneSpans` 分类方向/亮暗（`:1572-1847`）；⑧ `isValidLaneCutout` 护栏（拒彩色/大实心白/过宽，:1849-1895）。
- **媒体封面/歌词/文字抗误识别**：封面为方形高彩色/大面积实白/无居中车道排布，被 ①③⑤⑥⑧ 拒绝；歌词/歌名是左对齐文字，被 ⑤ 居中 + ⑥ T 形/方形标签拒绝；Dashboard 下部歌词行由"卡内 ±16px 纵向限制"（`vision_core.cpp:1971-1977`）隔离；**禁止**把整屏宽搜索放到非导航媒体页；S2/S4 在非导航 L-lane 采样与标定时运行，**没有导航指令可交叉验证**，因此额外叠加 §3.4.5 的地图上下文（`mapContext`）、3 帧一致、更高置信门槛（0.85）、几何自检与高亮采纳规则，任一不过即 `rejectReason` 并拒显（整层 HIDDEN）。
- **2 帧确认/桥接/指纹**：沿用上游 `VisionPipeline`：命中需 2 帧；缺失 2 帧才清；已确认行在一帧内缺失/动画中间态时桥接 ≤1500 ms（`laneHeld=true`，`main.cpp:929-939`）；像素指纹不变（采样 16px 网格，`main.cpp:43-65`）跳过重算；帧/阶段变化时抓帧更快（150/350 ms），静态 700 ms，非导航/无卡片 700–3000 ms。

**标定与配置（`vision-config.json` + 标定模式）**

- 默认 ROI 表：`payload/vision/lane_rois.json`（只读默认，归一化百分比 + `enabledApps` + 每 ROI `states`/`priority`/`mirror`）；用户/实车覆盖：`/var/opt/carwith/vision-config.json`（`reloadConfigIfChanged` 按 mtime 热加载，非法值拒绝并保留上一版）。
- 标定模式（参考上游 `cockpit_vision_web.js`）：① 只有 `display.hud=false`（或用户显式进入标定）时开启；② 抓帧并生成 640×240 RGB 预览 `/run/carwith/vision-preview.rgb`（标定时 1 s/次，普通 4 s/次），提供本地页面（热点 IP + 随机会话 token + TTL，结束即销毁 socket/停止预览）叠加 ROI 框与实时 `detected.card/lane/junction` 检测框；拖动/缩放（百分比 0.1 精度、w/h≥4）保存到 `vision-config.json`；③ 支持"恢复默认/结束标定"；④ 安全：只在车机热点接口绑定、token 鉴权、不暴露公网、不记录原始帧；⑤ 标定产出 4 状态各 ≥1 张实车截图与 ROI 数值，写入 `docs` 附录或发布说明。
- 额外自动标定启发式（减少手工）：对目标状态先跑候选顺序；若卡片锚定失败，可在"底部居中条带"搜索包络（全屏卡 `x∈[9,42]%`，分屏卡 `x∈[60,98]%` 或镜像）按列投影找"2–8 个等距竖直亮前景 span + 分隔线"作为 lane 条候选，再回填 ROI；必须通过完整抗误判护栏才接受，绝不把搜索包络直接当 ROI 上线。

**`/run/carwith/lanes.json` 输出契约（v2；`carwith-vision` 写，`carwith-hud` 读；完整示例见 §5.3）**

| 字段 | 类型 | 必需 | 说明 |
|---|---|---|---|
| `version` | int | 是 | `2` |
| `source` | string | 是 | 当前 `"vision"`（保留 `"carwith"` 协议源） |
| `timestamp` | epoch ms | 是 | 本次识别结果采样/确认时间（wall clock） |
| `updatedAt` | epoch ms | 是 | 文件写入时间（心跳/状态变化均更新） |
| `active` | bool | 是 | 是否识别到通过护栏与几何自检的车道行（`no_lanes`/低置信/几何失败时为 false；非导航下成功识别时为 true，是否上屏由 `displayable` 决定） |
| `state` | `"S1"\|"S2"\|"S3"\|"S4"\|null` | 是 | 四状态；`null` 表示布局未知（`layout_unknown`） |
| `stateConfidence` | 0..1 | 是 | 状态判定置信 |
| `layout` | `"full"\|"split"\|"unknown"` | 是 | 全屏/非全屏 |
| `navActive` | bool | 是 | 协议导航状态（图交叉校验） |
| `displayable` | bool | 是 | **v2.1**：`active && displayReason≠"" && stateConfidence≥0.80 && confidence≥confidenceThreshold && stableFrames≥required && stale===false`；导航状态 `S1/S3` 还需 `navActive===true && state∈{S1,S3}`（required 帧=2、阈值 0.65）；非导航 `S2/S4` 还需 `navActive===false && mapContext.ok===true && quality.geometryOk===true`（required 帧=3、阈值 0.85）。**S1/S2/S3/S4 满足各自条件时均可为 true**；HUD 只在 `displayable===true` 时展示车道（导航 L1/L1h 或非导航 L-lane/L-laneh） |
| `displayReason` | string | 是 | `displayable=true` 时：`nav_lane`（S1/S3）或 `non_nav_lane`（S2/S4）；`displayable=false` 时为 `""` |
| `rejectReason` | string | 是 | `""`（成功）或 `no_lanes` / `low_confidence` / `not_map` / `unstable` / `geometry_reject` / `layout_unknown` / `roi_rejected` / `app_disabled` / `stale` / `capture_failed` / `grabber_missing` / `nav_state_mismatch`（互斥/首个命中优先） |
| `highlightAdopted` | bool | 是 | 是否采纳推荐高亮：导航 `S1/S3` 按 `hi`；非导航 `S2/S4` 仅 `confidence≥0.90 && mapContext.ok && highlightContrast≥阈值` 时为 true，否则 false（且 `lanes[].hi` 全部降级为 false，仅画普通车道） |
| `stableFrames` | int | 是 | 连续一致帧数（同 ROI/同车道签名）；导航确认阈值 2、非导航 3 |
| `mapContext` | object | 是 | `{ok, mapPalette, blueArrow, scaleBar, edgeDensity, photoScore, menuScore, letterbox}`（S2/S4 必须 `ok=true`；S1/S3 记为 true/诊断值） |
| `confidenceThreshold` | number | 是 | 当前状态门槛（S1/S3=0.65；S2/S4=0.85） |
| `app` / `side` | `"amap"\|"baidu"\|"apple"\|"unknown"` / `"LHD"\|"RHD"\|"unknown"` | 是 | 应用与转向侧（RHD 模板镜像） |
| `roi` | `{name,x,y,w,h}` (%) 或 null | 是 | 实际命中的 ROI（归一化） |
| `lanes` | array 1..8（非导航 2..8） | 是 | 每项 `{hi, follows[], others[], info, glyphX?, glyphW?}`；方向归一化到 §3.4.3 枚举；`info∈NONE\|BLOCKED\|ELLIPSIS`；非导航 `hi` 仅在 `highlightAdopted=true` 时可为 true |
| `recommendedLaneIndex` | int 或 null | 否 | 可选推荐索引（来自提供方）；非导航同样受 `highlightAdopted` 规则约束 |
| `confidence` | 0..1 | 是 | 识别综合置信（背景/几何/稳定帧/地图上下文/与状态一致性） |
| `quality` | object | 是 | `{perimeterMatch, fgRatio, arrowCount, brightRatio, frameStable, geometryOk, cellWCV, baselineDev, highlightContrast}` 诊断 |
| `frame` | object | 是 | `{w,h,format,seq,captureMs}` 诊断（M1-V 对齐尺寸/耗时） |
| `stale` / `ageMs` | bool / int | 是 | 写入时判定：`age = now - timestamp`；`stale = age > 5000 ms`（v2.1 统一源 stale=5 s；HUD 侧导航接受 ≤3000 ms、非导航 ≤5000 ms，见 §3.4.5；age>1500 ms 不主动重绘/置信衰减） |
| `reason` | string | 是 | 兼容旧字段：等同 `rejectReason`（成功为空串） |

**新鲜度与降级（v2.1）**：`carwith-vision` 活跃期每帧/≥3 s 心跳写 `updatedAt`；`hud_nav` 读取条件：`version>=1`、`displayable===true`、`active===true`、`stale===false`；`now - timestamp` 门槛按状态：**导航 S1/S3 ≤3000 ms；非导航 S2/S4 ≤5000 ms**（超过 1500 ms 不主动重绘/置信衰减；超过对应门槛或文件缺失/JSON 坏 → 该车道不可用：导航隐藏车道条切 L2/L2h、非导航 HIDDEN 或进入 5 s 导航结束保留期规则）；源 `stale` 统一按 5000 ms 写入；**车道更新永不延长 `nav.json` 的 6 s stale**；失败/低置信/非地图一律不显示部分或猜测车道；capture 失败按 3/10/30/60 s 退避写 `rejectReason`。若未来协议源 `source:'carwith'` 出现，同样按此契约/阈值消费，优先级：`lanes.json`（若新鲜且有效）> `nav.json.lanes`（需 `laneTimestamp` 新鲜；当前无）。

#### 3.4.1 数据、来源与位置（v2 改写）

- **数据来源**：只接受带来源/状态的显式车道数据：`/run/carwith/lanes.json`（首选，`source:'vision'|'carwith'`，字段见 §3.4.0/§5.3）或 `nav.json.lanes`（仅当未来协议提供 `laneTimestamp` 且新鲜）。**不再**把"当前完全拿不到"当默认前提；v2 默认按"视觉服务失败 → 无车道 → L2/L2h"降级。
- **位置**（全高 L1 右列底部）：`main` 局部 `y=160..210`（世界 `y=300..350`），高 50，最大宽 240（6 格×40），水平居中于右列（局部 `x=14..254`，中心 134）；6 格之外留白。优先级：车道条在主列底部，不挤占横幅；`then` 在左上，不在右列。
- **半屏 L1h 位置**：`main` 局部 `y=112..162`，5 格×34=170 宽，居中局部 `x=19..189`（世界 x 459..629），格高 50；与图标/距离/文案/进度条同一 208×170 矩形（§3.2）。
- **无有效车道时（v2.1）**：导航中隐藏整条（含分隔线/省略点），走 L2（全高）或 L2h（半屏）；非导航下整层 HIDDEN（无 L-lane）；出现/消失/状态切换时整层重绘一次，无位移补间；`lanes` 在过渡窗口内缺失不保留旧行（只允许 vision 自身 1500 ms 桥接并标记 `laneHeld`；HUD 硬门槛导航 3000 ms、非导航 5000 ms，导航结束保留 ≤5000 ms 见 §3.4.5）。
- **非导航位置（v2.1 新增）**：不再沿用 L1 的 `main` 底部 y=300..350；L-lane 在右列居中（`main` 内行中心世界 `(542,260)`，格 44×54、最多 6 格）；L-laneh 在 `main_h` 居中（局部 y=60..110，格 34×50、最多 5 格），均无标题/横幅/距离/`then`/转向图标，详见 §3.4.5。

#### 3.4.2 车道窗口与格位

- 每格基准：全高 `CELL_W=40, CELL_H=50`，`LANES_MAX=6`；半屏 L1h `CELL_W=34, CELL_H=50`，`LANES_MAX=5`；间距含分隔线（相邻边相贴，分隔线画在两格边界）；实际格宽 `min(CELL_W, availW/n)`（预留省略点边条）。
- `n ≤ LANES_MAX`：全部显示，居中。
- `n > LANES_MAX`（视觉源最多 8 条）：取 `W=LANES_MAX` 的窗口：若高亮车道（`recommended/hi`）跨度 < W，窗口中心 = 最左与最右高亮的中点；否则中心 = 第一个高亮（或全部高亮的均值）；`from = clamp(round(mid - (W-1)/2), 0, n-W)`；`from>0` 左侧画省略点，`from+W<n` 右侧画省略点（3 个 `r=2` 点，`#8EA6BF` 65%，置于格宽内或外侧 6px 边条）。Cockpit+ 的 `laneWindow` 算法可参考（`redline-hud-nav.js:392-405`）。
- 无任何高亮时：窗口取正中间 `from = round((n-W)/2)`。
- 视觉源每条车道只能来自 `lanes.json` 的 `follows/others/hi/info`；`glyphX/glyphW` 只作诊断/离线对照，不直接贴 cutout（我们用向量重绘，见 §3.4.3）。

#### 3.4.3 每车道方向类型与映射

> **协议现实**：CarWith 0x10030 无车道字段；以下为内容类别/视觉源可映射的归一化方向枚举（设计目标），不是当前 CarWith 可取值域。视觉源若输出 Cockpit+ 的 `follows/others` 枚举（`STRAIGHT_ON, SLIGHT_LEFT, LEFT, HARD_LEFT, SHARP_LEFT, UTURN_LEFT, SLIGHT_RIGHT, RIGHT, HARD_RIGHT, SHARP_RIGHT, UTURN_RIGHT`，`redline-hud-nav.js:354-372`、`hud_nav_renderer.js:34-38`），按此表归一；其它枚举（`BUS/可变/公交专用`）**仅在提供方确有该字段时**才画，否则不出现在界面。

| 归一化方向 | 箭头几何（40×50 格内，主干宽约 5.5–6px 见 §3.5） | 说明 |
|---|---|---|
| `straight` | 竖干 `(20,44)→(20,12)` + 头上尖 `(20,5)` 底宽 12 | 来自 `STRAIGHT_ON` |
| `slight_left` | `(20,44)→(20,30)→(11,13)` + 斜头 | `SLIGHT_LEFT` |
| `left` | `(20,44)→(20,24)→(9,24)` + 左头 | `LEFT` |
| `sharp_left` | `(20,44)→(20,24)→(11,34)` + 左下头 | `HARD_LEFT/SHARP_LEFT` |
| `uturn_left` | `(25,44)→(25,18)` 半圆到 `(15,18)` 下行至 `(15,32)` + 下头 | `UTURN_LEFT` |
| `slight_right/right/sharp_right/uturn_right` | 镜像 | 右侧枚举 |
| `straight+left` 等组合箭头 | 共享一个竖干，主方向（`follows`）画粗/亮，另一方向（`others`）略细/暗；支路从 `y=18..24` 分出到 45° 或 90°（参考 Cockpit+ 组合车道 `laneGlyphSpec` 上移分支） | `follows` 一个 + `others` 一个/多个时 |
| `blocked`（不可用） | 箭头仍按方向画但 35% 亮度 + 橙色虚线胶囊/斜杠标记 | `info=BLOCKED` |
| `ellipsis`（截断车道） | 3 个圆点横排（`r=2.2`，中心间距 7，`#8EA6BF` 65%） | `info=ELLIPSIS` 或窗口截断占位 |
| `bus` / `variable`（公交/可变） | 设计预留：顶部小字"公交"/菱形符号 + 细虚线车道边；**无数据不启用** | 提供方显式给出才画 |
| 未知/`NONE` | 不画箭头，只画空槽位与分隔线（不猜方向） | 兜底 |

#### 3.4.4 三种状态（推荐 / 可选 / 不可用）

| 状态 | 判定（归一化后） | 箭头 | 格框/底 | 透明度 |
|---|---|---|---|---|
| **推荐** | `recommended/hi=true` 且未 blocked | 主方向 `C_WHITE` 粗箭头（画布 6px，箭头顶橙 `#FF9A4A` 或整箭头白 + 橙框，本稿统一：**箭头白、头部橙**，与主图标一致）；组合里 `others` 用 `C_BLUE` 正常亮度 | 圆角胶囊 `36×48` 内缩 2px、半径 10、**3px `#FF9A4A` 描边** + `#FF9A4A` 12% 填充 | 100% |
| **可选** | `hi=false`、未 blocked、有方向 | 主方向 `#8EA6BF`（100%）、组合其它方向 `#8EA6BF` 65%、线宽 5 或同 6 | 无框、无填充 | 100%（蓝灰本身已弱于白） |
| **不可用** | `info==BLOCKED`（或提供方显式 blocked） | 同方向几何但 `#8EA6BF` 35%、线宽 4.5 | 胶囊虚线（2px 线宽、dash 4/gap 4、`#8EA6BF` 35%）+ 一条 2px 斜线（从格左上到右下，35%） | 35% |
| 分隔线 | 相邻格之间 | 2px 竖线 `#8EA6BF` 40%，从格顶 y=164 到格底 y=206（内缩 6px） | 无 | 40% |

- 推荐车道若为 `follows + others` 组合：仅在推荐格内把主方向画白/橙，其余方向 `C_BLUE` 亮（不降 65%，保持可读）；参考 Cockpit+ `otherCol` 提亮（`hud_nav_renderer.js:154-157, 181-185`）。
- 高亮选择（若 `lanes.recommended` 未给但提供方有 `recommendedCarPositionLaneIndex`，如 Cockpit+ `nav_tracker.js:524-529`）：取该索引车道提升为推荐。

#### 3.4.5 非导航状态车道显示（L-lane / L-laneh，v2.1 新增，决策 D2）

> **决策 D2（2026-12-31，已定）**：非导航状态（S2 全屏 / S4 非全屏）识别到有效车道**要上 HUD**，推翻 v2 中"S2/S4 `displayable=false` 不展示"的推荐。因为非导航没有转向指令做交叉验证，必须叠加更严格的**地图上下文 + 高置信 + 连续 3 帧 + 几何自检 + 高亮采纳规则**；任一不满足即 `rejectReason` 拒显（整层 HIDDEN，不显示部分/猜测车道）。

**A. 显示/拒显条件（HUD 侧与视觉侧双门控，全部满足才显示 L-lane/L-laneh）**

| 条件 | 要求 | 来源/字段 | 不满足时 |
|---|---|---|---|
| 总开关 | `display.hud===true`、`display.hudShowLanes!==false`、`display.hudNonNavLanes!==false` | `display.json`（新增 `hudNonNavLanes` 默认 true） | HIDDEN `disabled`/`non_nav_disabled` |
| 让出/冲突 | 无原厂引导/弹窗/panel fallback、无其它 claim、`target hud` 可用、非 quarantine、非 WAIT 锁槽 | §2.4/§4.1 | HIDDEN（让出） |
| 协议状态 | `navActive===false`（非导航：`nav===null` 或 `active!==true` 或 `stale===true` 或 `actionCode===3`） | `nav.json` | 转导航布局（§4.1） |
| 四状态 | `state∈{S2,S4}` 且 `layout` 与状态一致（S2=full、S4=split）、`stateConfidence≥0.80` | `lanes.json` | `layout_unknown`/拒显 |
| 识别有效 | `active===true`、`displayable===true`、`rejectReason===""`、`displayReason==="non_nav_lane"` | `lanes.json` | 对应 rejectReason，HIDDEN |
| 置信度 | **`confidence≥0.85`**（导航 S1/S3 为 0.65）；且过 §3.4.0 八项像素/几何护栏 | `lanes.json.confidence` | `low_confidence` |
| 稳定性 | 连续 **3 帧**结果一致（同 ROI、同车道数、同 `follows/others` 签名；约需 0.7–2.1 s，采样 0.5–1 次/s）；掉一帧不重置（vision 1.5 s 桥接），连续 2 帧缺失/不一致才清 | `stableFrames≥3`、`quality.frameStable` | `unstable` |
| 地图上下文 | `mapContext.ok===true`（§B，必须能证明当前是地图画面，不是播放器/封面/列表/菜单/倒车） | `lanes.json.mapContext` | `not_map` |
| 车道几何自检 | `geometryOk===true`（§C）：2–8 条、水平等宽基线一致、方向合法、分隔线/箭头结构合规 | `quality.geometryOk` | `geometry_reject` |
| 新鲜度 | `stale===false` 且 `now - timestamp ≤ 5000 ms`（非导航硬门槛 5 s）；`age>1500 ms` 不主动重绘/置信衰减 | `lanes.json.timestamp/stale` | `stale` → HIDDEN |
| 布局 | `layout==='full'` → L-lane；`layout==='split'` → L-laneh（半屏 profile 时用 L-laneh） | `lanes.json.layout` + `display.hudProfile` | — |

**明确不上 HUD 的情况（拒显清单）**：
1. **未识别/无车道行**（`no_lanes`）：画面是地图但没有车道条，或只识别到 1 条（非导航要求 `laneCount≥2`）。
2. **低置信度**（`low_confidence`：<0.85），或连续稳定帧不足 3 帧（`unstable`，含仅 1–2 帧、刚切屏/动画中）。
3. **不是地图画面**（`not_map`）：全屏播放器/音乐封面/歌词、媒体列表/歌单、CarPlay 主页 App 网格、设置页/菜单、通话/通知弹层、倒车影像/360 环视、纯色/黑屏/开机动画、全屏视频通话等；S4 中仅媒体卡无水印地图、或分屏两侧均非地图。
4. **地图上下文不足**（`not_map`）：有地图底图但没有可验证的自车位置/比例尺等地图元素（`mapContext.ok=false`，防渐变背景+文字箭头误判）。
5. **几何自检失败**（`geometry_reject`）：非水平/不等宽/基线错位/箭头方向字段非法/分隔线异常/疑似文字或 UI 图标。
6. **过期**（`stale`：>5 s 无新识别）或捕获失败（`capture_failed`/`grabber_missing`）。
7. **高亮未达采纳门槛**：不隐藏（仍显示普通车道），但不得画推荐橙胶囊（§D）。
8. **倒车/菜单页**：除图像 `not_map` 判别外，若未来可获得档位/界面状态信号可作为额外否决位（当前不依赖未验证信号）；倒车影像/菜单画面按 `not_map`/几何失败拒显。

**B. 地图上下文判别（`mapContext`，在 `carwith-vision` 内实现；阈值 M1-V 标定后可调）**

对整帧降采样到 `96×36` 统计（ROI 外区域权重 70%，ROI 内背景 30%），输出下列子分与 `ok`：

| 子项 | 可实现判别要点 | 反例（应拒绝） |
|---|---|---|
| `mapPalette`（底图配色） | 地图典型底色（浅灰/暖白/米色/浅蓝水域/浅绿公园/夜间深灰蓝），大块连续低纹理区域；主色数 3–6 类、非照片型高频色彩；对非导航要求低饱和像素占比 ≥55%，照片/封面高饱和或大面积纯黑/纯白降低该分 | 专辑封面/照片/视频（高饱和+高频彩色）、纯黑/纯色屏、渐变壁纸 |
| `roadNetwork`（道路/边界结构） | 中尺度（96×36）边缘密度在 `[0.03, 0.28]`，存在细长浅色/白色线条连成路网/路口；车道条附近有连续底图纹理（非纯卡片或纯照片） | 播放器控制条、封面方形边缘（单一大方框）、菜单分割线（整行等宽） |
| `blueArrow`（自车/定位标记） | 检测蓝色（RGB：b 高且 b-r≥35, b-g≥15）小连通域，面积占全帧 `0.02%–1.2%`、长宽比 0.6–1.8、位于地图区域中心附近（画面中下 1/3 或分屏地图块中心区），外缘带白色/亮色环或尖角 | 封面/UI 中的蓝色按钮、蓝色文字、纯蓝背景 |
| `scaleBar`（比例尺/地图控件） | 地图角落（左下/右下/左上 15%×12% 区）存在短水平亮线段 + 邻近小文字块/刻度（高对比低饱和，长约 3–15% 宽，厚 1–3px），或圆形定位/指南针小图标；不依赖 OCR | 播放进度条（通常更宽）、列表分隔线 |
| `photoScore`（照片/封面分） | 大面积高饱和（HSV S>0.35 占比）/高色彩方差、方形大块（封面）占屏 ≥25%、粘连人脸/纹理高频 → 分高则拒 | 全屏音乐封面、视频画面、视频通话 |
| `menuScore`（列表/菜单分） | 整屏深/浅单色底 + 多行左对齐文字（>5 行高亮笔画行）、行间距均匀；或 4×N 应用图标网格 → 分高则拒 | 设置页、音乐列表、主页 App 网格、通知页 |
| `letterbox`（信箱/黑边） | 上下或左右连续纯黑/纯色边带合计 >25% 画面（视频播放/倒车画面常见） | 全屏视频、倒车影像 |

- `mapContext.ok = (mapPalette ≥ TP) && (roadNetwork ∈ [TE0,TE1]) && (blueArrow ≥ TB || scaleBar ≥ TS) && photoScore ≤ TPmax && menuScore ≤ TMmax && !letterbox`；默认起点：`TP=0.55, TE0=0.03, TE1=0.28, TB=1（检出）, TS=1（检出）, TPmax=0.35, TMmax=0.45`（M1-V 用实车正/负样本校准并在 `vision-config.json` 固化；**没有阈值实拍前不得上线非导航显示**）。
- 以上全部是图像轻量统计（96×36 降采样 + 小连通域），不引入 ML/OCR；与现有 ROI 识别同一 C++ 核心。

**C. 车道条带几何自检（`geometryOk`，非导航强制；导航中沿用上游护栏）**

1. **水平排列**：`arrowCount∈[2,8]`；所有箭头 span 的底部/顶部 y 坐标来自同一水平基线带；车道行包围盒 `rowW/rowH ∈ [2.2, 8.0]`。
2. **单格尺寸与等宽**：每格宽 `w_i`（相邻分隔线中心距或箭头中心距）满足 `w_i / laneH ∈ [0.55, 1.15]`（典型 40/50=0.8、44/54≈0.81）；等宽性 `max(w_i)/min(w_i) ≤ 1.35`；相邻中心距 `max(pitch_i)/min(pitch_i) ≤ 1.25`；`laneH ∈ [0.045H, 0.16H]`（720p 约 32–115 px，默认候选 50±10 px）。
3. **基线一致**：各箭头 `|top_i - median(top)| ≤ 0.12*laneH` 且 `|bottom_i - median(bottom)| ≤ 0.12*laneH`；分隔线竖直、宽度 ≤3 px、高度 ≥0.65*laneH、间距与格宽一致。
4. **方向合法性**：每个 span 必须分类为 §3.4.3 的合法枚举或 `NONE`；非导航要求 ≥2 个方向识别成功、未知/`NONE` 比例 ≤1/4、禁止出现彩色图标/非中性色笔画（沿用 `isValidLaneCutout` 彩色占比 ≤35% 等护栏）；箭头尖/干/斜线结构须通过上游形态判定（`vision_core.cpp:587-726,1572-1847`），T 形文字/方形标签/圆盘一律拒。
5. **背景一致**：卡片/地图底背景均匀度 `perimeterMatch≥0.65`（非导航高于导航 0.58）；前景比例 `fgRatio∈[0.004,0.35]`；亮前景像素下限 ≥20（非导航 ≥30）；橙色推荐胶囊等彩色元素不参与方向判定，由亮像素对比单独评估。
6. **与地图共存**：ROI 外必须有地图上下文（§B）；若 ROI 周围是纯色卡片/播放器背景，`mapContext.ok` 失败 → 拒显。

**D. 非导航推荐高亮采纳规则（`highlightAdopted`）**

- **仅采纳"有高亮且高置信 + 地图上下文"的推荐**：`highlightAdopted = anyHi && confidence ≥ 0.90 && mapContext.ok && highlightContrast ≥ 1.6 && brightPixelRatio ≥ 0.55`（`highlightContrast` = 推荐格主方向亮像素均值 / 非推荐格均值；`brightPixelRatio` = 推荐格亮像素占主方向墨量比例，来自 `classifyLaneSpans` 的 `hi` 判定细节）。
- 采纳时：`lanes[i].hi=true` 的格按 §3.4.4 推荐样式（白箭头 + 橙头 + 橙胶囊描边/12% 填充），窗口跟随高亮；`lanes.json.highlightAdopted=true`。
- 未达采纳门槛（有高亮但 confidence 0.85–0.90 或对比不足）：**降级为普通车道**：强制全部 `hi=false`、`highlightAdopted=false`，只画 `#8EA6BF` 可选箭头/无橙胶囊，仍可显示（`displayable=true`，`displayReason='non_nav_lane'`）；不得把弱高亮当推荐。
- 没有高亮：全部按可选灰箭头显示；若 `lanes` 为空则 `no_lanes` 隐藏。`recommendedLaneIndex` 在非导航同样只在 `highlightAdopted=true` 时生效。

**E. 显示形态 L-lane（全高）/ L-laneh（半屏）——仅车道条**

| 布局 | 触发 | 层/矩形 | 车道行几何 | 格尺寸/最大格数 | 标题/其它元素 |
|---|---|---|---|---|---|
| **L-lane（L4，全高）** | 非导航 S2/S4，`profile=full`，非导航条件满足 | 复用 `main` 层 `(408,140,268,240)`；`banner`/`then` 不建/`visible:false`；z=21 | 右列水平居中、垂直居中：行中心世界 `(542,260)`（局部 `(134,120)`）；6 格总宽 264 → 世界 x `410..674`、局部 x `2..266`；4 格总宽 176 → 世界 x `454..630`（局部 x `46..222`）；行 y 局部 `93..147`（世界 `233..287`）；**不沿用导航 L1 时 y=300..350 的底部位置，改为右列居中**，视觉均衡且不碰左下保留区 | 每格 **44×54**，最多 **6 格**（`LANES_MAX_LANE=6`）；无间距（分隔线在边界）；格内箭头主描边 6.5px、次 5.5px、箭头底宽 13 长 16；推荐胶囊 40×52 内缩 2px、圆角 11、3px 橙描边 + 12% 填充；省略点同 §3.4.2 | 无转向图标、无距离、无单位、无动作文案、无进度条、无 `then`、无横幅、**无"车道"标题文字**（避免误导/噪声）；仅车道箭头 + 可选推荐高亮 + 截断省略点 |
| **L-laneh（L4h，半屏）** | 非导航 S2/S4，`profile=half`（或 `layout=split` 在 half 下），非导航条件满足 | 复用固定层 `main_h` `(440,212,208,170)`；`banner`/`then` 不存在 | 在 `main_h` 内水平/垂直居中：5 格总宽 170 → 局部 x `19..189`（世界 `459..629`），行局部 y `60..110`（世界 `272..322`），行中心局部 `(104,85)` / 世界 `(544,297)`；不占据 header 槽，不画任何文字 | 每格 **34×50**，最多 **5 格**（与 L1h 车道一致，不放大以免超出 208 宽）；推荐胶囊 30×46；箭头按 34×50 格内几何 | 同 L-lane：仅车道条，无标题/图标/横幅/距离；轨道超 5 格取跟随高亮的 5 格窗口 + 省略点 |

- **样式**：与 §3.4.4 完全一致（推荐 = 白箭头+橙头+橙胶囊；可选 = `#8EA6BF`；不可用 `BLOCKED` = 35% + 虚线胶囊 + 斜线；分隔线 2px `#8EA6BF` 40%；截断省略点 3 个 `r=2`）；不画背景卡/半透明底。
- **为什么居中右列而非沿用原位**：非导航时无图标/距离/进度条，若仍放在 y=300..350 会显得偏下且上方大片空白；居中于右列（世界中心 y=260）与全高 L1 右列视觉重心一致，且完全不进入左下 `x≤404,y≥202` 保留区；半屏同理在 `main_h` 中心。若 M1-H 实拍显示该位置与 HUD 投影/视野不协调，只改 `hudViewport`/层偏移常量，不改逻辑。

**F. 导航 ↔ 非导航切换规则（防抖与过渡）**

1. **非导航 → 导航**：`nav.json` 进入导航（`active===true && !stale && actionCode∈{1,2}`）且连续 2 次轮询确认（≤250 ms）→ 下一轮询按导航布局切换：`lanes.json` 已为 S1/S3 且新鲜有效（≤3 s）→ L1/L1h；否则 L2/L2h（转向/距离/横幅先出，不等视觉）；**不保留 L-lane 残影**；整层重绘/重建一次，无淡入补间（cluster-render 层显隐自身 250 ms 淡入）。若在确认窗口内 nav 又消失则保持原 L-lane。
2. **导航 → 非导航（结束）**：
   - 触发：`nav.json` `active!==true`/`stale===true`/`actionCode===3`/文件消失，连续 2 次轮询确认；记 `navInactiveSince=now`。
   - **保留策略**：若结束前正在显示有效车道行（L1/L1h 或已持有最新有效 lanes），且 `display.hudNonNavLanes` 开、`lanes.json` 年龄 ≤5000 ms、无明确拒绝原因 → 切换到 **L-lane/L-laneh**（同一车道行，无转向/横幅/距离），进入 **导航结束保留期 `navEndHoldMs=5000 ms`**（`hud.json.displayReason='nav_end_hold'`，`holdRemainingMs` 递减）；保留期内 vision 每次刷新若 `displayable=true`（S2/S4 非导航）→ 转为正常非导航显示（`displayReason='non_nav_lane'`），不再受 5 s 起点限制（只要每帧新鲜 ≤5 s 持续显示）；若 vision 写明确拒绝（`not_map`/`low_confidence`/`no_lanes`/`geometry_reject`/`roi_rejected`/`app_disabled`）或 `stale` → **下一次轮询立即清空 HIDDEN，不硬等 5 s**；保留期满 5 s 仍无新鲜非导航结果 → HIDDEN 清空。若结束前是 L2/L2h（无有效车道行）→ 无行可保留，直接 HIDDEN（除非同一轮询已有新鲜非导航 `displayable`）。
   - 重新进入导航 → 取消保留期，按导航布局切换。
   - **过渡防抖**：导航启停均需连续 2 次轮询（100–125 ms 间隔，≤250 ms）确认；`navState` 抖动（如 1 轮询内 action/active 抖动）不触发切换；`lanes.json` 在保留期内的状态从 S1/S3→S2/S4 变化本身不触发清空，只由 `displayable/rejectReason/新鲜度` 决定；布局只在 L-lane↔L2/L1 等实际类别变化时整层重绘/建层，不做逐帧补间。

**G. 刷新与新鲜度（非导航）**

| 项 | 规则 |
|---|---|
| 视觉采样 | 非导航候选（S2/S4 且 `display.hud && hudShowLanes && hudNonNavLanes`）0.5–1 次/s（350–700 ms）；地图画面无变化时指纹跳过识别、降到 0.25–0.5 次/s；非地图画面可降到 1 s 但仍需在 5 s 内给出拒绝/重新确认 |
| 源 stale | `carwith-vision` 写 `stale = (now - timestamp) > 5000 ms`；无有效结果时也写 `rejectReason` 与 `active=false`，`displayable=false` |
| HUD 接受门槛 | 非导航：`displayable && active && !stale && age≤5000 ms`；导航：`age≤3000 ms`；>1500 ms 不主动重绘/置信衰减（不隐藏，遵循 §3.7 源数据懒更新） |
| 清空时机 | 任一明确拒绝/低置信/非地图/几何失败 **下一次轮询（≤125 ms）立即清空**；过期/停更：非导航 >5 s 隐藏（保留期同时受 navEndHold 5 s 限制，取较早者）；导航 >3 s 隐藏车道条切 L2（nav 本身 6 s stale/7 s failsafe 处理隐藏转向） |
| 导航结束保留 | 从 `navInactiveSince` 起 **最多 5 s**（`navEndHoldMs=5000`）；期间任何新鲜非导航 `displayable` 可续命；明确拒绝立即终止；配置 `hudNonNavLanes=false` 时保留期不启用（结束即 HIDDEN） |
| 导航结束→非导航 `lanes.json` 保留/刷新 | 保留的是 HUD 侧最后有效车道行（显示用），不伪造 `lanes.json`；vision 对相同画面切换 navActive=false 后重新输出 S2/S4（3 帧确认约 0.7–2.1 s），此期间 HUD 保留旧行；若画面已切到媒体/播放器，vision 下一采样给 `not_map` 立即清空 |
| 重绘 | 非导航只在 `visualKey`（含 `layout=L-lane|L-laneh`、`lanesSig`、`highlightAdopted`、`profile`）变化时重绘 `main`/`main_h` 整帧（L-lane 138 KB / L-laneh 138 KB 全帧，只在车道行变化时约 20–70 KB 脏矩形）；上限 10 Hz、无脉冲/闪烁 |

**H. `lanes.json` 契约增补（v2.1，字段总表见 §3.4.0/§5.3）**

新增/变化字段：`displayable`（S1/S2/S3/S4 满足各自条件均可 true）、`displayReason`（`nav_lane`/`non_nav_lane`/空）、`rejectReason`（`no_lanes`/`low_confidence`/`not_map`/`unstable`/`geometry_reject`/`layout_unknown`/`roi_rejected`/`app_disabled`/`stale`/`capture_failed`/`grabber_missing`/`nav_state_mismatch`）、`highlightAdopted`、`stableFrames`、`mapContext`、`confidenceThreshold`；非导航低置信 0.85/3 帧/2–8 车道/几何自检；推荐高亮仅高置信 0.90 + 地图上下文采纳。完整 JSON 示例见 §5.3。

**I. 单测/验证用例表（非导航车道显示/拒显，12+ 条；`tests/node/hud-lanes-nonnav.test.js` + `tests/vision` 离线样本回归）**

| # | 场景 | 输入（关键） | 期望输出 |
|---:|---|---|---|
| N1 | 非导航地图识别到 4 车道+强高亮 | S2、navActive=false、mapContext.ok、confidence=0.92、stableFrames=3、4 格、highlightContrast=1.9、age=800 ms | SHOW L-lane；`displayReason='non_nav_lane'`；`highlightAdopted=true`；高亮格白箭头+橙胶囊；无标题/横幅/图标 |
| N2 | 非导航高亮但置信不足 0.90 | 同上但 confidence=0.86（≥0.85） | SHOW L-lane 普通车道：全部 `hi=false`、`highlightAdopted=false`、无橙胶囊；`displayable=true` |
| N3 | 全屏播放器画面文字箭头 | S2、画面为视频/播放器/歌词，`mapContext.ok=false`、reason=`not_map` | HIDDEN；`rejectReason='not_map'` |
| N4 | 媒体封面/列表中大箭头 | S2/S4 封面图或歌单/菜单；photoScore/menuScore 超阈 | HIDDEN `not_map`（即使置信度 0.9、3 帧） |
| N5 | 置信度 0.60/0.80 | S2 地图上下文 ok、3 帧稳定，但 confidence=0.60（或 0.80） | HIDDEN；`rejectReason='low_confidence'`；`displayable=false` |
| N6 | 仅连续 1 帧（或 2 帧）有效 | confidence=0.92、mapContext.ok，stableFrames=1（或 2） | HIDDEN；`rejectReason='unstable'`；第 3 帧一致后下一次轮询 SHOW |
| N7 | 有车道但地图上下文不足 | S2 背景纯渐变/纯卡片，无自车箭头、无比例尺、无路网 | HIDDEN `not_map` |
| N8 | 几何自检失败：不等宽/基线错位/竖排 | 4 span 宽度比 1.6 或 top 偏差 >0.12H 或行 w/h<2.2 | HIDDEN `geometry_reject` |
| N9 | 非导航只识别到 1 条车道 | arrowCount=1、confidence=0.9 | HIDDEN `no_lanes`（非导航要求 ≥2） |
| N10 | 方向非法/彩色图标/文字 T 形 | 未知方向占比 >1/4、出现彩色笔画或 T 形 span | HIDDEN `geometry_reject`/`low_confidence` |
| N11 | 导航结束 5 s 内保留 | 结束前 L1 有 4 车道；nav 结束确认后 2 s 内 vision 尚未刷新 S2；lanes age=2.2 s | 立即切 L-lane；`displayReason='nav_end_hold'`；`holdRemainingMs` 递减；3 s 后新 S2 刷新 → 转 `non_nav_lane` 继续显示 |
| N12 | 导航结束 5 s 后隐藏 | 结束后无新鲜非导航结果，lanes age 到 5.0 s | 第 5.0 s 后下一次轮询 HIDDEN；`rejectReason='stale'` |
| N13 | 导航结束但画面切到播放器 | nav 结束确认后 vision 下一帧 `not_map` | **立即 HIDDEN**（不等 5 s），`displayReason` 清空 |
| N14 | 非导航 stale 边界 | age=4.9 s 且最新帧仍 displayable → SHOW；age=5.1 s → HIDDEN | 4.9 SHOW、5.1 HIDDEN（`stale`） |
| N15 | 保留期内重新进入导航 | N11 保留期内 nav 恢复 active/action=2 | 取消保留期，下一轮询切 L1（lanes 新鲜）或 L2；不显示 L-lane |
| N16 | S4 分屏地图+媒体 | 分屏左侧地图带 4 车道高置信、右侧媒体卡；mapContext.ok | SHOW L-laneh（half 下）或 L-lane（full 下按 split 目标；full 时 world 矩形复用 `main`，尺寸按 L-lane）；`displayReason='non_nav_lane'` |
| N17 | S4 全媒体卡片/菜单无地图 | S4、分屏两侧均媒体/菜单 | HIDDEN `not_map` |
| N18 | 配置关闭非导航车道 | `hudNonNavLanes=false` 或 `hudShowLanes=false`，其他同 N1 | 非导航 HIDDEN；导航中仍按 L1/L1h（只受 HudShowLanes 管） |
| N19 | 高亮采纳阈值边界 | confidence=0.90、highlightContrast=1.5（<1.6） | 降级普通车道 `highlightAdopted=false`；若 confidence=0.90 且 contrast=1.8 → 采纳 |
| N20 | 倒车影像/黑边视频 | S2 画面带黑边/倒车画面 letterbox=true | HIDDEN `not_map` |

> 验收建议：N1–N20 全部通过为 M2 单测/M3 回放门槛；实车 M1-V/M4 用对应正/负样本校准 `mapContext` 阈值并留 0 误显记录。

### 3.5 视觉规格汇总表

| 元素 | 字号/字重 | 颜色 | 线宽/描边 | 圆角 | 间距/位置 |
|---|---|---|---|---|---|
| 路名 | 25px 粗体（22→19 降级，≥省略） | `#F2F6FB` + 1px `#02060CEE` 暗描边 | 描边 1px | — | 横幅内居中（有徽章时徽章左置后接）；基线局部 y=28 |
| 出口徽章 | 19px 粗体 | 字 `#DCFCE7`；底 `#15803D` | 内 1.5px `#DCFCE7`；外 1px `#02060CEE` | 6 | 高 30、宽 = 字宽+16（≥36）；y=4，x=6 起 |
| 距离数字 | 56px 粗体（L1）/64px（L2/L3）；半屏 44px（L1h）/48px（L2h/L3h） | `#F2F6FB` | 无（暗描边 1px 可选） | — | 全高右列局部 x=124/134 起；基线 y=72（L1）/118（L2/L3）；半屏见 §3.2 |
| 单位 | 22px（L1）/26px（L2/L3）；半屏 18px（L1h）/20px（L2h/L3h）单 pass | `#8EA6BF` | 无 | — | 数字后 4px，同基线 |
| 动作文案 | 22px 粗体（L1）/26px（L2/L3）；半屏 20px（L1h）/22px（L2h） | `#F2F6FB` | 1px 暗描边 | — | 全高基线 y=102/152；半屏见 §3.2；approach 写"直行"，action 写动作文案 |
| 进度条 | — | 填充 `#FF9A4A`；底轨 `#8EA6BF` 50% | — | 2 | 全高 126×4（L1 120×4）@ (124,112) / (134,166)；半屏 100×4 @ 局部 (96,96) / (104,112) |
| 主图标（v2 透视 AR） | 112×112（L1）、124×124（L2）、128×128（L3）；半屏 84×84（L1h）、92×92（L2h）、96×96（L3h） | 主面白 `#F2F6FB`/橙 `#FF9A4A`；高光 `#FFC078`；暗侧 `#C96A1F`；远段白 `#C9D6E6`；路 `#8EA6BF` 14%；网格 30%（≥88px）；护栏 55%（≥88px）/11%（48–87px）；暗描边 `#02060C` | 视点 `VP(56,20)`、`hw(y)=34*(y-20)/82`、挤出 `(+2.5,+3)`；路面/护栏/网格/路径带/立体箭头/目标点 6 层；`HUD_ICON_GRID_MIN_PX=88`（<88 去 rungs、留 11% 细护栏）；`HUD_ICON_RAIL_MIN_PX=48`（<48 网格+护栏全关） | 路径带圆头；箭头/路面角可用 1px 圆角 | 全高 L1 @ 右列局部 (10,8)；L2 @ (4,58)；L3 @ (4,52)；半屏见 §3.2 |
| 环岛中心号 | 30px 粗体（随图标缩放：84px 档约 22px） | `#F2F6FB` + 2px 暗描边 | 描边 2px | — | 透视椭圆环中心 (56,60)；仅 `roundaboutExit∈1..4` 显示，>4/缺失按 unknown 省略 |
| `then` 小箭头 | 36×36（s=0.32） | 同图标规则（`size<48` 简化档：网格/护栏全关） | 箭头暗描边 ≥1.5px；路面/路径带按比例 | 圆头 | 全高左上局部 (4,12)；半屏折叠进 `header` 不单独画 |
| `then` / `goalHint` 文字（v2.2） | 全高："随后" 20px；动作 24px 粗体；距离 20px；半屏 `header`：16px 单行 `随后 {动作}[ {距离}]`（then 与 goalHint 共用样式） | 随后/距离 `#8EA6BF`；动作 `#F2F6FB` | 动作 1px 暗描边 | — | 全高 `then` 槽基线 y=38；x=46 / 88 / 右对齐 268；半屏局部 x=4 基线 y=16（距离内联、超宽先省距离）；**槽位优先级 `then > goalHint > 压缩路名`；goalHint 仅 approach 且 kind 已知** |
| 车道箭头（2D 扁平例外） | 全高 40×50 格内，主描边 6px，次 5px，箭头底宽 12 长 14；半屏 34×50 格内按 0.85 缩放（主 5px、底宽 10 长 12） | 推荐：白+橙头；可选：`#8EA6BF`；不可用：`#8EA6BF` 35% | 暗描边 +2px（可选） | 圆头圆角 | 全高格内居中 (20,25)；半屏格内居中 (17,25) |
| 推荐胶囊 | — | 描边/填充 `#FF9A4A`（3px / 12%） | 3px | 10（半屏 8） | 全高 36×48 @ 格内 (+2,+1)；半屏 30×46 @ (+2,+2) |
| 不可用胶囊 | — | `#8EA6BF` 35% 虚线 2px（dash4/gap4） | 2px 虚线 | 10（半屏 8） | 全高 36×48；半屏 30×46 |
| 车道分隔线 | — | `#8EA6BF` 40% | 2px（半屏 1.5px） | — | 全高格边界 y 164..206；半屏格边界局部 y 114..160 |
| 截断省略点 | — | `#8EA6BF` 65% | r=2–2.2 | — | 窗口两侧 3 点一组 |
| **L-lane 非导航（全高）** | 仅车道条：格 **44×54**，最多 6 格（最大总宽 264） | 同 §3.4.4（推荐白+橙头+橙胶囊；可选 `#8EA6BF`；不可用 35% 虚线）；`highlightAdopted=true` 才画橙胶囊 | 箭身主描边 6.5px、次 5.5px、底宽 13 长 16；分隔线 2px | 格 2px 圆角感；胶囊圆角 11 | 复用 `main (408,140,268,240)`；行中心世界 `(542,260)`，行 y 233..287；4 格 x 454..630；无图标/横幅/距离/标题 |
| **L-laneh 非导航（半屏）** | 仅车道条：格 **34×50**，最多 5 格（总宽 170） | 同上（`highlightAdopted` 控制橙胶囊） | 同 L1h 车道（主 5px、底宽 10 长 12）；胶囊 30×46 | 圆角 8 | 复用 `main_h (440,212,208,170)`；局部 x 19..189、y 60..110（世界 459..629 / 272..322）；无 header/文字 |

### 3.6 四档典型状态示例（v2：原三例 + 半屏 L1h，供 SVG/PNG 设计稿）

> 说明：示例 A/B/C 中的图标文字仍是 ASCII 示意（`↑`/`╮`），实际图标按 §3.3.2 透视 AR 规则绘制（透视路面 + 网格 + 路径带 + 立体箭头）；示例 D 为 v2 新增半屏 L1h 布局（`display.hudProfile='half'`）；**v2.2 明确示例 D（设计稿 G 帧）header 的「随后 左转 2.0 km」是 `goalHint`（当前 maneuver 目标动作预告），不是 `then`**——若存在 `then` 则显示 `then` 且不显示 `goalHint`。

**示例 A：简单直行（全高 L2，无车道）** — `roadName="东平大道"`, `modifier=直行`, `distance=450 m`, `total=3700`, 无 `then`/出口/车道（v2：图标为 124 直行透视路面 + 橙路径带 + 立体箭头）

```
800×480 画布（仅显示有像素处，其余 alpha=0）
[横幅 544×38 @ (132,100)]
   ┌──────────────────────────────────────────────┐
   │               东 平 大 道                      │ 25px 白 居中
   └──────────────────────────────────────────────┘
[右列 268×240 @ (408,140)]  垂直居中块：
                    ╭───────╮
                    │   ↑   │ 124×124 直行图标：白干 + 橙头
                    │   │   │ @ 右列 (4,58)
                    ╰───────╯
        450 m         ← 64px 白数字 + 26px 蓝灰 m，右列 x=134 基线 y=118
        直行          ← 26px 白粗体 基线 y=152
        ▓▓▓▓▓▓▓▓░░░░  ← 126×4 橙条（450/3700≈12% 剩余 → 填充 12%）@ (134,166)
   （左上 then 区隐藏；无车道条；左下/底带全空）
```

**示例 B：右转 + 4 车道（L1）** — `roadName="湖畔北路"`, `modifier=右转`, `distance=120 m`, `total=400`, `then=直行 350 m`, lanes = 4 条：`[直行(可用), 直行(可用), 直行+右转(推荐), 公交/右转(可选？)]`（按实际数据；此处取 `[直行, 直行, 直行+右, 右]`，推荐第 3）

```
[横幅 @ (132,100)] 无出口徽章时路名居中：
   ┌──────────────────────────────────────────────┐
   │                 湖 畔 北 路                    │
   └──────────────────────────────────────────────┘
[左上 then 272×60 @ (132,140)]
   ┌──────────────────────────────────────────────┐
   │  ↑  随后  直行                         350 m  │ 36px 小箭头 + 24px 动作 + 20px 蓝灰
   └──────────────────────────────────────────────┘
[右列 268×240 @ (408,140)]
   ┌──────────────────────────────────────────────┐
   │ ╭───────╮  120 m                             │ 112×112 右转图标(白干+橙弯+橙头)
   │ │   ╮   │  右转                              │ 56px 白 + 22px 蓝灰；22px 白文案
   │ │   │   │  ▓▓▓▓▓▓▓▓▓▓▓▓░░                  │ 120×4 橙条(剩余 30%)
   │ ╰───────╯                                       │
   │       │  ↑  │  ↑  │ ╭─↑╮│  │ ↗  │            │ 6 格窗口只占 4 格=160px 居中：
   │       │     │     │ │  ┆ ││  │    │            │ 格1 直行 灰；格2 直行 灰；
   │       │     │     │ ╰───╯│  │    │            │ 格3 直+右组合，推荐：橙胶囊+白主箭头
   │                                             │ 格4 右转 可选灰；分隔线 2px 蓝灰40%
   └──────────────────────────────────────────────┘
```

**示例 C：环岛出口 3 + 6 车道（L1）** — `roadName="环岛路"`, `roundaboutExit=3`, `distance=80 m`, `total=200`, `then` 无，lanes = 6 条：`[左(可), 左(可), 直+左(推荐), 直(推荐), 直(推荐), 右(不可用/公交可选)]`

```
[横幅] 路名"环岛路"居中（环岛出口数字在图标内，不用横幅徽章）
[左上 then] 隐藏
[右列 @ (408,140)]
   ┌──────────────────────────────────────────────┐
   │ ╭───────╮  80 m                              │ 112×112 环岛图标：
   │ │  (3)  │  环岛 第3出口                     │ 灰满环 + 橙入环弧（6点→东→北→西，逆时针 270°/3/4 圈）到西出口 + 橙箭头
   │ │  ←    │  ▓▓▓▓▓▓░░░░░░                   │ 中心白字 3；56px 白 + 22px 蓝灰；22px 文案
   │ ╰───────╯                                       │
   │    │ ↑ │ ↑ │╭─↑↰╮│╭─↑╮│╭─↑╮│ ╎ ⤴ ╎        │ 6 格各 40px=240 居中 x=14..254：
   │    │   │   ││  ┆ ││ ┆ ││   │ ╎ 虚线╎        │ 格3、4、5 推荐（橙胶囊白箭头）；
   └──────────────────────────────────────────────┘ 格1、2 可选灰；格6 不可用（35%+虚线）
```

**示例 D：半屏 L1h（v2 新增；设计稿 G 帧，v2.2 明确 header 为 `goalHint`）** — `hudProfile='half'`，`roadName="东平大道"`, 动作 `左转` 处于 `approach` 阶段（`d=2000 m`，阈值 500 m，尚差 1500 m），**`then=null`（无下一 maneuver 数据）**，lanes = 5 条（第 4 条推荐）

```
800×480 画布（仅 main 层有像素；标称 half 盒 y=228..384；main 世界矩形 (440,212,208,170)，向上溢出 16px ≤20px）
Y=208 ┌──────────────────────────────────────────────────────────────┐ half.overflow 上沿
      │            x=440..648 右列内 main_h：                        │
Y=212 │  ┌──────────────────────────────────┐                        │
      │  │ 随后 左转 2.0 km                 │ header 16px = goalHint │
      │  │  ╭────────╮        2.0 km        │ 图标 84×84 @(4,20)     │
      │  │  │透视白路 │        直行 (文案)   │ 44px 白 + 18px 蓝灰   │
      │  │  │ +目标点 │       ▓▓▓░░░░░░      │ 20px 白；100×4 橙条   │
      │  │  ╰────────╯                       │                        │
      │  │   │ ↑ │ ↑ │╭─↑╰╮│ │ ↑ │  │ 5 格 170px 居中 x=19..189 │
      │  └──────────────────────────────────┘                        │
Y=382 └──────────────────────────────────────────────────────────────┘ main 底 382 ≤384
      （x≤404,y≥202 左下保留区全空；banner/then 独立层 visible:false）
 说明：header「随后 左转 2.0 km」是 goalHint（当前 maneuver 目标动作预告），不是 then；
       若此帧存在 then（如「随后 直行 350 m」）则 header 显示 then、不显示 goalHint。
 到达阈值（d≤500）后：图标换 `left` 透视 AR（满框 100% + 可选 glow），文案 "直行"→"左转"，
       goalHint 在 action 阶段变 null；因 then 也为空，header 回退为压缩路名「东平大道」，其余位置不变。
```

**示例 E：非导航 L-lane（v2.1 新增）** — `nav.active=false`（S2 全屏地图），识别到 4 条车道（第 3 条高亮，`confidence=0.92`、`highlightAdopted=true`、`mapContext.ok=true`、`stableFrames=3`，`age=1.2 s`）

```
800×480 画布（仅 main 层有像素；banner/then 不建；左下 x≤404,y≥202 全空）
[main (408,140,268,240)] 右列：4 格 ×44 =176，局部 x=46..222（世界 454..630），局部 y=93..147（世界 233..287），中心 (542,260)
      ┌─────────────────────────────────────────────┐
      │                                             │
      │        ↑    │    ↑    │  ╭─↑╮  │    ↗     │  格1 直行可选灰；格2 直行可选灰；
      │       (44×54 格，无标题/无转向/无距离/无横幅)   │  格3 推荐：白箭头+橙头+橙胶囊(highlightAdopted)；
      │        ↑    │    ↑    │  ╰───╯  │    ↗     │  格4 右转可选灰；分隔线 2px 蓝灰 40%
      └─────────────────────────────────────────────┘
（若 confidence 0.85–0.90 或有高亮但不够强 → highlightAdopted=false：全部改灰箭头、无橙胶囊，仍显示）
```

### 3.7 刷新与动效、日夜

- **轮询**：`nav.json`、`nav-icon.*` 仅 stat、`display.json`、`/run/carwith/lanes.json`（stat + JSON 按 mtime/size 变才解析）、`/run/carwith/vehicle.json`、`status.txt`、claim 目录每 **100–125 ms** 检查一次（与 `cluster_media.js:1793-1806` 的 120 ms 轮询一致）；用 `stat` 的 size+mtime 判定文件变化（`cluster_media.js:1458-1463` 的 `fileKey` 模式）避免重复解析。`lanes.json` 的 3 s 过期判定每轮询做一次（不依赖文件变化）。
- **重绘条件**：`visualKey = profile + layout + stage + displayKind + actionText + distText + unit + roadName + exitBadge + thenSig + lanesSig + progressBucket(1/64) + theme`；key 不变不发任何 `pixels`。**最小刷新间隔 100 ms（≤10 Hz）**，距离数字变化时只更新右列脏矩形（约 `136×72`→ ~40 KB）；车道/布局/阶段切换时才重绘图标区/车道区/整列。`profile` 变化（full↔half）整层重建一次。
- **无闪烁/脉冲/呼吸**：HUD 上默认不做任何动画（不闪、不滚动、不做倒计时环）；显示/隐藏淡入淡出交由 cluster-render 的 `fade_ms=250`（`conf:456`）；到达 20 m 内不闪烁报警（避免驾驶干扰）。唯一可选动效是阶段切换的 `hudStageTransitionMs=180` 两帧淡入（默认 0 硬切，§3.3.6）。
- **昼夜**：v2 仍为单一高对比配色（白/橙/蓝灰/新增 AR 高光与暗面均为亮色系；`alpha=0` 处透明）。**不画大面背景填充**——半透明底会在风挡上投出灰块；透视图标仅用低 alpha 路面（≤14%）与细线网格。夜间过亮风险 M4 实车评估；如需要，后续仅加 `display.hudNightDim`（或读取车机昼夜状态）切换低亮令牌（如白 `#DCE6F2`、橙 `#E58A3C`、蓝灰 `#7E94AB`、高光 `#E0B070`、暗面 `#9A5A24`），不改变布局/alpha 规则。当前无车机昼夜信号来源文档（不新接）。
- **像素/alpha 约定**：图层 RGBA8888；所有未绘制像素保持 `[0,0,0,0]`；发光/暗描边使用 alpha 但不要大面模糊（投影 HUD 没有屏幕黑底，半透明即混光变亮）；新增 AR 图层的暗描边/暗侧面 alpha 见 §3.1。
- **数据陈旧中庸（v2.1）**：`nav.timestamp` age > **2000 ms** 时仍显示但不再主动更新（源本身长距离 10 s 一步，**不能**在 2 s 就隐藏）；是否超时让出导航显示只看 `active/stale/age>6000ms`（见 §4），但非导航 L-lane 另有自己的车道新鲜度。`lanes.json` 独立新鲜度：`stale = age > 5000 ms`；HUD 导航 S1/S3 硬门槛 ≤3000 ms（超时隐藏车道条切 L2/L2h），非导航 S2/S4 硬门槛 ≤5000 ms（超时 HIDDEN）；>1500 ms 不主动重绘/置信衰减；导航结束保留 ≤5000 ms 且遇明确拒绝立即清空（§3.4.5）；视觉抓帧失败不沿用旧车道超过 1500 ms 桥接（视源自带）。

---

## 4. 状态机与让出规则

### 4.1 状态与判定

输入信号（v2.1 扩充）：`nav.active`、`nav.stale`、`nav.timestamp`（age = now − timestamp）、`nav.maneuver.actionCode`、`0x10026 module2`（已折进 active）、`display.hud`、`display.hudProfile`（`auto→full`/`full`/`half`）、`display.hudShowLanes`、**`display.hudNonNavLanes`**（v2.1 新增，默认 true）、`lanes.json`（`state/displayable/displayReason/rejectReason/active/stale/timestamp/confidence/stableFrames/mapContext.ok/quality.geometryOk/highlightAdopted/layout`，独立新鲜度导航 3 s / 非导航 5 s）、`vehicle.json`（`speedKmh`，仅阶段阈值用）、`yieldFromStatus`（原厂引导/panel fallback/弹窗）、`yieldFromClaims`（其它 app）、`targetState`（cluster-render 事件）、`targetSize`（hello targets）。派生状态：`navActiveNow`、`navStateConfirmed`（连续 2 次轮询一致，≤250 ms 防抖）、`navInactiveSince`、`lastValidLaneRow`、`navEndHoldUntil=navInactiveSince+5000 ms`。

| 优先级 | 条件 | 输出 | 图层动作 | claim |
|---:|---|---|---|---|
| 1 | `display.hud !== true`（缺省 false）或 `--no-hud` | **HIDDEN** `reason=disabled` | `set(visible:false)` 全部 | `hold(false)` |
| 2 | `cluster-render` `quarantine` 事件 / `target hud` 不可用（hello `targets` 不含 `hud` 或 `hud:480x240` 未适配） | **HIDDEN** `reason=quarantine|hud_unavailable|hud_wrong_size` | 停止发送，日志一次；不循环重试 | `hold(false)` |
| 3 | `yieldFromClaims` 或 `yieldFromStatus`（原厂 HUD 引导 `0x01000200/201`、原厂弹窗 `0x321/0x322` 显式出现、`panel` fallback 到 `0x01000400`） | **HIDDEN** `reason=stock_guidance|stock_popup|panel_fallback|other_app_claim` | 同上 | `hold(false)`（让出期间不 touch，尽快过 6 s 失效；重新满足后再取） |
| 4 | 目标暂态 `waiting/loaded/suspended`（启动/锁槽/弹窗让出） | **WAIT**（保留已渲染内容，不发送新帧） | 不重绘；不释放 claim 直到超过 `5000 ms`（防抖）或明确 reason | 维持/短暂停 |
| 5 | **导航路径**：`navActiveNow`（`nav!=null && active===true && stale===false && actionCode∈{1,2} && now-nav.timestamp≤7000 ms`）且 `navStateConfirmed` 为真 | **SHOW 导航布局**：L1/L2/L3（full）或 L1h/L2h/L3h（half）；`lanesValid` 仅当 `lanes.json` 满足 `state∈{S1,S3} && navActive===true && displayable===true && active===true && stale===false && now-timestamp≤3000 ms` | 建/切换层（full 3 层或 half `main_h`，见 §5.4）→ `pixels` 脏/整帧 → `set visible:true` | `hold(true)`，2 s touch |
| 6 | **非导航路径（新鲜结果）**：`navActiveNow=false` 且 `navStateConfirmed`（非导航）且 `hudShowLanes!==false && hudNonNavLanes!==false` 且 `lanes.json` 满足：`state∈{S2,S4}`、`navActive===false`、`displayable===true`、`active===true`、`rejectReason===""`、`displayReason==="non_nav_lane"`、`stale===false`、`now-timestamp≤5000 ms`、`confidence≥0.85`、`stableFrames≥3`、`mapContext.ok===true`、`quality.geometryOk===true`、`stateConfidence≥0.80` | **SHOW L-lane（full）/ L-laneh（half）**：仅车道条（§3.4.5）；若 `highlightAdopted!==true` 强制全部 `hi=false` 画普通车道；`age>1500 ms` 不主动重绘/衰减 | 复用 `main` 或 `main_h`，隐藏 banner/then/转向等；整帧/脏矩形；`set visible:true` | `hold(true)`，2 s touch |
| 7 | **非导航路径（导航结束保留）**：`navActiveNow=false` 且 `navStateConfirmed` 且 `hudShowLanes!==false && hudNonNavLanes!==false` 且 `navInactiveSince` 存在且 `now < navEndHoldUntil`（≤5000 ms）且 `lastValidLaneRow` 有效且 `lanes.json` **无明确拒绝**（`rejectReason` 为空或仅旧状态，`active` 不 false、`stale===false`、`now-timestamp≤5000 ms`） | **SHOW L-lane/L-laneh（保留）**：显示最后有效车道行；`hud.json.displayReason='nav_end_hold'`、`holdRemainingMs=navEndHoldUntil-now`；保留期内任何新鲜非导航可显示结果立即转优先级 6；明确拒绝/过期立即转优先级 8 或 HIDDEN | 同优先级 6 的层 | `hold(true)`，2 s touch |
| 8 | 其它（`navActiveNow=false` 且无非导航可显示车道：未识别/低置信 `<0.85`/`not_map`/`unstable`/`geometry_reject`/`roi_rejected`/保留期满 5 s/`lanes.json` 过期>5 s/`hudNonNavLanes=false`；或导航 `stale`>7 s/`actionCode=3` 且无非导航结果） | **HIDDEN** `reason=nav_inactive|no_non_nav_lanes|lanes_stale|non_nav_rejected|nav_end_hold_expired|stale_failsafe|nav_stopped|non_nav_disabled`（附 `lanesRejectReason`） | `set(visible:false)` 当前层；释放 `lastValidLaneRow`（HIDDEN 清空） | `hold(false)` |

> **导航/非导航判定防抖**：`navActiveNow` 由 `nav.json` 计算，但切换导航↔非导航需连续 2 次轮询确认（≤250 ms）；导航结束确认时记录 `navInactiveSince=now`。导航结束保留期内 `lanes.json` 的 `navActive` 从 true→false 或状态 S1/S3→S2/S4 本身不触发清空，清空只看优先级 6/7/8 的条件与 `rejectReason`。非导航 L-lane 显示不再要求 `nav.active===true`（v2.1 推翻旧行 2"nav inactive → 一律 HIDDEN"）。

### 4.2 导航结束 / 无 maneuver / stale 的具体行为

| 场景 | 行为 |
|---|---|
| 导航中，有 modifier + distance + roadName | 正常 L1/L2/L3 |
| 导航中，`modifierCode` 不在映射表 | 图标 `unknown`（直行灰白 + `?`）+ 文案"前方路口" + 距离 + 路名照常；**不隐藏**（仍有距离/路名价值） |
| 导航中，`distance=null` | 保留图标/文案/路名/横幅；不画距离/单位/进度条 |
| 导航中，`roadName=""`、无 then、无车道 | 切 L3（仅图标+距离） |
| `0x10030` action=3 / `0x10026 module2=0`（导航结束） | navd 清空 → 确认后（≤250 ms）**若结束前有有效车道行且 `hudNonNavLanes` 开**：切 L-lane/L-laneh 保留 ≤5 s（§3.4.5-F/§4.1 优先级 7），期间 vision 刷新为 S2/S4 则续显；vision 明确 `not_map`/`low_confidence`/`no_lanes`/`geometry_reject`/`stale` → 下一轮询立即 HIDDEN；**5 s 后仍无新鲜非导航结果 → HIDDEN**（层 `visible:false` 250 ms 淡出；L2 无行可保留则直接 HIDDEN）；不做"导航结束"自绘卡片；若 `hudNonNavLanes=false` 直接 HIDDEN |
| 6 s 无 0x10030（nav stale） | navd 写 `active=false, stale=true` → 同样进入非导航路径：继续显示需满足 §3.4.5 非导航条件或 5 s 保留（`lanes.json` 另需 ≤5 s 新鲜）；否则 HIDDEN（最迟 6 s + 轮询 125 ms + 淡出 250 ms） |
| 手机断连 / `session_ended` | navd 清空 → 视 `lanes.json` 是否仍有新鲜非导航可显示结果/保留期决定 L-lane 或 HIDDEN（同上；画面通常会变 CarWith 断开/原厂界面，vision 下一次采样 `not_map` 立即清空） |
| **v2.1 非导航地图 + 有效车道** | SHOW L-lane/L-laneh（§3.4.5）；`displayReason='non_nav_lane'`；导航中同屏有转向/横幅，非导航只有车道条 |
| **v2.1 非导航播放器/封面/列表/菜单/倒车** | HIDDEN `rejectReason=not_map`（不显示任何车道，不等保留期） |
| **v2.1 非导航低置信 `<0.85` / 少于 3 帧 / 几何失败** | HIDDEN `low_confidence`/`unstable`/`geometry_reject`；明确拒绝立即清空保留行 |
| **v2.1 非导航高亮未达 0.90/强对比** | 不隐藏；降级普通车道（`hi=false,highlightAdopted=false`，无橙胶囊），仍为 `displayable=true` |
| 服务崩溃/被停 | 进程消失，cluster-render 立即丢弃该 client 层并淡出释放；M4 验证整屏恢复 |
| 配置 `display.hud=false` | 轮询发现 → hidden + `hold(false)`，进程保持存活不重连 flood |

### 4.3 让出/恢复时序（设计目标）

1. 进入导航：module2=1 或 action=1/2 → 首个 0x10030 → 满足条件后在 **≤250 ms**（下一轮询）内 `hold(true)` + 整帧上传 + `visible:true`；cluster-render 250 ms 淡入；目标 `target` 事件 `shown`。
2. 原厂 HUD 引导/弹窗/其它 claim 出现：下一轮询（≤125 ms）内 `visible:false`；淡出 250 ms；`hold(false)`；不等待原厂离开的 1.5 s（cluster-render 自行重新映射），恢复条件满足后再 show（整帧重传；`ready` 事件后必须整帧重发，客户端断线重连自动重放层但需 `pixels` 重灌，见 client 头注释 `cr.on('ready', () => cr.pixels(...))`）。
3. 冲突期间若原厂仅短暂闪断（<1.5 s），`hud_yield_ms=1500` 后 cluster-render 自动恢复槽位；我们只负责重新 `visible:true` + 重发整帧。
4. **导航→非导航（v2.1）**：导航结束确认（≤250 ms）→ 有有效行则切 L-lane/L-laneh（保留 ≤5 s，期间新鲜 S2/S4 续显，明确拒绝立即 HIDDEN）；无非导航车道则下一轮询 HIDDEN + `hold(false)`（槽位释放/原厂恢复遵循 cluster-render linger）。
5. **非导航→导航（v2.1）**：导航开始确认（≤250 ms）→ 下一轮询切导航布局 L1/L1h（`lanes.json` 已为 S1/S3 且 ≤3 s）或 L2/L2h（无车道），取消 `navInactiveSince`/保留行；不显示 L-lane 残影。

### 4.4 阶段切换与车道输入的边界（v2.1 更新）

- **阶段机不改变隐藏/让出优先级**：`stage` 只在导航 SHOW 条件满足时计算与渲染；HIDDEN/WAIT/非导航 L-lane 期间不评估阶段（冻结状态：保留 `maneuverKey`/`stage`/`locked`）；恢复导航后若 `maneuverKey` 未变且已锁存 action 则直接渲染 action；若 nav 已被清空则重置 `makeInitialStage()`。阶段切换不写 `nav.json`，不触发 dcsm 层显隐，不改变 claim/target 事件。
- **导航中车道输入独立**：`lanesValid=false`（文件缺失/坏 JSON/过期/`displayable!==true`/`state` 不符）只降级布局 L1→L2（或 L1h→L2h），不影响转向、距离、阶段；`lanes.json` 的更新/新鲜度**不得**延长 `nav.json` 的 6 s stale / 7 s failsafe。
- **S2/S4 非导航（v2.1 改写）**：`lanes.json` 在 S2/S4 满足 §3.4.5 条件时 `displayable=true, displayReason='non_nav_lane'`，§4.1 优先级 6/7 会以 **L-lane/L-laneh** 上屏（不再一律 HIDDEN）；`displayable=false`/非地图/低置信/几何失败/过期则拒绝上屏（HIDDEN 或保留期结束时清空）；HUD 强制要求 `navActive===false` 对应 S2/S4、`highlightAdopted` 复核、`age≤5 s`，并在 `hud.json.lanesFile` 记录 `displayReason/rejectReason`。
- **导航结束保留（v2.1 新增）**：`navInactiveSince` 起 ≤5 s 仅保留最后有效车道行；视觉明确拒绝或 `lanes.json` 过期（>5 s）立即清空；新非导航结果续显不受 5 s 起点限制；`hudNonNavLanes=false` 时禁用保留期。
- **模式切换（full↔half）**：在下一轮询（≤125 ms）发现 `display.hudProfile` 变化 → 隐藏/丢弃旧模式层、按新模式建层并整帧上传，不经过 HIDDEN 状态（保持 claim，避免槽位释放再取）；若切换发生在 WAIT/HIDDEN，则只更新配置，下次 SHOW 按新模式建层。半屏溢出 clamp 结果写 `hud.json`（§5.8）。**非导航模式**：full 用 L-lane（复用 `main`），half 用 L-laneh（复用 `main_h`）。

---

## 5. 实现架构与契约

### 5.1 进程与模块

```
packages/receiver-tool/
├─ payload/cluster/
│  ├─ cluster_render_client.js      （已有，MPL-2.0，复用，不改）
│  ├─ cluster_media.js              （已有，仪表盘 map/panel，不改）
│  ├─ hud_nav.js                    （新增）服务守护：参数、轮询、claim、状态机、profile 层管理、ClusterRender 层、hud.json
│  ├─ hud_render.js                 （新增）纯渲染：距离/文本/布局（full L1-L3 + half L1h-L3h）/透视 AR 图标/车道 → RGBA 图层 + visualKey
│  ├─ hud_stage.js                  （新增）阶段分解状态机纯函数（§3.3.6 伪代码）+ v2.2 goalHint/then 槽位优先级解析 + 单测入口
│  ├─ hud_layout.js                 （新增）hudViewport/preset 几何（full/half、溢出 clamp、reserved 避让）
│  ├─ hud_maneuver_map.json         （新增）modifierCode→{kind,split} 映射表（v2，version + 证据），未标定 → {unknown,false}
│  ├─ font-meta.json / font-atlas.bin.gz（已有，复用）
├─ payload/vision/                  （v2 新增，独立视觉服务资产）
│  ├─ carwith_vision.js | carwith_vision（原生）守护：按需抓帧/节流/指纹/2 帧确认/写 lanes.json + vision.json
│  ├─ lane_rois.json                4 状态 ROI 默认表（百分比 + states/priority/enabledApps/mirror）
│  ├─ vision_core.*                 ROI/背景/前景/连通域/箭头分类/状态判别核心（clean-room，不复制上游源码）
│  └─ vision_calib.js               （可选）本地标定预览页/token/ROI 保存；仅在标定模式
├─ units/
│  ├─ carwith-hud.service           （新增）独立 systemd 服务（HUD）
│  └─ carwith-vision.service        （v2 新增）独立 systemd 服务（中控视觉；Nice=10；与 transport/navd 同用户/组 M1-V 验证）
```

- **为什么独立服务而不是并进 `cluster_media.js`**：① HUD 与仪表盘是两条主线（project-plan §3），失败域隔离：HUD 进程崩溃/触发 `loss_guard quarantine` 不影响仪表盘 `map/panel`；② `loss_guard` 按 app id 隔离，独立 app id `carwith_hud` 避免把仪表盘一起隔离；③ 可单独 `systemctl stop carwith-hud` 回退，符合 `project-plan:202`；④ 独立 `--no-hud` 与 `display.hud` 开关；⑤ 不引入对 `cluster_media.js` 主循环的回归风险。
- **为什么视觉也必须独立进程（`carwith-vision`）**：① 抓帧走外部 `winston-grabber`（每次 spawn + 5.3 MB tmpfs），独立 Nice=10 进程可节流/退避/休眠，不拖累 HUD 10 Hz 轮询与 cluster-render 上传；② 视觉失败只影响 `lanes.json`，车道隐藏，HUD 转向/阶段/距离照常；③ 可单独 `systemctl stop carwith-vision` 回退 L2；④ `hud_nav.js` 只读文件不碰 Wayland/抓帧权限，符合最小权限；⑤ 未来协议源或其它视觉实现只需写同一 `lanes.json` 契约。
- **`carwith-vision` 控制输入**：读 `/run/carwith/nav.json`（`active/stale/timestamp`）与 `/run/carwith/display.json`（`hud`、`vision.enabled`、标定开关）；不要求新的控制 socket；按需条件：`nav.active&&!stale` 或（非导航采样开启且 `hud` 开启）或标定模式；无需求时释放 `frameBuf` 休眠（参考上游 `main.cpp:843-868`）。服务 unit 草案：

```ini
[Unit]
Description=CarWith center-display vision lane recognition (CID grab + 4-state ROI)
After=carwith-navd.service carwith-transport.service carwith-netd.service local-fs.target
Wants=carwith-navd.service

[Service]
Type=simple
RuntimeDirectory=carwith-vision
RuntimeDirectoryMode=0700
RuntimeDirectoryPreserve=yes
Environment=XDG_RUNTIME_DIR=/run/wayland
Environment=WAYLAND_DISPLAY=wayland-0
Nice=10
ExecStart=/var/opt/carwith-receiver/current/payload/vision/carwith_vision \
  --control /run/carwith/nav.json --display-settings /run/carwith/display.json \
  --runtime-dir /run/carwith --shm-dir /run/carwith/vision \
  --rois /var/opt/carwith-receiver/current/payload/vision/lane_rois.json \
  --config /var/opt/carwith/vision-config.json \
  --grabber /usr/bin/winston-grabber
Restart=on-failure
RestartSec=5
SyslogIdentifier=carwith-vision

[Install]
WantedBy=multi-user.target
```

> 权限注意：上游 `cockpit-cid-vision.service` 用 `User=hmi_5000` + `SupplementaryGroups=tm_oap_app` 访问 Wayland 抓屏（`tools/cockpit-fullview/units/cockpit-cid-vision.service`）；我们现有 `carwith-*` unit 未设 User（默认 root）。M1-V 必须先实测 root 或显式 User/Group 哪种能成功调用 `winston-grabber` 并写 `/run/carwith`；不可用则降级。运行目录 `/run/carwith/vision` 与 navd 的 `/run/carwith`（0750，RuntimeDirectoryPreserve=yes）权限需协调（建议 `/dev/shm/carwith-vision` 0700 或子目录由先启动者 chown）。
- **复用方式**：`hud_nav.js` 通过 `require('./hud_render.js')` 使用 `cluster_media.js` 导出的 `Canvas`、`loadFont`、`fitText`、`textWidth`、`clamp`、`rgba`（`cluster_media.js:1842-1863` 已导出；`main()` 有 `require.main===module` 保护 :1840，不会启动仪表盘逻辑）。`hud_render.js` 额外实现向量路径光栅化（折线描边圆头、圆弧、多边形填充、虚线圆角矩形）与小 `encodePng`（仅 `--dump-dir` 离线用，`zlib.deflateSync` + PNG chunk，不引入依赖）。
- **不新增 `cluster_input`/不改 `display/factory-bridge.c`**：HUD 不需要触摸/按键输入；开关走既有 `display.json`（ui_service 写，netd 校验配置）。
- **Node 8.16.2 / ES2017 约束**（project-plan:34）：禁止 `?.`、`??`、对象展开、`Array.prototype.flat` 等；只用 `require('fs'|'path'|'zlib'|'net'|'events')`。
- **unit 草案**（`packages/receiver-tool/units/carwith-hud.service`）：

```ini
[Unit]
Description=CarWith HUD navigation overlay (target hud)
After=carwith-navd.service carwith-cluster.service carwith-netd.service local-fs.target
Wants=carwith-navd.service

[Service]
Type=simple
ExecStart=/usr/bin/node /var/opt/carwith-receiver/current/payload/cluster/hud_nav.js \
  --nav /run/carwith/nav.json --display-settings /run/carwith/display.json \
  --lanes /run/carwith/lanes.json --vehicle /run/carwith/vehicle.json \
  --map /var/opt/carwith-receiver/current/payload/cluster/hud_maneuver_map.json \
  --socket /dev/shm/cluster-render/render.sock \
  --status /run/cluster-render/status.txt --claims /dev/shm/mgu-hud \
  --runtime-dir /run/carwith
Restart=always
RestartSec=5
SyslogIdentifier=carwith-hud

[Install]
WantedBy=multi-user.target
```

### 5.2 数据流

```
v2 完整数据流：
手机 CarWith ─┬─控制通道─> transportd ──observe──> navd ──原子写──> /run/carwith/nav.json (+nav-icon.*)
              └─视频 H.264(ch1 0x20001)─> display_bridge.py ──┐(原样转发，不解码)
                                                           ▼
                 factory-bridge.c command 2 → 原厂 VideoChannelStub::OnPacket → 中控投屏（无解码帧可读）
中控实际屏幕 ──(按需) winston-grabber -s center -n 1──> /run/carwith/vision/center.rgb (tmpfs，读后删)
                                                           │
                                                           ▼
carwith-vision (独立 C++/守护，Nice=10；已定路线 A) ◄── nav.json (导航状态) + display.json (hud/hudShowLanes/hudNonNavLanes/标定)
   ├─ 4 状态判别 (layout×navActive → S1/S2/S3/S4) + 候选 ROI/动态锚点
   ├─ 导航 S1/S3: 2 帧确认/1500 ms 桥接；非导航 S2/S4: 地图上下文(mapContext)+几何自检+3 帧稳定+置信 0.85+高亮采纳
   ├─ 写 /run/carwith/lanes.json (v2.1 契约：state/roi/confidence/displayable/displayReason/rejectReason/mapContext/highlightAdopted/staleness) + vision.json
   └─ [标定模式] /run/carwith/vision-preview.rgb + 本地 token 页 (仅热点，TTL)

                       (100–125ms 轮询)           (100–125ms 轮询)
display.json (media,panel,xviewY,hud,hudProfile,hudShowLanes,hudNonNavLanes,split…) ──> carwith-hud (hud_nav.js)
nav.json ────────────────────────────────────────────────────>   ├─ 状态机/让出: 导航/非导航(2 次确认)、nav-end 5 s 保留、status.txt、claim、cr 'target'
lanes.json (导航 3 s / 非导航 5 s 门槛) ───────────────────>   ├─ hud_stage.js (仅导航: approach/action 阈值+滞回+防抖)
vehicle.json (speedKmh) ─────────────────────────────────────>   ├─ hud_layout.js + hud_render.js（导航 full/half L1-L3/L1h-L3h + 非导航 L-lane/L-laneh 仅车道条）
                                                                 ├─ ClusterRender('carwith_hud') ──> render.sock (target:'hud'；full 3 层 / half 1 层 / 非导航复用 main|main_h 仅画车道)
                                                                 └─ /run/carwith/hud.json (调试/API/诊断包；含 displayReason/rejectReason/holdRemainingMs)
```

### 5.3 输入契约

**`/run/carwith/nav.json`**（已有，只读；HUD 只读以下字段，对未知/缺失/越界全部容错）：

| 字段 | 类型/范围 | HUD 使用 |
|---|---|---|
| `active` | bool | 必须 `true` |
| `stale` | bool | 必须 `false` |
| `timestamp` | epoch ms | `now - timestamp ≤ 7000` 才显示；>2000 不主动重绘 |
| `maneuver.actionCode` | int；1/2 显示；3 隐藏 | 3 → hidden（二重防御） |
| `maneuver.modifierCode` | int ≥0 | 查 `hud_maneuver_map.json`，未命中 → `unknown` |
| `maneuver.exitNumber` | string（当前恒 `""`） | 非空才画横幅出口徽章 |
| `maneuver.roundaboutExit` | int（当前恒 `0`） | 环岛 kind 且 **仅 1..4** 才画中心数字与对应弧长（东 90°/北 180°/西 270°/南 360° 整圈，屏幕逆时针）；0/缺失/>4/非整数按 unknown（无数字，文案"环岛"） |
| `distanceToManeuverMeters` | int 0..10,000,000 或 null | 距离/进度条；null 则不画 |
| `segmentTotalMeters` | int >0 或 null | 进度条 `distance/total`（clamp 0..1）；null/0 不画条 |
| `roadName` | string ≤256（navd 已裁剪） | 横幅；空则隐藏 |
| `then` | object `{kind, label?, distanceMeters?}` 或 null（当前恒 null） | 左上预告层；**需自行校验新鲜度/结构**，字段缺失整层隐藏 |
| `lanes` | array（当前恒 `[]`） | 只在 lanesValid 时切 L1 |
| `junctionImage` | 元数据 | 仅调试写 hud.json，不用于绘制 |
| `version` / `source` / `mappingVersion` | — | 诊断；未知 version 仍按字段存在性容错 |

**`/run/carwith/lanes.json`（v2.1 契约：`carwith-vision` 写，`carwith-hud` 读；字段定义见 §3.4.0/§3.4.5）**

导航状态示例（S1）：

```json
{
  "version": 2,
  "source": "vision",
  "timestamp": 1798636800000,
  "updatedAt": 1798636800042,
  "active": true,
  "state": "S1",
  "stateConfidence": 0.93,
  "layout": "full",
  "navActive": true,
  "displayable": true,
  "displayReason": "nav_lane",
  "rejectReason": "",
  "highlightAdopted": true,
  "stableFrames": 2,
  "mapContext": {"ok": true, "mapPalette": 0.81, "blueArrow": 1, "scaleBar": 0, "edgeDensity": 0.11, "photoScore": 0.05, "menuScore": 0.08, "letterbox": false},
  "confidenceThreshold": 0.65,
  "app": "amap",
  "side": "LHD",
  "roi": {"name": "laneCardBottom", "x": 14.5, "y": 32.6, "w": 19.0, "h": 9.2},
  "lanes": [
    {"hi": false, "follows": ["straight"], "others": [], "info": "NONE", "glyphX": 0, "glyphW": 12},
    {"hi": true,  "follows": ["straight"], "others": ["left"], "info": "NONE", "glyphX": 14, "glyphW": 14},
    {"hi": false, "follows": ["left"], "others": [], "info": "NONE", "glyphX": 30, "glyphW": 12}
  ],
  "recommendedLaneIndex": null,
  "confidence": 0.87,
  "quality": {"perimeterMatch": 0.92, "fgRatio": 0.063, "arrowCount": 3, "brightRatio": 0.58, "frameStable": 2, "geometryOk": true, "cellWCV": 0.04, "baselineDev": 0.03, "highlightContrast": 1.9},
  "frame": {"w": 1920, "h": 720, "format": "bgra32", "seq": 1234, "captureMs": 186},
  "stale": false,
  "ageMs": 42,
  "reason": ""
}
```

非导航状态示例（S2 全屏地图，满足非导航显示条件，L-lane 上屏）：

```json
{
  "version": 2, "source": "vision", "timestamp": 1798636860000, "updatedAt": 1798636860032,
  "active": true, "state": "S2", "stateConfidence": 0.90, "layout": "full", "navActive": false,
  "displayable": true, "displayReason": "non_nav_lane", "rejectReason": "",
  "highlightAdopted": true, "stableFrames": 3,
  "mapContext": {"ok": true, "mapPalette": 0.78, "blueArrow": 1, "scaleBar": 1, "edgeDensity": 0.12, "photoScore": 0.04, "menuScore": 0.06, "letterbox": false},
  "confidenceThreshold": 0.85,
  "app": "amap", "side": "LHD", "roi": {"name": "laneCardBottom", "x": 14.5, "y": 32.6, "w": 19.0, "h": 9.2},
  "lanes": [
    {"hi": false, "follows": ["straight"], "others": [], "info": "NONE"},
    {"hi": false, "follows": ["straight"], "others": [], "info": "NONE"},
    {"hi": true,  "follows": ["straight"], "others": ["left"], "info": "NONE"},
    {"hi": false, "follows": ["left"], "others": [], "info": "NONE"}
  ],
  "recommendedLaneIndex": null, "confidence": 0.92,
  "quality": {"perimeterMatch": 0.88, "fgRatio": 0.071, "arrowCount": 4, "brightRatio": 0.61, "frameStable": 3, "geometryOk": true, "cellWCV": 0.03, "baselineDev": 0.02, "highlightContrast": 1.9},
  "frame": {"w": 1920, "h": 720, "format": "bgra32", "seq": 1301, "captureMs": 190},
  "stale": false, "ageMs": 32, "reason": ""
}
```

拒显示例（核心字段）：`{"state":"S2","navActive":false,"active":true,"displayable":false,"displayReason":"","rejectReason":"not_map","confidence":0.90,"stableFrames":3,"mapContext":{"ok":false,"photoScore":0.82,"menuScore":0.12,"letterbox":true},"lanes":[...]}`；或 `rejectReason:"low_confidence"`（confidence 0.80<0.85）/`"unstable"`（stableFrames 2<3）/`"geometry_reject"`/`"no_lanes"`/`"stale"`。

- `lanes.length`：导航 `active=true` 时 1..8；**非导航要求 2..8**（仅 1 条 → `no_lanes` 拒显）；`follows/others` 只用 §3.4.3 归一化枚举（`straight, slight_left, left, sharp_left, uturn_left, slight_right, right, sharp_right, uturn_right`；`bus/variable` 预留）；`info∈NONE|BLOCKED|ELLIPSIS`；导航中 `hi=true` 至少一条时窗口跟随；非导航仅 `highlightAdopted===true` 时才允许 `hi=true` 并画橙胶囊，否则强制全部 `hi=false` 画普通车道。
- **新鲜度（v2.1）**：独立于 `nav.json`；`carwith-vision` 写 `stale = (now - timestamp) > 5000 ms`；`hud_nav` 只接受 `displayable===true && active===true && stale===false`，且 **导航 S1/S3：`now-timestamp ≤ 3000 ms`；非导航 S2/S4：`≤ 5000 ms`**；`age>1500 ms` 不主动重绘/置信衰减；不满足：导航隐藏车道条切 L2/L2h、非导航 HIDDEN（保留期同时受 `navEndHoldMs=5000` 限制，明确拒绝立即清空）。**车道更新不得刷新 nav 的 stale**。
- **验证规则**（`hud_nav` 侧，v2.1）：① 导航 SHOW 时接受 `state∈{S1,S3} && navActive===true && displayable===true`；② 非导航时接受 `state∈{S2,S4} && navActive===false && displayable===true && rejectReason==="" && displayReason==="non_nav_lane" && confidence≥0.85 && stableFrames≥3 && mapContext.ok===true && quality.geometryOk===true`；③ `highlightAdopted!==true` 时渲染层强制 `hi=false`；④ 若 `layout/state` 与当前导航/布局不一致（如 nav active 但 state=S2）→ 拒用记 `nav_state_mismatch`；⑤ 非法字段/长度/枚举 → 整体拒用记 `lanesReason='schema'`，不做半截渲染；⑥ `displayReason` 与 `rejectReason` 互斥（displayable true 时 rejectReason 必须为空）。
- 若将来 navd 直接把 `lanes`/`laneSource`/`laneTimestamp` 写进 `nav.json`，优先 `lanes.json`，否则用 `nav.json.lanes`（需 `laneTimestamp` 新鲜：导航 ≤3000 ms、非导航 ≤5000 ms；当前无此字段 → 忽略空数组）。
- 调试计数/捕获状态在 `/run/carwith/vision.json`（`frames`、`captureMs`、`failStreak`、`backoffMs`、`lastError`、`grabberAlive`、`candidateTried`、`roiRejectedReason`、`state`、`enabled`、`stableFrames`、`mapContext`），随诊断包采集，不含原始帧。

**`/run/carwith/display.json`**（由 `ui_service.DisplaySettings.write_runtime` 写，`ui_service.py:317-327`；v2.2 扩键）：`{version, media, panel, xviewY, hud, hudProfile, hudShowLanes, hudNonNavLanes, hudSplitManeuver, hudSplitBaseSeconds, hudSplitMinMeters, hudSplitMaxMeters, hudSplitFallbackMeters, hudSplitHysteresisMeters, hudStageTransitionMs, hudSpeedFreshMs, hudGoalHint, updatedAt}`；缺省/非法按默认（`hud:false, hudProfile:'auto', hudShowLanes:true, hudNonNavLanes:true, hudSplitManeuver:true, T:18,MIN:300,MAX:800,fallback:500,H:50,transition:0,speedFresh:3000,hudGoalHint:true`）；每次轮询重读，任一变化 `hud_nav` 即时生效（不重启）。**`display.json` 中 `vision` 相关**：标定开关可由 UI/调试入口加 `display.visionCalibrate`（bool，默认 false；标定结束自动清）。

**`/run/cluster-render/status.txt`**（可选）：每 ~1 s 重写（conf:20-24）。解析（M1 固化）：
- `slot 0x3xx ...` 行：寻找 content `0x01000200|0x01000201` 且 map 状态 1..3 且 slot 状态 1|2 → `stock_guidance`；寻找 `0x321|0x322` 上非原厂引导/非白名单 content 且 map 1|2 → `stock_popup`（cluster-render 会自动 yield，这里作为二重防御）。参考 `nav_tracker.js:591-632` 的正则。
- panel fallback：寻找 `target panel` 行的 `fallback` / `0x01000400` 字样（M1 确认实际文本；若无法可靠判定则记录并在 M4 实车核验）。若检测到 → `panel_fallback`，让出 HUD。
- `target hud` 行：`shown / waiting / suspended / stalled / locked / disabled` 与 holder（用于日志/hud.json，不用来推断原厂引导）。

**`/dev/shm/mgu-hud/<id>` claim**（沿用 `hud_claim.js` 协议并自实现，不直接复制其文件到本仓库以规避许可混用；协议本身是文件约定）：

| 项 | 约定（`hud_claim.js:8-15,34-35,62-73,93-121`） |
|---|---|
| 目录 | `/dev/shm/mgu-hud`（env `MGU_HUD_CLAIMS` 可覆盖便于测试），权限 1777（sticky） |
| 我方文件 | `/dev/shm/mgu-hud/carwith_hud`，原子写（temp+rename）`{"held":true,"at":<ms>}\n`，仅 SHOW 时每 2 s touch |
| 失效 | 文件 mtime 距今 ≥ 6000 ms 或内容 `held!==true` 视为无主 |
| 释放 | `{"held":false,"at":<ms>}` 且停止 touch（文件保留，用于 `thisBoot()` 判断车机是否重启过） |
| 他人 | 读取目录下所有非 `.standing`、非 `.tmp`、非自己的文件：fresh 且 `held===true` → 别的 app 正在占 HUD → 我们让出；`*.standing` 中 `on===true` 且不是自己 → 固定 app 在 HUD 上 → 让出 |
| 自检 | 写目录失败（权限）→ 记录日志一次，不影响渲染（无法协调时按"没有其它 claim"保守处理？**不**：若无法读/写 claim 目录，优先不让出，但记录 `claimFailed`；M1 验证权限） |

### 5.4 输出契约：图层与渲染

| 模式/层（local name） | target / klass / z | 世界矩形 (x,y,w,h) | 像素 (`iw==w, ih==h`) | 内容 |
|---|---|---|---|---|
| **full** `banner` | `hud` / `overlay` / 20 | `(132, 100, 544, 38)` | 544×38 RGBA | §3.3.1 出口徽章+路名；空则 `visible:false` |
| **full** `main` | `hud` / `overlay` / 21 | `(408, 140, 268, 240)` | 268×240 RGBA | 右列：透视 AR 图标+距离+单位+文案+进度条+车道条（L1/L2/L3 都此矩形内） |
| **full** `then`（兼 `goalHint` 槽，v2.2） | `hud` / `overlay` / 22 | `(132, 140, 272, 60)` | 272×60 RGBA | 槽位优先级 `then`（下一 maneuver）> `goalHint`（当前 approach 目标动作）> 隐藏；`then` 存在时不画 goalHint；都无则 `visible:false` |
| **half** `main_h` | `hud` / `overlay` / 21 | `(440, 212, 208, 170)`（固定，L1h/L2h/L3h 共用） | 208×170 RGBA | 半屏唯一层：L1h 充满该矩形；L2h 内容块 `(440,228,208,150)`（局部 y 16..166）、L3h `(454,236,180,140)`（局部 (14,24)..(194,164)）居中排版；header/图标/距离/文案/进度条/5 格车道；L1h↔L2h 切换只重绘不重建层 |
| **half** `banner` / `then` | — | — | — | **不建/`visible:false`**；半屏 header 折叠在 `main_h` 内（优先级 `then > goalHint > 压缩路名`，v2.2） |
| **full 非导航** `main`（**L-lane/L4**） | `hud` / `overlay` / 21 | 复用 `(408, 140, 268, 240)` | 268×240 RGBA（仅车道区域有像素） | 仅车道条：格 44×54、最多 6 格（总宽 ≤264），行局部 x=`(268-n*44)/2`..、y=93..147（4 格 x=46..222，世界 454..630）；中心世界 `(542,260)`；banner/then `visible:false`/不建；无标题/转向/距离/`then` |
| **half 非导航** `main_h`（**L-laneh/L4h**） | `hud` / `overlay` / 21 | 复用 `(440, 212, 208, 170)` | 208×170 RGBA | 仅车道条：格 34×50、最多 5 格（总宽 ≤170），局部 x=19..189、y=60..110（世界 459..629 / 272..322）；无 header/文字/图标/横幅 |

- 创建：`cr.image({ target:'hud', klass:'overlay', z, x, y, w, h, iw:w, ih:h, visible:false, contend:false })`；**不设 `yield:0`**，不设 `exclusive`，不设 `prewarm/preload`（启动隐藏避免占槽位/提前拉场景）。full 模式三块固定层不常规 drop（`visible` 切换）；**非导航 L-lane/L-laneh 复用现有 `main`/`main_h` 层**（不新增层，层数仍 full 3 / half 1），只改绘制内容与脏矩形；导航↔非导航切换时同一 `main`/`main_h` 重绘整帧（不 drop）；**profile 切换（full↔half）**：drop 旧模式层（`cr.drop`）后按新 profile 建层（建议两套层名 `banner/main/then` 与 `main_h`，同 app id 下 z 均为 20..22），整帧上传后 `visible:true`；长期关闭/无导航且无非导航车道保持进程但层隐藏。
- 首次/重建连接（`'ready'`）：对所有当前可见层 `cr.pixels(ref, null, fullBuf)` 整帧，再 `set(visible:true)`；断线重连自动重放层（client :44-52），`ready` 回调里整帧重灌。
- 局部更新：`cr.pixels(main, [{x:…, y:…, w:…, h:…}], packed)`（`rects` 像素按 rect 顺序打包，≤16 rect，client :1064-1107）。full 推荐脏矩形：距离数字区 `{x:124, y:8, w:136, h:78}`（L1）或 `{x:134, y:52, w:130, h:80}`（L2/L3）≈41–42 KB；进度条 `{x:124|134, y:112|166, w:126, h:8}`；整个 main 257 KB（布局/车道/图标/路名/阶段切换整帧）；phase 淡入时图标+文案区约 `{x:88,y:16,w:120,h:96}` ≈ 46 KB×2 帧。half `main_h` 全帧 208×170×4 = 141,440 B ≈ 138 KB；距离数字脏矩形 `{x:104,y:8,w:100,h:58}` ≈ 23 KB；图标/文案区 `{x:88,y:16,w:120,h:88}` ≈ 42 KB×2（淡入）。**非导航 L-lane 脏矩形**：`main` 车道行 `{x:2, y:93, w:264, h:54}` ≈ 57 KB（仅车道变化时）；**L-laneh**：`main_h` 车道行 `{x:19, y:60, w:170, h:50}` ≈ 34 KB；导航↔非导航切换/高亮采纳变化整帧重绘（main 257 KB / main_h 141 KB）。
- 大小/带宽核算：full 全帧 405,248 B ≈ 396 KB 首次/全重绘；half 全帧 141,440 B ≈ 138 KB（更小，因为只 1 层）；距离 1 Hz 局部更新 full ≈42 KB/s、half ≈23 KB/s；极端 10 Hz 仍 < 420 KB/s，远低于 HUD 可用上限 2750 KB/s；自约束稳态 <250 KB/s。z 顺序：then(22)、main/main_h(21)、banner(20)（同 target 不重叠，仅争用兜底）。
- `target` 事件：`hud` 的 `shown` 才认为可见；`waiting/suspended/stalled` 记 hud.json 并在 >5 s 时隐藏；`quarantine` 事件 → 立即停止发送并写 `yieldReason='quarantine'`，不重试。
- 尺寸适配：`cr.on('ready')` 时检查 `cr.targets`（hello 字符串，格式 M1 确认）若 `hud` 不在或报告 `480x240` → 不建层/隐藏，`hud.json.hudSize='480x240'` 记录 `hud_wrong_size`（G32 预期 800×480；F 系列 480×240 的等比缩放版仅作为后续适配项，不在本期承诺）。**注意**：`targets` 的 `800x480` 不表示 full/half；半屏由 `hudProfile` 决定，与 target 尺寸判断正交（§2.6）。

### 5.5 渲染实现要点

- **Canvas 与 PNG**：`hud_render.js` 用 `cluster_media.js` 的 `Canvas`（RGBA buffer、`blend/fillRect/fillRoundRect/strokeRoundRect/fillCircle/strokeCircle/drawLine/drawRgba/drawText/clear`，:180-420）为基础；补充 `strokePolyline`（圆头/圆角近似：逐段 `drawLine` + 关节 `fillCircle`）、`fillPolygon`（扫描线/非零环绕）、`strokeArc`/`fillArc`（环岛透视椭圆弧）、`strokeDashedRoundRect`、`fillRoundedRect`、`drawEllipse`、`fillQuadGradient`（竖直两段/多段线性色带近似，用于路面/路径/箭头主面）、`transformPoints`（按 `hw(y)` 投影地面坐标）。**v2 图标层**：`hud_icons_ar.js`（或 `hud_render.js` 内模块）导出 `drawManeuverIcon(ctx, kind, x, y, size, opts)`，内部分 6 层函数 `drawGround/drawRoad/drawGrid/drawPathBand/drawArrow3D/drawTarget` + `drawBadges`，所有视点常量/坐标/颜色集中定义并与 §3.3.2 示例一一对应；**不依赖 CarWith 的 320×320 PNG**（`nav-icon.png` 仅调试对照）。PNG 编码器仅离线 `--dump-dir` 用（`zlib.deflateSync`，RGBA 8-bit，filter 0，自写 IDAT/IEND），不用于线上（线上传原始 RGBA）。
- **布局/阶段/半屏/L-lane**：`hud_layout.js` 导出 `resolveProfile(displaySettings, viewportConfig)`、`viewportFor(profile)`、`clampHalfOverflow(rect)`、`resolveHudMode({navState, lanes, hold})`（nav L1-L3/L1h-L3h、非导航 L-lane/L-laneh、HIDDEN、nav_end_hold）；`hud_stage.js` 按 §3.3.6 伪代码实现纯函数（另含 `buildGoalHint`/`resolveHintSlot`/`hintDisplayText` v2.2）——`then` > `goalHint` > 压缩路名，全高 `then` 槽与半屏 `header` 共用同一 `resolveHintSlot`，避免两套优先级漂移；`hud_render.js` 按 `{profile, mode, layout, stage, plan, lanes, highlightAdopted}` 生成层矩形与脏矩形；half 仅画 `main_h`，header 优先级 `then > goalHint > 压缩路名`（v2.2），车道 5 格；**非导航 L-lane/L-laneh 只调用车道条绘制函数（§3.4.4 样式，全高 44×54/半屏 34×50），不画图标/文案/横幅/标题**；`highlightAdopted!==true` 时渲染入口强制 `hi=false`。
- **字体**：启动时 `loadFont(FONT_DIR)` 惰性——仅在 `display.hud===true` 且首次 SHOW 前加载，或 `--dump-dir` 强制加载；复用 `drawText(font,text,x,y,maxW,size,color,align,bold)`（`cluster_media.js:370-420`）与 `fitText`（:133-142）。36px 图集放大到 56–64px 会略软，M2 如观感不佳再生成 HUD 专用 64px ASCII 数字子集（`tools/generate_cluster_font.py` 可加 `--charset digits`，内存增量小；中文路名仍用全图集）。图集覆盖 GBK（21914 字形，含 CJK/标点/省略号），生僻 Ext-B 字符回退 `?`（README:133 已知限制）；半屏 16px/44px 等尺寸均来自同一图集缩放，M2 检查小字号清晰度。
- **视觉识别实现**（`payload/vision/`，独立进程，不在 `hud_render.js`）：解析 `center.rgb`（按字节数判 BGRA32/RGB24 及尺寸，支持 1920×720/1440×540/1280×480 或已知分辨率；M1-V 固化）→ 4 状态判别 → ROI 候选顺序/动态锚点 → 背景/前景/护栏/span/几何分类 → **v2.1 非导航：`mapContext`（96×36 降采样 + 蓝自车箭头/比例尺小连通域/照片/菜单/黑边分）+ 几何自检（等宽/基线/方向）+ 3 帧一致 + 高亮采纳判定**；导航 2 帧确认/1500 ms 桥接 → 写 `lanes.json`/`vision.json`（含 `displayReason/rejectReason/stableFrames/mapContext/highlightAdopted`）；休眠/退避/指纹去重见 §1.8 与 §3.4.0/§3.4.5。**不复用上游 `lane.rgba` 裁图**，只输出结构化 `lanes`。
- **离线预览**：`node payload/cluster/hud_nav.js --dump-dir docs/hud-drafts --fixture fixtures/roundabout3.json` 输出每层 PNG（透明）与合成在 800×480 深色/浅色底上的 `hud-<case>.png`；M2 增加 `--profile full|half`、`--stage approach|action`、`--age` 及图标大图导出（供设计稿评审；**不改本稿**已有 SVG 文件）。

### 5.6 配置与 UI 设置（关键风险点）

**配置键（v2.1 完整清单；`/var/opt/carwith/config.json` → `display.*`，运行时镜像 `/run/carwith/display.json`；v2.1 决策 D3/D4 已定默认）**

`display.hud`（bool，默认 **`false`**，M1/M4 实车通过后评估改默认 `true`）；`display.hudProfile`（`'auto'|'full'|'half'`，默认 `'auto'`→当前解析为 full；**已定 D4**）；`display.hudShowLanes`（bool 默认 `true`，车道总开关）；**`display.hudNonNavLanes`（v2.1 新增 bool 默认 `true`，非导航 L-lane 显示开关，**已定 D2**；设 false 时非导航不显示且不启用导航结束 5 s 保留）**；`display.hudSplitManeuver`（bool 默认 `true`）；`display.hudSplitBaseSeconds`（默认 18，8..30）；`display.hudSplitMinMeters`（默认 300，100..1000）；`display.hudSplitMaxMeters`（默认 800，300..1500 且 ≥Min）；`display.hudSplitFallbackMeters`（默认 500，100..1500）；`display.hudSplitHysteresisMeters`（默认 50，0..150）；`display.hudStageTransitionMs`（`0` 或 150..300，默认 0）；`display.hudSpeedFreshMs`（默认 3000，1000..10000）；**`display.hudGoalHint`（v2.2 新增 bool 默认 `true`：控制 approach 阶段 `goalHint` 目标动作预告是否显示；不影响 `then`）**；`display.visionCalibrate`（bool 默认 false，标定临时开关）。**阶段默认值 `18/300/800/500/50/0` 已定（D3，§8.2）**；可选只读覆盖 `/var/opt/carwith/hud-viewport.json`（M1-H 调参用，字段同 `hudViewport`，校验失败忽略并日志）。
> 非导航内部常量（不走用户配置）：`NONNAV_MIN_CONFIDENCE=0.85`、`NONNAV_STABLE_FRAMES=3`、`NONNAV_MAX_AGE_MS=5000`、`NAV_END_HOLD_MS=5000`、`NAV_LANE_MAX_AGE_MS=3000`、`HIGHLIGHT_MIN_CONFIDENCE=0.90`、`HIGHLIGHT_MIN_CONTRAST=1.6`；如需实车微调，随版本常量/`vision-config.json` 更新，不新增 UI 配置行。

| 位置 | 现状 | 需要改动（v2.1） |
|---|---|---|
| `payload/netd/config.py:18-41` `DEFAULT_CONFIG` | `display: {media:true, panel:true, xviewY:22}` | 加 `"hud": False`、`"hudProfile": "auto"`、`"hudShowLanes": True`、**`"hudNonNavLanes": True`**、`"hudSplitManeuver": True`、`"hudSplitBaseSeconds": 18`、`"hudSplitMinMeters": 300`、`"hudSplitMaxMeters": 800`、`"hudSplitFallbackMeters": 500`、`"hudSplitHysteresisMeters": 50`、`"hudStageTransitionMs": 0`、`"hudSpeedFreshMs": 3000`、**`"hudGoalHint": True`**、`"visionCalibrate": False`。**`_merge`（:48-60）严格拒绝未知键**：不改 DEFAULT_CONFIG 的话，任何含新键的配置都会 `ConfigError: unknown config key: ...`，`carwith-netd` 启动失败（v0.10.2 前车之鉴）。 |
| `config.py:92-133` `validate_config` | `for key in ("media","panel"): isinstance(bool)`（:123-125） | 校验：`display.hud`、`hudShowLanes`、**`hudNonNavLanes`**、**`hudGoalHint`**、`hudSplitManeuver`、`visionCalibrate` 为 bool；`hudProfile ∈ {auto,full,half}`；数值键为 int 且范围如上（bool 不算 int）；`hudSplitMinMeters ≤ hudSplitMaxMeters`；`hudStageTransitionMs === 0 || 150≤v≤300`；`hudSpeedFreshMs` 范围。错误消息格式沿用 `display.<key> must be ...`。旧配置缺键 → `_merge` 用默认（`hudNonNavLanes` 默认 true）；`_normalize_legacy_display`（:63-89）不必改动（若旧配置含未知旧键仍按既有逻辑拒绝）。 |
| `config-default.json:15-19` | media/panel/xviewY | 补齐上述默认值（含 `"hudNonNavLanes": true`） |
| `payload/ui/ui_service.py:268-361` `DisplaySettings` | `KEYS=("media","panel")`；`state` 无 hud；`_save()` 用 `self.snapshot()` **整体替换** `cfg["display"]`（:329-339） | **必须** `KEYS` 扩为所有 `display.*` 新键（或显式白名单保留），`state` 带默认值，`load()` 容忍缺失并按类型读取，`snapshot()/write_runtime()` 输出全部键（`display.json` 与 `config.json` 一致）。否则用户在 UI 改任意显示项时 `_save()` 会把 `display.hudProfile/split/hudNonNavLanes...` **抹掉**回默认！`display-set` 需支持 `key ∈ {...,'hudProfile','hudShowLanes','hudNonNavLanes','hudGoalHint','hudSplitManeuver'}`（枚举/布尔）。 |
| `packages/projection-app/src/ui_model.js:74-102` `displayLabel/displayView` | 2 个开关（媒体/扩展区），计数 `/2` | 显示设置行扩为：`hud`（开关）、`hudProfile`（三档选择：`自动(全高)`→`全高`→`半屏` 循环或子菜单）、`hudShowLanes`（开关"车道视觉"）、**`hudNonNavLanes`（开关"非导航车道"，v2.1 新增，默认开）**、**`hudGoalHint`（开关"目标动作预告"`随后左转…`，v2.2 新增，默认开）**、`hudSplitManeuver`（开关"阶段分解"）；`count`/状态文案按总行数调整；`displayLabel` 增 `HUD开/关`、`全高/半屏`、`车道开/关`、`非导航车道开/关`、`目标预告开/关`、`分解开/关`；旧快照缺字段按默认（`hudNonNavLanes:true, hudGoalHint:true`）。 |
| `packages/projection-app/src/app.js:525-530, 1025-1028` | 只绑定 `displayMedia`/`displayPanel` | 加 `displayHud`、`displayHudProfile`、`displayHudShowLanes`、`displayHudNonNavLanes`、**`displayHudGoalHint`**、`displayHudSplitManeuver` 行与对应 `_command('display-set', {key,on/value}, 'display', ...)`；文案示例：HUD 开关"无导航/冲突时自动让出原厂 HUD；非导航地图可显示车道条"；半屏"仅在 iDrive 设置 > 显示器 > 抬头显示 开启'降低高度/Reduced height'时选择"；车道"视觉识别失败自动隐藏车道条"；非导航车道"非导航地图通过高置信+地图上下文校验后仅显示车道条（L-lane）"；目标动作预告"approach 阶段无 then 时在提示槽显示'随后 左转 2.0 km'（goalHint）"；分解"切换动作前先显示直行路面"。 |

**降级兼容**：新 UI + 旧 `ui_service`（不认识新键）→ `display-set` 返回 `未知显示项目`（`ui_service.py:346-347`）；旧 UI + 新 `ui_service`/`netd` → 配置缺新键 → 默认（`hud:false`、`hudProfile:auto` 等）；新配置 + 旧 `netd` → `unknown config key: ...` 导致 netd 启动失败——所以**升级必须整套组件一起发**（README 安装方式 A/B 已是整套 unit 部署；发布说明写明不可单独降级 netd/ui_service）。新增 `carwith-vision.service` 独立安装/停止不影响旧组件；旧版本不认识 `lanes.json`，忽略即可（无破坏）。

**回退/开关**：`display.hud=false`（UI/配置即时生效）→ `systemctl stop carwith-hud.service`/`disable` → unit 可加 `--no-hud` 启动参数（与 `cluster_media.js` 的 `--no-panel` 同风格，`cluster_media.js:68`；解析后直接不建层/进程常驻空转或退出 0）→ 卸载包。默认 false 意味着发布初期只有显式开启才显示。

### 5.7 故障与回退矩阵

| 故障 | 检测 | 行为 | 回退 |
|---|---|---|---|
| `nav.json` 缺失/坏 JSON/旧 schema | JSON.parse 失败、字段缺失 | 视为 `nav_inactive`：若 `lanes.json` 满足非导航 L-lane 条件则显示 L-lane/L-laneh，否则 HIDDEN；日志限频（每 5 s 一条）；不崩溃 | 原厂 HUD 自然可见（或非导航车道条，失败则隐藏） |
| `navd` 停/崩溃 | 文件不更新（age 涨） | 6 s stale（navd 仍在写时）/7 s failsafe 后按非导航路径：新鲜非导航 L-lane 可继续，否则最多 5 s 保留后 HIDDEN | 同上 |
| `cluster-render` socket 不在 | client 自动重连退避 250/500/1000/2000 ms（`cluster_render_client.js:65, 254-268`） | 不写 hud.json 为 visible；日志；不忙等 | 修复后 ready 自动恢复 |
| `cluster-render` 拒绝层（refused）/error | `refused`/`layer` 事件 | 记录 reason 到 hud.json；不循环重建层 | 隐藏 |
| 目标 `hud` 不可用/尺寸不符 | hello targets / target 事件 `disabled`/`error` | `hud_unavailable`/`hud_wrong_size` hidden，停止重试 | 关闭功能 |
| `quarantine` | 事件 | 停发，记 reason；到下次点火/服务重启自动消失（`cluster_render_client.js:404-409`） | 不重试 |
| 渲染异常（JS 异常） | try/catch 包裹每轮 tick | 记日志、隐藏层、不退出进程；连续 5 次异常 → 释放 claim 仅保留 hidden | 进程可停 |
| 字体加载失败 | `loadFont` 抛错 | 记错误，hidden（不画无字体半成品）；不崩溃 | 修复文件/停服务 |
| claim 目录不可写 | fs 异常 | 记 `claimFailed`，仍可显示（不阻断）；不写 `.standing` | — |
| 原厂引导/弹窗/panel fallback | status.txt / target 事件 | 让出 hidden + `hold(false)` | 条件消失后重新 SHOW |
| 告警/开门锁槽 | target 事件 `suspended` | 等待，不重绘；超过 5 s 仅停止新写入；数据 stale 仍按 staleness 隐藏 | 解锁后放回已加载场景，重发整帧 |
| **v2.1：`winston-grabber` 缺失/超时/尺寸不符/权限失败** | 视觉服务 capture 失败（已定路线 A 的失败面） | 退避 3/10/30/60 s；`lanes.json.active=false, rejectReason=capture_failed|grabber_missing`；`vision.json.lastError`；**不擅自转 B 路线**；不影响 nav/HUD 其它元素 | 导航中隐藏车道条切 L2/L2h；非导航 HIDDEN（保留期外）；停 `carwith-vision` 即完全回退 |
| **v2.1：`lanes.json` 缺失/坏 JSON/schema 不符/过期** | `hud_nav` 读失败或字段校验失败 | `lanesValid=false`；日志限频；`lanesReason`/`lanesRejectReason` 写 hud.json；不崩溃 | 导航中切 L2/L2h；非导航 HIDDEN（导航结束最多 5 s 保留后清空）；转向/距离/阶段照常 |
| **v2.1：视觉低置信/封面或歌词误识别/非地图/几何失败** | 识别结果 `displayable=false` 且 `rejectReason ∈ low_confidence|not_map|unstable|geometry_reject|no_lanes|roi_rejected` | 永不输出可展示车道（`displayable=false`）；非导航明确拒绝立即清空保留行、不等 5 s；`not_map` 含全屏播放器/封面/列表/菜单/倒车 | 导航切 L2/L2h；非导航 HIDDEN；M4 抓错例回归；可关 `hudNonNavLanes` 或停 vision |
| **v2：`display.hudProfile='half'` 但实车未标定/越界** | `hudViewport` clamp 日志 | 按默认 half 盒 + overflow 渲染并把 `overflowClamped`/照片差异写入 hud.json；M1-H 未通过前 UI 标"实验/待校准" | UI 选回 `full`/`auto` 即时切换；停服务回退 |
| **v2：`hud_stage` 输入异常（速度 NaN/负值/配置越界）** | 配置校验 + 状态机 clamp/默认 | 速度非法走 fallback 500 m；配置越界拒绝保存；异常 try/catch 保持上一 stage，不崩 | 关 `hudSplitManeuver` 即单阶段 |
| **v2：`vehicle.json` 停更** | age 超 `hudSpeedFreshMs`（3 s）后缓存 ≤10 s 再 fallback | `speedSource='cache'/'fallback'`；阶段阈值固定 fallback；不影响其它 | 恢复后自动回 `vehicle` |

### 5.8 调试快照与 API 输出（`/run/carwith/hud.json`）

每状态变化或每 1 s 原子写（模式 0644），供 `/api/debug`、调试包、诊断包与实车排查（不包含原始坐标/隐私）：

```json
{
  "version": 2, "updatedAt": 1798636800000,
  "enabled": true, "configHud": true, "visible": true,
  "profile": "full", "profileSource": "manual-full",
  "mode": "nav", "layout": "L2", "yieldReason": "",
  "displayReason": "", "rejectReason": "", "holdRemainingMs": 0,
  "nav": {"active": true, "stale": false, "ageMs": 420, "actionCode": 2,
          "modifierCode": 11, "kind": "unknown", "distanceMeters": 3300,
          "distanceText": "3.3", "unit": "km", "roadName": "东平大道",
          "segmentTotalMeters": 3700, "lanesValid": false, "laneCount": 0,
          "lanesReason": "missing", "lanesRejectReason": "capture_failed",
          "thenPresent": false, "exitNumber": ""},
  "maneuverPlan": {"kind": "unknown", "split": false, "stage": "single", "stageIndex": 0, "stageCount": 1,
                   "displayKind": "unknown", "displayLabel": "前方路口", "decomposedFrom": null,
                   "stageThresholdM": 500, "stageThresholdRawM": 500, "hysteresisM": 50,
                   "speedKmh": null, "speedSource": "fallback", "thresholdT": 18,
                   "thresholdMin": 300, "thresholdMax": 800, "distanceAtSwitchM": null,
                   "stageChangedAt": 1798636790000, "stageReason": "unknown_no_split",
                   "maneuverKey": "2:11:东平大道:3700", "locked": false, "subStage": null,
                   "goalHint": null, "goalHintEnabled": true, "hintSource": ""},
  "lanesFile": {"present": false, "ageMs": null, "state": null, "confidence": null,
                "confidenceThreshold": null, "stableFrames": 0, "mapContextOk": null,
                "geometryOk": null, "highlightAdopted": null, "displayReason": "",
                "rejectReason": "capture_failed", "source": null, "displayable": false, "roi": null},
  "vision": {"daemonAlive": false, "grabberAlive": false, "failureStreak": 0, "backoffMs": 0,
             "lastError": "", "captureMs": null, "state": null},
  "overflow": {"up": 0, "down": 0, "left": 0, "right": 0, "clamped": false},
  "stageTransition": "cut",
  "layers": {"banner": true, "main": true, "then": false, "main_h": false},
  "renderedKey": "nav|full|L2|single|unknown|3.3|km|东平大道||...",
  "upload": {"bytesTotal": 412000, "lastFrameBytes": 41800, "frames": 3},
  "claim": {"held": true, "others": [], "standingOn": false, "failed": false},
  "target": {"state": "shown", "holder": "carwith_hud", "size": "800x480", "quarantine": ""},
  "errors": []
}
```

- **集成**：`ui_service.py` 的 `/api/debug` `files` 增 `hud`（读 `/run/carwith/hud.json`）与 `lanes`/`vision`（读 `/run/carwith/lanes.json`、`vision.json`，若存在）；`/api/bundle` 与 `diag/collect_diag.py` 增加 `hud.json`、`lanes.json`、`vision.json`（及可选 `hud-note.txt`、`vision-config.json`）；`ui_service`/`diag` 测试同步（参考 v0.10.5 加 `protocol.json` 的做法，`v0.10.5-changes.md:24-30`）。标定抓帧原始图**不**进诊断包（隐私/体积）；仅保留 `vision.json` 计数与最近拒绝原因。
- **注意**：`hud.json` 不包含完整 `payloadHex`/路名以外个人信息；`lanes.json` 不含原始像素/坐标外的屏幕内容；路名已有隐私提示（README:134），分享前脱敏。

- **v2.1 非导航调试字段**：`mode ∈ {nav, non_nav_lane, hold, hidden}`；`displayReason ∈ {nav_lane, non_nav_lane, nav_end_hold, ""}`；`rejectReason` 透传 `lanes.json` 或 `nav_state_mismatch`/`schema`；`holdRemainingMs` 仅在导航结束保留期 0..5000；`lanesFile` 含 `confidenceThreshold/stableFrames/mapContextOk/geometryOk/highlightAdopted/displayReason/rejectReason`；`layers` 在 L-lane/L-laneh 下仅 `main` 或 `main_h` 为 true，`banner`/`then` 为 false。
- **v2.2 goalHint 调试字段**：`maneuverPlan.goalHint`（approach 且 kind 已知且 `hudGoalHint` 开时非 null，否则 null）、`goalHintEnabled`、`hintSource ∈ {then,goalHint,roadName,""}`；全高 `then` 层在显示 `goalHint` 时仍为 `layers.then=true`（槽位复用），`hintSource` 区分内容来源；`goalHint` 与其距离从不写入 `nav.json`/`lanes.json`。

### 5.9 navd/NavState 的后续扩展建议（非本期必需，但契约先定）

- 若抓包确认出口/环岛/then/车道字段：`extract_turn_candidate` 增字段读取，`observe` 写入 `maneuver.exitNumber`、`maneuver.roundaboutExit`、`then`；映射表放 `hud_nav`（`hud_maneuver_map.json` v2，含 `split`），navd 保持纯协议。
- **v2：`lanes.json` 外置方案已定为视觉主路线**：navd 不改；`carwith-vision` 写 `/run/carwith/lanes.json`；`hud_nav` 只做消费者，不内嵌抓帧（避免把 HUD 进程与视觉服务/权限/功耗耦合）。若未来协议直接给车道，navd 可在 `nav.json` 增 `lanes/laneSource/laneTimestamp`，`hud_nav` 按 §5.3 优先级消费，消费逻辑不变。
- `junctionImage` 字段目前只写 PNG/JPEG；HUD 不直接使用（视觉服务的 3D 路口图检测只服务车道 ROI 锚定，不画路口图），仅保留在诊断里。
- **阶段分解不扩展 navd**：`stage/maneuverPlan` 是 HUD 侧派生状态（`hud_stage.js`），若未来 `0x10030` 出现环岛/出口/多阶段字段，仅扩展映射与状态机输入，不改变 `nav.json` 既有字段语义。

---

## 6. 里程碑与验证

> 顺序遵循 `project-plan.md:167-172`：先证明通道可绘制/可隐藏/可恢复原厂，再补字段、再设计定稿、再实现道路验证。v2 将原 M1 拆为 **M1-H（HUD 通道 + 全高/半屏尺寸标定）** 与 **M1-V（中控视觉取帧 + 4 状态 ROI 标定）**，两者可并行（不同实车工况/时间）。M1-H 不通过则路线 B 暂停；M1-V 不通过只把车道条降级为 L2（不阻塞转向/阶段/半屏实现，但需向用户明确车道功能未交付）。

### M1-H：HUD 通道 + 全高/半屏尺寸实车验证（只做测试图层，不做业务 UI）

**目的**：证明 G32 上 `target:'hud'` 可安全绘制、可隐藏、可恢复原厂；标定真实几何/安全区/让出信号；**标定 iDrive 7 HUD 高度档与 "Reduced height" 下车机标称 800×480 场景的实际可见区与原厂元素位置**（§2.6，对应要求 4）。

**步骤/验证项**

1. 实车 `systemctl status cluster-render`；读 `/run/cluster-render/status.txt` 与 `cluster-render status`：确认 `targets` 含 `hud`、`slot 0x323` 状态、`target hud` 行、scene `0x01000400`、尺寸（800×480 或其它）；**确认 status/hello 是否暴露任何 HUD 高度/Reduced height 信息**（预期没有）。
2. 用测试客户端（独立 app id，如 `carwith_hud_probe`）在 `target:'hud'` 建 800×480 全幅标尺层：边框矩形 + 网格（每 50px 刻度、坐标数字 0/132/408/440/648/676/800、y 0/100/202/208/228/384/480）+ 四角 L 标 + 中心十字 + **重影分界标记（y=228/384 与 x=132/408/676）**；拍照记录实际可见范围（投影 FOV/裁切/偏移），校验 132/676/100/384 安全框与 v2 半屏盒 132..676/228..384 是否落在可视区且不压原厂信息。
3. **M1-H 尺寸标定（新增）**：iDrive `CAR > Settings > Displays > Head-up display`：① 固定座椅/机位，在 Height 最低/中/最高（或各档）拍标尺；② `Reduced height` 关→开，各拍一次标尺与"标尺+原厂车速/限速/ACC/导航"同屏照片；③ 记录 Reduced height 下实际可见 y 范围（是否只显示下半、是否裁掉 y<228、原厂车速/限速/ACC/Arc 是否随之下移）、原厂元素像素区；④ 用 `/var/opt/carwith/hud-viewport.json` 临时覆盖 `hudViewport.full/half` 验证 `main_h (440,212,208,170)` 溢出 16px 是否全部可见且不压原厂；⑤ 产出 `hudViewport.full/half` 与 `reserved` 修订值，标明哪些来自实拍。
4. 空/纯原厂拍照：CarWith 未导航、巡航、ACC 开启、电话来电、媒体列表、门开/告警、**全高与 Reduced height 各工况**下原厂 HUD 内容（车速数字、限速圆牌、ACC 绿车/设定车速、Arc 弧线（若出现）、原厂导航箭头/路口图）位置，用标尺/网格照片标定其像素区域并更新 §2.3/§3.2 安全区；**特别记录 Arc 弧线出现条件与范围**（两种高度模式分别记录）。
5. 显示/隐藏/恢复时序：`visible:true` → 记首次出现时间；`visible:false`/client 断开 → 记录淡出、槽位释放（linger 3 s）与原厂 HUD 完全恢复的时间；重复 5 次无残留/闪烁；**full↔half 模式切换（drop/重建层）时序与恢复**各 3 次。
6. 原厂引导冲突：手机用宝马原厂导航/CarPlay/或触发原厂 HUD 路口小地图（若可）时看 `status.txt` 对应 slot 行与 target 状态，验证测试层是否被原厂覆盖/共存；固化 `0x01000200/0x01000201`、`hud_state`、弹窗 `0x321/0x322`、panel fallback 的解析正则。
7. `panel` 协同：`carwith-cluster` 正常运行（xView + BC 在 `panel 0x203`）时同时挂 `hud` 测试层；确认 `panel` 没有 fallback 到 `0x01000400`，hud/panel 同屏不互斥；如发生互斥/等待，记录 status 行并验证"检测到 fallback 就让出 HUD"的开关。
8. 让出/claim：写入假 `carwith_hud` 与另一 id 的 claim 文件测 `others` 判定；与其他 HUD 应用（若安装了 Redline/Cockpit+ 类）/原厂列表弹窗并存，确认自动让出与 1.5 s 后恢复；确认 `/dev/shm/mgu-hud` 权限（服务用户可写）；确认 `hud_claim` 约定与退出清理（重启后 tmpfs 清空）。
9. 预算/隔离：读 `budget`/`quarantine`/`refused` 事件与 status 上传计数；测试层 1 帧全幅约 1.5 MB（800×480×4）一次性上传，观察是否触发 `budget` hold/降速；**再实测 half `main_h` 一帧 141 KB 与 full 三帧 405 KB 上传耗时**；确认无 `quarantine`、无整屏黑/重启。
10. 多尺寸：确认 `hud_slot=auto` 在 G32 不会落到 `0x373/480×240`；若 hello 报其它尺寸，记录 `cr.targets` 字符串原样以便写判断。
11. 亮度/日夜：白天强光与地库/夜间各拍一次标尺与纯白/纯橙/新 AR 高光-暗面色块，评估过曝、重影、可读性；记录是否需要夜间降亮。
12. 原厂设置读取：尝试从车辆 DID/状态读取 HUD 高度/Reduced height 以决定 `auto` 能否自动识别（预期不可得；若可得则记录信号路径并更新 §3.2 的 `resolveHudProfile()`）。

**M1-H 验收标准**：① `hud` 在 G32 可稳定出图，标尺照片确认实际安全框（含 full 与 Reduced height 两套）；② 隐藏后 4 s 内原厂 HUD 完全恢复、原厂车速/限速/告警/原厂引导未被遮挡或破坏（两种高度都验）；③ 检测到原厂引导/弹窗/其它 claim 时测试层 ≤250 ms 隐藏；④ `panel 0x203` 与 `hud` 可共存或已明确 fallback 处理规则；⑤ 无 `quarantine`/整屏异常；⑥ 半屏 `main_h` 不压原厂且溢出 ≤20px 的假设被确认或修订；⑦ 产出《M1-H 实车报告》：status.txt 原文样例、标尺/各工况/两种高度照片、`hudViewport` 修订值、解析正则、风险结论。**未达标 → 终止或改道，不进入 M2 业务实现。**

### M1-V：中控视觉取帧与 4 状态 ROI 实车验证（v2 新增，对应要求 1）

**目的**：证明 G32 上可稳定按需复用 `winston-grabber`（**已定路线 A，§8.2-D1**）抓中控帧并跑通 4 状态 ROI/识别，产出可信 `lanes.json`；**同时验证非导航 L-lane（S2/S4）显示与拒显规则（已定 D2）**；不通过则导航中车道条按 L2 交付、非导航不显示 L-lane。

**步骤/验证项**

1. **抓帧能力**：确认 `/usr/bin/winston-grabber` 是否存在、版本、`-s center -n 1` 与回退参数是否可用；服务用户（root 或显式 hmi_5000/tm_oap_app）与 `XDG_RUNTIME_DIR=/run/wayland`、`WAYLAND_DISPLAY=wayland-0` 权限；记录抓帧输出尺寸/字节数/像素格式（1920×720 BGRA32 等）、`captureMs` p50/p95、失败模式/错误 stderr、tmpfs 写入耗时；确认抓帧不闪屏/不影响 CarWith 投屏播放。
2. **4 状态样本采集（S1–S4）**：在 CarWith 实车上分别制造并抓样，每状态至少 3 组、含白天/夜间（若有）：S1 全屏导航+CarWith 高德导航中（多车道/高速/路口卡）；**S2 全屏地图未导航（自由驾驶有车道条/推荐车道为正向样本）+ 全屏媒体/播放器/主页/菜单/倒车（负向样本）**；S3 分屏/浮窗导航中（CarWith 实际分屏如有；CarPlay Dashboard 若可）；**S4 分屏地图+媒体非导航（正向）与全媒体卡片/菜单（负向）**。每组保存：原始 `center.rgb`（放本地/调试目录，不进公开包）、`nav.json`、`protocol.json`、`state` 标注、ROI 框截图；同时用手/手机 CarPlay 对照上游默认 ROI 验证 `laneUpper` 等是否适用于 CarWith 布局。
3. **ROI 标定与 `mapContext` 校准**：按 §3.4.0 候选顺序跑 `laneCardBottom`/`laneUpper`/`laneUpperShifted`/`laneLower`/`laneDashboard` 等，记录每状态命中 ROI 与检测框；用标定页/`vision-config.json` 微调并固化；**收集 S2/S4 地图正向与播放器/封面/列表/菜单/倒车负向样本各 ≥10 帧，标定 §3.4.5-B `mapContext` 阈值（mapPalette/edgeDensity/blueArrow/scaleBar/photo/menu/letterbox）与非导航置信门槛/3 帧规则**；对 Baidu/Apple/CarWith 分屏新增 ROI 样本（无样本则 `enabledApps` 不启用）。
4. **抗误识别专项（v2.1 更新）**：**非导航负向**：S2/S4 全屏播放器、媒体封面、歌词、列表、菜单、设置页、CarPlay 主屏、倒车影像、地图 POI 文字/限速圆牌等各 5 帧，要求全部 `displayable=false`、`rejectReason ∈ {not_map,low_confidence,geometry_reject,no_lanes}`（**0 误显上屏**）；**非导航正向**：S2/S4 真实地图带 2–6 车道样本（含推荐/无推荐/弱高亮）要求 ≥90% 帧正确显示 L-lane/L-laneh 且方向/高亮采纳正确（弱高亮必须降级普通车道）；S1/S3 真实车道条 ≥95% 帧方向/推荐与屏幕一致（人工对照）。
5. **性能/预算**：记录导航 1/2/4 次/s 与**非导航 0.5–1 次/s** 抓帧时 CPU（grabber+vision）、内存峰值、tmpfs 写入、对 HUD 轮询/投屏帧率/音频的影响；验证 3/10/30/60 s 失败退避与 HUD 关闭/无地图休眠 0 抓帧；25 分钟导航+非导航压力测试无泄漏/无掉帧。
6. **输出/降级联调（v2.1 更新）**：写 `lanes.json`（含 `displayReason/rejectReason/stableFrames/mapContext/highlightAdopted`）→ `hud_nav` 消费 → 导航全高/半屏车道条 + **非导航 L-lane/L-laneh 仅车道条**；模拟低置信/未稳定/非地图/几何失败/过期/缺失/坏 JSON 确认：导航 3 s/非导航 5 s 过期、导航结束 5 s 保留（明确拒绝立即清空）、导航↔非导航 2 次确认切换、`hudNonNavLanes=false` 不显示。
7. **标定页安全**（若实现）：热点接口绑定、token/TTL、不暴露原始帧、结束即关。

**M1-V 验收标准**：① `winston-grabber` 可按需稳定抓帧（或明确不可用 → 记录并触发路线降级；不转 B 路线）；② S1–S4 四状态样本与 ROI 数值齐全，S1/S3 车道识别准确率 ≥95%；**S2/S4 正向地图样本 ≥90% 正确 L-lane/L-laneh 显示、负向播放器/封面/列表/菜单/倒车 0 误显**；③ `lanes.json` v2.1 契约/新鲜度（导航 3 s/非导航 5 s）/5 s 保留/降级联调通过；④ 性能在预算内（抓帧/识别不导致 HUD/投屏异常）；⑤ 产出《M1-V 实车报告》：抓帧耗时/格式、四状态 ROI 表、`mapContext` 阈值、误检/漏检回归样本、`vision-config.json`、风险与结论。

### M2：离线渲染与设计稿（dump PNG + 单测）

- 实现 `hud_render.js` + `hud_layout.js` + `hud_stage.js` + `hud_maneuver_map.json`（v2 含 `split`）+ `--dump-dir/--fixture/--profile/--stage`；生成：
  - `docs/hud-drafts/hud-l1-right-4lanes.png`、`hud-l1-roundabout3-6lanes.png`、`hud-l2-straight.png`、`hud-l3-turn-only.png`（full 800×480 透明合成在深色/浅色底）；
  - **v2 半屏**：`hud-half-l1h-approach.png`、`hud-half-l1h-action.png`、`hud-half-l2h.png`、`hud-half-l3h.png`（208×170 层透明合成在 800×480 画布并标注 `half.overflow` 与 reserved 区）；
  - **v2 透视图标**：17 类 `docs/hud-drafts/icons-ar-*.png`（112×112 @4×，含 straight approach 与 action 两版）及 1×（112/84/36）清晰度对照；
  - **v2 状态图**：`hud-stage-*.png`（approach→action 对比、往返/环岛/匝道/合流/分流）、`hud-half-overflow-annotated.png`；SVG 设计稿按本文档 §3 坐标/令牌更新（含安全区与半屏注释版）。
  - **v2.1 非导航 L-lane**：`hud-lane-full-4lanes-highlight.png`、`hud-lane-full-4lanes-plain.png`（弱高亮降级）、`hud-lane-full-6lanes.png`、`hud-lane-half-5lanes.png`、`hud-lane-l2h-nav-end-hold.png`（版式示意），标注 `main`/`main_h`、行中心 `(542,260)`/局部 `(104,85)`、无标题/横幅/图标。
- 单测（Node，`tests/node/hud-render.test.js` + `hud-stage.test.js` + `hud-layout.test.js` + `hud-lanes-nonnav.test.js`）：`formatDistance` 全部边界（含 999/1000/990 滞回、null、0、10000）；`visualKey` 稳定性；full L1/L2/L3 与 half L1h/L2h/L3h 判定；`laneWindow`（full n=4,6,7,8；half n=3,5,6,7；高亮在两端/中间/无高亮）；**半屏溢出 clamp（up≤20、down≤0、不进 reserved、`overflowClamped`）**；**透视图标几何快照（像素 hash：17 类 × full/approach/action，`unknown` 兜底，透视点投影 `hw(y)` 数值断言）**；**阶段状态机 §3.3.6 表 28 条全部用例（含 v2.2 goalHint 23–28）**；**透视图标 `drawManeuverIcon` 基准快照：112/84/36 三档 × 17 类 × 4×（另 straight approach），并按 §3.3.2-F 断言 `P_end`/尖/底角推导坐标（±0.5px）与 `HUD_ICON_UNSELECTED_BAND_K=0.28`、`HUD_ICON_GRID_MIN_PX=88`/`HUD_ICON_RAIL_MIN_PX=48` 档位、环岛 e=1..4 弧长 90/180/270/360° 与 `>4` unknown**；`hud_maneuver_map` v2 未命中→`{unknown,split:false}`、旧 v1 兼容、`split` 规则；**非导航 §3.4.5-I 表 N1–N20 全部用例**（L-lane/L-laneh 判定、地图上下文/低置信/不稳定/几何失败拒显、高亮采纳/降级、导航结束 5 s 保留、stale 5 s 隐藏、2 次确认切换、`hudNonNavLanes` 开关）。
- **验收**：全部单测通过 + Windows 本地可跑（与 `tests/node/cluster-media.test.js` 同方式）；评审通过 PNG/SVG 草稿（含用户确认 AR 图标观感、半屏布局与 L-lane 版式）；单帧层字节与 §5.4 预算一致（full 405,248 B / half 141,440 B 误差 <1%）；代码仅 ES2017/Node 8 语法（CI 检查）。

### M3：模拟数据回放与状态机测试

- 夹具：真实 `nav.json` 序列（`bundle-20261230-100220` 的 84→0 + 跳 3700→3300 时间线，压缩/放慢为 1 Hz 回放；`bundle-20261230-132101` 的 41 m→stale 序列）+ **v2/v2.1 合成**：`lanes.json` S1/S3/S2/S4 成功/低置信/不稳定/非地图/几何失败/高亮采纳与降级/过期/坏 schema、非导航导航结束 5 s 保留与明确拒绝、`hudProfile` full/half 切换、`vehicle.json` 速度序列（0/60/100/180/缺失/过期）、`then`/`exitNumber`/`roundaboutExit`、`hud_maneuver_map` 未标定/部分标定、故障 JSON。
- 用假 cluster-render Unix socket（Node `net.createServer`，记录 JSON 消息与 FRAME）跑 `hud_nav.js`：验证轮询、状态机、让出优先级、claim 文件、status.txt 解析、`hud.json` 输出、**profile 层切换（full 3 层 ↔ half main_h 1 层、旧层 drop）**、**阶段切换脏矩形/可选取舍淡入**、**`lanes.json` 导航 3 s/非导航 5 s 过期、S2/S4 L-lane/L-laneh 显示与拒显、导航结束保留 5 s/明确拒绝立即清空、导航↔非导航 2 次确认切换**。
- **验收**：① 导航中 action=3/module2=0 → 有有效行则 ≤250 ms 切 L-lane 保留 ≤5 s（无行/明确拒绝则 HIDDEN）；非导航无有效车道 → 下一轮询（≤125 ms）HIDDEN；stale → 导航显示随 nav ≤7 s 结束，非导航 L-lane 5 s 过期隐藏；② 出现原厂引导/其它 claim → ≤250 ms 隐藏；③ 距离变化只发脏矩形（full ≈42 KB、half ≈23 KB；L-lane 车道行 ≈57 KB、L-laneh ≈34 KB）且 visualKey 不变不发包；阶段切换只更新图标/文案脏矩形（硬切 1 帧 / 淡入 2 帧）；④ 断线重连后 ready 整帧重灌；⑤ 无异常崩溃（坏 JSON、缺字段、bool 型数值、超长路名、lanes 8 条、profile 非法、速度 NaN/负、非导航非地图/低置信）；⑥ `hud.json` 字段齐全（含 `profile/mode/displayReason/rejectReason/holdRemainingMs/maneuverPlan/lanesFile/vision/overflow`）且不泄露非预期内容；⑦ 稳定运行 30 min 无泄漏（full 固定 3 层 / half 固定 1 层，无残留层；非导航复用 main/main_h 不新增层）；⑧ 视觉服务模拟脚本（假 grabber 输出预录 `center.rgb`）验证 4 状态判别、导航 2 帧/非导航 3 帧确认、`mapContext`/几何自检、退避、`lanes.json` v2.1 契约与 N1–N20 拒绝/显示场景。

### M4：实车道路验证

- 真实道路（含普通路口、多车道、高架/高速出口、环岛尽量覆盖）用 CarWith 导航 + 手机屏拍对照：标定并更新 `hud_maneuver_map.json`（每类至少 1 个实车样本；无样本的 kind 保持不会出现）；验证距离读数与手机一致（±10 m / 阈值格式规则）；验证 **阶段分解**（**默认已定 T=18/MIN=300/MAX=800/回退 500/滞回 50/硬切；§8.2-D3**）：在 60/80/100/120 km/h 与低速/停车场景记录实际切换距离与显示观感（是否在阈值前误显示转弯、是否抖动、硬切是否突兀），记录是否需在后续版本微调；验证 **车道视觉（导航）**：S1/S3 CarWith 高德真实路口车道方向/推荐与手机一致、失败/退出服务自动 L2；**验证非导航 L-lane（v2.1 已定 D2）**：导航结束→L-lane 保留 ≤5 s、自由驾驶全屏/分屏地图带车道时 L-lane/L-laneh 显示（含高亮采纳/弱高亮降级）、切到媒体/播放器/列表/菜单/倒车/来电时立即 HIDDEN 且 0 误显、导航重新开始恢复 L1/L2；验证 **透视图标**：17 类实车观感/可读性、白天/夜间/隧道/强光、AR 网格/渐变是否发虚、半屏 84px 是否可辨；验证 **全高/半屏**（**已定 D4：`hudProfile='auto'`→full，UI 手动 half**）：按 M1-H 标定的 `hudViewport` 在 iDrive Height 常用档 + Reduced height 开关下分别观察全高 L1/L2/L3 与半屏 L1h/L2h/L3h（及非导航 L-lane/L-laneh），无 `Arc`/原厂车速/限速/ACC 遮挡、溢出 ≤20px 且视觉均衡；验证导航结束/关闭手机导航/断连/来电/原厂弹窗时的让出与恢复；验证 `display.hud` / `hudProfile` / `hudShowLanes` / **`hudNonNavLanes`** / `hudSplitManeuver` UI 开关与持久化、降级回退（停 hud / 停 vision / 关配置 / --no-hud）；验证与原车 `panel` 共存；收集 `hud.json`/`lanes.json`/`vision.json` 与日志进调试包。
- **验收**：`project-plan:200-203` 全部满足——导航时稳定显示、非导航 L-lane 按规则显示/拒显无干扰、异常时让出原厂、原厂安全信息完整可读、可单独停服务/关开关回退、双日/夜照片与路测记录、风险/限制入对应版本文档；否则发布说明标默认 `display.hud=false`/实验性。

---

## 7. 风险清单

| # | 风险 | 概率/影响 | 证据/触发 | 缓解/验证 |
|---:|---|---|---|---|
| 1 | HUD 标称 800×480 与实际 FOV/裁切不符，安全框越界 | 中/高 | `cluster-render.conf:129` 自注"size is a guess" | M1 标尺全幅实拍；层坐标可整体 `scale/offset`；M1 未确认前不实现 |
| 2 | 原厂车速/限速牌/ACC/Arc 被遮挡或视觉干扰 | 中/高 | Cockpit+ 坐标线索（左下/底带/`y≥202` 左区）；Arc 无公开坐标 | 永久避让左下/底带/顶带/左条；M1 各工况拍照标定；让出原厂引导 |
| 3 | 原厂 HUD 导航/路口小地图与我们重叠 | 中/高 | `hud_take_over_stock=0`，cluster-render 不为"路线引导"让出（README）；Cockpit+ 自己检测 `0x01000200/201` | 解析 `status.txt` 在该 content mapped/shown 时让出；M1 实车触发验证；不确定时保守隐藏（可配置） |
| 4 | `panel 0x203` 与 `hud` scene 冲突（panel fallback 0x01000400，24） | 低/高 | `conf:116-124`；README "Arbitration" | M1 验证 G32 panel 不 fallback；检测到 fallback 自动让出 HUD；默认 `display.hud=false` |
| 5 | `modifierCode` 映射错误 → 画错转向 | 高/高 | 实车只见 3/11；无权威值表 | 可配置 `hud_maneuver_map.json` + 未知兜底；M1/M4 手机屏对照标定；未知不猜左/右 |
| 6 | **v2.1：中控视觉车道识别失败/误识别/性能开销**（grabber 缺失/权限不足、CarWith 布局与上游 CarPlay 默认 ROI 不符、封面/歌词/文字误检、CPU/内存/投屏干扰、日夜间阈值；**非导航 S2/S4 已定要上屏，误检风险更高**） | 中/高 | 上游仅验证 CarPlay Amap（`vision_core.cpp:2283-2289`），CarWith 布局未验；抓帧百毫秒级/5.3 MB tmpfs；非导航无转向指令交叉验证 | M1-V 实拍四状态标定 ROI；候选 ROI 动态锚点 + 抗歌词/封面护栏；导航 2 帧/0.65；非导航 L-lane 3 帧/0.85/`mapContext`/几何自检/高亮 0.90；按需抓帧/休眠/失败退避；失败只降级（导航 L2、非导航 HIDDEN）；`carwith-vision` 独立 Nice=10 可停；0 误显门禁（M1-V 验收）；详见风险 #22 |
| 7 | exitNumber/roundaboutExit/then/speedLimit 缺失 | 高/中 | §1.2 占位字段 | 设计按"无则隐藏对应元素"；M2 用夹具出视觉稿；不从路名猜 |
| 8 | HUD 零数据（全缺）或 stale 残留导致卡死/误导航 | 中/高 | 6 s stale/7 s 兜底；旧 timestamp | 状态机 7 s failsafe + `stale`/`active` 双检；action=3/module2=0/session_ended 清空；M3 回放验证 |
| 9 | 字体不可用/中文缺字/放大发虚 | 中/中 | 36px R8 图集 ×1.78 放大到 64px；图集仅 GBK 覆盖 | 复用已验证图集；耐心：`?` 兜底；M2 评审清晰度，必要时生成 64px ASCII 子集；字体文件缺失→隐藏不崩溃 |
| 10 | 性能/上传预算/渲染卡顿影响 KOMBI | 中/高 | 全幅层 257 KB、HUD 一半预算（2750 KB/s）；fps 30；KOMBI 1.2 s 卡顿会重启 cluster/HUD（README shader pacing）；loss guard 2 次掉线隔离到下次点火 | 仅 `image` 层、无 shader/视频；脏矩形 ≤10 Hz、稳态 <250 KB/s；visualKey 去重；不整帧循环；异常 try/catch；遵守 `quarantine` 不重试 |
| 11 | 夜间过亮/白天过曝 | 中/中 | 投影 HUD 无屏底色；白/橙高亮 | 无底色块；M1/M4 日夜实拍；预留 `hudNightDim` 调色（不默认启用）；可读性不达标时减白/描边 |
| 12 | 配置严格校验/覆盖：`display.hud` 未知键使 netd 启动失败；`DisplaySettings._save` 替换 display 丢 hud | 中/高 | `config.py:48-53` 未知键报错；`ui_service.py:333` `cfg["display"]=self.snapshot()` | 同步改 `DEFAULT_CONFIG`/validate/ui_service/UI；发布整套；默认 false；升级/降级说明；测试覆盖旧配置加载/保存不丢 hud |
| 13 | 与其它 HUD 应用/Cockpit+ 抢层或 claim 失效 | 中/中 | `hud_claim.js` 只是 app 自愿约定；场景是共享的 | 显示前查 `others/standingOn`，有则让；只在显示时写 claim、2 s touch；不写 `.standing`；不设 `exclusive`/`yield:0`；M1 验证 `/dev/shm/mgu-hud` 权限 |
| 14 | 占位/数据隐私 | 低/中 | `hud.json` 含路名/状态 | `hud.json` 不含原始坐标/hex；随调试包/诊断包采集，沿用脱敏/分享提示（README:134） |
| 15 | 行驶中调试/操作风险 | —/高 | 系统修改/行车安全（README:143） | 仅停车调试；实车先空挡/静态验证再道路只读验证；出现原厂安全信息异常立即停服务/卸载 |
| 16 | 通道不可用（`target hud left out`/KOMBI 拒绝/无 0x323） | 低/高 | `cluster-render` 日志 "target hud left out"（conf 注释与二进制字符串） | M1 首项验证；不可用则路线 B 终止或仅保留设计稿 |
| 17 | **v2.2：透视图标可读性（112/84/36 小尺寸透视细节糊/网格噪点、挤出暗面像脏边、橙色渐变过曝）** | 中/中 | 112 框内 6 层图元；HUD 投影无黑底、低分辨率/强光；84 档护栏 vs 网格取舍、36 档细节 | 固定视点与线宽；`HUD_ICON_GRID_MIN_PX=88`（<88 去 rungs、保留 11% 亮细护栏）；`HUD_ICON_RAIL_MIN_PX=48`（<48 网格+护栏全关）；暗描边 2px；M2 17 类 @4×/1×（112/84/36）与实车日夜评审；观感不佳可 `iconGlow=false`/减网格，但保留透视路面+路径带+立体箭头三要素；最差回退 v1 扁平箭头（保留配置开关 `iconStyle:'ar'|'flat'` 备选） |
| 18 | **v2：阶段切换抖动/误切（阈值附近距离跳动、速度毛刺、100 m 量化跳步、地图换 maneuver 残留 action）** | 中/中 | 源约 1 Hz/100 m 量化；速度 0/NaN/过期；阈值随速度漂移 | 阈值仅在新 `nav.timestamp` 评估；单向锁存 + 50 m 滞回 + 连续 2 样本回退；`maneuverKey` 变化强制重置；速度 EMA+fallback 500 m；M2 22 条单测 + M4 实车记录切换距离；可关 `hudSplitManeuver`；硬切为默认避免动画干扰 |
| 19 | **v2：半屏布局越界/遮挡原厂车速、限速、ACC/Arc（Reduced height 下原厂元素位置未知）** | 中/高 | iDrive "Reduced height" 语义仅来自外部手册；G32 实拍未做；本地 conf/上游无半屏参数 | 半屏单层只占右列 268×176，标称溢出上限 20px 且不越 y=384 / 不进入左下区；`display.hudProfile` 默认 auto→full，half 需显式选择；M1-H 两模式拍照标定 `hudViewport`；UI 在未标定前提示实验性；停服务/切回 full 即回退 |
| 20 | **v2.1：视觉抓帧权限/外部二进制依赖（`winston-grabber` 不存在、Wayland 权限、/run 目录权限；已定路线 A 的单点依赖）与隐私（抓取中控画面含通知/路名）** | 中/中 | 上游服务用 `hmi_5000`+`tm_oap_app`；本仓库 unit 默认 root 未验；抓帧含屏幕内容；B 路线仅保留备选不做 | M1-V 首项验证二进制与最小权限；失败即降级（导航 L2、非导航 HIDDEN）并停用视觉，**不擅自转 B**；帧只写 0700 tmpfs、读后即删、不进诊断包/公网；标定页 token/TTL 只绑热点；`lanes.json` 只含结构化车道不含像素 |
| 21 | **v2.1：配置键膨胀/兼容（`display.hudProfile/split/hudNonNavLanes...` 旧 netd 拒绝未知键、`DisplaySettings._save` 覆盖丢键）** | 中/高 | `config.py:48-60` 严格 merge；`ui_service.py:333` 整体替换 display | 同步更新 DEFAULT_CONFIG/validate/ui_service/UI 并整套发布；单测覆盖旧配置缺键默认（`hudNonNavLanes:true`）、保存所有键不丢、非法枚举/越界拒绝；发布说明不可单独降级 netd；运行时 `hud_nav` 对缺键/非法值按默认容错 |
| 22 | **v2.1：非导航车道误显（无转向指令交叉验证；播放器/封面/歌词/菜单/倒车/渐变背景文字箭头被误判；高亮弱推荐被放大；导航结束保留过久/切媒体后残留）** | 中/高 | 非导航 S2/S4 没有当前/下一转向可交叉验证；全屏播放器/音乐 App/封面常见大箭头；保留期 5 s 可能跨页面 | §3.4.5 高门槛：置信 0.85 + 连续 3 帧 + `mapContext`（蓝自车箭头/比例尺/路网/照片分/菜单分/黑边）+ 几何自检（2–8 条、等宽、基线、方向合法）+ 高亮仅 0.90/强对比采纳否则降级；播放器/列表/菜单/倒车 `not_map` 0 误显门禁；导航结束 ≤5 s 保留、明确拒绝立即清空、5 s 过期隐藏；`hudNonNavLanes` 默认开但可 UI 关闭；`hud.json` 记录 `displayReason/rejectReason/holdRemainingMs`；M1-V 正/负样本 + M4 道路验证 |

---

## 8. 待实车验证清单与已确认决策记录

### 8.1 待实车验证清单（汇总）

**M1-H（HUD 通道 + 全高/半屏尺寸，必须先做）**
- [ ] `/run/cluster-render/status.txt`：`targets` 含 `hud`；`hud` slot 实际为 `0x323`、尺寸 `800×480`；`target hud` 行文本、`slot 0x3xx` 行文本原件；确认无 HUD 高度/Reduced height 状态字段
- [ ] 800×480 标尺全幅实拍 → 有效可见区/裁切/偏移；确认/修订安全盒 `x132..676, y100..380` 与半屏盒 `y228..384`、`half.overflow y208..384`
- [ ] **iDrive Height 各档 + Reduced height 关/开** 分别拍标尺与"标尺+原厂元素"同屏 → 记录实际可见 y 范围、原厂车速/限速/ACC/Arc 是否下移、`hudViewport.full/half` 与 `reserved` 定稿
- [ ] 半屏 `main_h (440,212,208,170)` 溢出 16px 是否全部可见、是否压原厂（Reduced height 下实测）→ 不足则调 `hudViewport.half`（不改布局公式）
- [ ] 原厂 HUD 两模式下各工况照片与区域标注：左下角车速/限速圆牌、ACC 绿车/设定车速（y≥202 左区）、原厂 Arc 弧线（出现条件/位置）、原厂导航箭头/路口图、列表/弹窗
- [ ] 显示/隐藏/断连/linger 3 s/淡出 250 ms/原厂恢复时序，重复 ≥5 次；full↔half 层 drop/重建时序 3 次
- [ ] `status.txt` 原厂引导 content `0x01000200/0x01000201`、`0x01000210/0x01000211`、弹窗 `0x321/0x322`、panel fallback 的真实文本与解析；检测到后让出
- [ ] `carwith-cluster` 的 `panel 0x203` 与 `hud` 同屏：是否 fallback/互斥；若互斥，让出策略生效
- [ ] `/dev/shm/mgu-hud` 权限、claim 文件互见、与他人 app（若装）/无他人时的行为
- [ ] `budget`/`quarantine`/`refused` 事件、上传计数、full 一帧 800×480 全幅 / half `main_h` 141 KB 上传耗时、无整屏异常
- [ ] hello `targets` 字符串格式原样（用于代码判断 `hud:800x480`）
- [ ] 白天强光/夜间/地库标尺与纯白/纯橙/AR 新色块实拍：亮度/重影/可读性/是否要夜调

**M1-V（中控视觉 + 4 状态 ROI + 非导航 L-lane，可与 M1-H 并行；不通过则车道降级：导航 L2、非导航不显示）**
- [ ] `/usr/bin/winston-grabber` 存在/版本/参数/回退参数可跑；服务用户与 `XDG_RUNTIME_DIR=/run/wayland`、`WAYLAND_DISPLAY=wayland-0`、组权限；输出尺寸/格式（1920×720 BGRA32/RGB24 或其它）、captureMs p50/p95、失败 stderr、抓帧不闪屏/不影响投屏
- [ ] S1–S4 四状态 CarWith 实车样本各 ≥3 组（日/夜尽可能）：S1 全屏导航中 / **S2 全屏非导航（自由驾驶地图有车道为正向 + 全屏播放器/封面/列表/菜单/主页/倒车为负向）** / S3 分屏或浮窗导航中 / **S4 分屏非导航（地图+媒体正向、全媒体/菜单负向）**；保存 `center.rgb`+`nav.json`+`protocol.json`+标注截图
- [ ] 标定四状态 ROI：`laneCardBottom`/`laneUpper`/`laneUpperShifted`/`laneLower`/`laneSubJunction`/`laneDashboard` 等在 CarWith 布局的命中率（上游默认是否适用）；CarWith 分屏/Baidu/Apple 模板无样本则保持禁用
- [ ] **标定非导航 `mapContext` 阈值与几何自检**：S2/S4 地图正向与播放器/封面/歌词/菜单/设置/POI 文字/限速圆牌/主屏/倒车/黑边视频负向各 ≥10 帧；阈值写入 `vision-config.json` 并记录正/负样本命中率
- [ ] **非导航正/负向验证**：正向地图带 2–6 车道样本 ≥90% 正确显示 L-lane/L-laneh 且方向/高亮采纳正确（弱高亮必须降级普通车道）；负向样本 0 误显（`displayable=false`、`rejectReason ∈ {not_map,low_confidence,geometry_reject,no_lanes}`）；S1/S3 车道方向/推荐准确率 ≥95%
- [ ] 性能预算：导航 1/2/4 次/s 与非导航 0.5–1 次/s 抓帧 CPU/内存/tmpfs、对 HUD/投屏/音频影响；3/10/30/60 s 退避；HUD 关闭/无地图休眠 0 抓帧；25 min 压力无泄漏
- [ ] `lanes.json` v2.1 写入/HUD 消费/导航 3 s、非导航 5 s 过期/导航结束 5 s 保留/明确拒绝立即清空/导航↔非导航 2 次确认切换/`hudNonNavLanes` 开关/坏 JSON 降级；`vision.json` 计数与拒绝原因
- [ ] 标定页（若做）：热点绑定/token/TTL/不泄露原始帧

**M4（道路）**
- [ ] 实车标注 `modifierCode→kind` 映射（车机 `protocol.json` + 图标哈希 + 手机屏截图），更新 `hud_maneuver_map.json` v2（kind + split）
- [ ] 距离读数 vs 手机屏：各档格式（≥10 km/1 位小数 km/10 m/整米/0）与阈值滞回
- [ ] **阶段分解（默认已定 T=18/MIN=300/MAX=800/回退 500/滞回 50/硬切）**：60/80/100/120 km/h 与低速/停车实测切换距离、是否抖动/误切、硬切观感；记录实车体验（如需改默认另议）
- [ ] **透视图标**：17 类实车观感/可读性（112/84/36，日/夜/隧道/强光），透视网格是否发虚、立体箭头是否可辨、半屏 84 是否清晰；评审决定保留/简化/回退 flat
- [ ] **半屏（已定 auto=full + UI 手动 half）**：iDrive 常用 Height + Reduced height 开/关中分别验 L1h/L2h/L3h 及非导航 L-laneh（含 header 优先级 `then > goalHint > 压缩路名`、车道 5 格、溢出 16px）无遮挡、视觉均衡
- [ ] **车道视觉导航**：真实多车道/高速/路口 S1/S3 方向/推荐与手机一致；停 vision/关 `hudShowLanes`/剪断 grabber 均隐藏 L2；主/副驾屏（RHD 模板）如适用
- [ ] **非导航 L-lane（已定显示）**：自由驾驶全屏/分屏地图带车道时 L-lane/L-laneh 正常显示（含高亮/弱高亮降级）；切播放器/音乐封面/歌单/菜单/倒车/来电立即 HIDDEN 且 0 误显；导航结束→L-lane 保留 ≤5 s、期间刷新续显、切媒体立即消失、5 s 后无结果隐藏；导航重新开始恢复 L1/L2；关 `hudNonNavLanes` 不显示
- [ ] 导航开始/更新/action=3/导航结束/关闭 CarLife 导航/断连/6 s stale，显示/隐藏时延
- [ ] 原厂弹窗/来电/ACC/原厂导航同时出现时让出与恢复
- [ ] 日夜/隧道/强光下的图标、文字、车道条可读性；无 Arc/车速/限速/ACC 遮挡
- [ ] 开关 `display.hud`/`hudProfile`/`hudShowLanes`/**`hudNonNavLanes`**/`hudSplitManeuver` UI 行文案/持久化/`display.json` 同步；停服务/重连/整屏恢复
- [ ] 无异常日志、无 `quarantine`、无 KOMBI 黑屏/重启；`hud.json`/`lanes.json`/`vision.json` 与诊断包可见

### 8.2 已确认决策记录（2026-12-31）

用户已对 v2 的 4 个决策点拍板；以下为**最终决策**（不再保留"待拍板"选项；后续变更须另开决策记录并升版本）：

| 编号 | 决策点 | 用户确认结果 | 对设计/实现的影响 | 落点 |
|---|---|---|---|---|
| **D1** | 中控视觉取帧路线（要求 1） | **A：复用系统 `/usr/bin/winston-grabber` + 独立 `carwith-vision.service`**（原推荐 A 采纳）；抓 1920×720 单帧到 tmpfs，按需节流/退避，HUD 只读 `lanes.json` | 路线 B（H.264 tee + 原生解码）仅保留为备选/风险说明，**首期不实现、不预引入解码器**；`winston-grabber` 缺失/权限失败按失败降级（导航 L2、非导航 HIDDEN）并回报，不擅自转 B；M1-V 首项验证 grabber 可用性 | §1.8、§3.4.0、§5.1、§5.2、§6 M1-V、§7 #20、§0 |
| **D2** | 非导航状态是否显示车道（要求 1） | **要显示**（推翻 v2 推荐"S2/S4 识别但不展示、`displayable=false`"）：S2/S4 识别到有效车道时上 HUD，仅显示车道条 **L-lane（全高 L4，44×54 格、最多 6 格、行中心 `(542,260)`）/ L-laneh（半屏 L4h，34×50 格、最多 5 格、局部 y=60..110）**；无标题/横幅/距离/`then`/转向 | 新增 §3.4.5 完整规则：置信门槛 **0.85**（导航 0.65）、连续 **3 帧**一致、必须 `mapContext.ok`（地图底图/蓝自车箭头/比例尺等）、车道几何自检（2–8 条、等宽/水平基线/方向合法）、全屏播放器/封面/列表/菜单/倒车 `not_map` 0 误显；**推荐高亮仅 `confidence≥0.90`+强对比+地图上下文采纳，否则降级普通车道或无高亮**；`lanes.json` 增 `displayReason/rejectReason/stableFrames/mapContext/highlightAdopted`，S2/S4 满足条件 `displayable=true`；导航结束→L-lane **保留 ≤5 s**（新鲜非导航刷新续显、明确拒绝立即清空、5 s 过期/无结果隐藏）；新增 `display.hudNonNavLanes=true` 开关；§4 状态机非导航不再一律 HIDDEN | §3.4.0、§3.4.1、**§3.4.5（新）**、§3.2、§3.5、§3.6 示例 E、§3.7、§4.1/4.2/4.4、§5.2-5.8、§6、§7 #6/#22、§8.1、§9.7、§0 |
| **D3** | 阶段分解默认参数与过渡（要求 3） | **采纳推荐默认**：`hudSplitManeuver=true`、`T=18 s`、`MIN=300 m`、`MAX=800 m`、速度无效回退 `500 m`、滞回 `50 m`、**默认硬切**（`hudStageTransitionMs=0`，可选 180 ms 淡入关闭）；可拆 set = 左右/稍/急/掉头/环岛/匝道/合流/分流；straight/keep/destination/unknown 不拆 | 阈值公式 `clamp(v_ms*T, MIN, MAX)`（100 km/h≈500 m，下限 300 m、上限 800 m）；单向锁存 + 新样本评估 + 连续 2 样本回退；参数保持可配置但默认值冻结；M2 阈值核心 22 条单测保持（v2.2 单测表扩至 28 条，新增 goalHint 23–28）；M4 实车记录体验，改默认需另立决策 | §3.3.6、§0.3、§5.6、§6 M2/M4、§7 #18 |
| **D4** | 全高/半屏模式与默认（要求 4） | **采纳推荐**：`display.hudProfile='auto'` 当前保守解析为 `full`；半屏由用户在 UI 显示设置手动选择 `half`（提示对应 iDrive "Reduced height"）；M1-H 实拍后固化 `hudViewport.half` 与 `reserved`；半屏 L1h 单层 208×170（图标 84、距离 44、车道 5 格、header 优先级 `then > goalHint > 压缩路名`，v2.2），允许向上溢出 16px（上限 20）在 `half.overflow` 内且不进入原厂区 | `auto` 不承诺自动检测车辆 HUD 高度（无信号）；若未来发现车辆信号仅扩展 `resolveHudProfile()`；full 维持 L1/L2/L3；half 维护 L1h/L2h/L3h + 非导航 L-laneh；实拍前 UI 标"实验/待校准" | §2.6、§3.2、§3.4.5、§5.4、§5.6、§6 M1-H/M2/M4、§7 #19 |
| **沿用 v1 决策** | `display.hud` 默认值与布局边界 | `display.hud` 初始默认 **`false`**（M1-H/M1-V/M4 通过后评估改默认 true）；右列为主内容列、左下 `x≤404,y≥202` 留空给原厂 ACC/车速（M1-H 若证明可放宽再另议） | 发布初期需用户显式开启；全高/半屏/非导航布局都不进入左下保留区 | §0.4、§3.2、§5.6、§7 #2/#19 |

| **v2.2 设计评审修正（非新决策）** | 图标/阶段/布局自洽修正 | ① 环岛出口按右侧通行逆时针 6 点→东(90°)→北(180°)→西(270°)→南(360°整圈)，`>4`/缺失按 unknown 只画灰环+入口、不写数字；② 图标细节档统一 `HUD_ICON_GRID_MIN_PX=88`（去 rungs 留 11% 细护栏）/`HUD_ICON_RAIL_MIN_PX=48`（全关）；③ **`goalHint` 与 `then` 分离（v2.2）**：新增 `goalHint` 字段（当前 approach 目标动作预告）、槽位优先级 `then > goalHint > 压缩路名`，action/unknown 无 goalHint，新增 `display.hudGoalHint=true`；④ 17 类箭头坐标回填并统一"路径带端点+法向底宽"推导，作为 112/84/36 ×17 类 ×4× 快照基准 | §3.2、§3.3.2、§3.3.3、§3.3.4、§3.3.6、§3.5、§3.6 示例 D、§5.3、§5.4-5.8、§9.7 |

> 决策状态：D1–D4 已确认，**无待拍板决策点**；后续工作按 M1-H/M1-V → M2 → M3 → M4 推进。若实车验证发现必须偏离以上决策（如 `winston-grabber` 不可用、非导航误显率不达标、半屏需改视口），须把实测证据与建议写入新版决策记录（v2.3+）后再改设计/实现。**v2.2 设计评审修正沿用了 D3（阶段机）与 D4（全高/半屏）框架，仅补 `goalHint` 与 `then` 分离及图标/环岛自洽修正，不改变 D1–D4 决策结论。**

---

## 9. 附录：证据与文件索引

### 9.1 本仓库文件（行号以当前 v0.10.7 工作树为准）

| 文件 | 关键行 | 内容 |
|---|---|---|
| `packages/receiver-tool/payload/navd/nav_state.py` | 16-20, 23-70, 89-104, 107-152, 155-164, 167-196, 214-234, 236-312 | 0x10026/0x10030 解码、图标检测、`extract_turn_candidate`、NavState/清理/stale |
| `packages/receiver-tool/payload/navd/navd.py` | 59-118, 120-146, 198-211 | nav.json/图标原子写、socket 命令、启动参数 |
| `packages/receiver-tool/payload/transport/protocol_debug.py` | 23-27, 37-60, 93-159 | 协议调试：只语义解码 0x10026/0x10030；未知服务字段摘要与样本上限 |
| `packages/receiver-tool/payload/common/carlife_protocol.py` | 15-27, 32-71, 160-200, 272-308 | 通道/服务名（无 0x10200）、protobuf 解码与摘要 |
| `packages/lab-tools/decode_nav.py` | 30-62, 65-104 | 抓包解码/跟踪脚本 |
| `docs/v0.10.5-changes.md` | 7-12, 16-30, 32-38, 40-49 | 图标修复/调试增强/车道来自 Cockpit+ 视觉（非 0x10030）/ETA 局限 |
| `docs/carlife-protocol-notes.md` | 52-69 | 导航候选服务文档（候选映射） |
| `docs/project-plan.md` | 27-38, 147-172, 186-203, 207-213 | 原则、HUD 主线、里程碑与验收 |
| `README.md` | 23-40, 52-64, 75, 105-108, 128-134, 143 | 现有风格/开关/依赖/API/已知限制/安全声明 |
| `docs/design-top-eta.svg` | 7-8, 31（另见 `docs/design-top-eta.svg:23`） | 颜色证据 `#F2F6FB`、`#8EA6BF`、`#FF9A4A` 与字号风格 |
| `docs/idrive7-cluster-design.md` | 30-36, 61-67 | cluster-render 槽位、原厂叠加层参考 |
| `docs/v0.6.0-cluster-overlay.md` | 54-58, 60-67 | 字体图集/性能策略、panel 风险与 `--no-panel` 回滚 |
| `packages/receiver-tool/payload/cluster/cluster_media.js` | 20-37, 43-71, 76-142, 180-420, 1458-1486, 1509-1571, 1614-1658, 1793-1828, 1840-1863 | 客户端用法、字体图集/Canvas、display 读取、dump、建层/显示/事件/轮询/动画、导出 |
| `packages/receiver-tool/payload/cluster/cluster_render_client.js` | 1-53, 59, 64, 531-537, 577-580, 593-711, 841, 1025-1107 | 客户端 API/限制/`pixels`/`drop` |
| `packages/receiver-tool/payload/netd/config.py` | 18-41, 48-60, 63-89, 92-133 | 默认配置、严格 `_merge`、归一化、校验（display） |
| `packages/receiver-tool/payload/config-default.json` | 15-19 | display 默认值 |
| `packages/receiver-tool/payload/ui/ui_service.py` | 268-361 | DisplaySettings 读写/`_save` 整体替换 display |
| `packages/projection-app/src/ui_model.js` | 31-35, 74-102 | 显示设置行/标签/计数 |
| `packages/projection-app/src/app.js` | 525-530, 1025-1028 | 显示设置开关命令/行绑定 |
| `packages/receiver-tool/units/carwith-cluster.service` | 1-14 | 现有 cluster 服务 unit（新 HUD unit 参照） |
| `tests/python/test_nav_state.py` | 48-49, 73 | modifier 4 等合成测试值 |
| **v2 视频链路证据** `packages/receiver-tool/payload/transport/carlife_session.py` | 112-127, 143, 349-374, 452-485 | 视频默认 1920×720@30；`0x10008` 初始化 → `bridge.begin`；ch index1 `service==0x20001` 原样 `bridge.send_video`（H.264），仅计数，不解码/不落盘/不截帧 |
| `payload/transport/display_bridge.py` | 1-12, 334-348, 368-374 | command 2 = video frame (H.264 bytes)；`begin(width,height)`；`send_video` 直发 |
| `packages/receiver-tool/display/factory-bridge.c` | 622-655, 870-898, 906-908 | `push_video` 把 command 2 交原厂 `VideoChannelStub::OnPacket`；`observe_video` 只计 accepted/dropped；无解码像素导出/截屏接口 |
| `payload/cluster/jpeg_decoder.js` / `payload/cluster/cluster_media.js` | jpeg:1-27,1101-1129；media:21,500 | 纯 JS JPEG（jpeg-js）只用于媒体封面；仓库无 H.264 解码器/ffmpeg/OpenCV 依赖 |
| `payload/cluster/vehicle_bridge.js` / 实车 `vehicle.json` | 91, 726-727 | `speedKmh` 来自 SOME/IP `speedVehicleCentreOfGravity*0.015625`；样本 `speedKmh:0`（阶段阈值输入） |
| `docs/v0.5.0-cluster-media.md` / `docs/progress.md` / `docs/project-plan.md` | v0.5:6,13-22；progress:53；plan:29,149 | 不把 CarLife 视频投到仪表盘/HUD、不投放 HUD 视频流；在 MGU 侧重绘 |
| `packages/receiver-tool/units/*.service`（v2 现状） | carwith-cluster/navd/transport | 均未设 User（默认 root）；无 `User=hmi_5000`/`tm_oap_app`，M1-V 需验 Wayland 抓帧权限 |
| `docs/hud-design-plan.md` 本文件 | §3.2/§3.3.2/§3.3.6/§3.4.0/§5.3/§6/§8/§9 | v2 设计契约（四状态 ROI、AR 图标、阶段分解、full/half 布局、lanes.json v2、M1-H/M1-V） |

### 9.2 本地 `cluster-render@0.11.4.tgz`（`.cache/` 解包后）

| 内部文件:行 | 内容 |
|---|---|
| `files/cluster-render.conf:84` | `targets = map,panel,hud` |
| `files/cluster-render.conf:92, 97-127` | scene_id 白名单；map/panel 配置（panel fallback 0x01000400、panel_scene 0x010004f8） |
| `files/cluster-render.conf:128-157` | HUD 配置（slot auto、scene 0x01000400、size 800x480、linger 3000、take_over_stock 0、size is a guess）；**v2 核对全文无 HUD 高度/半屏/reduced/profile 字段**（"half" 仅指上传预算一半，:134-135） |
| `files/cluster-render.conf:158-171` | HUD yield slots 0x321,0x322 / 1500 ms |
| `files/cluster-render.conf:389-408` | 上传预算 5500/2000/500、burst、slow flush |
| `files/cluster-render.conf:410-456` | shader pacing、loss guard、fps 30、fade 250 |
| `units/cluster-render.service:13-34` | 运行身份/目录/socket 依赖 |
| `files/cluster_render_client.js` | 与仓库内 client 基本同源（MPL-2.0） |

### 9.3 上游 `Hyperionism/idrive7-cockpit-plus`（`main`，2026-12-31 取）

| 文件:行 | 内容 |
|---|---|
| `apps/id7_cockpit_plus/overlay_renderer.js:4-11, 420-431, 5507-5597` | HUD 800×480 图层坐标（hud_road/hud_main/hud_nav/hud_cid_lane、SAFE BOTTOM 384、OPTICAL_BOTTOM 394、ACC y≥202 等） |
| `overlay_renderer.js:2125-2146, 2208-2221` | status.txt 读取、`cr.image` 建层 |
| `overlay_renderer.js:3785-3809` | HUD 让出条件（原厂弹窗/电话/Sport/原厂 minmap/原厂路线/原厂车道） |
| `overlay_renderer.js:5600-5612, 5662-5693` | hud_road / hud_nav 层创建与绘制 |
| `hud_nav_renderer.js:3-12, 24-38, 159-173, 500-516, 536-543, 697-745` | 布局常量、车道方向枚举、车道画法、颜色（OUTLINE/ACCENT/SOFT_BLUE/EXIT_GREEN）、出口徽章、路名横幅 |
| `vendor/.../kit/runtime/hud_claim.js:3-23, 34-35, 62-73, 93-121` | `/dev/shm/mgu-hud/<id>` claim、2 s/6 s、`.standing`、`others/standingOn/thisBoot` |
| `vendor/.../apps/redline/hud-nav.js:392-405, 464-547` | `laneWindow`、距离/文字布局参考 |
| `apps/id7_cockpit_plus/nav_tracker.js:505-541` | LaneResult 解码（`follows/others/hi/info/markers`） |
| `apps/id7_cockpit_plus/nav_tracker.js:591-632, 634-644` | `status.txt` 原厂 HUD guidance/0x321/0x322/popup 解析与 `hud_state` |
| 上游 `robertnisipeanu/idrive-apps` `native/cluster-render/README.md`（较新版的说明） | Targets 表（hud 0x323/0x373 800x480/480x240）、Arbitration（HUD giving way / panel fallback 互斥 / 告警锁槽）、Upload budget（5500/2000、HUD 一半份额、HUD 写入不计拥堵、loss guard） |
| **v2 视觉/全高半屏证据** 详见 §9.5：`native/cockpit-cid-vision/main.cpp`、`vision_core.h/.cpp`、`cover_decode.*`、`tools/cockpit-fullview/files/cockpit_vision_web.js`、`cockpit_fullview.js`、`cockpit_lane_inject.js`、`apps/id7_cockpit_plus/cid_vision_client.js`、`main.js:599-699`、`overlay_renderer.js:3723-3898,5506-5593,8712-8733` | 抓帧方式/ROI 默认值/算法类型/状态流水线/注入路径；`hudLayoutProfile=standard|reduced` 仅缩排、`hudNudgeX/Y` 值域，无 half 高度 |

### 9.4 本机实车/调试样本（只读）

| 样本 | 观测 |
|---|---|
| `C:\Users\Hin\AppData\Local\Temp\opencode\bundle-20261230-132101\protocol.json` | 30 帧，11 个服务；0x10030×4（action 1→2，modifier 3，field4/distance 41，`湖畔北路`，icon PNG 7801 B，320×320 RGBA）；0x10026 module 2 从 0→1→…；无 0x10200 |
| 同目录 `nav.json` | `active:false, stale:true, timestamp:1798636817394`（最后 0x10030 后 ~19 s，6 s stale 已清理），`lanes:[]` |
| `C:\Users\Hin\AppData\Local\Temp\opencode\bundle-20261230-100220\protocol.json` | 60 帧，0x10030×36：modifier 3/`惠州大道` total 88 distance 84→0（~1 Hz，180 frames 样本内 25 条）；跳 `东平大道` total 3700，modifier 11、icon PNG 13751 B，distance 3700→3300（约 9–11 s/100 m）；无 0x10200 |
| 同目录 `nav.json` / `nav-icon.png` | active true, stale false, modifierCode 11, distance 3300, segmentTotal 3700, roadName `东平大道`, lanes `[]`；PNG 320×320 RGBA |
| 外部线索 `fw867/hypercar docs/NAVIGATION.md`（非本仓/非本目标车证据） | 0x10030 字段 1–6；提到 CarWith 存在"原始车道报文/5 秒有效期"但无服务号与字段；仅作抓包线索 |

### 9.5 上游视觉证据索引（v2 新增，`Hyperionism/idrive7-cockpit-plus@main`，2026-12-31 取）

| 文件:行 | 事实 |
|---|---|
| `native/cockpit-cid-vision/main.cpp:5-7` | 注释：按需用 `winston-grabber (-s center -n 1)` 抓单帧 1920×720 raw 到 tmpfs |
| `main.cpp:36-41` | 抓帧间隔常量：确认/桥接 150 ms、变化 350 ms、静态 700 ms、无卡片 700 ms、Google 3000 ms；抓帧超时 2500 ms |
| `main.cpp:43-65` | 区域指纹：按 16px 网格采样左右两带（6%-44%、56%-94%）FNV-1a，用于跳过静态重复帧 |
| `main.cpp:67-88` | 帧尺寸/格式自动识别：1920×720 / 1440×540 / 1280×480 × BGRA32 / RGB24 |
| `main.cpp:152-173` | `parseRoiObj`：从 vision_config.json 解析 {x,y,w,h} 百分比 |
| `main.cpp:175-231` | `ControlState/readControl`：control.json 的 `active/needLane/needJunction/calibrate/recordFrames/screenSeq/screenProjected/laneEpoch`；15 s dead-man |
| `main.cpp:233-255` | 配置热加载 `/var/opt/cockpit-fullview/vision_config.json`（mtime 变化才 reload）：laneUpper/laneUpperShifted/laneLower/laneDashboard/junction3d/... + laneEnabled/junctionEnabled |
| `main.cpp:257-281,295-301,312-365` | `serializeLanesJson`（hi/glyphX/glyphW/follows/others）、`serializeBoxJson`、`writeStateJson`（state.json 含 lane.active/w/h/hash/roi/lanes、detected.box、captureStats、grabberAlive 等，原子写） |
| `main.cpp:367-469` | `runGrabberOnce`：posix_spawn + 清环境变量强制 `XDG_RUNTIME_DIR=/run/wayland`、`WAYLAND_DISPLAY=wayland-0`，轮询 waitpid/超时 SIGKILL，收集 stderr 诊断 |
| `main.cpp:471-555` | `captureSingleFrame`：首选 `winston-grabber -s center -n 1 <shm>/center.rgb`；回退 `--screen=center --geometry=1920x720 --num-frames=1 --pipeline=rgb,file`；按字节数匹配尺寸/格式；读入 buffer 后 unlink center.rgb |
| `main.cpp:557-745` | `CoverSocketServer`：cover.sock 串行处理封面解码请求（`cover_decode`），与车道识别并行但独立；非视频帧来源 |
| `main.cpp:748-868` | `--shm` 默认 `/dev/shm/cockpit-vision`；无请求时释放 frameBuf 并 `inotify` 休眠（注释 0% CPU/0 wakeups）；screenSeq 变化重置几何+2 s 快速恢复；laneEpoch 变化推进 turn/清桥接 |
| `main.cpp:880-1003` | 主抓帧循环：抓帧失败退避 `{3000,10000,30000,60000}` ms；像素指纹不变跳重算（静态仍需 ≥1 次重采样确认）；确认并写 `lane.rgba`，桥接缓存 ≤1.5 s（:929-939）；按 app/static/bridging 调间隔（:972-984）；标定/录帧时 640×240 RGB 预览 `cid_preview.rgb`（1 s/4 s 间隔，:987-995）；状态变化即写 state.json、活跃 ≥3 s 心跳（:998-1002） |
| `native/cockpit-cid-vision/vision_core.h:41-53` | `VisionConfig` 默认 ROI（LHD 1920×720 标定，RHD 镜像）：laneUpper {9.5,32.0,31.5,10.8}、laneUpperShifted {9.5,45.0,31.5,10.8}、laneLower {9.5,84.0,31.5,12.0}、laneLowerMid {9.5,66.0,31.5,11.0}、laneDashboard {65.0,37.5,32.0,11.0}；junction3d 等 |
| `vision_core.h:62-79,136-171` | `ParsedLane {hi,glyphX,glyphW,follows,others}`、`LaneResult {active,appName,roiName,box,img,lanes}`；`VisionPipeline` 2 帧确认/缺失、`needsConfirmation()` |
| `vision_core.h:1-7` | 模块声明：从 1920×720 BGRA32 中控抓帧提取透明车道裁图、结构化 BMW TurnDirection 车道（供 Amap OEM 注入）与 3D 路口图；C++14 clean-room |
| `vision_core.cpp:58-100` | `hasCarplayDock`：按屏幕左右 7.2%/92.8% 带亮度/边界对比判 CarPlay Dock（LHD/RHD） |
| `vision_core.cpp:102-122,173-188` | 路口图颜色判定（日间草绿/夜间青绿）；蓝地图徽章判定（Amap 识别） |
| `vision_core.cpp:190-256` | `LaneColumns`：分隔线/箭头/标签中心；`isolate`/`restore` 用分隔线边界重建车道行、拒绝空槽宽度异常、最多 8 条 |
| `vision_core.cpp:258-795` | `tryExtractLaneRoi` 全流程（如 §1.7 表：背景中位/边界一致性、行中值截断、前景距离图、flood-fill、rim 行过滤、居中/去饱和/前景比例、列投影 span、箭头/分隔/标签几何、T 形/方块/限速盘拒绝、透明裁图 ≤264×64） |
| `vision_core.cpp:1177-1478` | `detectGuidanceCard`：4 个 LHD/RHD 常规/下移探针；Dashboard 分屏判据（Dock+蓝徽章+61.8%/38.2% 竖缝≥75% 或双亮卡水平缝，:1196-1263，tile pct {62.5,1.5,37,48}）；扫描卡片左右/上下边界，卡宽 16%-44%，高度 ≥10%，全宽深色菜单拒绝；打分/最佳卡 |
| `vision_core.cpp:1480-1566` | `detectNavApp`：Dashboard→amap；Google 青绿头→google；Amap 蓝徽章全屏/分屏位置→amap；卡片深蓝 vs 中性炭黑/亮卡→amap/baidu；其它 unknown |
| `vision_core.cpp:1572-1847` | `classifyLaneSpans`：列投影切 1–8 车道、竖向高度/峰值亮度、暗亮卡/双峰自适应阈值、干茎（底部 1/4）定位方向、亮像素比例定 hi/follows vs others |
| `vision_core.cpp:1849-1895` | `isValidLaneCutout` 护栏：无箭头拒绝、彩色占比 ≥35% 拒绝、不透明面积 >72% / >55% 且近白 ≥55% 拒绝、密列 >40% 拒绝、宽条跨度不足拒绝 |
| `vision_core.cpp:1902-2063` | `extractLaneCutout`：Dashboard 固定 ROI + ±8/16 px 纵探（不越界到歌词行）+ 125..165 灰阶双极性重试；动态锚点：3D 路口图底 → 卡片底 → 卡片下；最后才回退 cfg ROI；字符串 tag 命名（laneSubJunction/laneCardBottom/laneSubCard/laneUpper/laneUpperShifted/laneLower/laneLowerMid 及 _rhd） |
| `vision_core.cpp:2231-2405` | `VisionPipeline::processFrame`：Dashboard 卡重验证、LHD/RHD 侧锁（3 次确认/12 次反向）、4-App 路由（amap: 路口+车道；baidu: 仅路口；google/unknown: 都跳过，:2283-2289）、junc/lane 2 帧确认与同 maneuver 保留纹理、缺失 2 帧清空、桥接 1 帧同位置等 |
| `native/cockpit-cid-vision/cover_decode.cpp:3-30,64-125,129-160`；`cover_decode.h:1-6,49-63` | 封面 JPEG/PNG（stb_image）内存解码/方图/主色，上限 2 MB/1600 源边/256 目标；与车道识别无直接关系（`main.cpp:676-695` cover.sock 调用） |
| `tools/cockpit-fullview/files/cockpit_vision_web.js:5-9,21-33,45-52,392-413,419,445-500` | 本地 Wi-Fi 标定页：热点绑定、session token/TTL（10 分钟默认）、ROI 默认表、sanitize（百分比 0.1/≥4% 与 HUD 矩形约束）、两个 tab（中控 1920×720 / CarPlay 地图 1632×720）、ROI 拖动与检测框叠加、保存 vision_config.json |
| `tools/cockpit-fullview/files/cockpit_fullview.js:5` | "1632x720 FullView H.264 CarPlay/AMAP/Baidu map" —— 1632×720 是 waze-on-cluster FullView 地图裁剪，不是中控抓帧分辨率 |
| `tools/cockpit-fullview/files/cockpit_lane_inject.js:1-10,16-19` | Amap OEM 原生车道注入器（Node 8，User=cia_13002，SOME/IP ProjectedModeGuiding/Guidance，读 `/dev/shm/cockpit-vision`）；与 CarWith 无关 |
| `tools/cockpit-fullview/units/cockpit-cid-vision.service` | 上游视觉服务：User=hmi_5000、Group=hmi_5000、SupplementaryGroups=tm_oap_app、Nice=10、`XDG_RUNTIME_DIR=/run/wayland`、`WAYLAND_DISPLAY=wayland-0`、清理并 chmod 0777 `/dev/shm/cockpit-vision`、Restart=on-failure 3 s |
| `apps/id7_cockpit_plus/cid_vision_client.js:21-33,265-303,315-394,396-415,435-582,584-600` | 客户端：配置路径/默认 hudLane；pollState 250 ms 读 state.json + 双缓冲 lane.rgba（容量 264×64×4，按 hash 换帧）；control.json 3 s 心跳；syncHudJunctionCrop 经 addition socket |
| `apps/id7_cockpit_plus/main.js:599-643,644-699,1026-1029,1518` | `hudNeedsLane/wantCidLane`（投影导航活跃、非休眠、非菜单、非 yield_route、HUD 需要车道且原生无车道或 OEM 模式）、`laneOutputMode`、`wantDaemon`、control.json 字段（needLane/needJunction/laneEpoch/screenSeq/screenOwner/laneOutputMode 等）、cidVision 模型 |
| `apps/id7_cockpit_plus/overlay_renderer.js:3759-3865` | `cidLaneObj`/`cidJunction`/cover 拒绝、HUD 让出（popup/call/Sport/own_nav_minimap minimalMap/fallback/yield_lanes）、`showHudNativeLane` vs `showHudCidLane` 去重/锁定、`canDrawCidRow` 门槛、WOC 300 ms dropout hold |
| `overlay_renderer.js:3866-3898` | `hudLayoutProfile = standard|reduced`（仅缩小排版，非半屏高度）；`hudNudgeX` [-40,40]、`hudNudgeY` [-40,80] |
| `overlay_renderer.js:5506-5593` | HUD 几何预计算：`hudTopY=clamp(HUD_BASE.y+hy,100,102)`；`HUD_OPTICAL_BOTTOM=394`；reduced 时 nav 224×90 @436/232 或 186；lane 矩形夹取；junction 刚性组平移 |
| `overlay_renderer.js:8712-8733` | HUD 标定叠字：`HUD` 框 + `SAFE BOTTOM 384` + 安全线 |
| `apps/id7_cockpit_plus/nav_tracker.js:505-541,543-580` | 原生 SOME/IP `currentLaneGuiding` 解码（follows/others/hi/info/markers/rec）；与视觉 lanes 是两路数据；不是视觉注入路径 |
| `vendor/cauliflowermossgrape-idrive7-apps/apps/redline/nav.js:21-35,42-43,57-65,230-258,286` | Redline 原生车道对象形状 `{lanes:[{follow,others,hi,info}],rec,markers}`；STALE_MS=3000、NEAR_M=1000、THEN_M=150；`TurnDirection` 10 值 + `AdditionalLaneInfo`/`LaneMarker` 枚举 |

### 9.6 外部资料（BMW iDrive 7 HUD "Reduced height" 语义线索，非 G32 实测）

| 来源 | 关键内容 | 用途/边界 |
|---|---|---|
| BMW 3 Series (G20) 手册页 `bmw3g20.com/head_up_display-3011.html`；BMW X5 手册页 `bmwx5info.com/head_up_display-1770.html`；BMW 5/4 系列手册同文 | "Reduced height": if not all of the information is in the driver's field of vision, the information can be displayed in the lower section of the Head-up Display；另有 Height/Brightness/Rotation 与 Sport displays/Display infotainment lists in 设置 | 说明 iDrive 7 存在"降低高度（Reduced height）"用户设置，信息显示在 HUD 下部；**不等于**告诉我们 800×480 target 的像素映射 |
| BMW USA FAQ `faq.bmwusa.com/.../Head-up-display-OS7-Set-image-height-cI3vC` | iDrive 7 调 HUD 高度路径：CAR > Settings > Displays > Head-up display > Height | M1-H 操作路径 |
| Bimmerpost G05 论坛帖（g05.bimmerpost.com/forums/showthread/1779279，2021-02） | 车主："when REDUCED, you only use the lower half, which still displays all the info" | 旁证"半屏=只用下半、仍显示全部信息"；非官方/非 F/G32 实测，仅作假设依据 |
| 本仓库/上游文档中无 | 无任何 HUD 高度档位像素边界、Arc 坐标、Reduced height 下原厂元素位置 | **M1-H 实拍标定项**（§2.6/§6/§8.1） |

### 9.7 自洽性核对表（v2/v2.1 相对 v1 的改写/冲突消除）

| 原表述/章节（v1/v2） | v2/v2.1 处理 | 落点 |
|---|---|---|
| §0.1/§1.6 车道"当前完全拿不到/仅设计目标/三条路线待选" | 改为"CarWith 协议无车道；v2 选定中控视觉为主路线（**v2.1 已定路线 A：winston-grabber + carwith-vision**）；失败降级（导航 L2、非导航 HIDDEN）" | §0.1、§1.6、§1.7、§1.8、§3.4.0、§8.2-D1 |
| §3.3.2 平面 AR 风格（粗线 + 三角头、入针点/折线表） | 整节改写为透视 AR（固定视点/6 图层/挤出/17 类配方/3 示例/缩放例外） | §3.3.2、§3.5、§3.6 |
| 只有 L1/L2/L3（无阶段概念） | 新增 `stage` approach/action/single 与阈值状态机；图标/文案/强调联动；布局不变；then/横幅/距离/进度条不参与阶段判定 | §3.3.3、§3.3.6、§3.6 示例 D、§4.4、§5.8 |
| §3.2 只有单一 544×280 安全盒、L1/L2/L3 | 扩为 `hudViewport.full/half` + L1h/L2h/L3h + 溢出允许规则 + `hudProfile` 检测/配置；full 不变 | §2.6、§3.2、§5.4、§5.6 |
| §3.4.1 "仅接受显式 lanes，当前两者都没有→隐藏" | 数据源改为 `lanes.json`（v2/v2.1：source vision/carwith、state S1–S4、confidence、stale、displayable/displayReason/rejectReason）；**v2.1：S2/S4 非导航满足条件时 `displayable=true` 以 L-lane/L-laneh 显示车道条（推翻 v2 "识别但不展示"）**；半屏 5 格 | §3.4.0-3.4.2、**§3.4.5**、§5.3、§8.2-D2 |
| §5.1 仅 `carwith-hud` | 新增 `carwith-vision.service` + `payload/vision/*`（**v2.1 已定路线 A**）；`hud_nav.js` 增 `hud_stage.js/hud_layout.js`、lanes/vehicle 参数；非导航复用 `main`/`main_h` | §5.1、§5.2、§8.2-D1 |
| §5.3 lanes.json v1 示例 | 升级 v2.1 全字段/验证/新鲜度：`displayReason/rejectReason/highlightAdopted/stableFrames/mapContext/confidenceThreshold`；源 stale 5 s；HUD 导航 3 s / 非导航 5 s；导航结束保留 5 s | §3.4.0、§3.4.5、§5.3、§8.2-D2 |
| §5.4 固定 3 层 | 增 half `main_h`（单层 208×170）、profile 切换 drop/重建、**非导航 L-lane/L-laneh 复用 `main`/`main_h` 只画车道条**、half/L-lane 帧字节/脏矩形核算 | §5.4、§3.4.5 |
| §5.6 只 `display.hud` | 增 `hudProfile/hudShowLanes/`**`hudNonNavLanes`**`/hudSplitManeuver/T/MIN/MAX/fallback/H/transition/speedFresh/visionCalibrate` 与校验/UI 行/兼容；**D3/D4 默认已定** | §5.6、§8.2-D3/D4 |
| §5.8 hud.json v1 | 增 `profile/profileSource/mode/displayReason/rejectReason/holdRemainingMs/maneuverPlan/lanesFile(扩展)/vision/overflow/stageTransition` 与 `main_h` | §5.8 |
| §6 M1 单一通道验证、M2/M3/M4 旧清单 | 拆 M1-H（含全高/半屏尺寸标定）与 M1-V（抓帧/4 状态 ROI/**非导航 mapContext 校准与 L-lane 正负向验证**）；M2/M3/M4 增 AR 图标/阶段/半屏/L-lane 验证 | §6、§8.2 |
| §7 风险 | #6 更新为非导航上屏后的视觉误判/性能；新增 #17 透视图标可读性、#18 阶段抖动、#19 半屏遮挡、#20 抓帧权限/隐私、#21 配置兼容、**#22 非导航车道误显** | §7 |
| §8 旧决策（无车道交付策略等） | **v2.1 改为「已确认决策记录（2026-12-31）」D1–D4 + 沿用 v1 决策；无待拍板项**；同步 §8.1 非导航 L-lane 实车项 | §8.1、§8.2 |
| 文首/文档声明 | 标题/状态改 v2.1；顶部 v2+v2.1 变更记录；声明仍为设计契约、未实现、未改其它文件 | 顶部、文末 |
| **v2.1 专门核对**：所有 "S2/S4 不展示 / `displayable=false` / 非导航隐藏" 旧表述 | 已全文替换为"S2/S4 满足条件 `displayable=true` 以 L-lane/L-laneh 显示；`displayable=false` 时按 `rejectReason` 拒显 HIDDEN"（§0、§1.6、§3.4.0/3.4.1/3.4.5、§3.7、§4.1/4.2/4.4、§5.2/5.3/5.4/5.6/5.7/5.8、§6、§7、§8、§9.7） | 全文 |

| **v2.2 本轮检查：#1 环岛** | §3.3.2 原"顺时针/东0°北-90°西180°南90°"自相矛盾 → 统一右侧通行出口几何：6 点→东(e=1,90°,1/4 圈)→北(e=2,180°,1/2 圈)→西(e=3,270°,3/4 圈)→南(e=4,360° 整圈)，屏幕逆时针（`x=56+26*sinφ,y=60+11*cosφ`）；`>4`/0/缺失/非整数按 unknown（灰环+入口、无中心数字、不写 `?`、文案"环岛"）；同步 §3.3.3/§3.3.5/§3.3.6/§3.6 示例 C/§5.3 nav 字段 | §3.3.2、§3.3.3、§3.3.5、§3.3.6、§3.6、§5.3、§8.2 |
| **v2.2 本轮检查：#2 图标档位** | §3.2 与 §3.3.2 对 84px 阈值不一致 → 统一 `HUD_ICON_GRID_MIN_PX=88`（<88 去透视网格 rungs、保留细护栏 11% 亮 1px）；`HUD_ICON_RAIL_MIN_PX=48`（<48，then 36px 网格+护栏全关，仅路面+路径带+立体箭头+目标点）；同步 §3.2/§3.3.2/§3.3.3/§3.5/§7 #17 | §3.2、§3.3.2、§3.3.3、§3.5、§7 |
| **v2.2 本轮检查：#3 goalHint** | 新增派生字段 `goalHint={kind,actionCode,modifierCode,text,distanceMeters}`（仅 approach+kind 已知+`hudGoalHint` 开；action/single/unknown=null）；`then` 只表示下一 maneuver；槽位优先级 `then > goalHint > 压缩路名`（全高 `then` 槽/半屏 header 共用）；新增 `display.hudGoalHint=true`；单测 23–28；Example D（G 帧）`随后 左转 2.0 km` 明确 goalHint 非 then；`hud.json` 增 `goalHint/goalHintEnabled/hintSource`；§0/§8.2 补"goalHint 与 then 分离（v2.2）" | §3.2、§3.3.3、§3.3.4、§3.3.6、§3.5、§3.6、§5.3-5.8、§8.2、§0.3 |
| **v2.2 本轮检查：#4 坐标回填** | §3.3.2 表 #4/#5/#10/#11/#15/#17 回填设计稿坐标（keep `(47,48)→(33,28)` + 未选支 `k=0.28`；fork `(±0.72,46)`/箭头 `(65,48)→(82,28)`；sharp `(36,82)→(24,98)`；uturn 底 `(42,72)` 尖 `(42,98)`；unknown `(56,68)→(56,43)`）；新增 §3.3.2-F "路径带端点 `P_end`+法向底宽+切向头长"统一推导规则与 112/84/36 ×17 类 ×4× 快照基准；同步 §6 M2/§7 #17/§5.5 | §3.3.2、§3.3.2-F、§3.5、§5.5、§6 M2、§7 #17 |
| **v2.2 本轮检查：#5 版本/决策同步** | 顶部加 v2.2 变更记录；§0.3/§8.2 补 `goalHint` 与 `then` 分离（v2.2）；文末版本声明改 v2.2；D1–D4 决策结论不变 | 顶部、§0.3、§8.2、§9.7、文末 |

> 文档声明（v2.2）：本稿所有约定（特别是 `lanes.json` v2.1、`hud.json` v2、`hud_maneuver_map.json` v2、`hudViewport.full/half`、`display.hudProfile/split/hudNonNavLanes/hudGoalHint...`、`carwith-hud.service`、`carwith-vision.service`、`hud_stage.js`、`hud_layout.js`、`payload/vision/*`、L-lane/L-laneh 非导航布局与拒显规则、`goalHint` 与 `then` 分离、`HUD_ICON_*` 常量与环岛/箭头坐标金值）均为**设计契约**，尚未实现；除本文件 `docs/hud-design-plan.md` 外未修改仓库任何文件，未做 git 操作。上游代码仅作只读研究/证据引用（GPL-3.0-only 兼容，但需 clean-room 自行实现，不直接复制）。v2.1 已把用户 2026-12-31 确认的 D1–D4 写入正文；v2.2 已应用设计稿评审 5 项修正（不改变 D1–D4）；如后续需偏离决策，按 §8.2 末尾说明新增决策记录并升版本（v2.3+）。
## 10. 后续决策记录（针对 20270101 调试包；v0.11.3 前 dev 修复，未发版）

- **§3.3.6 splitUnknown 与 key 稳定化**：默认 `splitUnknown=true`，未映射/unknown kind 且 actionCode∈{1,2} 时按 approach→action 拆分，approach 文案可配 `unknownApproachText`（≤4 字，默认“前往”），主图 approach 恒 straight 配方（含目标点），action 主图 L0；`maneuverKey` 去除原始 roadName，`segmentTotalMeters=0` 且旧值>0 时平滑保留，空/`无名道路` 不覆盖已接受路名，新具体路名需连续 2 样本确认；阈值保持 `T=18/MIN=300/MAX=800/fallback=500/hysteresis=50/dwell=150`；`speedCacheMs` 默认=speedFresh(3000)。
- **§4.2 / §3.7 源静默保留窗口**：navd 三态 fresh / held / cleared；`holdMovingMs=20000`、`holdStoppedMs=60000`（新鲜车速≤5 km/h）、硬上限 `hardMaxAgeMs=120000`；held 不改变视觉，HUD/ETA/vision 接受 held 且不推进 stage；`actionCode=3`/`module2=0`/transport 会话结束/超时立即清除；held 期间定时写诊断但避免重复写图标。
- **§3.4.x lanes 年龄/忽略源 stale**：HUD 以 `frame.capturedAt ?? lanes.timestamp` 为年龄基准，`lanesMaxAgeMs` 默认 8000（clamp 2000..15000），源端 `lanes.stale` 仅诊断；状态 gutters 失败保留真实指标（前次修复）延续。
- **§5.6 新配置键**：`vision-config.json`：`lane.{rimMode,dualBg,clipToSeam,rimWidthFrac,rimRowRejectFrac,rimExtremeFrac}`、`eta.{segmentMode,charGapMergePx,valleyRatio,multiThreshold}`、`eta.textAreas[].layout/pane`、`eta.exclude[].pane`、`calib.{autoDump,outDir,minIntervalMs,maxEntries,maxTotalBytes,includeFullThumb,includeFullHd,includeMasks}`；`hud-tuning.json`：`navHardMaxAgeMs`、`lanesMaxAgeMs`、`splitUnknown`、`unknownApproachText`、`speedCacheMs`、`statusFormat`。
- **§3.4/§5.8 标定材料**：自动 calib 默认开、本地轮转；`/api/calib` 只读下载；`/api/bundle` 默认不含 calib，显式 `?calib=1|<entry>` 才附带并在 README 顶部加隐私警告；calib/原始帧不入仓库与默认诊断包。
- **§1.6 图标归档**：navd 按 `(modifier, sha1)` 归档 nav-icon 到 `/var/opt/carwith/nav-icons/`（≤64 文件/4 MB LRU + index.json，不含路名）；映射仍由人工通过 `hud-maneuver-map.json` 覆盖，不预置、不自动生成。

## 11. v0.11.4 增量设计决策（针对 20270102 两调试包；v0.11.4-dev 生效）

- **§3.3.1 / §5.4 banner 移除**：`FULL_LAYERS.banner`（`(132,100,544,38)`，z=20）与 `SPECS.*.banner` 删除；`hud_render.renderBannerLayer` 移除；full 仅 `main`（`(408,140,268,240)`，z=21），`then` 保留定义不渲染；`hud.json.layers.banner` 恒 false（兼容键）。主层/半屏/安全盒坐标不变。路名改由主文案（unknown action）或“随后”副文案承载，不再有顶部独立路名条。
- **§3.3.6 主文案与路名占位符**：`ROAD_PLACEHOLDERS=['无名道路','目的地']`、`validRoadName()`（trim、空/占位→''、>16 字截断）；`displayLabel`：approach=`直行`；known action=kind label（左转/右转…）；unknown action=`roadNameValid || 前方路口`；`actionText` 同此并受层宽约束（full 268 / half 208）。稳定化值优先，首帧 raw 有效路名立即可用，抖动 `无名道路` 不覆盖；`目的地` 不再作为路名显示。
- **§3.3.4 / L2 选择条件**：`hasRoadOrHint = !!(hintSource || hintText || validRoadName || (stage==='action' && kind==='unknown'))`；unknown action 即使无有效路名也选 L2 显示回退“前方路口”；known action 无路名且无 hint 才 L3（仅图标+距离）；known action 有路名 → L2（路名作 hintText）。
- **§3.3.3 “随后”副文案/半屏 header**：路名有效 → `随后 {动作} {路名}`（不显示距离；如 `随后 左转 湖畔北路`、`随后 前往 湖畔北路`）；路名无效 → 保留原距离回退（`随后 前往 2.0 km`，超宽先去距离）。副文案宽度：随后 18px + 动作 22px 优先，路名 18px 超宽先降 16px 再省略号；半屏 header 超宽降 14px 再省略。`goalHint` 增 `roadName`；`hintSig`/`goalHintSig` 纳入路名，距离仍不入 signature。
- **§5.4 partial 脏矩形**：按 `SPECS` 计算：距离区（L1 y12..91 / L2 y54..142 / L1h y10..79 / L2h y20..94，x 右侧对齐区）+ 进度条（`progress±4`）；`actionText` 变化仍走整层；路名无效且 `hintSource='goalHint'` 时距离在副文案/header 中 → 追加副文案区（full `subCopy` 附近）或半屏 header 区 `{0,0,208,24}`。每层 `needFull` 首帧完整、之后才允许 partial；多矩形被渲染器拒绝时逐小矩形重试，仍失败才整层。
- **§5.4 层拆分**：本期不做（仅修 partial + 去 banner）。
- **§1.6/§3.4 视觉门控与降频**：CarWith 前台门控（`vision_gate.py` 64×36 下采样特征）在车道/ETA 之前；错屏不 vote seam、不跑识别、不触发 autoCalib；连续 2 帧失败清空为 `rejectReason:"not_nav_screen", rejectStage:"gate"`；相同帧指纹且结果稳定时只刷新时间戳；抓帧默认 2.5 s（慢 tick 自适应至 6 s）；ETA 默认每 2 帧 OCR；held 期间不抓帧/不识别（结果按 8 s/15 s 年龄自然过期）；autoCalib 默认关、`includeFullThumb` 默认 false。

## 12. v0.11.5 增量设计决策（v0.11.5-dev 生效；针对 20270102 v0.11.4 两调试包，基于 20270102 095726 / 100259）

- **§4.2 动态 hold**：`hold_mode="dynamic"` 默认（`static` 可回退）；`holdMs = clamp(100/(max(v, stopSpeedKmh)/3.6)*1000*holdSafety + holdMarginMs, holdMovingMs, holdStoppedMs)`，`holdSafety=1.5`（1..3）、`holdMarginMs=3000`（0..30000）、`holdStoppedMs=300000`（5 分钟）、`holdMovingMs=20000`、`stopSpeedKmh=5`；`v<=stopSpeedKmh`（fresh）→ `holdStoppedMs`，speed 缺失/不新鲜 → `holdMovingMs`；**`holdUntil` 单调不减**（`max(prevHoldUntil, last_update_ms+limit)`），起步/抖动不缩窗口、不 repeated hold 事件；`actionCode=3`/`module2=0`/`session_ended` 仍立即 clear；`nav.json` 增 `holdBudgetMs/holdBaseMode`；三处消费者硬上限 `NAV_HARD_MAX_AGE_MS=300000`（`hud_nav.js`/`cluster_eta.js`/`carwith_vision.py`，`hud-tuning.json.navHardMaxAgeMs` 默认 300000、clamp 30000..600000）。
- **§3.3.6 直道映射**：`hud_maneuver_map.json.codes` 与 `hud_stage.DEFAULT_CODES` 内置 `'1' -> {kind:'straight', label:'直行'}`（仅 `'1'`，不猜 `2/3/11`）；`normalizeMap` 以 `DEFAULT_CODES` 为基底合并文件/override（缺 `'1'` 补上，override 可覆盖不可移除）；modifier 1 → `straight`/`split=false`/`splitSource='mapped'`/`stage='action'`/`stageReason='no_split_action'`/`goalHint=null`/`hintSource='roadName'`（有效路名）/`displayLabel='直行'`/橙直行 AR 图标（非 L0）；1→3 回 `unknown_split` approach（`随后 前往 {路名}`）。
- **§3.3.3 方案 B 路名副文案**：full L1/L2 在 `goalHint` 为空且 `hintSource='roadName'` 且有效路名时于 `subCopy` 区绘制纯路名（18px `C_UNIT #8EA6BF`、左对齐 `subCopy.x`、无“随后”/动作前缀、超宽 18→16px 再省略，位于 `maxRight` 内）；L3 无 subCopy 不变；半屏 header 保持现有路名压缩；`partialRects` 在 `hintSource='roadName'` 时包含 subCopy 区（距离变化仍 partial），路名变化 full。
- **§1.6 图标内容去重**：navd 任意状态 icon 字节与上次相同且目标文件存在且大小匹配 → 不重写 `nav-icon.*`（mtime 稳定）；`nav.json.junctionImage` 增 `sha1`；HUD `iconL0Sig='L0:'+sha1+'|'+bytes`，sha+bytes 相同且已解码直接复用，变化时校验 `size==bytes && sha1(bytes)==sha1` 再解码；新鲜度以 sha1 声明+文件匹配为准（不再依赖 mtime>=navTs-1500）；旧 navd 无 sha1 回退 mtime 逻辑；`hud.json.iconL0` 增 `sha1`。
- **§3.4/§5.10 ETA 字宽模型与软路径**：每行 `cjkW=median(满高且宽>=0.85bh 组件)`（fallback 0.9bh）、`digitW=0.58bh`；标点（右组件宽<=0.22bh 且高<0.6bh，且非水平重叠）不合并，其余仅 `combined_w<=cjkW` 合并；仅 `cw>1.05*cjkW` 才谷切分，按 digit/cjk 拟合选类，`min_piece=0.35*class_w`（`午` 不切、`6:` 不并）。软路径配置 `eta.softGlyph=true/softNccMin=0.60/softMarginMin=0.015/softMaxGlyphs=2/softRepeatFrames=2`（校验 clamp 0.4..0.78 / 0..0.1 / 0..4 / 1..4）；软字需 `best>=softNccMin && margin>=softMarginMin`；每组软字>上限或强锚点<2 → `low_confidence`；公里组（split 组 0 / full 行 1）软字经 5 重校验后 `rejectReason="soft_pending"`（`active=false`，不发布数值），下一帧公里数字一致才发布，否则继续 pending；其余组软字直接接受，confidence=`min(所有字 score,0.95)`。
- **§3.4 行分割**：像素计数投影 `rc[y]`、`rowMin=max(2,int(0.08*max(rc)))`、GAP=3；跨带/实心块组件（伸入相邻两带、或侵入带间空白 >20% 组件高、或高 >1.25×中位组件高）标 spanning 并剔除，仅由 spanning 构成的带丢弃；full 仍要求恰 2 行；诊断 `bandMeta/spanningComponents`。
- **§3.4 年龄/频率**：`lanesMaxAgeMs` 默认 **14000**（clamp 2000..20000）；ETA stale（`eta_ocr.STALE_MS` / `cluster_eta.ETA_MAX_AGE_MS`）**20000**；有效抓帧间隔 ≥4500 ms 时 ETA 每帧处理（`etaEveryFramesEffective=1`，否则配置 `everyFrames`，默认 2）。
- **§4.2/§3.4 车道多形态模板 + 弱容错 + coloredGuard**：模板「原图 / 1px 腐蚀」两变体取 max（`TEMPLATES_VARIANTS`）；cell 强 `best>=0.55`，弱 `0.40<=best<0.55 && best-second>=0.08`，弱 cell ≤1 且 `avg_t>=0.50`，仅弱路径 confidence 门槛 0.70（强路径 0.65），`quality.weakCells/weakPath/confidenceThreshold`；`vision-config.json` `lane.coloredGuard: "count"|"hue"` 默认 **"count"（旧行为）**，hue 模式彩色像素 10°/30° 聚簇：显著簇(≥15%)≥3 或非 UI 强调色占比>60% → 拒绝，否则放行；实车 split 帧确认彩色高亮箭头后再切 `"hue"`。
- **§5.6 新配置键汇总（v0.11.5）**：`vision-config.json`：`eta.{softGlyph,softNccMin,softMarginMin,softMaxGlyphs,softRepeatFrames}`、`lane.coloredGuard`；`navd` CLI：`--hold-mode static|dynamic`、`--hold-safety`、`--hold-margin-ms`、`--hold-dynamic-max-ms`。版本号 `0.11.5`（`v0.11.5-dev` 预发布生效）；详见 `docs/v0.11.5-changes.md`。

