# HUD 导航设计规划 v3（评审稿 · 规划·待用户确认）

- 文档日期：2026-12-31（v3 规划稿）
- 适用项目：`carwith-mgu`（CarWith MGU Bridge），基线 `v0.10.7-dev`（`dev` 分支）
- 目标车型：2023 BMW G32 630GT，MGU / iDrive 7，固件 `P18_23w44.2-1-3`，带 HUD
- 文档状态：**规划稿 · 待用户确认**。本文只产出规划与设计稿引用，**不修改任何实现代码**（不碰 `packages/`、`tests/`、`tools/` 等），也不修改 `README` / `CHANGELOG` / `progress.md` / `project-plan.md` 与任何现有 v2.2 / v3 设计稿文件。
- 沿用：v2.2 的 4 项已确认决策 **D1–D4**（不重开）：D1 视觉取帧 = `winston-grabber` + 独立 `carwith-vision.service`；D2 非导航也显示车道（L-lane / L-laneh）；D3 阶段默认阈值 `T=18 s / MIN=300 m / MAX=800 m / 回退 500 m / 滞回 50 m / 硬切`；D4 `hudProfile='auto'` 当前解析 `full` + UI 手动 `half` + M1-H 固化。
- 关联设计稿（v4，均为本次新增，不改现有稿）：
  `hud-design-v4-layout-full.svg`、`hud-design-v4-layout-half.svg`、`hud-design-v4-dual-icon.svg`、`hud-design-v4-icons-ar.svg`、`hud-design-v4-lanes-nonnav.svg`、`hud-design-v4-vision-roi.svg`、`hud-design-v4-cluster-eta.svg`、`hud-design-v4-state-machine.svg`
- 关联旧稿（**只读参考，未修改**）：`hud-design-plan.md`（v2.2 评审稿，下文简称「v2.2」）、`hud-design-icons.svg`（v2 21 卡）、`hud-design-hud-layout-v3.svg`（v3 布局候选）、`hud-design-lanes.svg`、`hud-design-states.svg`、`hud-design-vision.svg`、`idrive7-cluster-factory.svg`、`design-top-eta.svg`（已删除顶部 ETA 的视觉语言）
- 实拍底图：`docs/20261231截图/` 共 9 张（8 张中控 1920×720 + 1 张 HUD 实拍 1706×1280），只读引用

### 相对 v2.2 的变更记录

| # | 变更 | 来源 | v3 落点 |
|---:|---|---|---|
| 1 | 中控视觉 ROI 全部按 20261231 实拍重标：新增 `laneFullCard` / `laneSplitTopCenter` / `laneSplitTopWide` / `laneFullCardFallback` 与 ETA `F-full` / `F-split`；v2.2 旧 `laneUpper` / `laneDashboard` 标「实测不符」不再启用 | 8 张中控实拍 | §1、§4、`hud-design-v4-vision-roi.svg` |
| 2 | 全高双图标排布（主 + 副 48 去橙单色），F-C 推荐 / F-A 备选 / F-B 不推荐；半屏 S-B 默认（无副图标）/ S-A 可选 | 用户需求一 | §2、`hud-design-v4-layout-full.svg`、`hud-design-v4-layout-half.svg`、`hud-design-v4-dual-icon.svg` |
| 3 | `goalHint` 派生规则落细（仅 approach 且 kind 已知且 `hudGoalHint!==false`）；`then` 当前不可用（协议恒空） | v2.2 §3.3.2-F + 实车数据 | §1.4、§2.3 |
| 4 | 非导航车道改为「右上安全带」L-lane `y=108`（层 `main` 下移）；半屏 L-laneh 默认 HIDDEN；新增 `reserved.oemSpeedCluster` 避让（`rejectReason='oem_speed_cluster'`） | HUD 非导航实拍（1706×1280）+ v3 布局候选 | §4.7、§6、`hud-design-v4-lanes-nonnav.svg` |
| 5 | 车道格新增 `info='LABEL'`（`未划线` 文字格，不画箭头、不拒整条） | 全屏巡航 / 非全屏导航3 实拍 | §4.8、§4.9 |
| 6 | 新增**仪表盘底部 ETA**（不恢复顶部 ETA、ETA 不上 HUD）：OCR 模板匹配 + 共享抓帧 + 5 重交叉校验 + 独立服务 `carwith-cluster-eta`；槽位 C1–C4 | 全屏/非全屏实拍 ETA 区 | §5、`hud-design-v4-cluster-eta.svg` |
| 7 | 否决 v3 布局候选中的「HUD 上 ETA」两方案（横幅右槽 / 半屏 header 拼接 / 半屏 (b) 插入行）；v3 图标候选降为 flat 备选 | v4 评审方向 | §10 |
| 8 | 新增 display 键 `etaOnCluster` / `etaShowEstimate` / `etaClusterY`（禁止复用 `etaY`），须同步 4 处 | D 键扩展约束 | §7.3 |
| 9 | 调试文件新增 `lanes.json` / `eta.json` / `hud.json` / `vision.json` / `cluster-eta.json` | 新增服务 | §7.5 |

---

## 0. 结论摘要

| 需求 | 结论 | 强度 | 依据 |
|---|---|---|---|
| **需求一：双图标**（approach 时同时显示「现在该做什么」+「随后做什么」） | **做**。全高 F-C 推荐：main 局部 主 96@(4,4) + 副 48@(4,102)，副图标 **P1 去橙单色**（目标点保留橙）；距离 52px 基线 72、文案 22px 基线 104、进度条 (134,114,120,4)、副文案 `随后 左转 2.0 km` 基线 146、车道条 y160..210 不变。半屏 S-B 默认不画副图标（由 header 文字承担），S-A 并排可选 | 中（布局改动小，风险在 2px 垂直缝与 48px 小图标可读性） | §2、`hud-design-v4-layout-full.svg`、`hud-design-v4-dual-icon.svg` |
| **需求二：仪表盘底部 ETA** | **做，但只做「仪表盘底部」。** 以 `carwith-cluster-eta` 独立服务读中控截图 OCR（13 数字符号 + 13 汉字模板），1 次/2 s 共享抓帧，5 重校验含「到达时刻 ↔ 剩余时间」互校；槽位 C1 (470,668,400,40) 推荐，C2/C3 备选，**C4 禁止**；无底卡无边框；无数据整层隐藏；导航结束立即隐藏（无保留期）；**不恢复顶部 ETA、ETA 不上 HUD** | 中（依赖 OCR 标定与面板双客户端共存，M1-C 验证） | §5、`hud-design-v4-cluster-eta.svg` |
| **需求三：非导航车道视觉 / 原厂车速居中** | 非导航车道**做**（全高 L-lane 右上安全带 `y=108`，6 格 44×54；半屏默认 HIDDEN）；**原厂车速左移不做** —— 本地无证据可触发（无法控制原厂元素位置；`hud_take_over_stock=0`、`hud_scene_files=0` 不能伪造导航激活；`guide_hold` / `guide_disabled` 无文档；全仓无相关代码）。降级：右上安全带 + 半屏 HIDDEN + `reserved.oemSpeedCluster` 相交整层 HIDDEN | 高（诚实边界，降级闭环） | §6、`hud-design-v4-lanes-nonnav.svg` |
| **需求四：中控视觉 ROI 按实拍重标** | **做**。新默认 ROI 4 个 + ETA ROI 2 个；v2.2 旧 `laneUpper` / `laneDashboard` 实测不符停用；`info='LABEL'` 不拒整条；新增彩色卡判别（蓝底 luma≈113）；非全屏竖缝 x≈1465=76.3%；非导航 mapContext 四要素 | 高（已有 8 张实拍证据） | §1、§4、`hud-design-v4-vision-roi.svg` |

---

## 1. 实拍截图分析（`docs/20261231截图/`，只读）

### 1.1 逐张分析（坐标 = 1920×720 像素；`HUD非导航.jpg` 为 1706×1280）

