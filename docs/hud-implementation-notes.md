# HUD 导航图标 / 底部 ETA 实现说明（v0.11.0-dev / v0.11.1-dev / v0.11.2-dev）

本说明对应 `docs/hud-design-plan-v3.md`、`docs/hud-design-v5-icons-simple.svg`、`docs/hud-design-v5-icons-context.svg` 与 `docs/hud-design-plan.md`（v2.2）的实现落地。**仅实现导航态**：非导航状态一律隐藏（HUD 无 L-lane/hold 保留期），视觉服务非导航不抓帧，只在状态变化时写一次 inactive 结果；图纸与截图不作为仓库资产入库。

## 1. 新增模块

| 路径 | 作用 |
|---|---|
| `packages/receiver-tool/payload/cluster/hud_util.js` | 自带 `clamp/rgba/textTop`、RGBA `HudCanvas`、PNG 编码（zlib）、原子写 JSON；不修改 `cluster_media.js` |
| `packages/receiver-tool/payload/cluster/hud_icons_simple.js` | v5 简洁图标：19 个 kind 名称（17 张金值卡 + `fork_left` / `ramp_left` 镜像）、`drawManeuverIcon`/`drawUnknown`/`drawRoundabout`、4 令牌、紧凑档、镜像在坐标阶段完成 |
| `packages/receiver-tool/payload/cluster/hud_maneuver_map.json` | kind 词表/中文标签/split 默认；`codes` 默认空（不预置 3/11 映射） |
| `packages/receiver-tool/payload/cluster/hud_layout.js` | 世界 800×480 层与 full L1/L2/L3、half L1h/L2h/L3h 坐标；距离格式（999↔1000 滞回）与 1/64 进度 |
| `packages/receiver-tool/payload/cluster/hud_stage.js` | 纯函数阶段机（T=18/MIN=300/MAX=800/fallback=500/滞回 50/dwell 150/transition 0/speedFresh 3000；可选 `/var/opt/carwith/hud-tuning.json`；`/var/opt/carwith/hud-maneuver-map.json` 白名单校验覆盖） |
| `packages/receiver-tool/payload/cluster/hud_yield.js` | `status.txt` 逐行结构化解析（v0.11.2 默认 `strict`，`hud-tuning.json.statusParse="legacy"` 回退旧全文 token 扫描；返回 `parseMode/matches/mentions`）、`/dev/shm/mgu-hud` claim 读取、让出优先级（M1-H 固化格式） |
| `packages/receiver-tool/payload/cluster/hud_render.js` | 纯渲染（F-C/S-B 布局、banner、车道格、visualKey、部分脏矩形、PNG dump） |
| `packages/receiver-tool/payload/cluster/hud_nav.js` | `carwith-hud` 服务：120 ms 轮询、2 次导航确认、`ClusterRender('carwith_hud')`、claim（2 s touch）、`/run/carwith/hud.json` v2（无任何 ETA 字段） |
| `packages/receiver-tool/payload/vision/*` | Python 3.12 标准库视觉服务：共享抓帧（1 次/2 s）、S1/S3 车道、ETA OCR（26 字符模板）；v0.11.2 新增 `vision_calib.py` 本地标定工具（`--grab/--frame/--out/--no-full/--config`）与 `carwith_vision.py --calib-dir` 一次性抓帧标定 |
| `packages/receiver-tool/payload/vision/eta_templates.json` | 随包模板（16×24 8-bit base64，version 1，hash 固定），由 `tools/eta_templates_build.py` 从现有字体图集离线生成 |
| `packages/receiver-tool/payload/cluster/cluster_eta.js` | `carwith-cluster-eta` 服务：`target panel`、z=22、`(470,etaClusterY,400,40)`，**v6 对齐 xView 样式（`STYLE_REV='xview-v1'`，`KEY_VERSION=2`）**，A→B→C 真实字宽回退（C 仅时间，修正旧旗帜错配），估算态全 `C_UNIT`，`/run/carwith/cluster-eta.json`（追加 `style/combo/width`） |
| `packages/receiver-tool/units/carwith-{hud,vision,cluster-eta}.service` | 三个新 systemd unit（vision 使用 `/var/opt/mgu-python/current/bin/python3`，Nice=10） |

未修改的禁止文件：`cluster_media.js`、`cluster_render_client.js`、`payload/navd/*`、`vehicle_bridge.js`、`jpeg_decoder.js`、`install.js`、`tools/build-release.py`、`tools/run-checks.py`。

## 2. 开关与配置

