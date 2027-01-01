# 2027-01-01 实车调试包根因与 P0/P1 修复（dev，未发版）

调试包：`carwith-debug-20270101-025233.tgz`（实车，1920×720 BGRA32，导航进行中 `actionCode=2 modifierCode=11`、`roadName=瞰湖二路`、730 m）。
本次仅在 `dev` 分支修复代码与测试：**不改版本号（仍 v0.11.1-dev）、不 tag/push、不改默认 ROI/机动映射/navd stale 语义、不实现非导航**。
修复后需要重新构建预发布版部署实车复测（何时发由用户决定）。

## 1. 根因（A–F）

### A. HUD 被 `stock_guidance` 假阳性永久隐藏
- 证据：`hud.json` 中 `enabled=true, configHud=true, profile=full/auto-full, mode=hidden, yieldReason/rejectReason="stock_guidance"`；而真实导航状态正常：`nav.active=true, stale=false, actionCode=2, modifierCode=11, confirmed=true, distanceMeters=730, roadName="瞰湖二路"`；`layers` 全 false、`upload.frames=0`、`target.state=idle`。
- 根因：`payload/cluster/hud_yield.js` 旧实现对 `status.txt` **全文任意 hex token** 命中 `0x01000200/201/210/211` 即判引导；`panelFallback` 对任意含 `panel`+`fallback` 的文本命中（如静态配置行 `panel_fallback_scene_id=0x01000400` 也会误伤）。
- 修复：`hud_yield.js` 重写为**逐行结构化解析**（strict 默认）。
  - 常量 `GUIDANCE_CODES=[0x01000200,0x01000201,0x01000210,0x01000211]`、`POPUP_CODES=[0x321,0x322]`、`PANEL_FALLBACK_CODES=[0x01000400]`。
  - 每行抽取 `slot`（`0x3xx`）、`content/scene` 代码（支持 `content 0x01000200,0x..` 列表）、`state`（`1/2/shown/mapped/active` 与 `parked/idle/free/hidden/0/3/4` 等）、`map`（0..3）。
  - **guidance strict**：同一行同时满足 ① `slot 0x3xx` ② `content ∈ GUIDANCE_CODES` ③ `map ∈ {1,2,3}` ④ `state ∈ {1,2,shown,mapped,active}`（明确排除 `parked|idle|free|hidden|0|3|4`）。仅代码无上下文/状态不符只记入 `mentions`，不触发。
  - **popup strict**：`slot 0x3xx` + `state ∈ {1,2,shown,active}` + `alert/content/alert-codes ∈ 0x321/0x322`（兼容 `0x010003xx` 低 16 位）。
  - **panelFallback strict**：同一行含 `target panel`（或 `target=panel`）且含运行态 `fallback` 或 `0x01000400`；排除 `panel_fallback_scene|id|code` / `panel_fallback_*_id` / `panelFallbackSceneId` 这类配置键名。
  - JSON 状态文本：`JSON.parse` 成功时按通用字段扫描（`slot/content/scene/state/map/alert/target/fallback`，以及 `lines/text/raw/status` 字符串行），`parseMode="json"`；解析失败退回文本。
  - 无法识别任何行格式：`parseMode="unrecognized"`、`guidance/popup/panelFallback=false`（fail-open 不误让出），`mentions`/`raw(≤160)` 记录原文供固化。
  - 返回值新增诊断：`{available, parseMode, guidance, popup, panelFallback, matches:{guidance,popup,panelFallback:[{line,slot,state,map,content,raw}]}, mentions:[{line,raw}], reason}`。`yieldReason()` 优先级不变：other claim > stock_guidance > stock_popup > panel_fallback > status_unavailable。
  - `hud-tuning.json` 新增 `statusParse: "strict"|"legacy"`（默认 `strict`，非法值按 strict）；`legacy` 恢复旧的全文件 token 扫描（`parseStatusLegacy` 保留旧逻辑）。`requireStatus`/`status_unavailable` 语义不变。
  - 回归样例：`scene list: 0x01000200 parked`、`content 0x01000200 map 0 state 0`、`panel_fallback_scene_id=0x01000400` 均不再触发；`slot 0x323 state 1 content 0x01000201 map 2` 仍触发（与实车 status 期望一致）。