| # | 文件 | 状态 | 关键实测（像素） |
|---:|---|---|---|
| 1 | `全屏+导航.jpg` | S1 | 左 dock x0..130；顶部导航卡 x130..820, y15..215：行1 左转 + `3.7 km` + 东平大道，行2 车道条 y≈130..210（6 格：掉头灰 / 左转白 / 直行白×3 / 右转灰）；车速气泡 x820..960, y15..145；底部 ETA 面板 x130..820, y565..700：行1 `13分钟 8.6公里` y≈610..650，行2 `下午1:02到达` y≈655..690；✕ x165..205、拖拽条 x400..500 y570..578、切换图标 x740..800；路名胶囊 x1285..1440, y650..700；小地图 x1715..1900, y470..655 |
| 2 | `全屏+巡航.jpg` | S2 | 左上卡 x130..560, y15..215：行1 `已巡航 <1米 <1分钟`，行2 车道条 x150..555, y130..210（5 箭头 + 1 个 `未划线` 虚线文字框）；车速 x575..710, y15..145；底部工具条 x130..560, y605..700；路名胶囊 x1185..1310, y650..695；**无 ETA** |
| 3 | `全屏+巡航2.jpg` | S2 | 同布局；`已巡航 17米 1分钟`；车道 5 格全白；车速 37；无 ETA |
| 4 | `非全屏+导航.jpg` | S3 | dock x0..130；地图区 x130..1460；右侧面板 x1470..1910（上导航卡 x1480..1905, y20..215：左转 + `3.5 公里 进入` + 东平大道；下媒体卡 y250..705）；车道条（**黑底**）x545..1050, y35..120（6 格）；车速 x160..285, y40..150；底部 ETA 条 x160..1410, y610..675 三列 `8.5公里`(x200..400) / `13分钟`(x700..900) / `下午 1:03到达`(x1100..1380)；水印 x165..290, y575..605 |
| 5 | `非全屏+导航2.jpg` | S3 | 车道条 x670..925, y35..120（3 格全直行）；导航卡 `3 公里 进入`；ETA `8公里` / `12分钟` / `下午 1:03到达`；车速 9；**地图路面喷涂箭头 x480..700, y440..490（非车道条）** |
| 6 | `非全屏+导航3.jpg` | S3 | 车道条 x545..1050, y35..120（6 格：左转灰 / 左转灰 / 直行白×3 / `未划线` 虚线文字框）；导航卡 `2.8 公里 进入`；ETA `7.8公里` / `11分钟` / `下午 1:03到达`；车速 40 |
| 7 | `非全屏+巡航.jpg` | S4 | 车道条（**蓝底**）x310..750, y55..145（5 格全白）；右侧面板 = 家/公司 x1500..1880, y85..155 + 媒体卡 y250..705；车速 40；路名胶囊 x730..870, y635..680；无 ETA |
| 8 | `非全屏+巡航2.jpg` | S4 | 车道条（蓝底）同位置（5 格：急左 / 左+直 / 直 / 直 / 直+右）；车速 36；无 ETA |
| 9 | `HUD非导航.jpg` | HUD 实拍 | 1706×1280：四组 L 角标 x≈376 / 1392、y≈396 / 918（框 1016×522，宽高比 1.95，**身份待定，不得当投影区边界**）；限速圆牌 x658..750, y820..916；车速 `0` x880..1010, y828..905，km/h 至 x≈1130；上方水平线 y≈812；淡值 `35` y≈770；无导航元素 |

### 1.2 实测 ROI / ETA 区域（归一化 %，1920×720；`px = pct × (19.2, 7.2)`）

| 名称 | 状态 | 归一化 {x,y,w,h} | 像素区间 | 类别 |
|---|---|---|---|---|
| `laneFullCard` | S1 / S2 | `{6.0, 15.5, 36.0, 15.0}` | x115..806, y112..220 | 新默认 |
| `laneSplitTopCenter` | S3 / S4 | `{14.0, 2.5, 42.0, 18.0}` | x269..1075, y18..148 | 新默认 |
| `laneSplitTopWide` | S3 / S4 兜底 | `{8.0, 2.0, 62.0, 22.0}` | x154..1344, y14..173 | 兜底（仅标定/降级） |
| `laneFullCardFallback` | S1 / S2 兜底 | `{5.0, 12.0, 45.0, 22.0}` | x96..960, y86..245 | 兜底 |
| `F-full`（ETA） | 全屏 nav/巡航 ETA | `{6.8, 78.5, 35.9, 18.8}` | x131..820, y565..701 | ETA |
| `F-split`（ETA） | 非全屏导航 ETA 条 | `{8.3, 84.7, 65.1, 9.0}` | x159..1409, y610..675 | ETA |
| `laneUpper`（v2.2 旧） | S1/S2 | `{9.5, 32.0, 31.5, 10.8}` | x182..787, y230..308 | **实测不符：比实测车道条低 ~100px** |
| `laneDashboard`（v2.2 旧） | S3/S4 | `{65.0, 37.5, 32.0, 11.0}` | x1248..1862, y270..349 | **实测不符：该区为右侧导航卡 / 媒体卡** |

### 1.3 v2.2 与新实拍的冲突（C1–C12）

| # | 冲突 | 处理 |
|---:|---|---|
| C1 | `laneUpper` y230..308 比实测全屏车道条 y130..210 低约 100 px | 停用，改 `laneFullCard` |
| C2 | `laneDashboard` x1248..1862, y270..349 实拍为右侧导航卡/媒体卡内容 | 停用，改 `laneSplitTopCenter`（+`laneSplitTopWide` 兜底） |
| C3 | v2.2 假设全屏车道条在「转弯卡分隔线下方」；实拍车道条紧贴行1 之下 y≈130..210 | 新 ROI 覆盖行2 整带；候选顺序改为 `laneFullCard` → `laneFullCardFallback` |
| C4 | 非全屏车道条在**顶部居中** x545..1050, y35..120（v2.2 只有右卡 `laneDashboard` 与占位 `laneSplit*`） | 新 ROI `laneSplitTopCenter`；`laneSplit*` 标定占位仍保留但非默认 |
| C5 | 全屏 ETA 在底部面板 x130..820, y565..700；v3 布局候选把 ETA 塞 HUD 横幅右槽 | HUD 上 ETA **否决**；ETA 改仪表盘底部（§5），中控 `F-full` 仅作 OCR 源 |
| C6 | 非全屏 ETA 为通栏条 x160..1410, y610..675；v2.2 无此概念 | 新增 `F-split` ROI |
| C7 | 车道条出现 `未划线` 文字格（全屏巡航 1 个、非全屏导航3 第 6 格）；v2.2 只有 `NONE/BLOCKED/ELLIPSIS` | `lanes.json` 增 `info='LABEL'`；HUD 画无箭头文字格；**不因一个 LABEL 拒整条** |
| C8 | 非全屏巡航车道条为**蓝底**（luma≈113），v2.2 背景分类只有深卡 luma≤62 / 亮卡 luma≥176 | 新增第三类「彩色卡」：S≥0.35 且 luma∈(62,176) |
| C9 | 非全屏竖缝在 x≈1465 = 76.3%；v2.2 通用分屏缝只扫 x∈[34,42]% 或 [58,66]% | 布局判别改为「竖缝 x≈76.3% 且两侧 colorDistL1≥24 行占比 ≥60%」（同时可扫 [34,42]/[58,66]/[74,79]% 候选） |
| C10 | 非导航全屏车道条位于左上卡 y130..210；v2.2 L-lane 居中世界 (542,260)（y≈233..287）→ 与原厂车速簇推估框 (290,235,230,100) 冲突 | L-lane 改「右上安全带」：`main` 层 `set({y:108})`，车道 y114..168（§4.7） |
| C11 | HUD 实拍原厂簇含「上方水平线 y≈812 / 淡值 35 y≈770」；v2.2 保留区仅 `x≤404 ∧ y≥202` 矩形 | 新增 `reserved.oemSpeedCluster`（待 M1-H 标定），相交 → 整层 HIDDEN（§6.4） |
| C12 | 非全屏导航2 地图路面喷涂箭头（x480..700, y440..490）在车道条 ROI 之外 | 不作为车道输入；`laneSplitTopWide` 仅兜底且必须通过完整抗误判护栏，禁止把喷涂箭头当车道 |

### 1.4 字段派生方案

| 字段 | 现状 | v3 方案 |
|---|---|---|
| `then`（下一 maneuver） | `NavState.then` 只有键、实车恒空；`0x10030` 字段 1–7 中无 then | **当前不可用**：`then=null` → 槽位退到 `goalHint`；协议扩展前不猜、不用 roadName 反推 |
| `goalHint` | v2.2 已定义派生字段 | **派生**：`{kind, actionCode, modifierCode, text, distanceMeters}`，仅 `stage='approach'` 且当前 `kind` 已知（≠unknown）且 `hudGoalHint!==false` 时非空；`actionCode/modifierCode/distanceMeters` 取当前 maneuver；`text` 来自映射表中文文案；**不来自 `nav.json`**；action/single/unknown → null |
| `2.0 km` 必在 approach | — | `d_switch = clamp(v×18 s, 300, 800)`，上限 800 m；2.0 km = 2000 m > 800 m → 任何速度下必为 approach。故实拍/示例 `2 km 后左转` 的主图标恒为「直行白透视 + 橙目标点」，副图标恒为「左转」 |
| 阶段阈值 | D3 已定 | **沿用**：`T=18 s, MIN=300 m, MAX=800 m`，速度无效回退 500 m，滞回 50 m，连续 2 样本回退，dwell 150 ms，硬切默认 |
| `hintSlot` 优先级 | v2.2 `then > goalHint > 压缩路名` | 保持；`resolveHintSlot()` 单点：`then` 恒空时即 `goalHint > 路名` |

---

## 2. HUD 布局规范（世界画布 800×480）

### 2.1 坐标与安全区（不变）