- `display.hud=false`、`display.hudProfile="auto"`、`display.hudShowLanes=true`、`display.hudGoalHint=true`、`display.etaOnCluster=false`、`display.etaShowEstimate=false`、`display.etaClusterY=668`（600..690）；`etaY` 继续由 legacy 归一化丢弃，绝不复用。
- UI 仅新增 5 个布尔开关（HUD 导航 / HUD 车道 / 目标预告 / 底部 ETA / ETA 估算）；`hudProfile`、`etaClusterY` 只通过配置文件或本地标定 JSON 修改。
- 可选本地文件：`/var/opt/carwith/hud-tuning.json`（阶段阈值、`requireStatus=false` 与 v0.11.2 `statusParse:"strict"|"legacy"`）、`/var/opt/carwith/hud-maneuver-map.json`（`codes` 覆盖，非法整体忽略）、`/var/opt/carwith/vision-config.json`（ROI 百分比及 v0.11.2 `lane.{perimeterMin,perimeterTol,borderInset}`/`eta.{exclude,textAreas,filterNoise,nccMin}` 覆盖，非法项记 `configErrors`）、`/var/opt/carwith/eta-templates.json`（本车字模覆盖）。

## 3. 行为要点

- 唯一触发：`nav.active===true && nav.stale===false && maneuver && actionCode∈{1,2}` 且 `0 <= now - timestamp <= 7000`，连续 2 次轮询确认；`actionCode=3` / stale / 缺 maneuver / 文件损坏均在下一轮询隐藏并释放 claim。
- HUD 让出优先级：disabled → quarantine/targets/尺寸 → nav 未确认 → other_app_claim / stock_guidance / stock_popup / panel_fallback / status_unavailable（>5 s）→ target 暂态 WAIT（>5 s 隐藏）→ 导航 SHOW（无 lanes 有路名或提示 → L2/L2h；皆空 → L3/L3h）。
- 车道接受条件严格按 v3：`version=2, active, displayable, !stale, state∈{S1,S3}, navActive, rejectReason="", displayReason="nav_lane", age≤3000ms`；`lanes.json` 的 `mapContext` 恒为 `null`、`profile="nav-only"`、`state∈{"S1","S3",null}`。
- 视觉服务：`should_capture = navActive && ((hud && hudShowLanes) || etaOnCluster)`，共享同一内存帧、不落帧文件；失败退避 3/10/30/60 s；非导航只在状态变化时写一次 `rejectReason:"nav_inactive"`。
- ETA 5 重校验（present/format/range/continuity/cross）全 true 才 active；`etaText` 成功为 `{t}分钟 · {d}公里 · {HH:MM}到达`（`<1` 归一 remainingMinutes=1 并保留原文）；失败三数值与 etaText 全 null、`rejectReason` 取首个失败项；`estimate` 恒 false。
- `cluster-eta` 隐藏时整层 `visible:false`，不画 `--`、不留空块；`renderedKey` 不变零重绘；`ready` 重灌整帧。
- `cluster-eta` 样式 v6（`v0.11.1-dev` 生效，2026-12-31，`STYLE_REV='xview-v1'`，取代 v4 旧样式；设计稿 `docs/hud-design-v6-cluster-eta.svg` / `.png`，实现预览 `docs/hud-design-v6-eta-preview.png`，变更说明 `docs/v0.11.1-changes.md`）：三组 `[时钟] {t} 分钟 │ [道路] {d} km │ [旗帜] {HH:MM}`；`S_VALUE=28` 粗体 `#F2F6FB`、`S_UNIT=16` 非粗体 `#8EA6BF`（`km` 无前导空格）、图标 `C_ICON=#CBD8E6` + `C_ACCENT=#FF9A4A` + `C_HUB=#F2F6FB`（30 单位设计框，圆头，`HudCanvas` 自绘，无描边）、文字 1px 八向 `C_OUTLINE=#02060C@94%` 描边（数值与单位同）、组间渐隐竖线 `SEP_RGB=[210,224,240]` 逐行 `a=sin(πt)*70` y=9..31（估算态改 `C_UNIT` RGB 142,166,191）、`ICON_BOX=30`/`ICON_GAP=8`/`VALUE_GAP=5`/`SEP_GAP=14`/`SEP_W=1`（分隔块 29）、`CY=20`、`BASELINE=31`、`x0=round((400-total)/2)`；透明无底卡。基准实测 A=387.78（x0=6）/ B=246.11（x0=77）/ C=107.67（x0=146）/ 估算 A=436.78→B=278.78（x0=61）；`999/999`→B 269.44、`9999/9999`→B 302.11、`9999999/9999999`→B 400.11>400→C 189.33；极小值估算 1/1 三组仍 A=394.78。回退按真实 `textWidth` 只减组、不缩字号；C 档仅 `[时钟] {t} 分钟`（修正旧 C 旗帜错配）。估算态 `etaShowEstimate===true && eta.estimate===true`：`~` 前缀 + 文字/图标/分隔线全部 `C_UNIT`，仍走回退。`renderedKey`：`[2, combo, texts, est?1:0, est?'~':'', 31, 'xview-v1'].join('|') + '|y=' + y`；`cluster-eta.json` 追加 `style`/`combo`/`width`（隐藏态若可算也写入，不可算 `combo:""`、`width:null`），其余诊断字段与 `eta.json` v1 契约未改。