- 诊断：`hud.json` 追加 `status:{path,present,bytes,mtimeMs,available,parseMode,guidance,popup,panelFallback,matches,mentions,statusUnavailableMs}`、`ready`、`targets`、`hudSize`、`fontLoaded`、`stageEvaluated`、`iconL0:{usable,sig,mtimeMs,navTs,bytes,decodedW,decodedH}`；其它既有字段与行为不变。

### B. 车道诊断丢失 + 边框判定脆弱
- 证据：`lanes.json`：`rejectReason="perimeter_mismatch"`、`quality` 全 0、`roi=laneFullCard{6,15.5,36,15}`（px `x115..806, y112..220`）、`lanes=[]`。
- 根因：`payload/vision/vision_lanes.py` 失败路径把 `quality` 全 0 覆盖，`analyze_roi` 返回的真实 `bgClass/bgLuma/perimeterMatch/fgRatio/detail` 被丢；`try_rois` 只回首个 reject；`perimeter` 取 ROI 2px 外边框并要求 ≥58% 像素 L1≤60，对“边框跨卡片/底图/圆角/渐变”极脆。合成夹具把卡片恰好铺满 ROI，测试失真。
- 修复：
  - 失败路径保留真实指标：`_doc` 接受 `attempts/rejectStage/bgClass/bgLuma/perimeterMatch/detail`；`lanes.json` 失败时 `quality` 用真实 `perimeterMatch/fgRatio/…`（确无则 0 并写 `detail`）；新增 `attempts:[{roiName,roiPx,reject,stage,ok,bgClass,bgLuma,perimeterMatch,borderTop2Coverage,borderUniformity,fgRatio,detail}]`（遍历所有候选 ROI 每候选一条，成功时含命中项）、`rejectStage`（`geometry|bg|perimeter|rim|flood|geom|classify`）、`detail`；成功也可带 `attempts`。`_reject` 带 `stage/detail`。
  - 边框采样改为**内缩环**（`borderInset` 默认 4，环厚 2px，ROI 宽/高各缩进后取边框环；`w/h` 过小时回退外层 2px 边框）；统计主色+次色两簇（L1 容差 = `perimeterTol`）覆盖率：`borderTop2Coverage ≥ 0.80` 视为统一卡片（主色仍为 `bgColor`）；`perimeterMatch` 为主色覆盖率；通过条件 = 主色 ≥ `perimeterMin`（默认 0.58）**或** `borderTop2Coverage ≥ 0.80`。`rejectReason` 仍 `perimeter_mismatch`，并写 `borderTop2Coverage/borderUniformity/borderTop1/borderTop2` 与 `perimeterMatch`（成功时 `perimeterPass=true`）；`quality` 追加 `borderTop2Coverage/borderUniformity`。
  - 参数可由 `vision-config.json` 覆盖：`lane.perimeterMin`（0<v≤1）、`lane.perimeterTol`（0..255）、`lane.borderInset`（1..16）；非法忽略并记入 `configErrors`。
  - 保留 2 帧确认与严格接受条件；合成夹具（卡片铺满 ROI）在内缩环下仍通过，旧负例（cover menu / limit circle / light / colored / road spray）仍被拒。**未改默认 `lane_rois.json` 数值**。