- 永久避让：左条 `x<132`、顶带 `y<100`、右条 `x>676`、底带 `y≥384`
- 条件避让：左下原厂 ACC/车速保留区 `x∈[132,404] && y≥202`
- 安全盒：`x∈[132,676], y∈[100,380]`（544×280）
- 半屏标称盒：`x∈[132,676], y∈[228,384]`（544×156）；溢出包络 `y∈[208,384]`（向上 ≤20 px）
- 层（全高 3 层）：`banner (132,100,544,38)`、`main (408,140,268,240)`、`then (132,140,272,60)`；半屏单层 `main_h (440,212,208,170)`；非导航复用 `main`（`set({y:108})`）/ `main_h`
- 层局部原点：`main 局部 = 世界 − (408,140)`；`then 局部 = 世界 − (132,140)`；`main_h 局部 = 世界 − (440,212)`

### 2.2 全高双图标排布

**F-C（推荐）** — `main` 局部：

| 元素 | 局部坐标 | 规格 |
|---|---|---|
| 主图标 | (4,4) 96×96 | approach：白透视直行路面 + 橙目标点（96% 内缩）；action：完整橙 AR 箭头（100% + 可选 2px C_GLOW） |
| 副图标 | (4,102) 48×48 | P1 去橙单色（推荐）/ P2 降调橙（备选） |
| 距离 | 右对齐 x=260，基线 y=72 | 52 px 粗体 `C_WHITE`；单位 20 px `#8EA6BF` 数字后 4 px 同基线；`distance=null` 不画数字/单位（不写 `--`） |
| 动作文案 | x=134，基线 y=104 | 22 px 粗体；approach 写「直行」，action 写映射表文案 |
| 进度条 | (134,114,120,4) r2 | 填充 `C_ACCENT`，底轨 `#8EA6BF@50%` |
| 副文案 | x≈60..228，基线 y=146（世界 468,286） | `随后 左转 2.0 km`：「随后」18 px `#8EA6BF` · 动作 22 px 粗体白 · 距离 18 px `#8EA6BF` |
| 车道条 | x14..254, y160..210 | 6 格 40×50，分隔线 2 px `#8EA6BF@40%` |

净距（硬约束）：主底 100 → 副顶 102 = **2 px**；副底 150 → 车道顶 160 = **10 px**；主右 100 → 距离左 ≈134 = **34 px**；副右 52 → 文案左 134 = **82 px**；进度条底 118 → 车道顶 160 = **42 px**；副文案上离进度条 8 px、下离车道 14 px。

**F-A（备选）**：副 52×52 世界 (136,148)（then 槽局部 (4,8)）；「随后」局部 x=62 基线 y=38（18 px）；动作 x=102 基线 y=38（22 px 粗体）；距离右对齐局部 x=268 基线 y=38（18 px）；主图标保持 112×112 世界 (418,148)；主/副水平净距 230 px；语义为 then（真实下一动作）。

**F-B（不推荐）**：主 88@(4,6)、副 52@(100,6)（净距 8 px，两立体箭头暗描边互切）；距离基线 104、文案基线 134、进度条 (134,144,120,4)、车道 y160..210；副文案无位置，只能退回 then 槽。

**L2 无车道**：内容块 +38 垂直居中（局部 y38..202）→ 主 104@块(4,4)=局部(4,42)；副 52@块(4,112)=局部(4,150)；距离 60 px 右对齐 x=260 块基线 84（局部 122）；文案 24 px 块基线 120（局部 158）；进度条块 (134,132,126,4)=局部 (134,170)；副文案块 x≈64 基线 180（局部 218）。

**L3 仅转向**：主 128×128 @ (4,52) 世界 (412,192)；距离 64 px 右对齐 x=260 基线 y=118 世界 (668,258)；无副图标/无文案/无进度条/无车道；banner/then 不建。

### 2.3 半屏

**S-B 默认（不画副图标）** `main_h` 局部 = 世界 − (440,212)：

| 元素 | 局部 | 规格 |
|---|---|---|
| header | (4,4) 基线 y=16 | 16 px 单行，`then > goalHint > 压缩路名`，例 `随后 左转 2.0 km`；超宽先省距离 → 省略 → 不低于 14 px；不滚动不换行 |
| 主图标 | (4,20) 84×84 | 84 档：去网格 rungs，保留 11% 1px 细护栏 |
| 距离 | 右对齐 x=204 基线 y=62 | 44 px；单位 18 px |
| 文案 | x=96 基线 y=88 | 20 px |
| 进度条 | (96,96,100,4) | — |
| 车道条 | x19..189, y112..162 | 5 格 34×50（世界 x459..629, y324..374） |

层顶 212 相对标称 228 向上溢出 16 px ≤ 20 px；内容底 374 ≤ 384。

**S-A 可选（并排）**：header 15 px；主 68×68@(4,22) 世界 (444,234)；副 48×48@(76,22) 世界 (516,234)；距离 38 px 右对齐 x=204 基线 y=64（左缘≈局部 132，与副右 124 净距 8 px）；单位 16 px；文案 18 px @ x=132 基线 y=88；进度条 (132,96,74,4)；车道条 x19..189, y118..164（5 格 34×46，世界 y330..376 ≤380）；层顶 212 溢出 16 px ≤20 px。

**L2h**：内容块 `(440,228,208,150)`，主 92@(8,34)、距离 48@x=204 基线 76、文案 22@x=104 基线 104、进度条 (104,112,100,4)、header 16 px、无车道。
**L3h**：内容块 `(454,236,180,140)`，主 96@(8,40)、距离 48 右对齐 x=196 基线 76、无 header/文案/进度条。

### 2.4 双图标状态表

| 阶段 | 主图标 | 副图标 | 副文案 |
|---|---|---|---|
| approach + kind 已知 + 无 then | 直行白透视 + 橙目标点（96% 内缩） | `goalHint.kind` 去橙单色 | `随后 {动作} {距离}` |
| approach + 有 then | 直行白透视 | `then.kind` 去橙单色 | then 文案（then 优先） |
| approach + kind=unknown | unknown 兜底（L0 `nav-icon.png` / L1 `?`） | 无 | 无 |
| action | kind 完整 AR（100% + 可选 2px `C_GLOW`） | 无 | 无 |
| single（straight / destination / unknown / 未拆） | kind 完整 AR | 无 | 无 |
| 距离 null | 同上 | 同上 | `随后 {动作}`（省距离）；不画数字/单位（不写 `--`） |

接近示例：`2 km 后左转` → approach 主直行 + 副左转 + `随后 左转 2.0 km`；`d ≤ 阈值` 硬切 action 主左转、副消失。阈值 `T=18 s, MIN=300 m, MAX=800 m`，速度无效回退 500 m、滞回 50 m、连续 2 样本回退、dwell 150 ms。

---

## 3. 图标体系（沿用 v2.2 §3.3.2，112×112 基准）

### 3.1 AR 基线

- 灭点 `VP=(56,20)`、地平线 `HORIZON_Y=20`、路面近端 `ROAD_Y_NEAR=102`（半宽 `HW_NEAR=34`）、远端 `ROAD_Y_FAR=34`；`hw(y)=34·(y−20)/82`；路径带半宽 当前段 `0.42·hw(y)` / 远段白 `0.34·hw(y)`；挤出 `(+2.5,+3)`
- 6 图层顺序：① 地面/接触边 → ② 透视路面（`C_ROAD_FILL #8EA6BF@14%`）→ ③ 网格/护栏 → ④ 路径带 → ⑤ 立体箭头（暗侧 `C_ORANGE_LO` + `C_OUTLINE 2px@94%` + 主面 + 高光）→ ⑥ 目标点/徽章
- 17 类动作（与 v2.2 §3.3.2 表 #1–#17 一致）：`straight`、`slight_left/right`、`left/right`、`sharp_left/right`（`HARD_LEFT/…`）、`uturn_left/right`（`uturn` = `uturn_left` 兜底）、`keep_left/right`、`roundabout`、`ramp_right/left`、`merge`、`fork`、`destination`、`unknown`
- 金值（v2.2 §3.3.2-F）：`keep_left` 底 `(47,48)` 尖 `(33,28)`（镜像 `(65,48)→(79,28)`，未选支 `k=0.28`=`HUD_ICON_UNSELECTED_BAND_K`）；`fork` 右箭头 `(65,48)→(82,28)`、橙支带 `(±0.72,46)`（左镜像 `(47,48)→(30,28)`）；`sharp/hard_left` 底 `(36,82)` 尖 `(24,98)`（镜像 `(76,82)→(88,98)`）；`uturn` 底 `(42,72)` 尖 `(42,98)`（镜像 `(70,72)→(70,98)`）；`unknown` 白箭头底 `(56,68)` 尖 `(56,43)` 底宽 12
- 环岛右侧通行出口：6 点入口（φ=0）→ 东（e=1, 90°）→ 北（e=2, 180°）→ 西（e=3, 270°）→ 南（e=4, 360° 整圈），屏幕逆时针，`x=56+26·sinφ, y=60+11·cosφ`；`e>4`/0/缺失/非整数 → unknown（只画灰环 + 入口箭头，中心不写数字、不写 `?`）
- 档位常量：`HUD_ICON_GRID_MIN_PX=88`（`size<88` 去网格 rungs、保留 11% 亮 1px 细护栏）；`HUD_ICON_RAIL_MIN_PX=48`（`size<48` 网格+护栏全关）；尺寸档 128/124/112/104/96/92/88/84/68/52/48/44/36

### 3.2 副图标配色