## 4. 离线用法与验证

```sh
# 全部离线检查（Python 测试 + Node 测试 + JSON 校验 + JS 语法）
python tools/run-checks.py

# 图标/阶段/渲染/服务单测
node tests/node/hud-icons.test.js
node tests/node/hud-layout.test.js
node tests/node/hud-stage.test.js
node tests/node/hud-yield.test.js
node tests/node/hud-render.test.js
node tests/node/hud-service.test.js
node tests/node/cluster-eta.test.js

# 视觉 / ETA OCR 测试
python -m unittest discover -s tests/python -p "test_vision_*.py" -v
python -m unittest discover -s tests/python -p "test_eta_*.py" -v

# ETA 模板校验（26 字符齐全、hash 稳定）
python tools/eta_templates_build.py --check

# 离线渲染 PNG（不连接 socket）
node packages/receiver-tool/payload/cluster/hud_nav.js --dump-dir /tmp/hud --fixture tests/fixtures/hud/fc-approach.json
node packages/receiver-tool/payload/cluster/cluster_eta.js --dump-dir /tmp/eta --fixture tests/fixtures/hud/eta-basic.json
node packages/receiver-tool/payload/cluster/cluster_eta.js --dump-dir /tmp/eta --fixture tests/fixtures/hud/eta-wide.json
node packages/receiver-tool/payload/cluster/cluster_eta.js --dump-dir /tmp/eta --fixture tests/fixtures/hud/eta-estimate.json
```

实车字体差异：使用 `tools/eta_templates_calib.py --font-dir <含 font-meta.json/font-atlas.bin.gz 的目录> --out /var/opt/carwith/eta-templates.json` 生成覆盖文件（不抽截图字形），重启 `carwith-vision` 生效。

离线预览图（v0.11.0-dev / v0.11.1-dev，由上述 dump 生成后复制到 `docs/`，HUD/ETA 合成到深色底 `#070C12`）：
- `docs/hud-v0.11.0-fc-approach.png`（800×480，全高 F-C approach）
- `docs/hud-v0.11.0-fc-action.png`（800×480，全高 F-C action）
- `docs/hud-v0.11.0-fc-unknown.png`（800×480，L2 + L1 `?`）
- `docs/hud-v0.11.0-half-approach.png`（800×480，半屏 S-B）
- `docs/hud-v0.11.0-l2-no-lanes.png`（800×480，L2 无车道）
- `docs/hud-v0.11.0-l3-minimal.png`（800×480，L3 仅转向）
- `docs/hud-v0.11.1-cluster-eta.png`（400×40，底部 ETA C1 组合 A，**v6 对齐 xView**：`[时钟] 13 分钟 │ [道路] 8.6 km │ [旗帜] 15:06`，由实现 `cluster_eta.js --dump-dir` 的透明层合成 `#070C12`；原名 `docs/hud-v0.11.0-cluster-eta.png`，`v0.11.1-dev` 改名；与 `docs/hud-v0.11.0-cluster-eta-preview.png` 字节一致，6871 字节）
- `docs/hud-design-v6-eta-preview.png`（1600 宽 v6 评审板，由 `tools/eta_style_preview.js` 生成，评审/对照用不改生产代码）
- `docs/hud-design-v6-cluster-eta.svg`（1800×3360 手写设计板）/ `docs/hud-design-v6-cluster-eta.png`（Edge headless 渲染，取代 `hud-design-v4-cluster-eta.svg` §样式；v4 文件只读保留）
- `docs/hud-design-v5-icons-simple.png`（1800×6270）/ `docs/hud-design-v5-icons-context.png`（1800×2340，Edge headless 渲染）

对应 fixture：`tests/fixtures/hud/{fc-approach,fc-action,fc-unknown,half-approach,l2-no-lanes,l3-minimal,eta-basic,eta-wide,eta-estimate}.json`（后两个为 `v0.11.1-dev` 新增可选 fixture：`9999/9999` 回退 B、估算 B）。

## 5. 回滚