### C. ETA `ocr_missing` + 诊断丢失
- 证据：`eta.json`：`rejectReason="ocr_missing"`、`remainingMinutes=null`、`roi=F-full{6.8,78.5,35.9,18.8}`（px `x131..820, y565..700`）；真实 ROI 包含 ✕/拖拽条/切换图标等控件（实测拖拽条 y570..578 单独成行 → 3 行），而旧逻辑全屏要求 `len(lines)==2`；`self.last_detail` 只在 `snapshot()`，不写 `eta.json`/`vision.json`。合成夹具只画两条纯文字。
- 修复 `payload/vision/eta_ocr.py`：
  - `eta.json` 所有文档新增 `detail`（失败原因文本）与 `diagnostics:{stage,detail,lineCount,lines:[{y0,y1,glyphs,chars,avgScore}],roiPx,bg,thr,bright,maskPixels,componentsKept,glyphMatches:[{char,best,second}],templatesLoaded,templatesSource,nccMin,filterNoise,excludedPx,droppedComponents,droppedBands}`；`_fail_doc` 接收 `detail/stage/diagnostics`（不再只留 `last_detail`）；成功也附简版 diagnostics（`stage="ok"`、`lines` 带识别文字与平均分）；`snapshot()` 保留并追加 `templatesSource/lastDiag/configErrors`。
  - 噪声清理（默认开启，`eta.filterNoise=false` 可关）：`_read_alpha` 丢弃贴 ROI 边框（≤2px）且面积小（≤64 px）或细长（宽或高 ≤12 px）的连通域（如拖拽条）；`_line_spans` 丢弃高度 < 期望行高（最高行带）约 30% 的 row band。
  - `vision-config.json` 扩展 `eta` 段：`exclude:[{x,y,w,h}]`（全帧百分比，二值化前清零 mask/alpha，且不计入阈值/边框统计）、`textAreas:[{x,y,w,h}]`（给定则替代 F-full/F-split 文本裁剪区域：full 用第一个、split 在多个时用最后一个；`roi`/`roiPx` 反映实际裁剪区 `name="textArea"`）、`filterNoise?:bool`、`nccMin?:0.5..0.99`（覆盖默认 0.78，非法忽略并记 `configErrors`）。配置文件不存在时行为与旧版一致。
  - `EtaProcessor` 记录 `templatesLoaded/templatesSource/templatesError` 供 `vision.json` 上抛。
  - 未改默认 `eta_rois.json` 数值；`eta.json` v1 既有字段与 `cluster_eta.js` 未改（`cluster_eta.js` 仍不含 `lanes`）。

### D. 视觉配置与 `vision.json` 诊断缺口
- `payload/vision/vision_rois.py`：`parse_config(config_path)` 校验 `rois/lane/eta` 全段，非法项忽略并返回 `configErrors`；`effective_config` 给出生效摘要；`load_rois` 返回 `configError/configErrors/effective`。
- `payload/vision/carwith_vision.py`：
  - `vision.json` 追加 `eta:{templatesLoaded,templatesError,templatesSource,lastDetail,lastDiag}`、`lane:{lastDetail,roiPx}`、`configErrors`、`layoutSeam`（检测器竖缝 `{x,ratio}` 或 `null`）、`calib:{lastRunAt,files}`；既有字段不变。
  - 新增 `--calib-dir DIR`（别名 `--calib-once DIR`）：下一次成功捕获后把该帧标定裁剪 + `calib.json` 写入该目录一次，随后自动关闭；复用 `vision_calib.dump_calibration`，只本地写盘。
- 新 `payload/vision/vision_calib.py`（纯 Python 3.12 标准库，可 CLI 或 `dump_calibration(frame, out_dir, opts)`）：
  - CLI：`--frame <raw>`（按字节数判定 w/h/format，与 `frame_source.CAPTURE_SIZES` 一致）或 `--grab`（复用 `frame_source`，`CARWITH_GRABBER` 可覆盖 grabber 路径）；`--out DIR`（默认 `/var/opt/carwith/calib`）；可选 `--no-full`、`--config`、`--lane-rois/--eta-rois/--templates`。
  - 输出每个 lane 候选 ROI 的 `lane-<roiName>.png`、ETA 的 `eta-F-full.png`/`eta-F-split.png`、可选整帧缩略 `full-<ts>.png`（≤960×540 最近邻缩放，纯 stdlib zlib PNG RGB），并写 `calib.json`：`{version,generatedAt,generatedAtMs,frame:{w,h,format,bytes,seq},configErrors,effective:{lane,eta},lane:{attempts:[{roiName,roiPx,pct,ok,reject,stage,bgClass,bgLuma,borderTop1,borderTop2,borderUniformity,perimeterMatch,perimeterPass,fgRatio,detail}],processResult},eta:{F-full:{layout,roiPx,pct,rejectReason,detail,stage,lineCount,lines,glyphMatches,componentsKept,maskPixels,droppedComponents,droppedBands,excludedPx,bg,thr,bright,templatesLoaded,templatesSource},F-split:{...}},files:{name:{w,h,bytes}}}`。不写诊断包、不联网。