- **P1 推荐 · 去橙单色（用户评审 Q1）**：当前段路径带与箭头主面改 `C_WHITE`/`C_WHITE_LO`/`C_WHITE_HI`；目标点保留 `C_TARGET #FF9A4A` 菱形 r=2.6 + `#FFC078` 1px 外圈；无 glow
- **P2 备选 · 降调橙**：主面 `C_ACCENT@60%`、暗侧 `C_ORANGE_LO@60%`、高光 `@60%`（只改颜色令牌，不改几何）

### 3.3 unknown 兜底

- **L0**：`/run/carwith/nav-icon.png` 原始 PNG 等比缩放 + 2px `C_OUTLINE` 外描边（不重绘、不裁切、不改色；PNG 缺失/解码失败/超时 → L1）
- **L1**：v2.2 unknown 图标（白箭头 + 远段白路到 y=43 + 右上 24px 橙圆 `?` r=12@(88,20)、15px 白字，无橙高亮、无 glow）

---

## 4. 车道视觉识别

### 4.1 四状态
S1 全屏导航 / S2 全屏非导航 / S3 非全屏导航 / S4 非全屏非导航（定义与 v2.2 §3.4.0 一致）；`state = layout==='full' ? (navActive?'S1':'S2') : (navActive?'S3':'S4')`。

### 4.2 layout 判别
- 非全屏：右侧竖缝 `x≈1465 = 76.3%`，缝两侧 4px 采样 `colorDistL1≥24` 的行占比 ≥60%（连续 2 帧）→ `layout='split'`；同时保留 CarPlay Dashboard 证据链（Dock + 蓝地图徽章 + 缝 x≈61.8%）
- 全屏：无持续缝，且内容宽度 ≤44% 或地图区 ≥70% → `layout='full'`
- 兜底：无法判定沿用上一状态最多 1500 ms，超时 `layout='unknown'` → `state=null`

### 4.3 ROI（新默认，见 §1.2）
候选顺序：S1/S2 `laneFullCard` → `laneFullCardFallback` → `laneCardBottom`（动态）→ `laneSubCard` → `laneSubJunction`；S3/S4 `laneSplitTopCenter` → `laneSplitTopWide`（兜底，须完整护栏）→ `laneCardBottom` → 标定启用的 `laneSplit*`。v2.2 旧 `laneUpper` / `laneDashboard` 仅留对照、不启用。

### 4.4 底图/高亮/文字格规则
- 底色三类：深卡 `luma≤62` / 亮卡 `luma≥176` / 彩色卡 `S≥0.35 且 luma∈(62,176)`（非全屏巡航蓝底 luma≈113）
- 高亮 = 相对亮度（对比 ≥1.6、亮像素占比 ≥0.55，**不找橙色**）；非导航仅 `confidence≥0.90 && mapContext.ok && 强高亮` 才采纳 `highlightAdopted=true`
- `info='LABEL'`（`未划线`）**不拒整条**：视为合法文字格，HUD 渲染为无箭头文字格
- 路面喷涂箭头（非全屏导航2 x480..700, y440..490）不在车道条 ROI，禁止把宽 ROI 的喷涂箭头误当车道（列投影须 ≥2 个等距竖直 span + 分隔线）

### 4.5 识别流程（沿用 v2.2 护栏，新增项标 ★）
抓帧（共享 1 次/2 s）→ 状态判别 → 选 ROI → 背景一致性（★ 三类底）→ 前景 flood-fill → 剔 rim/分隔行 → 前景包围盒居中 / `fgRatio` / 彩色像素 ≤1/6 → 列投影切 span（箭头 / 分隔线 / 文字格 ★ LABEL）→ `classifyLaneSpans` → `isValidLaneCutout` → 高亮相对亮度 ★ → 2 帧/3 帧确认 → 写 `lanes.json`。

### 4.6 护栏修订（相对 v2.2）
| 项 | v2.2 | v3 |
|---|---|---|
| 背景分类 | 深卡 / 亮卡 | ★ + 彩色卡（S≥0.35, luma∈(62,176)） |
| 高亮判定 | 颜色/对比综合 | ★ 相对亮度（对比≥1.6、亮像素≥0.55），不看橙色 |
| 文字格 | 未定义 | ★ `info='LABEL'` 合法，不拒整条 |
| 分屏缝 | x∈[34,42]/[58,66]% | ★ 增 x≈76.3%（±2.5%）候选 |
| 兜底宽 ROI | 无 | ★ `laneSplitTopWide` 仅兜底且必须过完整护栏 |

### 4.7 非导航展示规格（L-lane / L-laneh）

- **全高 L-lane（推荐）**：`main` 层 `set({y:108})` → 层矩形 `(408,108,268,240)`（局部 = 世界 − (408,108)）；6 格 44×54，世界 `x410..674, y114..168`（行中心 (542,141)）；胶囊 40×52 r11；分隔线 2 px；`reserved.oemSpeedCluster` 相交检查先行
- **半屏 L-laneh 默认 HIDDEN**：`rejectReason='half_nonnav_uncalibrated'`（半屏原厂簇位置未标定；M1-H 后若证明无冲突可改 `hudNonNavHalfLanes=true`）
- 非导航禁画：转向 / 横幅 / 距离 / then / 出口徽章 / 进度条 / 「车道」标题；只画居中车道条
- 导航结束保留 ≤5 s；新鲜度：导航 ≤3 s / 非导航 ≤5 s / 保留 ≤5 s
- `reserved.oemSpeedCluster`（原厂「限速牌 + 车速 + 上方水平线/淡值」簇，待 M1-H 标定，初始保守框 `(290,235,230,100)`）与 `(410,114,264,54)` 相交 → 整层 HIDDEN（`rejectReason='oem_speed_cluster'`），三种相交情形见设计稿

### 4.8 车道格样式
- 推荐：白箭头 + 橙头 `#FF9A4A` + 橙 3px 圆角胶囊描边 + 12% 橙填充（全高导航 L1 36×48 r10；L-lane 40×52 r11；半屏 30×46 r8）
- 可选：`#8EA6BF` 65%，无胶囊
- 不可用 `BLOCKED`：35% + 虚线胶囊 + 斜线
- `info='LABEL'`：不画箭头，只画分隔线 + 可选 `…` 省略点（3 点 r=2 `#8EA6BF` 65%）
- 分隔线 2 px `#8EA6BF@40%`（半屏 1.5 px）；格内箭头保持 2D 扁平

### 4.9 `lanes.json` 增 `info='LABEL'`
`lanes[]` 每项 `info ∈ {NONE, BLOCKED, ELLIPSIS, LABEL}`；`LABEL` 表示文字格（如 `未划线`）；`lanes` 计数含 LABEL 格；几何护栏对 LABEL 格跳过箭头分类但要求与相邻格等宽、基线一致。

---

## 5. 仪表盘底部 ETA（cluster 1920×720）

### 5.1 源区域
- 全屏：`F-full {6.8, 78.5, 35.9, 18.8}`（导航卡底部面板：行1 `13分钟 8.6公里`、行2 `下午1:02到达`）
- 非全屏：`F-split {8.3, 84.7, 65.1, 9.0}`（底部通栏三列 `8.5公里` / `13分钟` / `下午 1:03到达`）

### 5.2 OCR 模板匹配
- 字符集：**13 个数字/符号**（`0-9 . : < 小` 或 `0-9 . : km` 等价集）+ **13 个汉字**（`分 钟 时 小 公 里 下 午 上 到 达 剩 余` 等固定词表，按实拍字体验证后固化）
- 仅解析固定格式：`{d}公里` / `{t}分钟` / `下午{h}:{mm}到达`（全屏行1 也可为 `{t}分钟 {d}公里`）；不做通用 OCR / 通用 ML 模型
- 抓帧：**1 次 / 2 s**，与 `carwith-vision` 复用同一抓帧调用（共享抓帧结果，**不新起第二个抓帧进程**）；`winston-grabber -s center -n 1` 同一口子

### 5.3 5 重交叉校验
1. 字段存在性（三段文本均被定位）
2. 格式白名单（正则严格匹配）
3. 数值范围（分钟 0..999、公里 0..9999、时刻合法）
4. 历史连续性（相邻两次跳变 ≤ 合理增量；突跳判失败）
5. **到达时刻 ↔ 剩余时间互校**：`|now + 剩余分钟 − 到达时刻| ≤ 2 min`（跨越 `12:00`/`24:00` 取模）→ 任一失败 → 对应字段 null → 隐藏

### 5.4 失败隐藏 · 估算默认关
- 失败/过期 → 字段 null → 整层隐藏；不画 `--`、不留空块
- 估算态 `display.etaShowEstimate` 默认 **false**（用户评审 Q5）；开启时数值改 `#8EA6BF` 并加 `~` 前缀（`~12分钟 · ~8.3 km`）

### 5.5 `eta.json` v1 契约（`/run/carwith/eta.json`）