1. 配置关闭：`display.hud=false`、`display.etaOnCluster=false`（即时生效，进程可留）。
2. 停用服务：`systemctl stop carwith-hud carwith-vision carwith-cluster-eta`（或 `disable`）。
3. `carwith-hud` 支持 `--no-hud`；`carwith-cluster-eta` 支持 `--no-eta`；`carwith-vision` 支持 `--no-grab`。
4. 卸载整包（本版本配置键必须整套组件一起升级/回退，避免旧 netd 拒绝新键）。

## 6. 待实车确认（M1-H / M1-V / M1-C）

- **M1-H**：`target hud` 通道/安全盒/半屏实际可见区与 `hudViewport`；`/run/cluster-render/status.txt` 与 `target hud` 事件文本格式（当前 `hud_yield.js` 用宽松十六进制/关键词正则）；`hud-wrong-size` 的尺寸来源（当前由 `ClusterRender` 侧提供的 `hudSize`/测试注入，实车需确认 hello/status 暴露方式）；原厂车速/限速簇位置；HUD 图标 48/84/96 px 实车可读性；claim 目录权限。
- **M1-V**：4 个车道 ROI 与 `vision-config.json` 实拍标定；S1/S3 抓帧时序、竖缝阈值、背景分类（深/亮/彩色卡）、高亮相对亮度阈值、LABEL 文字格识别；`winston-grabber` 在 root/运行目录权限下的实际可用性；抓帧命令参数与输出尺寸。
- **M1-C**：底部 ETA C1 槽位 `(470,668,400,40)`、panel 双客户端（`carwith-cluster` 与 `carwith-cluster-eta` 同 target）共存；26 字符模板与本车字体匹配度（需 `eta_templates_calib.py` 标定）；OCR 反光/夜间/字号缩放；导航结束 ≤125 ms 隐藏实测；`etaClusterY` 实车避让。

## 7. 实现中的约定/降级说明

- 距离数字与单位视为一组右对齐到布局给定 x（如 F-C x=260，`单位` 紧邻数字后 4 px），避免单位溢出层矩形被裁剪。
- 距离/进度单独变化走小脏矩形（v0.11.4 按 `SPECS` 计算：距离区 + 进度条；动作文案变化仍走整层）；`hintSig` 不含动态距离。v0.11.4 起：路名有效时副文案/header 不显示距离（无需扩大脏矩形）；**路名无效时距离仍显示在副文案/半屏 header 中**，此时 `partialRects` 追加副文案区/header 区，保证距离变化时该文字同步刷新。（v0.11.0–v0.11.3 旧行为为“不扩大脏矩形，等下次整帧刷新”，已由 v0.11.4 修正。）
- 未知图标 L0 的新鲜度判断：`nav.junctionImage` 存在且 `nav-icon.png|jpg` 的 mtime 不早于 `nav.timestamp - 1500ms`、解码尺寸 ≥64×64；否则回退 L1 白 `?`。
- 视觉抓帧失败时 `eta.json` 的 `rejectReason` 枚举不含 `capture_failed/grabber_missing`，映射为 `stale`（无新鲜帧）；模板缺失/损坏分别为 `templates_missing` / `templates_invalid`。
- 车道识别在无分隔线的宽 ROI（`laneSplitTopWide`）要求至少 2 个等宽 span，避免把路面喷涂箭头误当车道；彩色卡分类函数已实现但 S1/S3 导航不展示彩色卡车道。
- 等待 `ready` 或渲染层尺寸不可用等内部原因写入 `hud.json.rejectReason` 的字符串（如 `font_unavailable`、`target_transient_timeout`）为诊断扩展值，不改变外部让出优先级语义。
- 估算态样式（`etaShowEstimate` + `estimate=true`）给各显示数值加 `~` 前缀，文字/图标（stroke·accent·hub）/分隔竖线全部使用 `C_UNIT #8EA6BF`，仍按宽度回退（基准自然落 B）；本期 OCR 恒输出 `estimate=false`，仅单测/离线 fixture 覆盖。
- 底部 ETA v6 的 1px 八向 `#02060C@94%` 文字描边为**有意差异**：顶部 xView 代码用 `drawPlainText` 无描边；底部 ETA 叠在原厂状态行带，需保证深浅底均可读。图标不描边。

## 8. v0.11.2-dev 修复（2027-01-01 调试包）

详见 [v0.11.2-changes.md](v0.11.2-changes.md) 与 [debug-20270101-rootcause.md](debug-20270101-rootcause.md)。要点（`hud_yield.js` 结构化解析、`hud.json` 诊断、`vision-config.json` 扩展、`eta.json`/`lanes.json`/`vision.json` 诊断、`vision_calib.py` 标定与诊断包服务补齐）：