### E. 诊断包/服务清单缺口与日志淹没
- 旧 `ui_service.py` 的 `SERVICE_NAMES/LOG_SERVICES` 仅 6 个旧服务（缺 `carwith-ui,hud,vision,cluster-eta`）；`collect_diag.py` 仅旧 7 服务；`make_bundle()` 硬编码只跑 3 个 mediasource 命令；无 `status.txt`/`vision-config.json`/`hud-tuning.json`/`hud-maneuver-map.json`/`/dev/shm/mgu-hud` 列表；`logs.txt` 300 行共享池被旧服务淹没；`system.json` 只查 `--failed`。
- 修复：
  - `payload/diag/collect_diag.py`：`DEFAULT_COMMANDS` 保留旧命令名并新增：
    - `systemctl-status` 覆盖 10 个 `carwith-*` unit（含 hud/vision/cluster-eta/ui）；
    - `systemctl-show-hud/vision/cluster-eta`（`-p ActiveState,SubState,UnitFileState,LoadState,NRestarts,ExecMainStartTimestamp,ExecMainStatus,Result,MainPID`）；
    - `systemctl-is-enabled`（新 3 服务）、`systemctl-list-unit-files 'carwith-*'`；
    - `journal-hud/vision/cluster-eta/ui`（`journalctl -u <unit> -b 0 __SINCE__ -n 400 --no-pager -o short-iso`；`__SINCE__` 失败回退时已有 `-n` 的命令改为 `-n 600`，无 `-n` 的旧命令仍回退 `-n 3000`）；
    - `ls-mgu-hud`（`ls -la /dev/shm/mgu-hud`）、`ls-cluster-render`；`journal-carwith` 增加新 3 服务。
  - 文件采集：`/run/cluster-render/status.txt`（≤64 KiB 截断）、`/var/opt/carwith/vision-config.json`、`hud-tuning.json`、`hud-maneuver-map.json`、`/dev/shm/mgu-hud/*.json`（≤1 KiB/个）；`eta-templates.json` 只采摘要 `files/var/opt/carwith/eta-templates.summary.json`（present/bytes/sha256/version/width/height/charsCount/templatesCount/docHash + 运行态 `runtime.templatesLoaded/templatesSource/templatesError/lastDetail`，**不采模板数据**）；`calib/`、原始帧 `center.rgb`、完整 OCR 模板不入包；README 文案更新（隐私提示）。
  - `payload/ui/ui_service.py`：
    - `SERVICE_NAMES/LOG_SERVICES` 补齐 `carwith-ui, carwith-hud, carwith-vision, carwith-cluster-eta`（共 10 个）。
    - `default_logs_provider` journal 改为**按服务独立**：每服务 `journalctl -u <unit> --since <session> -b 0 -n min(300, max(20, lines)) --no-pager -o short-iso`（失败回退去掉 `--since`），合并后再并入 OAP app 日志；避免 300 行共享池被旧服务占满。
    - `make_bundle()` commands 改为从 `collect_diag.DEFAULT_COMMANDS` 按 `BUNDLE_COMMANDS` 选取 16 个相关命令（mediasource 原 3 个 + 新服务 journal/systemctl-is-enabled/list-unit-files/systemctl-status/failed/ls-mgu-hud/ls-cluster-render）；把 `status.txt`（≤64KiB 尾部）、`vision-config.json`、`hud-tuning.json`、`hud-maneuver-map.json`（存在才加）加入包；README.txt 更新说明与隐私提示。`DebugApi` 新增 `status_path` 参数（默认 `/run/cluster-render/status.txt`）。
    - `boot_diagnostics()`/`system.json` 追加 `units`（`systemctl show -p Id,ActiveState,SubState,UnitFileState,LoadState,NRestarts,ExecMainStartTimestamp,ExecMainStatus,Result,MainPID` 解析成 `{unit:{id,activeState,subState,unitFileState,loadState,nRestarts,execMainStartTimestamp,execMainStatus,result,mainPid}}`，`parse_systemctl_show` 可单测）；`status.json` 追加 `services`（`/run/carwith` 各服务状态文件 `present/updatedAt/ageMs/bytes`，失败返回 `{}`）。
    - `DisplaySettings`：`set/_save/load/snapshot/write_runtime/set_xview_y` 加 `threading.RLock`（`_save_locked` 内部无锁避免重入死锁）；`display-set` 成功日志 `display-set ok key=<key> on=<true|false>`。
  - `packages/projection-app/src/app.js`：`DISPLAY_SET_TIMEOUT_MS=8000`，`display-set` 超时 5000→8000 ms（其它普通命令仍 5000，`xview-adjust` 仍 5000；wifi/debug 保持 `COMMAND_TIMEOUT_MS=10000`）。