```json
{
  "version": 1,
  "source": "vision-ocr",
  "timestamp": 0,
  "updatedAt": 0,
  "active": false,
  "stale": false,
  "ageMs": 0,
  "layout": "full",
  "state": "S1",
  "roi": {"name": "F-full", "x": 6.8, "y": 78.5, "w": 35.9, "h": 18.8},
  "remainingMinutes": null,
  "remainingKm": null,
  "etaEpochSecond": null,
  "etaText": null,
  "estimate": false,
  "confidence": 0.0,
  "checks": {"present": false, "format": false, "range": false, "continuity": false, "cross": false},
  "rejectReason": "",
  "frame": {"w": 1920, "h": 720, "seq": 0, "captureMs": 0}
}
```
`remainingMinutes` / `remainingKm` / `etaEpochSecond` 任一为 null 即不显示对应组；`active=false`、`stale=true`（`ageMs>15000`）、`rejectReason!=""` → 整层隐藏。

### 5.6 槽位（世界 1920×720 · panel 0x203）
| 槽 | 矩形 (x,y,w,h) | 结论 |
|---|---|---|
| **C1（推荐，Q3）** | `(470,668,400,40)` | 「23:41」与「COMFORT」之间空隙；单行，透明无底卡 |
| C2 | `(720,604,480,38)` | 备选：底缺口上方，需 M1-C 确认无原厂内容 |
| C3 | `(1250,664,420,44)` | 备选：bc 左缘外侧空隙（x≈1226..1504） |
| **C4** | 任何覆盖 `y672..708` 状态行的位置（例 `(160,672,640,36)`） | **禁止**（红色警示） |

我方可视层（参考）：`layer.base` map `(416,120,1088,480)`、`layer.top` xView `(720,xviewY=22,480,78)`、`layer.bc` `(1268,186,392,338)`；原厂：底缺口 x≈694..1226、底白线 y≈644、状态行基线 y=700（`195 km` x=210、`23:41` x=352、`COMFORT` x=880、`D` x=1018、`+7.0°C` x=1074）。

### 5.7 样式（v4 原稿）
> **注（v0.11.1-dev，2026-12-31）**：本节样式已由 v6 改版取代，见 §5.10 与 `docs/hud-design-v6-cluster-eta.svg`（`docs/hud-design-v6-cluster-eta.png`）。下方内容保留为 v4 历史结论；槽位/生命周期/三分组仍有效，`docs/hud-design-v4-cluster-eta.svg` 只读保留不被覆盖。

- 剩余时间 26 px 粗体 `#F2F6FB`（`13分钟`）+ 剩余里程 26 px 粗体 `8.5` + 单位 16 px `#8EA6BF` `km` + 到达时刻 24 px 粗体 `#FF9A4A`（`13:02`）；分隔符 ` · ` `#8EA6BF@60%`；细线时钟（ETA 前）+ 细线旗帜（到达前，旗杆橙点 `#FF9A4A`）；1 px `#02060C@94%` 描边；**无底卡、无边框**
- 三种组合：A 时间 + 里程 + 时刻（宽≈345 ≤400）/ B 时间 + 里程 / C 仅时刻；超宽先省时刻再省里程，不缩到 20 px 以下
- 无数据：整层隐藏，不画 `--`、不留空块

### 5.8 生命周期
激活（导航中 + 校验通过 + age≤15 s）→ 每 2 s 刷新（值未变不重绘）→ 过期 `>15 s` 隐藏 → 失败立即隐藏 → **导航结束立即隐藏（≤125 ms 置 `visible:false` + 250 ms 淡出，无保留期）**；不恢复顶部 ETA（顶部仍归 xView）；ETA 不上 HUD。

### 5.9 独立服务
`packages/receiver-tool/units/carwith-cluster-eta.service`（新增）+ `payload/vision/carwith_cluster_eta`（共享抓帧 + 模板 OCR + 写 `eta.json`）；不并入 `cluster_media.js`；`DisplaySettings` 增 `etaOnCluster` / `etaShowEstimate` / `etaClusterY`。

### 5.10 v0.11.x 视觉改版：底部 ETA 对齐 xView 令牌（v6 · `STYLE_REV='xview-v1'`）

> `v0.11.1-dev` 正式记录（2026-12-31，随预发布 `v0.11.1-dev` 交付，不进入 catalog；`v0.11.0-dev` 发布时底部 ETA 仍为 v4 旧样式）。本改版只改 `cluster_eta.js` 的绘制/令牌/组合/回退/`renderedKey`/诊断字段，**不改**层与几何（`target panel` z=22、`(470, etaClusterY, 400, 40)`、`etaClusterY` 600..690 默认 668、120 ms 轮询、eligibility/ready 重灌/隐藏逻辑）、`etaText` 诊断格式、`eta.json` v1 契约、OCR/模板/ROI、`payload/vision/*`、display 键、systemd unit。`docs/hud-design-v4-cluster-eta.svg` 只读保留，其 §样式由本稿取代；新设计稿为 `docs/hud-design-v6-cluster-eta.svg`（渲染 `docs/hud-design-v6-cluster-eta.png`），离线预览 `docs/hud-design-v6-eta-preview.png` / `docs/hud-v0.11.1-cluster-eta.png`（实现 dump 合成深底，原名 `hud-v0.11.0-cluster-eta.png`，与 `docs/hud-v0.11.0-cluster-eta-preview.png` 字节一致）。实现：`packages/receiver-tool/payload/cluster/cluster_eta.js`，`KEY_VERSION=2`、`STYLE_REV='xview-v1'`。变更摘要见 `docs/v0.11.1-changes.md`。

- **令牌（对齐顶部 xView）**：`S_VALUE=28` 粗体 `#F2F6FB` [242,246,251,255]；`S_UNIT=16` 非粗体 `#8EA6BF` [142,166,191,255]；图标线 `C_ICON=#CBD8E6` [203,216,230,255]；点缀 `C_ACCENT=#FF9A4A` [255,154,74,255]；时钟中心白点 `C_HUB=#F2F6FB` [242,246,251,255]；文字 1px 八向描边 `C_OUTLINE=#02060C@94%` [2,6,12,240]（数值与单位同样描边；图标不描边）；渐隐竖线 `SEP_RGB=[210,224,240]`、`SEP_ALPHA_PEAK=70`（逐行 `t=(y-9)/22; a=sin(πt)*70; if(a>1)` blend `a/255`，y=9..31，1px）；旧 `C_SEP` 仅保留导出兼容（不用于绘制）。
- **布局与宽度**：`ICON_BOX=30`、`ICON_GAP=8`、`VALUE_GAP=5`、`SEP_GAP=14`、`SEP_W=1`（分隔块 `SEP_BLOCK=29`）、`CY=20`、`BASELINE=round(20+0.40*28)=31`、`SEP_Y0=9`、`SEP_Y1=31`；`x0=round((400-total)/2)` 水平居中，整行按真实 `textWidth` 测量，**不缩字号**。三组：`G1=[时钟槽] 8 {prefix}{round(minutes)}@28白 5 分钟@16蓝灰`；`G2=[道路槽] 8 {prefix}{formatKmNumber(km)}@28白 5 km@16蓝灰`（整数不带小数，否则 1 位小数；`km` 无前导空格字符）；`G3=[旗帜槽] 8 {prefix}{HH:MM}@28白`（无单位、无“到达”后缀）。组间分隔竖线局部 `x=round(该列) y9..31`。
- **实测宽度（1× px，本机字体）**：`G1=107.67`、`G2=109.44`、`G3=112.67`、分隔块 29；基准 `A=387.78`（≤400，x0=6）、`B=246.11`（x0=77）、`C=107.67`（x0=146）；估算态 `G1=124.00`、`G2=125.78`、`G3=129.00`，估算 A=436.78>400 自然落 B=278.78（x0=61）；`999/999`→B 269.44、`9999/9999`→B 302.11、`9999999/9999999`→B 400.11>400→C 189.33；极小值估算（1/1，`~` 前缀）三组仍 A=394.78。
- **组合回退**：`total≤400`→A（三组：时间+里程+到达）；否则 B（`[时钟] {t} 分钟 │ [道路] {d} km`）；否则 C（仅时间 `[时钟] {t} 分钟`，修正旧 C 仍带旗帜槽的错配）；按真实测量只减组、不缩 28/16 字号与 30px 图标槽。
- **图标几何（30 单位设计框中心 `(cx,cy)`，圆头，全部 `HudCanvas` 自绘，图标不描边）**：
  - 时钟：外环 `strokeCircle(cx,cy,13.2,1.55,银@α220)`；四向刻度宽 1.5（上 `(cx,cy−12.3)→(cx,cy−9.8)` α230；右 `(cx+9.8,cy)→(cx+12.3,cy)`、下 `(cx,cy+9.8)→(cx,cy+12.3)`、左 `(cx−12.3,cy)→(cx−9.8,cy)` α140）；分针橙 `(cx,cy)→(cx,cy−8.4)` 宽 2.3；时针橙 `(cx,cy)→(cx+4.8,cy+2.9)` 宽 2.3；中心白点 `fillCircle(cx,cy,2.1,hub)`。
  - 道路：左/右路缘 `(cx∓9.5,cy+12.0)→(cx∓4.8,cy−11.0)` 宽 1.9 银；中线虚线银宽 1.5 `(cx,cy+10.0)→(cx,cy+6.0)`、`(cx,cy+3.4)→(cx,cy−0.6)`；橙线宽 1.7 `(cx,cy−3.8)→(cx,cy−8.8)`；终点 `fillCircle(cx,cy−11.0,2.0,accent)`。
  - 旗帜：旗杆 `(cx−6.5,cy+14.0)→(cx−6.5,cy−11.0)` 宽 1.9 银；旗面 `polyline([[cx−6.5,cy−10.5],[cx+8.0,cy−6.0],[cx−6.5,cy−1.5]],1.9,银,不填充)`；旗杆底橙点 `fillCircle(cx−6.5,cy+14.0,2.2,accent)`（底点下沿 `cy+16.2`，略超 30 框 1.2 单位，仍在 40px 层内）。