- `hud_yield.js`：`status.txt` 改逐行结构化解析（默认 `strict`）；guidance 需同一行 `slot 0x3xx + content∈GUIDANCE_CODES + map 1..3 + state∈{1,2,shown,mapped,active}`；popup 需 `slot 0x3xx + active state + alert/content 0x321/0x322`；panelFallback 需同一行 `target panel` + 运行态 `fallback`/`0x01000400`，排除 `panel_fallback_scene|id|code` 键名；JSON 状态按字段扫描；无法识别文本 fail-open（`parseMode="unrecognized"`）并把原文记入 `mentions`。返回新增 `parseMode/matches/mentions/reason`。`hud-tuning.json` 新增 `statusParse:"strict"|"legacy"`（`legacy` 恢复旧全文件 token 扫描）。`parseStatus(text, modeOrOpts)` 第二参数可传 `'strict'|'legacy'` 或 `{statusParse}`。
- `hud.json` 追加 `status:{path,present,bytes,mtimeMs,available,parseMode,guidance,popup,panelFallback,matches,mentions,statusUnavailableMs}`、`ready`、`targets`、`hudSize`、`fontLoaded`、`stageEvaluated`、`iconL0:{usable,sig,mtimeMs,navTs,bytes,decodedW,decodedH}`。
- `vision-config.json` 扩展（全部可选，非法忽略并记入 `configErrors`；`lane` 段在 `lanes.json` 的 `attempts`/`bgClass/bgLuma/perimeterMatch/borderTop2Coverage/borderUniformity/detail` 与 `calib.json` 验证）：
  ```json
  {
    "rois": {"laneFullCard": {"x": 6.0, "y": 15.5, "w": 36.0, "h": 15.0}},
    "lane": {"perimeterMin": 0.58, "perimeterTol": 60, "borderInset": 4},
    "eta": {
      "exclude": [{"x": 82.0, "y": 79.0, "w": 6.0, "h": 4.0}],
      "textAreas": [{"x": 6.8, "y": 78.0, "w": 35.9, "h": 12.0}],
      "filterNoise": true,
      "nccMin": 0.78
    }
  }
  ```
  `eta.exclude/textAreas` 为全帧百分比：`exclude` 在二值化前清空 mask/alpha（不计入阈值/边框统计）；`textAreas` 替代 F-full/F-split 文本裁剪区（full 用第一个，split 多个时用最后一个，`eta.json.roi.name="textArea"`）；`filterNoise` 默认 `true`（丢弃贴 ROI 边框 ≤2px 的细小/细长连通域与高度 < 期望行高 30% 的 row band）；`nccMin` 0.5..0.99（默认 0.78）。
- `eta.json` 所有文档追加 `detail` 与 `diagnostics:{stage,detail,lineCount,lines:[{y0,y1,glyphs,chars,avgScore}],roiPx,bg,thr,bright,maskPixels,componentsKept,glyphMatches:[{char,best,second}],templatesLoaded,templatesSource,nccMin,filterNoise,excludedPx,droppedComponents,droppedBands}`（v1 既有字段不变；`cluster_eta.js` 未改且不含 `lanes`）。
- `lanes.json` 追加 `attempts`、`rejectStage`、`detail`、`bgClass`、`bgLuma`、`perimeterMatch`；失败时 `quality` 保留真实 `perimeterMatch/fgRatio/...`；边框改内缩环（默认 inset 4）+ 主色/次色双簇（`borderTop2Coverage≥0.80` 视为统一卡片）。
- `vision.json` 追加 `eta:{templatesLoaded,templatesError,templatesSource,lastDetail,lastDiag}`、`lane:{lastDetail,roiPx}`、`configErrors`、`layoutSeam`、`calib:{lastRunAt,files}`。
- `vision_calib.py` 用法（只本地写盘，不联网、不入诊断包）：
  ```sh
  # 实车抓一帧并输出裁剪 PNG + calib.json（默认 /var/opt/carwith/calib）
  python packages/receiver-tool/payload/vision/vision_calib.py --grab --out /var/opt/carwith/calib
  # 或离线 raw 帧（字节数判定 1920x720 BGRA32/RGB24 等）
  python packages/receiver-tool/payload/vision/vision_calib.py --frame frame.raw --out /tmp/calib --no-full
  # carwith-vision 一次性抓帧标定：下一次成功捕获后写该目录一次并自动关闭
  python packages/receiver-tool/payload/vision/carwith_vision.py --calib-dir /var/opt/carwith/calib --once
  ```
  输出：`lane-<roiName>.png`（每个 lane 候选 ROI）、`eta-F-full.png`/`eta-F-split.png`、可选 `full-<ts>.png`（≤960×540 缩略）、`calib.json`（`frame/configErrors/effective/lane:{attempts,processResult}/eta:{F-full,F-split}/files`）。