### F. `DisplaySettings` 未加锁的并发丢更新
- 旧实现 UI 连续操作并发读写 `config.json`，读-改-写无锁可能丢更新；已用 `RLock` 包裹全部读写（见 E），并新增并发 `set` 测试。`carwith-ui.log` 中的 `display-set failed: ui socket timeout` 最终成功，与 app 侧 5000 ms 超时偏紧有关，已放宽到 8000 ms。

### 其它（本次不处理）
- `0x10030` 曾 47 s/46 s 断更（>6–7 s 门槛）：**不改 `navd` stale 语义与 `nav_active` 逻辑**，仅保留现状并在此标注，后续实车继续观察。
- 非导航状态仍不实现（HUD/车道/ETA 仅导航）。

## 2. 测试与离线验证

- `python tools/run-checks.py` 全绿：Python 184 tests（原 164，+20）、Node 15 tests、22 JSON、40 JS 语法。
- 重点新增/更新：
  - `tests/node/hud-yield.test.js`：strict 真/假阳性、map/state 边界、popup strict、panelFallback 键名排除、`statusParse:"legacy"`、JSON 状态、unrecognized fail-open、mentions/raw 截断。
  - `tests/node/hud-service.test.js`：`hud.json.status` 字段、假阳性不隐藏、`statusParse` legacy 切换、`status_unavailable` 的 `statusUnavailableMs`、`ready/targets/hudSize/fontLoaded/stageEvaluated/iconL0`。
  - `tests/python/test_vision_lanes.py`：`attempts`、失败真实指标、`rejectStage/detail`、边框内缩/双簇、噪声边框拒绝、`vision-config` lane 覆盖与 `configErrors`。
  - `tests/python/test_eta_ocr.py` / `test_eta_contract.py` / `test_vision_service.py` / 新 `test_vision_calib.py`：`diagnostics/detail`、border 拖拽条/细行带过滤、`exclude/textAreas/filterNoise/nccMin`、`vision.json` 新段、`--calib-dir` 只写一次、`vision_calib` 输出 PNG 尺寸与 `calib.json` 字段。
  - `tests/python/test_diag.py` / `test_ui_service.py` / `test_receiver_build.py`：新命令/文件/eta 模板摘要/不入包项、服务清单、`logs.txt` 按服务独立、bundle 新文件、`units`/`services`、`DisplaySettings` 并发 `set`、`display-set ok` 日志、`vision_calib.py` 随包。
- 离线验证 `vision_calib`：`python packages/receiver-tool/payload/vision/vision_calib.py --frame <tmp raw> --out <tmp>` 输出 `lane-*.png`（尺寸=ROI px，如 laneFullCard 691×108）、`eta-F-full.png`（689×136）、`eta-F-split.png`、`full-<ts>.png`（960×360）与 `calib.json`（字段/attempts/eta/files 校验通过）。

## 3. 保留的待实车项

1. **真实帧标定**：`vision-config.json` 的 `lane.perimeterMin/perimeterTol/borderInset`、`eta.exclude/textAreas/filterNoise/nccMin` 需用实车 `vision_calib.py --grab` 截图与 `calib.json` 调参；默认 ROI 数值本次未改。
2. **`status.txt` 两态**：真实 `cluster-render` 的 `target hud` / `target panel` 运行态文本格式仍需实车固化；`hud_yield.js` 已按 strict 结构解析并保留 `legacy` 开关与 `mentions` 原文采集，固化后可收紧/对齐。`hud.json.status.matches/mentions` 与诊断包 `status.txt` 可直接回传确认。
3. **modifier 映射**：`modifierCode=11` 等语义未猜，`hud-maneuver-map.json` 默认 `codes` 仍为空，需实车对照确认后经 `hud-maneuver-map.json` 覆盖。
4. **`0x10030` 断更观察**：47 s/46 s 断更记录保持现状，不调整 `navd` stale/nav_active；需在新预发布版实车上继续观察 `nav.json` age/timestamp 与 `hud.json.nav.ageMs/stale`。
5. 修复后需重新构建预发布版（版本号保持不变，发布由用户决定）部署实车复测；`docs/v0.11.0-vehicle-verify.md` 新增标定/回传步骤。
## 4. 2027-01-01 两个实车调试包（075232 / 063309）追加修复（dev，未发版）

调试包：`carwith-debug-20270101-075232`、`carwith-debug-20270101-063309`。根因与修复：