- **估算态与隐藏**：`display.etaShowEstimate===true && eta.estimate===true` 时，文字、图标（stroke/accent/hub）、分隔线全部改 `C_UNIT`，各显示数值前加 `~`，仍走宽度回退（基准估算 B）；隐藏态整层 `visible:false`，不画 `--`、不留空块。
- **`renderedKey` / 诊断**：`key = [2, combo, texts, est?1:0, est?'~':'', 31, 'xview-v1'].join('|')`，控制器再拼 `|y=`；样例 `2|A|13分钟8.6km15:06|0||31|xview-v1|y=668`、估算 B `2|B|~13分钟~8.6km|1|~|31|xview-v1|y=668`。`cluster-eta.json` 现有字段不变，追加 `style:'xview-v1'`、`combo`（A/B/C）、`width`（本次整行宽度；隐藏态若可算也写入，不可算 `combo:""`、`width:null`）。
- **与 v4 差异 / 有意差异**：主读数 26→28px 粗体、到达时刻 24px 橙→28px 白（无“到达”）、分隔 `·` 圆点→渐隐竖线、旗帜槽由最左→到达组最右、图标 20px 简化→30 单位设计框（新增道路图标）、描边覆盖单位、`km` 去掉前导空格、C 档改时钟图标。**1px 描边为有意差异**：顶部 xView 代码用 `drawPlainText` 无描边；底部 ETA 叠在原厂状态行带需保证深浅底可读，故保留文字 1px 八向 `#02060C@94%` 描边（图标不描边）。
- **测试**：`tests/node/cluster-eta.test.js` 更新为 v6（key `2|A|…|xview-v1`、图标 clock/road/flag、28/16px 文本、`km` 无前导空格、A/B/C 宽度与 `999/999`/`9999/9999`/7 位回退、估算 B 全 `C_UNIT`/橙 0、极小值估算仍 A、SEP 峰值 α≤70、诊断 style/combo/width、层像素统计）；新增可选 `tests/fixtures/hud/eta-wide.json`、`eta-estimate.json` 用于 dump 回退 B/估算 B。

---

## 6. 非导航原厂车速居中（结论：**本地无证据可触发左移**）

### 6.1 结论
原厂 HUD 的车速/限速/ACC 簇位置**不可由我方控制**。v4 不做「把原厂车速挤到中间再在左下放车道」的路线；改为**避让式布局**（L-lane 右上安全带 + 半屏 HIDDEN + `reserved.oemSpeedCluster` 相交检查）。

### 6.2 证据
- 无法控制原厂元素位置：我方只写 `target:'hud'` 的透明叠加层；`cluster-render.conf` 中 `hud_take_over_stock = 0`（永不抢原厂槽位）、`hud_scene_files = 0`（不能伪造导航激活场景文件），故不能通过「让原厂进入导航态而重排车速」触发左移
- 唯一线索 `guide_hold` / `guide_disabled` 仅在外部资料出现，**本地无文档、无协议、无代码**
- 全仓 grep 无任何 HUD/车速/限速 位置控制代码（`packages/` 只有 `cluster_media.js` 的 panel/map 与 `cluster_render_client.js` 的通用图层接口）
- 实拍 `HUD非导航.jpg`（1706×1280）仅证明「非导航时原厂画面只有限速圆牌 + 车速 0 + 上方水平线 + 淡值 35」，四组 L 角标身份待定，不得当作投影区边界

### 6.3 风险
- 若 M1-H 证明原厂簇在画布上进入 `x∈[410,674] ∧ y∈[114,168]` → L-lane 整层 HIDDEN，非导航全高车道不可用（降级为导航才有车道）
- 半屏 L-laneh 默认 HIDDEN 会让「半屏非导航无车道」——用户已接受（Q2 方向一致）

### 6.4 降级（v4 采用）
1. 全高 L-lane → 右上安全带 `y=108`（世界 y114..168），远离左下保留区（y≥202）
2. 半屏 L-laneh → 默认 HIDDEN（`rejectReason='half_nonnav_uncalibrated'`）
3. `reserved.oemSpeedCluster` 相交检查（任一相交 → 整层 HIDDEN，`rejectReason='oem_speed_cluster'`）；不做自动下移/右移

### 6.5 验证项 H-13 ~ H-17（M1-H 新增）
- **H-13**：非导航实拍原厂簇（限速圆牌 / 车速 / 上方水平线 / 淡值）映射到 800×480 画布的保守框 → 回填 `reserved.oemSpeedCluster`
- **H-14**：验证 L-lane 世界 y114..168 与上述框无交集（否则整层 HIDDEN 路径验证）
- **H-15**：半屏非导航实拍：确认原厂簇是否出现在 y∈[208,384]，决定 `hudNonNavHalfLanes` 是否可开
- **H-16**：四组 L 角标身份确认（是否与相机/标定相关；确认前不得作为边界依据）
- **H-17**：全高非导航 + 原厂 HUD 引导（`0x01000200/201`）同时出现时的让出实测（优先级 3）

---

## 7. 架构与契约

### 7.1 新服务
| 服务 | 角色 | 输入 | 输出 |
|---|---|---|---|
| `carwith-vision`（v2.1 已定，v3 不改进程模型） | 中控视觉车道识别 | `nav.json`、`display.json`、shared grabber（1 次/2 s） | `/run/carwith/lanes.json`、`/run/carwith/vision.json` |
| `carwith-hud`（v2.1 已定） | HUD 渲染与让出 | `nav.json`、`lanes.json`、`display.json`、`vehicle.json`、`status.txt` | `/run/carwith/hud.json` + `target:'hud'` 图层 |
| `carwith-cluster-eta`（v3 新增） | 仪表盘底部 ETA | 共享抓帧、`nav.json`、`design/display.json`、`F-full`/`F-split` ROI | `/run/carwith/eta.json`、`/run/carwith/cluster-eta.json` |

### 7.2 `cluster_media.js` 不改
- **不改** `cluster_media.js`；其 `module.exports`（`:1842-1863`）只导出 `Canvas/loadFont/render*/fitText/textWidth/WIDTH/HEIGHT` —— **实际未导出 `clamp` / `rgba`**（v2.2 §5.1 曾写可复用 `clamp/rgba` 为误记，v3 更正：HUD/ETA 渲染器自带小工具或改从面板读取的纯函数复制，不改 `cluster_media.js`）
- xView 层：`layer.top = cr.image({target:'panel', x:720, y:xviewY, w:480, h:78})`（`:1568`），`XVIEW_DEFAULT_Y=22`（`:35`），范围 8..120（`:36-37`）；`layer.bc = cr.image({x:1268,y:186,w:392,h:338})`（`:1569`）；ETA 层作为新的独立 `cr.image({target:'panel', z:22, ...})` 挂同一 panel target（**panel 双客户端共存**须 M1-C 验证）

### 7.3 display 键扩展（新键须同步 4 处）
新增：`display.etaOnCluster`（bool，默认 **false**）、`display.etaShowEstimate`（bool，默认 false）、`display.etaClusterY`（int，默认 668，范围 600..690）。**禁止复用 `etaY`**（`netd/config.py:84` legacy 归一化会丢弃 `etaY`）。

必须同步的 4 处：
1. `packages/receiver-tool/payload/netd/config.py`：`DEFAULT_CONFIG.display`（`:32-35`，现只有 `media/panel/xviewY`）加新键；`_normalize_legacy_display`（`:63-88`）兼容；校验（`:124-128` 布尔/范围）覆盖新键；`_merge` 严格拒绝未知键
2. `packages/receiver-tool/payload/config-default.json`：`display`（`:15-19`）补齐默认值
3. `packages/receiver-tool/payload/ui/ui_service.py`：`DisplaySettings`（`:268-361`）`KEYS/state/load/snapshot` 带新键；`display-set`（`:1526-1528`）`key=clean_text(...,16)`（**16 字符截断**）且 `on=is_true(...)`（`:117`，**只收 bool**）→ 不支持枚举/数值键；故 ETA 键只在 `hudProfile` 等布尔外**单独允许 `etaClusterY` 数值键**（若 Q6 选择数值键不走 UI，则 `etaClusterY` 仅走配置文件）
4. OAP 显示页：`packages/projection-app/src/app.js`（`displayMedia/displayPanel` 绑定约 `:525-530, 1025-1028`）加 `displayEtaOnCluster` / `displayEtaShowEstimate` 行与对应 `_command('display-set', {key, on}, 'display', ...)`；`etaClusterY` 走文件（Q6 推荐）