- 诊断补齐：`collect_diag.py` 新增 `journal-hud/vision/cluster-eta/ui`、`systemctl-show-hud/vision/cluster-eta`、`systemctl-is-enabled`、`systemctl-list-unit-files`、`ls-mgu-hud`、`ls-cluster-render`、`systemctl-status` 覆盖 10 服务；采 `status.txt`（≤64KiB）、`vision-config.json`、`hud-tuning.json`、`hud-maneuver-map.json`、`/dev/shm/mgu-hud/*.json`（≤1KiB）、`eta-templates.summary.json`（sha256/字符数/loaded 摘要，不含模板数据）；`calib/`、原始帧、完整模板不入包。`ui_service.py` 服务清单补齐 10 个、`logs.txt` 按服务独立采集（每服务 `-b 0 -n ≤300`）、bundle commands 从 `DEFAULT_COMMANDS` 选取 16 条并加入 `status.txt`/`vision-config.json`/`hud-tuning.json`/`hud-maneuver-map.json`、`system.json.units`（`systemctl show` 摘要）、`status.json.services`、`DisplaySettings` 加 `RLock`、`display-set ok key=.. on=..` 日志；app `display-set` 超时 8000 ms。
## 9. v0.11.3-dev 修复（2026-12-31 后，基于 20270101 调试包）

- **navd 三态**：fresh / held / cleared；参数 `holdMovingMs=20000`、`holdStoppedMs=60000`、`stopSpeedKmh=5`、硬上限 `hardMaxAgeMs=120000`、车速新鲜窗口 3000 ms；held 期间保留机动字段、不改变视觉；`actionCode=3`/`module2=0`/transport 会话结束/超时清除；`navd.py` 后台 tick 线程 500 ms，`--vehicle /run/carwith/vehicle.json`、`--no-vehicle`。
- **消费者 held 语义**：`hud_nav.js` / `cluster_eta.js` / `carwith_vision.py`：`held===true && holdUntil>now && age<=hardMax` 视为有效；held 不推进 stage；过期回 `stale_failsafe`；`hud-tuning.json` 增 `navHardMaxAgeMs`。
- **时间戳**：`carwith_vision.py` 抓帧 `capturedAt`、处理完 `processedAt/procMs` 写入 lane/eta 文档与 `frame`；`vision.json` 增 `lastProcMs/avgProcMs/captureIntervalMs`；`hud_nav.js` 车道年龄基准 `frame.capturedAt ?? timestamp`，`lanesMaxAgeMs` 默认 8000（clamp 2000..15000），忽略源端 `lanes.stale`（仅诊断 `sourceStale`）。
- **车道视觉**：`rimMode=strip` 默认（strip 后继续，极端/不足才 `rim_dominated`）、`dualBg` 双背景、`clipToSeam`/`pane` 相对 ROI、seam 诊断；`vision-config lane.*` 新键；`vision_rois.pct_rect_to_px` 支持 `seam_x`。
- **ETA OCR**：`segmentMode=components` 默认（连通域 + 垂直投影谷切分）、`charGapMergePx`、`valleyRatio`、`multiThreshold` 备选阈值诊断、`textAreas` layout/pane、`exclude` pane、全部 `glyphMatches[{char,best,second,x0,x1}]`、`keptComponents/groups/gaps/procMs`；性能优化（字符集限制、早停、变换/模板缓存）。
- **配置热重载与自动标定**：vision 每 tick 按 mtime/size 重读 `vision-config.json`，非法项保留旧值并进 `vision.json.configErrors`；`calib` 配置默认 `autoDump=true/outDir=/var/opt/carwith/calib/minIntervalMs=300000/maxEntries=6/maxTotalBytes=12MB/includeFullThumb=true/includeFullHd=false/includeMasks=true`；连续 2 次失败且间隔足够时写 `<outDir>/<ts>-<layout>-<reason>/`（calib.json v2、`eta-mask-*.png`、可选 full/hd），本地轮转；`ui_service.py` 增 `/api/calib`、`/api/calib/<entry>/<file>`（白名单/路径安全/≤2MB/no-store）、`/api/debug.calib`、`/api/bundle?calib=1|<entry>`（默认不含，README 顶部隐私警告）、`debug_page.html` 标定材料区块。
- **HUD 拆分与稳定化**：`splitUnknown=true`、`unknownApproachText="前往"`、`speedCacheMs` 默认=speedFresh；无映射 modifier 走 unknown split（approach 主图 straight+目标点、副图标 L0/文案 `随后 前往 2.0 km`；action 主图 L0/`前方路口`）；`maneuverKey` 去原始路名、total 0 平滑、路名 2 样本确认；approach 恒画 straight 配方；`goalHint.l0`/`iconL0Sig` 纳入视觉 key。
- **status 解析**：`statusFormat:"strict"|"v2"`；strict 保持不触发并记录 `slotScenes/guidanceCandidates`；v2 解析 `slot 0xNNN status N: <hex> class C map M`（2=active/1=idle/0=off），075232 触发、063309 不触发。
- **图标归档**：navd 按 `(modifier, sha1)` 归档 `/var/opt/carwith/nav-icons/<modifier>-<hash8>.<ext>` + `index.json`（≤64 文件/4 MB LRU），不含路名、不写映射。