### 问题 1：车道卡片只占 ROI 子区 / 地图亮色横线 / 跨 seam
- `075232/063309` 的 `lanes.json` 均为 `rejectReason=nav_inactive`（导航源静默失活导致视觉停止抓帧，见问题 3）；复现还显示真实卡片只占 ROI 子区、卡片外地图有亮色长横线，split 布局 ROI 跨 seam。
- 修复：`vision_lanes.py` 默认 `rimMode="strip"`（剔除长横线行后继续，极端/剩余不足才 `rim_dominated`）、`dualBg` 双背景 flood fill、`clipToSeam` 按 seam-8px 裁剪 S3 ROI 并记录 `clipped/roiPxFinal`、`pane` 相对 ROI；`vision.json`/`lanes.json` 增 seam/pane/rim/dualBg 诊断。

### 问题 2：ETA OCR `low_confidence`（063309：`{'char': '7', 'best': 0.502}`，glyphMatches 仅 1 条）
- 根因：投影分割把粘连/图标/拖拽条混为字形或切错；低置信失败时 `_ocr_line` 立即返回，导致诊断只记录 1 个字形；`timestamp` 语义混淆（抓帧时间与处理时间相同）。
- 修复：`eta_ocr.py` 默认 `segmentMode="components"`（连通域 + 谷切分粘连）+ 全部 glyphMatches 收集 + 分组字符集限制与早停/缓存加速 + `multiThreshold` 备选阈值诊断 + `textAreas/exclude` 支持 layout/pane；时间戳改 `capturedAt/processedAt/procMs`，HUD 车道年龄改 `frame.capturedAt` 基准、`lanesMaxAgeMs` 默认 8000 且忽略源端 `stale`；`vision-config.json` 热重载 + `configErrors`；自动标定 dump（默认开、本地轮转 6 目录/12 MB）与 `/api/calib`、`/api/bundle?calib=1`（默认不含）。

### 问题 3：HUD `stale_failsafe` 过早隐藏（075232 `ageMs=42480`、`rejectReason=stale_failsafe`）
- 根因：`0x10030` 源静默 42 s（行驶/停车时手机停止推送），navd 6 s 即清空状态，HUD 判 stale_failsafe。
- 修复：navd 三态（fresh / held / cleared）：`holdStoppedMs=60000`、`holdMovingMs=20000`、`stopSpeedKmh=5`、硬上限 120 s；held 保留全部字段且不改变视觉，仅写诊断；`actionCode=3`/`module2=0`/transport 会话结束/`now>holdUntil`/hardMax 立即清除；`--vehicle` 速度新鲜窗口 3000 ms；HUD/ETA/vision 统一语义接受 held，过期回 stale_failsafe；transport worker 结束调用 navd clear。

### 问题 4：未知 modifier 直接 `未知/前方路口` 不拆分、长距离抖动重初始化、status 仅文本、图标无标定数据
- 063309 `modifierCode=3` 与 075232 `modifierCode=7` 未映射被直接 `unknown_no_split`；`roadName` 在 `竹园路↔无名道路`、`segmentTotalMeters` 在 `0↔63` 抖动导致 `maneuverKey` 变化重初始化；`status.txt` 真实结构为 `slot 0x330 status 2: 0x1000210 class 0 map 1`（旧 strict 不触发但无候选记录）；`nav-icon.png` 未按 modifier 归档。
- 修复：`hud_stage.js` 默认 `splitUnknown=true`、unknown approach 文案“前往”（可配 `unknownApproachText`≤4 字）、threshold 不变、`speedCacheMs` 默认=speedFresh 3000、key 稳定化（去原始路名 + total 0 平滑 + 路名 2 样本确认）；`hud_render.js` approach 恒画 straight+目标点、unknown 副图标用 L0（无 navIcon 省略）；`hud_yield.js` 增 `slotScenes/guidanceCandidates` 与 `statusFormat:"v2"`（075232 0x330 status2/map1 触发、063309 status0/map0 不触发）；navd 按 `(modifier, sha1)` 归档 `/var/opt/carwith/nav-icons`（≤64 文件/4 MB LRU + index.json，不含路名，不预置映射）。

### 验证与遗留
- 详见 `docs/v0.11.3-changes.md`：Python 219 tests、Node 15、合成性能单 tick 中位 ~219 ms（预算 1200 ms）。
- 遗留：真实帧标定（rim/dualBg/pane/ETA 参数）与 `hud-maneuver-map.json` 映射仍需实车 calib；`0x10030` 保持窗口需实车复测。