### 7.4 新服务 unit 草案（carwith-cluster-eta）
```ini
[Unit]
Description=CarWith cluster bottom ETA (shared CID grab + template OCR)
After=carwith-navd.service carwith-transport.service local-fs.target
Wants=carwith-navd.service

[Service]
Type=simple
RuntimeDirectory=carwith-cluster-eta
Nice=10
ExecStart=/var/opt/carwith-receiver/current/payload/vision/carwith_cluster_eta \
  --control /run/carwith/nav.json --display-settings /run/carwith/display.json \
  --runtime-dir /run/carwith --rois /var/opt/carwith-receiver/current/payload/vision/eta_rois.json \
  --grabber /usr/bin/winston-grabber
Restart=on-failure
RestartSec=5
SyslogIdentifier=carwith-cluster-eta

[Install]
WantedBy=multi-user.target
```
（与 `carwith-vision` 共享抓帧调用：由 `carwith-vision` 统一 spawn 写 `/run/carwith/vision/frame.rgb` + `frame.json`，ETA 服务只读该帧；**不新起第二个抓帧进程**。）

### 7.5 调试文件清单（新增 / 变更）
| 文件 | 角色 |
|---|---|
| `/run/carwith/lanes.json` | 视觉车道（含 `info='LABEL'`、新 ROI 字段） |
| `/run/carwith/vision.json` | 视觉诊断（帧、耗时、rejectReason） |
| `/run/carwith/eta.json` | 仪表盘底部 ETA v1 契约 |
| `/run/carwith/cluster-eta.json` | ETA 服务诊断（OCR 命中、校验、失败原因） |
| `/run/carwith/hud.json` | HUD 状态机（含 `lanesRejectReason`、`hintSource`、`goalHintEnabled`、`stage`） |

---

## 8. 里程碑

- **M1-H**（HUD 通道/安全区/半屏）：沿用 v2.2 M1-H 全部项 + 新增 **H-13 ~ H-17**（§6.5）；产出：`hudViewport.full/half`、`reserved`（含 `oemSpeedCluster`）回填
- **M1-V**（中控视觉）：按 20261231 实拍重标 ROI（`laneFullCard`/`laneSplitTopCenter`/`laneFullCardFallback`/`laneSplitTopWide`）并写入 `vision-config.json`；彩色卡/高亮相对亮度/LABEL/竖缝 x≈76.3% 阈值标定；`info='LABEL'` 用例 N21–N24
- **M1-C**（仪表盘底部 ETA，v3 新增）：底部 ETA 槽位实测（C1 优先）+ OCR 模板标定（13 数字符号 + 13 汉字，字体验证）+ panel 双客户端共存（`carwith-cluster` xView/bc 与 `carwith-cluster-eta` 同时挂 `target:'panel'`）+ 导航结束立即隐藏验证
- **M2**（离线渲染与设计稿）：`drawManeuverIcon` 112/84/36 × 17 类 × 4× 快照（沿用）；新增 `eta` 离线渲染（三组合 + 估算 + 隐藏）
- **M3**（模拟回放）：阶段机 22 条单测（沿用）+ 双图标显隐 6 条（T1–T6）+ oemSpeedCluster 三情形
- **M4**（实车道路）：实拍核对 ROI / 占位 / 让出八级 / ETA 稳定性（含过隧道/夜间）

---

## 9. 风险（R-v3-1 ~ R-v3-20，精简合并）、待确认 Q1–Q6、明确不做

### 9.1 风险
| # | 风险 | 等级 | 缓解 |
|---:|---|---|---|
| R-v3-1 | 副图标 48 px 在风挡上可读性不足（去橙后与主图标抢读） | 中 | P1 去橙 + 目标点保留橙；M2 产出 48 px 4× 快照；可回退 P2 或 F-A |
| R-v3-2 | 主/副 2 px 垂直缝在实际显示贴合时混成一块 | 中 | M1-H 实拍；可改 LAYOUT_FULL_DUAL iconSub.y（102→104）单点 |
| R-v3-3 | `goalHint` 文案过长（`随后 左前转弯 2.0 km`）压到距离 | 低 | 副文案先省距离 → 省略号；距离列独立右对齐不受影响 |
| R-v3-4 | 阶段硬切 Time 与数据 1 Hz 量化错位，副图标闪 | 中 | 2 样本防抖 + 150 ms dwell；沿用 D3 |
| R-v3-5 | 未知 kind 阶段主/副同时 unknown | 低 | unknown 不拆、无副图标；L0/L1 兜底 |
| R-v3-6 | `laneFullCard` 对异形全屏卡（导航卡更高）覆盖不到 | 中 | `laneFullCardFallback` 兜底 + `laneCardBottom` 动态锚点；M1-V 多 App 抓样 |
| R-v3-7 | 彩色卡判别（蓝底 luma≈113）阈值未覆盖所有主题 | 中 | 只在 S4 启用；M1-V 标定 S、luma 边界 |
| R-v3-8 | `info='LABEL'` 被误判为拒绝 / 或漏判把非文字格当 LABEL | 中 | 单测 N21–N24；几何护栏要求 LABEL 与邻格等宽同基线 |
| R-v3-9 | L-lane 右上安全带与全屏卡顶部原厂元素冲突 | 中 | 只画在 y114..168；M1-H H-14 验证 |
| R-v3-10 | 半屏 L-laneh 永久关闭造成体验缺口 | 低 | 用户已接受（Q2）；M1-H H-15 后可解锁 |
| R-v3-11 | `oemSpeedCluster` 初始框不准导致整层误 HIDDEN | 中 | 框可配置、M1-H 回填；初始值仅保守推估 |
| R-v3-12 | OCR 在反光/夜间/字体缩放时失败率上升 | 高 | 5 重校验 + 失败隐藏（绝不显示错值）；M1-C 采集夜间样本 |
| R-v3-13 | 「到达时刻 ↔ 剩余时间」跨 12:00 取模算错 | 中 | 单测覆盖 23:59→00:01、11:59→12:01 |
| R-v3-14 | panel 双客户端（cluster_media 与 cluster-eta）同 target 竞争 | 高 | M1-C 验证；z=22 独立层；失败即停服务回退 |
| R-v3-15 | 顶部 ETA 被误恢复 / ETA 串到 HUD | 低 | 明确不做项；单测断言 hud.json 无 ETA 字段 |
| R-v3-16 | 新 display 键未同步 4 处导致 netd 启动失败（`unknown config key`） | 高 | 整套组件一起发；M2 config 单测（DEFAULT/legacy/validate/merge） |
| R-v3-17 | `etaY` 复用被 `netd/config.py:84` legacy 丢弃 → 配置静默失效 | 中 | 新键 `etaClusterY`；单测断言 `etaY` 被 pop |
| R-v3-18 | 共享抓帧帧龄过大 → 读旧帧 | 中 | `frame.json` 带时间戳；> 2 s 帧拒用 |
| R-v3-19 | 车道格 LABEL 文字格在 HDR/低对比屏上不可辨 | 低 | 仅画 3 点 `…` 弱提示；不画文字本身（避免字形依赖） |
| R-v3-20 | v2.2 旧 ROI 被冒用（文档/配置残留） | 中 | `lane_rois.json` 默认表删除旧 ROI；文档标「实测不符」 |

### 9.2 待确认（推荐项）
- **Q1**：副图标配色 → **推荐 P1 去橙单色**（目标点保留橙）
- **Q2**：半屏是否画副图标 → **推荐 S-B 默认不画**（S-A 可选）
- **Q3**：ETA 槽位 → **推荐 C1 `(470,668,400,40)`**
- **Q4**：全高双图标排布 → **推荐 F-C**（F-A 备选）
- **Q5**：ETA 估算态 → **推荐默认关**（`etaShowEstimate=false`）
- **Q6**：`etaClusterY` 数值键 → **推荐不走 UI**（只走配置文件 / 标定 JSON）；UI 只给 `etaOnCluster` / `etaShowEstimate` 两个布尔

### 9.3 明确不做
- 不伪造导航激活（不使用 `hud_scene_files` / `guide_hold` / `guide_disabled` 或无文档接口）
- 不改 `cluster-render.conf`（`hud_take_over_stock=0` 保持不变）
- 不恢复顶部 ETA（顶部仍归 xView）
- ETA 不上 HUD（只在仪表盘底部）
- 不猜 `then`（协议恒空时不派生伪造 then）
- 不新起第二个抓帧进程（与 `carwith-vision` 共享抓帧）
- 不改 `cluster_media.js`
- 不引入通用 OCR / 通用 ML 模型 / H.264 解码器（只用模板匹配 + 系统 `winston-grabber`）

---

## 10. v4 设计稿清单与现有设计稿处置

### 10.1 新增设计稿（8 份，均 `docs/hud-design-v4-*.svg`，UTF-8，独立可打开）