- **重启诊断（A+B+C，v0.11.3-dev 生效）**：新增 `payload/diag/boot_state.py`（60 s 心跳/上一 boot 归档，保留 3 个/≤1 MiB）与 `payload/diag/system_diag.py`（pstore/watchdog/thermal/power/journalStorage/previousBoot* 等重启证据，`system.json` 与 `collect_diag` 共用）；自动诊断包改为 300 s/首轮延迟 60 s/light 模式；`/api/bundle` 保持完整并新增 `system.json` 重启证据字段；详见 [reboot-diagnostics.md](reboot-diagnostics.md)。

## 10. v0.11.4-dev 修复与优化（20270102 两调试包后，随 v0.11.4-dev 预发布生效）

详见 [v0.11.4-changes.md](v0.11.4-changes.md)。要点：

- **vision 前台门控**：新增 `vision_gate.py`（64×36 下采样特征 `meanSat/hiSatRatio/meanLuma/lumaStd/dockLuma/leftEdgeStrength/...` + 整帧 hash；阈值来自 20261231 参考图与 20270102 错屏 calib 离线统计：8/8 参考图 `carwith_screen`、2/2 错屏 `not_nav_screen`、合成帧 `unknown` 放行）。`carwith_vision.py` tick：门控失败不 vote seam/不跑 lane+ETA/不计 badStreak/不触发 autoCalib，首败保留有效结果、连续 2 败清空 `rejectReason:"not_nav_screen", rejectStage:"gate"`；相同帧 hash 且结果稳定走重复帧快路径（只刷新 lanes/eta 时间戳）；`CAPTURE_INTERVAL_MS` 默认 2500、慢 tick（>1500 ms）×2 上限 6000/快 tick 减半；ETA 每 `eta.everyFrames`（默认 2，1..4）帧 OCR；**held 期间不抓帧/不识别**（lanes/eta 按年龄自然过期）。`vision.json` 增 `screenGate/gateFails/framesRepeated/etaSkips/eta.lastStage/procHistogram/etaEveryFrames/baseCaptureIntervalMs`；`lanes.attempts[].roiPx` 保留裁剪前值（`roiPxFinal` 裁剪后）。
- **早退护栏**：`eta_ocr` 新增 ROI 文本护栏（maskRatio>0.25 或 maxCompRatio>0.20 → `rejectReason:"roi_not_text", stage:"guard"`，diagnostics 增 `maskRatio/maxCompRatio/guard`）；`vision_lanes` flood fill 后 `fgRatio>0.45` → `geometry_reject`（`rejectStage:"fg_guard"`）。
- **autoCalib 默认关**：`calib.autoDump=false`、`includeFullThumb=false`（`--calib-dir` 手动路径保留缩略图）；PNG zlib 级别 1；`roi_not_text`/门控失败不计数不触发。
- **HUD**：移除 `banner` 层（`hud_layout/hud_render/hud_nav`，`hud.json.layers.banner` 恒 false）；`upload` 增 `full/partial/partialFailed/none/byLayer/lastMode/lastReason`，per-layer `needFull` 首帧整层后才 partial、`hideAllLayers` 仅隐藏曾可见层、多矩形被拒时逐小矩形重试再回退整层；`undef→L2/L3` 规则：unknown action 恒 L2（无有效路名回退“前方路口”），known action 无路名无 hint→L3。
- **文案**：`hud_stage.validRoadName`（`ROAD_PLACEHOLDERS=['无名道路','目的地']`、>16 字截断）与 `displayLabel/roadNameValid`：approach=`直行`、known action=动作名、unknown action=有效路名或“前方路口”；`goalHint` 增 `roadName`，“随后”副文案/半屏 header 路名有效时显示 `随后 {动作} {路名}`（不显示距离），无效回退距离；`drawAction` maxWidth 按 profile（half 208 / full 268）；`hintSig` 含路名；`partialRects` 在路名无效时覆盖副文案/header。
- **降载**：`netd` 心跳默认 300 s、自动诊断包遇 `EROFS/EACCES/EPERM/ENOSPC` 单条日志+指数退避 300→3600 s；`boot_state.read_kernel_tail` 优先 `dmesg` 回退 `journalctl` 并缓存 60 s；`navd` 不再记录每帧 `observe/tick/status` 命令日志。
- 预览图：`docs/hud-v0.11.4-preview-board.png`（总览板）与 `docs/hud-v0.11.4-*.png`（无 banner；含 `road-fallback`、`road-long`）；fixtures 新增 `tests/fixtures/hud/road-{fallback,long}.json`。离线用法 `node packages/receiver-tool/payload/cluster/hud_nav.js --dump-dir <dir> --fixture tests/fixtures/hud/<name>.json`。

## 11. v0.11.5 修复与改动（v0.11.5-dev 生效；20270102 v0.11.4 两调试包后）

详见 [v0.11.5-changes.md](v0.11.5-changes.md)。要点：

- **动态 hold**（`nav_state.py`/`navd.py`）：`hold_mode="dynamic"` 默认，`holdStoppedMs=300000`（5 分钟）、`holdMovingMs=20000`、`holdSafety=1.5`、`holdMarginMs=3000`；`holdMs=clamp(100/(max(v,5)/3.6)*1000*1.5+3000, 20s, 300s)`，`v<=5`（fresh）→300 s，speed 缺失/不新鲜→20 s；`holdUntil` 单调不减；`--hold-mode static` 回退（旧 60 s/20 s 逻辑由 `--hold-stopped-ms` 等参数控制）；CLI 新参 `--hold-mode/--hold-safety/--hold-margin-ms/--hold-dynamic-max-ms`；`nav.json` 增 `holdBudgetMs/holdBaseMode`。消费者硬上限 `NAV_HARD_MAX_AGE_MS=300000`（hud_nav/cluster_eta/carwith_vision）；`hud-tuning.json.navHardMaxAgeMs` 默认 300000（clamp 30000..600000）。
- **直道映射 + 方案 B 路名副文案**（`hud_maneuver_map.json`/`hud_stage.js`/`hud_render.js`）：`'1'` → straight 直行（`DEFAULT_CODES` 合并，`2/3/11` 仍 unknown）；full L1/L2 `subCopy` 在无 goalHint 且 `hintSource='roadName'` 时画纯路名（18px `#8EA6BF` 左对齐 `subCopy.x`，超宽降 16/省略），无“随后”；`partialRects` 含 subCopy；fixture `straight-road.json` + 预览 `docs/hud-v0.11.5-straight-road.png`。
- **图标内容去重**（`navd.py`/`nav_state.py`/`hud_nav.js`）：同字节任意状态不重写 `nav-icon.*`；`nav.json.junctionImage.sha1`；HUD `iconL0Sig='L0:'+sha1+'|'+bytes`，同 sha 复用、变化校验 size+sha1、无 sha1 回退 mtime；`hud.json.iconL0.sha1`；同图标距离变化走 partial。
- **ETA**（`eta_ocr.py`/`vision_rois.py`/`carwith_vision.py`/`cluster_eta.js`/`hud_nav.js`）：字宽模型（`cjkW` 中位/`digitW=0.58bh`、标点不并、`cw>1.05*cjkW` 才切、`min_piece=0.35*class_w`）；软字符两级门限（`softGlyph/softNccMin=0.60/softMarginMin=0.015/softMaxGlyphs=2/softRepeatFrames=2`，公里组软字 `soft_pending` 下一帧复现才发布，其余组自然降 confidence）；行投影像素计数阈值 + spanning 组件剔除；`lanesMaxAgeMs` 14000（clamp 2000..20000）、ETA stale 20000、抓帧间隔 ≥4500 ms 时 `etaEveryFramesEffective=1`。
- **车道**（`vision_lanes.py`/`vision_rois.py`/`vision_fixtures.py`）：模板「原图/1px 腐蚀」两变体取 max；cell 弱容错（0.40/0.08/≤1 格/avg≥0.50/弱路径 confidence≥0.70，强 0.55/0.65）；`lane.coloredGuard` 默认 `"count"`，`"hue"` 为 opt-in（10°/30° 聚簇，≥3 显著簇或非 UI 占比>60% 拒绝）；合成 CarWith 风格箭头 fixture（`build_carwith_arrow_frame`）。
- **测试/预览**：`python tools/run-checks.py` 全绿（Python 289 tests、Node 15 tests、JSON 25、JS 40）；预览 `docs/hud-v0.11.5-straight-road.png`；`docs/20261231截图/` 保持 untracked。待实车项见 `docs/v0.11.0-vehicle-verify.md` 第 13 节。