| 文件 | 内容 | 关键数值 |
|---|---|---|
| `hud-design-v4-layout-full.svg` | 全高 5 块板：F-C（推荐）/ F-A（备选）/ F-B（不推荐）/ L2 / L3 + 契约与净距 | `main 局部 = 世界 − (408,140)`；F-C 主 96@(4,4)、副 48@(4,102)、距离 x=260 基线 72（52px）、文案 x=134 基线 104（22px）、进度条 (134,114,120,4)、副文案基线 146、车道 x14..254 y160..210 |
| `hud-design-v4-layout-half.svg` | 半屏：S-B 默认 / S-A 可选 / L2h / L3h + 溢出演算 | `main_h 局部 = 世界 − (440,212)`；S-B header 16px、主 84、距离 44、文案 20、进度条 (96,96,100,4)、车道 34×50 y112..162；S-A 主 68+副 48、距离 38、车道 34×46 y118..164 |
| `hud-design-v4-dual-icon.svg` | 三个槽位坐标系（1.6×）+ 双图标状态表 6 行 + approach→action 示例与阈值 | 副图标来源 `then.kind > goalHint.kind > 无`；阈值 `T=18/MIN=300/MAX=800/回退 500/滞回 50/2 样本/150ms` |
| `hud-design-v4-icons-ar.svg` | 112 基线参数、6 图层、9 张金值卡（图形直接取自 `hud-design-icons.svg`，只读复用）、P1/P2 对照、unknown L0/L1、环岛几何 | 金值、`HUD_ICON_GRID_MIN_PX=88`、`HUD_ICON_RAIL_MIN_PX=48`、`k=0.28`、金值坐标 |
| `hud-design-v4-lanes-nonnav.svg` | L-lane 右上安全带、L-laneh 默认 HIDDEN、`oemSpeedCluster` 三种相交、车道格四状态、尺寸档 | `main set({y:108})`→`(408,108,268,240)`；车道 6 格 44×54 世界 x410..674 y114..168；`half_nonnav_uncalibrated`、`oem_speed_cluster` |
| `hud-design-v4-vision-roi.svg` | 9 张实拍底图（URL 编码引用）+ 新/旧 ROI 叠加 + ROI 表 | `laneFullCard`、`laneSplitTopCenter`、`laneSplitTopWide`、`laneFullCardFallback`、`F-full`、`F-split`；旧 `laneUpper`/`laneDashboard` 标「实测不符」 |
| `hud-design-v4-cluster-eta.svg` | 1920×720 仪表盘底部 ETA：槽位 C1–C4、三组合、估算态、无数据、生命周期 | C1 `(470,668,400,40)`；26/16/24 px；`·` @60%；无底卡；导航结束立即隐藏（**§样式已被 v6 取代，文件只读保留**） |
| `hud-design-v6-cluster-eta.svg`（v6 增补） | （同 `docs/hud-design-v6-cluster-eta.png`）v6 对齐 xView：1920×720 上下文/槽位 C1、令牌对照表、1×/3× 的 A/B/C/估算 B/隐藏态、图标 30 框几何、渐隐竖线、实测宽度与回退规则、`renderedKey` 样例 | C1 `(470,668,400,40)` z=22；28/16 px；`S_VALUE/S_UNIT/ICON_BOX=30/ICON_GAP=8/VALUE_GAP=5/SEP_GAP=14/SEP_W=1/CY=20/BASELINE=31/SEP_RGB/SEP_ALPHA_PEAK=70`；渐隐竖线 y=9..31；`STYLE_REV='xview-v1'`、`KEY_VERSION=2`；A 387.78 / B 246.11 / C 107.67 / 估算 B 278.78；无底卡 |
| `hud-design-v4-state-machine.svg` | 显隐状态图、阶段机、双图标显隐、车道新鲜度、让出八级 + oemSpeedCluster、ETA 生命周期 | 八级顺序照 v2.2 §4.1；新增门控在优先级 6 内 |

### 10.2 现有设计稿处置（**不修改任何现有文件**）
| 现有文件 | 处置 |
|---|---|
| `hud-design-plan.md`（v2.2） | 只读基线；§3.3.2 金值与 §4.1 八级顺序被 v3 沿用；v3 修正其「`clamp/rgba` 已导出」误记（§7.2） |
| `hud-design-icons.svg`（v2.2） | 不改；v4 图标稿直接抽取其 21 卡图形只读复用 |
| `hud-design-hud-layout-v3.svg`（v3 布局候选） | 不改；其中「HUD 上 ETA」两方案（横幅右槽 / 半屏 header 拼接 / 半屏 (b) 插入行）**否决**；L-laneh 避让方案被 v4 L-lane 右上安全带取代 |
| `hud-design-icons-v3.svg`（v3 图标候选） | 不改；降为 **flat 备选**（v4 主用沿用 v2.2 透视 AR 基线） |
| `hud-design-vision.svg`（v2.2 示意） | 不改；其 4 状态示意由 v4 实拍 ROI 稿取代（以实拍为准） |
| `hud-design-lanes.svg` / `hud-design-states.svg` | 不改；仍为 v2.2 参考稿 |
| `idrive7-cluster-factory.svg` | 不改；作为「底部 ETA」原厂布局底稿（只读） |
| `design-top-eta.svg` | 已删除的顶部 ETA 视觉语言；仅作风格参考，**不恢复顶部 ETA** |
| `README.md` / `CHANGELOG.md` / `progress.md` / `project-plan.md` | **不改** |

---

## 附：证据索引

| 证据 | 位置 / 要点 |
|---|---|
| 8 张中控实拍 + 1 张 HUD 实拍 | `docs/20261231截图/`：`全屏+导航.jpg`、`全屏+巡航.jpg`、`全屏+巡航2.jpg`、`非全屏+导航.jpg`、`非全屏+导航2.jpg`、`非全屏+导航3.jpg`、`非全屏+巡航.jpg`、`非全屏+巡航2.jpg`、`HUD非导航.jpg`（1706×1280） |
| v2.2 已确认决策 D1–D4 | `docs/hud-design-plan.md:22-32`（v2.1 变更记录）、`§8.2` |
| 安全区/半屏视口/reserved | `docs/hud-design-plan.md:445-459`（`hudViewport` JSON）、`§3.2` |
| 图标基线/金值/`k=0.28` | `docs/hud-design-plan.md:505-629`（§3.3.2 A–F） |
| 环岛右侧通行几何 | `docs/hud-design-plan.md:555`（表 #12）、`§3.3.2-F` |
| `goalHint` 与 `then` 分离 | `docs/hud-design-plan.md:42`、`§3.3.6` 单测 23–28 |
| 阶段阈值默认值 | `docs/hud-design-plan.md:18`、`§3.3.6`、`§8.2-D3` |
| 让出八级（1–8） | `docs/hud-design-plan.md:1365-1374`（§4.1 表） |
| 导航结束保留 ≤5s | `docs/hud-design-plan.md:1373`（优先级 7）、`§4.2` |
| 非导航车道 v2.1 条件 | `docs/hud-design-plan.md:1004-1009`、`§3.4.5` |
| 旧 ROI `laneUpper` / `laneDashboard` 定义 | `docs/hud-design-plan.md:983, 990`（§3.4.0 ROI 表） |
| `hud_take_over_stock=0` / `hud_scene_files=0` | `docs/hud-design-plan.md:77`、`§2.1`、`§2.6` |
| `cluster_media.js` 实际导出（无 clamp/rgba） | `packages/receiver-tool/payload/cluster/cluster_media.js:1842-1863` |
| xView 层 / 默认 y / 范围 | `cluster_media.js:35-37, 1568`；`layer.bc` `:1569`；`layer.base` `:1564` |
| `XVIEW_DEFAULT_Y=22` / `etaY` legacy 丢弃 / `xviewY` 校验 | `packages/receiver-tool/payload/netd/config.py:16, 32-35, 63-88, 124-128` |
| `config-default.json` display 段 | `packages/receiver-tool/payload/config-default.json:15-19` |
| `DisplaySettings` / `display-set` 16 字符 + `is_true` | `packages/receiver-tool/payload/ui/ui_service.py:117, 268, 1516, 1526-1528` |
| OAP 显示页绑定 `displayMedia/displayPanel` | `packages/projection-app/src/app.js`（约 `:525-530, 1025-1028`） |
| OAP 显示页说明（第 5 页显示设置） | `CHANGELOG.md:83`；`docs/hud-design-plan.md:1678` |
| 原厂仪表底部状态行基线 y=700 与各元素 x | `docs/idrive7-cluster-factory.svg`（`195 km` x=210、`23:41` x=352、`COMFORT` x=880、`D` x=1018、`+7.0°C` x=1074；文字基线与 `§5.6` 一致） |
| 顶部 ETA 视觉语言（已删除） | `docs/design-top-eta.svg`（仅参考） |
| v3 布局候选（HUD 上 ETA / L-laneh 避让） | `docs/hud-design-hud-layout-v3.svg:173-460`（否决项） |
| v3 图标候选（flat） | `docs/hud-design-icons-v3.svg`（降为备选） |
| `display-set` 现有单测 | `tests/python/test_ui_service.py:301-341`；`tests/node/app-ui-runtime.test.js:474-483` |
