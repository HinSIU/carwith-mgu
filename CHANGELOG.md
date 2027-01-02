# 变更记录

本项目每次发布新版本都必须更新本文件和 GitHub Release 说明，写清改动内容、适用范围和已知限制。

## 0.11.5 · 动态导航保持抑制停车/低速还原、直道不拆分、ETA/车道识别修复与图标去重

> 预发布 tag `v0.11.5-dev`（`dev` 分支，GitHub prerelease，**不进入 MGU Store catalog**；最近正式发布仍为 `v0.10.7`）。本版基于 2027-01-02 两个 v0.11.4 调试包（`carwith-debug-20270102-095726` / `...-100259`；calib 为旧 boot 倒车影像不可用）确认的 5 个问题：车速 0/低速 HUD 还原、直道拆分、ETA 不显示、车道不显示、整层上传残留。非导航仍不实现；不改 `cluster_media.js`/`cluster_render_client.js`/`vehicle_bridge.js`/`jpeg_decoder.js`/`install.js`/`tools/build-release.py`/`tools/run-checks.py`。详见 `docs/v0.11.5-changes.md`（预览 `docs/hud-v0.11.5-straight-road.png`）。

- **动态 hold（问题 3，`navd/nav_state.py`、`navd/navd.py`、`hud_nav.js`、`cluster_eta.js`、`carwith_vision.py`）**：`--hold-mode dynamic` 默认（`static` 回退旧 20 s/60 s 逻辑）；`holdMs=clamp(100/(max(v,stopSpeedKmh)/3.6)*1000*holdSafety+holdMarginMs, holdMovingMs, holdStoppedMs)`，`holdSafety=1.5`、`holdMarginMs=3000`、`holdStoppedMs=300000`（5 分钟）、`stopSpeedKmh=5`；`v<=5`（fresh）→300 s，speed 缺失/不新鲜→20 s；**`holdUntil` 单调不减**（起步/抖动不缩窗口，不 repeated hold 事件）；`actionCode=3`/`module2=0`/`session_ended` 仍立即 clear；`nav.json` 增 `holdBudgetMs/holdBaseMode`；CLI `--hold-mode/--hold-safety/--hold-margin-ms/--hold-dynamic-max-ms`；三处消费者硬上限 `NAV_HARD_MAX_AGE_MS=300000`（`navHardMaxAgeMs` tuning 上限仍 600000）。
- **直道映射 + 方案 B 路名副文案（问题 4，`hud_maneuver_map.json`、`hud_stage.js`、`hud_render.js`、`hud_nav.js`）**：`codes['1']={kind:'straight',label:'直行',split:false}` 与 `DEFAULT_CODES` 合并（仅 `'1'`，不猜 `2/3/11`）；modifier 1 → action/无 goalHint/无随后/`splitSource='mapped'`/橙直行图标；full L1/L2 `subCopy` 在 `hintSource='roadName'` 且无 goalHint 时绘制纯路名（18px `#8EA6BF` 左对齐 `subCopy.x`，超宽 16px 再省略），L3/半屏规则保持；`partialRects` 含 subCopy；新增 fixture `straight-road.json` 与预览 `docs/hud-v0.11.5-straight-road.png`。
- **图标内容去重（额外，`navd.py`、`nav_state.py`、`hud_nav.js`）**：任意状态同字节 icon 不重写 `nav-icon.*`（mtime 稳定）；`nav.json.junctionImage.sha1`；HUD `iconL0Sig='L0:'+sha1+'|'+bytes`，同 sha+bytes 且已解码复用、变化时校验 `size==bytes && sha1(bytes)==sha1` 再解码，新鲜度不依赖 mtime（旧 navd 无 sha1 回退 mtime）；`hud.json.iconL0.sha1`；同图标距离变化走 partial。
- **ETA（问题 2，`eta_ocr.py`、`vision_rois.py`、`carwith_vision.py`、`cluster_eta.js`、`hud_nav.js`）**：每行字宽模型（`cjkW` 满高组件中位/`digitW=0.58bh`、标点不并、仅 `cw>1.05*cjkW` 谷切分、`min_piece=0.35*class_w`，`午` 不拆、`6:` 不并）；软字符两级门限（`eta.softGlyph=true/softNccMin=0.60/softMarginMin=0.015/softMaxGlyphs=2/softRepeatFrames=2`，软字>上限或强锚点<2 拒绝，公里组软字 `rejectReason="soft_pending"` 下一帧复现才发布，其余组自然降 confidence）；行分割改像素计数阈值 + spanning 组件（跨带/侵入带间空白>20%/高>1.25×中位高）剔除，full 仍恰 2 行；`lanesMaxAgeMs` 默认 14000（clamp 2000..20000）、ETA stale 15000→20000、有效抓帧间隔 ≥4500 ms 时 ETA 每帧（`vision.json.etaEveryFramesEffective`）。
- **车道（问题 1，`vision_lanes.py`、`vision_rois.py`、`vision_fixtures.py`）**：模板「原图 / 1px 腐蚀」两变体取 max；cell 弱容错（`CELL_SCORE_HARD_MIN=0.40`、`CELL_WEAK_MARGIN_MIN=0.08`、弱 cell ≤1、`avg_t>=0.50`、弱路径 confidence≥0.70；强 0.55/0.65 保留）；`lane.coloredGuard` 默认 `"count"`（旧行为），`"hue"` opt-in（10°/30° 颜色簇：显著簇≥3 或非 UI 强调色>60% 拒绝）；`quality.weakCells/coloredGuard/coloredClusters`；合成 CarWith 风格箭头 fixture。
- **测试/文档**：新增 `tests/python/test_eta_ocr.py::EtaV0115Tests`、`test_vision_lanes.py::V0115LaneTests`，更新 `test_nav_state.py`/`test_navd.py`/`test_eta_contract.py`/`test_vision_service.py`/`vision_fixtures.py`/`hud-stage.test.js`/`hud-render.test.js`/`hud-service.test.js`/`cluster-eta.test.js`；版本/产物断言更新到 `0.11.5`（`test_receiver_build.py`：`carwith-receiver@0.11.5.tgz`、`carwith_projection@0.11.5.tgz`、catalog URL `v0.11.5/`、`requires` `0.11.5`、`carwith-mgu-usb-0.11.5.zip`；`test_ui_service.py` 版本夹具）；新增 fixture `tests/fixtures/hud/straight-road.json` 与离线预览 `docs/hud-v0.11.5-straight-road.png`；新增 `docs/v0.11.5-changes.md`，更新 `docs/hud-design-plan.md`（§12）、`docs/hud-implementation-notes.md`（§11）、`docs/v0.11.0-vehicle-verify.md`（§13）、`README.md`、`docs/progress.md`、`docs/project-plan.md`、`packages/receiver-tool/README.md`、`packages/projection-app/README.md`、本文件；`python tools/run-checks.py` 全绿（Python 289 tests（5 skipped）/ Node 15 tests / JSON 25 / JS 40）。
- **已知限制/待实车**：动态 hold 与车道/ETA 新阈值来自合成测试与 01-02 调试包分析；待实车确认动态 hold 5 分钟/低速预算体感、直道 modifier 1（`2/3/11` 仍 unknown_split）、`soft_pending` 首帧隐藏体感、车道弱容错与拿到实车 split 彩色帧后切 `coloredGuard:"hue"`、同图标 upload 仅 partial、CarWith 导航前台 calib 再采集；详见 `docs/v0.11.5-changes.md` 与 `docs/v0.11.0-vehicle-verify.md` 第 13 节。
- **构建产物（Release 资产）**：`carwith-receiver@0.11.5.tgz`（9,054,247 字节，SHA256 `26a97eaf13ec38d7c5b9f15e520ca78463ab53efc8fd0fe0486177fc2be8fab0`）、`carwith_projection@0.11.5.tgz`（49,609 字节，SHA256 `02f50e06db38b150af768689b7be8437bc461fabce166d5cc5ba41acbed61c6e`）、测试 U 盘包 `carwith-mgu-usb-0.11.5.zip`（10,279,637 字节，SHA256 `fe4d997e1de698a98b5267d4f524811847130129b1302179f169301b44fa5a51`，含 `cluster-render@0.11.4.tgz`）；本地 Windows 构建的 tgz/zip 因 zlib 压缩实现不同，字节数/SHA256 略有差异（见 `docs/v0.11.5-changes.md` §8）；`v0.11.5-dev` 为预发布 tag，不更新 MGU Store `catalog`。

## 0.11.4 · 车机卡顿优化、CarWith 前台画面门控、移除 HUD 横幅并改用路名文案

> 预发布 tag `v0.11.4-dev`（`dev` 分支，GitHub prerelease，**不进入 MGU Store catalog**；最近正式发布仍为 `v0.10.7`）。本版基于 2027-01-02 两个实车调试包（`carwith-debug-20270102-041852` / `...-043940`）：两包 `calib/full-*.png` 实为 BMW 360 泊车界面与 iDrive 应用列表（**不是 CarWith 中控画面**），lanes/ETA 失败是错屏导致，**未改任何默认 ROI/模板/车道算法阈值**；针对车机卡顿（vision 单 tick 2.6–4.4 s、HUD 反复整层重传 183 MB/334 s、autoCalib 错屏 dump、netd/navd 日志与心跳开销）与 HUD 文案问题，实施 CarWith 前台门控 + 重复帧快路径 + 降频、移除 banner 并改路名/动作文案、partial 上传修复、autoCalib 默认关、诊断降载。默认开关、非导航行为、`eta.json` v1 契约与底部 ETA v6 视觉均不变；变更详情与预览板见 `docs/v0.11.4-changes.md`（`docs/hud-v0.11.4-preview-board.png`）。

- **vision 门控 / 快路径 / 降频（`payload/vision/vision_gate.py` 新增、`carwith_vision.py`、`vision_rois.py`、`vision_calib.py`）**：
  - 新增纯标准库 `vision_gate.py`：64×36 下采样（2304 像素，不跑车道/OCR），输出 `{ok,reason,hash,features}`（`meanSat/hiSatRatio/meanLuma/lumaStd/dockLuma/contentLuma/leftEdgeStrength/topLuma/bottomLuma/hash`）；阈值来自 20261231 参考截图（`docs/20261231截图/`，不入库）与 20270102 错屏 calib 缩略图离线统计：`carwith_screen`（`meanSat≥0.42 && hiSatRatio≥0.55 && meanLuma≥30 && lumaStd≥18 && dockLuma≥60`）、`not_nav_screen`（`meanSat<0.40 && hiSatRatio<0.55`）、`unknown` 保守放行。离线验证 **8/8 参考图 → `carwith_screen`**、**2/2 错屏 → `not_nav_screen`**、合成测试帧 → `unknown`（放行），门控中位 ≈1.4 ms。
  - 门控失败：`LayoutDetector.invalidate()`、不 vote seam、不跑 lane/ETA、不计 `badStreak`/不触发 autoCalib、`framesSkipped++`；首败保留既有有效结果（防闪烁），连续 2 败（`GATE_CLEAR_STREAK=2`）写清除文档（`active=false, displayable=false, rejectReason:"not_nav_screen", rejectStage:"gate", state:null, layout:"unknown"`，eta `diagnostics.stage="gate"`）；恢复后需重新 2 帧 layout 投票 + 2 帧车道确认。
  - **重复帧快路径**：整帧下采样 `hash` 与上一帧相同且上次结果已稳定时，跳过 layout/lane/ETA 重算，仅刷新 `lanes.json`/`eta.json` 的时间戳字段（`timestamp/capturedAt/updatedAt/processedAt/frame.*`，值/reject 结论不变），`vision.json.framesRepeated++`。
  - **AIMD 降频**：`CAPTURE_INTERVAL_MS` 默认 **2500**；单 tick `procMs>1500` 下次间隔 ×2（上限 6000），快 tick 减半回 2500；`vision.json` 增 `baseCaptureIntervalMs/captureIntervalMs`。
  - **ETA 每 2 帧 OCR**：`eta.everyFrames` 默认 2（1..4，非法记 `configErrors` 并保留旧值）；非 ETA 帧跳过 OCR、不重写 `eta.json`（年龄自然增长 <15 s），`vision.json.etaSkips/etaRuns` 计数。
  - **held 期间不抓帧/不识别**：`fresh_active = navActive && !held`，held 只更新 `vision.json`（`navHeld/shouldCapture=false`），不写 lanes/eta、不抓帧；结果按年龄自然过期（HUD lanes 8 s、cluster ETA 15 s）。修订 v0.11.3 “held 期间继续抓帧”行为。
  - **autoCalib 默认关 + 降成本**：`DEFAULT_CALIB_CONFIG.autoDump=false`、`includeFullThumb=false`（`--calib-dir` 手动路径保留缩略图）；门控失败与 `roi_not_text` 不计数不触发；PNG 编码 zlib 级别 6→1。
  - 诊断：`vision.json` 增 `screenGate{ok,reason,changed,hash,features}`、`gateFails`、`framesRepeated`、`etaSkips`、`eta.lastStage`、`procHistogram{samples,p50,p95,recent[8]}`、`etaEveryFrames`、`baseCaptureIntervalMs`；`lanes.attempts[].roiPx` 恢复为**裁剪前**矩形，`roiPxFinal` 为 seam 裁剪后矩形。
- **早退护栏（`eta_ocr.py`、`vision_lanes.py`）**：`eta_ocr` 新增 `text_guard_metrics`（`maskRatio>0.25` 或 `maxCompRatio>0.20` → `rejectReason:"roi_not_text", stage:"guard"`，不进行带/分组/模板匹配；`diagnostics` 增 `maskRatio/maxCompRatio/guard`，`REJECT_ENUM` 增 `roi_not_text/not_nav_screen`）；`vision_lanes` flood fill 后 `fgRatio>0.45` → `geometry_reject`（`rejectStage:"fg_guard"`），不进列投影/模板。
- **HUD 移除 banner 层（`hud_layout.js`、`hud_render.js`、`hud_nav.js`）**：`FULL_LAYERS` 删 `banner`（仅 `main`/`then`，`then` 仍不渲染）、`SPECS.*` 删 `banner` 键、移除 `renderBannerLayer`；主层/半屏/安全盒坐标不变；`hud.json.layers.banner` 保留兼容键恒 false。
- **HUD 文案改路名/动作（`hud_stage.js`、`hud_render.js`、`hud_nav.js`）**：新增并导出 `ROAD_PLACEHOLDERS=['无名道路','目的地']`、`ROAD_NAME_MAX_CHARS=16`、`validRoadName()`；`createStageState()` 增 `displayLabel/roadNameValid`；`displayLabel`：approach=`直行`、known action=动作名、unknown action=`roadNameValid || 前方路口`；`goalHint` 增 `roadName`，`随后` 副文案/半屏 header 路名有效 → `随后 {动作} {路名}`（不显示距离，超宽先降路名 16px 再省略，半屏 header 降 14px），无效 → 原距离逻辑（超宽先去距离）；`hintSource='roadName'` 仅在有效路名时成立；`drawAction` `maxWidth` 按 profile（half 208 / full 268）；`hintSig`/`goalHintSig` 纳入路名（距离不入）；`buildRenderState` `hasRoadOrHint` 使 unknown action 恒选 L2（无有效路名显示回退“前方路口”）、known action 无路名无 hint 才 L3；`renderState` 增 `displayLabel/roadNameValid`，`hud.json.maneuverPlan` 增 `displayLabel/actionLabel/roadNameValid`。
- **HUD partial 上传修复（`hud_nav.js`、`hud_render.js`）**：`partialRects` 按 `SPECS` 计算距离区 + 进度条（`progress±4`），路名无效且 `hintSource='goalHint'` 时追加副文案区/半屏 header 区 `{0,0,208,24}`；`actionText` 变化仍走整层；per-layer `needFull`（新层/隐藏后重现/`handleReady` 该层下次必整层，整层发送后清零才允许 partial）；多矩形 `cr.pixels` 失败改为逐矩形重试，仍失败才整层（`partialFailed` 只计一次）；`hud.json.upload` 增 `full/partial/partialFailed/none/byLayer{banner,main,then,main_h}/lastMode/lastReason`。
- **netd / boot_state / navd / 诊断降载**：`netd` 心跳默认 60→**300 s**；自动诊断包遇只读文件系统错误（`EROFS/EACCES/EPERM/ENOSPC`，新增 `collect_diag.is_readonly_fs_error`）只记一条日志并指数退避 300→600→1200→2400→3600 s（成功恢复并重置）；`boot_state.read_kernel_tail` 改为**优先 `dmesg`**、空/受限回退 `journalctl -b 0 -k`，结果按 `(limit,prefer_dmesg)` 缓存 60 s（新增 `clear_kernel_tail_cache()`）；`navd` 的 `observe/tick/status` 命令不再写 journal（`should_log_command`）；未改 `ui_service` 调试页与 `/api/calib`。
- **测试/文档**：新增 `tests/python/test_vision_gate.py`（8 项）；`tests/python/test_vision_service.py`、`test_vision_lanes.py`、`test_eta_ocr.py`、`test_vision_perf.py`、`test_boot_state.py`、`test_netd_core.py`、`test_navd.py`、`test_ui_service.py`、`test_receiver_build.py`（版本/产物断言 `0.11.4`，产物清单含 `vision_gate.py`）；`tests/node/hud-layout.test.js`、`hud-render.test.js`、`hud-stage.test.js`、`hud-service.test.js`；新增 fixtures `tests/fixtures/hud/road-fallback.json`、`road-long.json` 与离线预览 `docs/hud-v0.11.4-*.png`、总览板 `docs/hud-v0.11.4-preview-board.png`；新增 `docs/v0.11.4-changes.md`，更新 `README.md`、`docs/progress.md`、`docs/project-plan.md`、`docs/hud-design-plan.md`（§11）、`docs/hud-implementation-notes.md`（§10 与 §5.4 脏矩形说明）、`docs/v0.11.0-vehicle-verify.md`（第 12 节）、`packages/receiver-tool/README.md`、`packages/projection-app/README.md`；`python tools/run-checks.py` 全绿（Python 268 tests（5 skipped）/ Node 15 tests / JSON 24 / JS 40）。
- **已知限制/待实车**：仍**仅导航态**；门控阈值仅由 8 张参考图 + 2 张错屏缩略图离线统计（实车不同主题/夜间可能落 `unknown` 放行；误拒先看 `vision.json.screenGate.features`）；held 期间不抓帧后 lanes 8 s / ETA 15 s 自然过期；ETA 每 2 帧 OCR（默认 2.5 s × 2 ≈ 5 s 刷新）；重复帧快路径依赖抓帧像素逐位一致（不命中仅退化正常路径）；重启心跳 300 s 使最后心跳距重启最多 5 分钟；文案 16 字截断、L3 仍仅图标+距离；待实车项——CarWith 导航前台重新采集 calib（`?calib=1`）、门控阈值与 `screenGate.features` 回报、held/ETA 刷新体感、`modifierCode` 映射、`statusFormat` 切 v2 前回传 `slotScenes`、重启证据回报；既有 `v0.11.0`–`v0.11.3` 待实车项见 `docs/v0.11.0-vehicle-verify.md` 与 `docs/v0.11.2-changes.md`/`docs/v0.11.3-changes.md`。
- **构建产物（Release 资产）**：`carwith-receiver@0.11.4.tgz`（9,045,793 字节，SHA256 `32a31561ade8973b0703e33e9108d1a5d16e92722e0ce61d05dcdc023b129060`）、`carwith_projection@0.11.4.tgz`（49,609 字节，SHA256 `7fd1f3619e92cf8a298be0279660ebe73ded61fef762289d419af09f4dfe4f03`）、测试 U 盘包 `carwith-mgu-usb-0.11.4.zip`（10,271,158 字节，SHA256 `3192876a868da95779685378be815b59b03aedef94dc6c7286e9d20de99f571c`，含 `cluster-render@0.11.4.tgz`）；本地 Windows 构建的 tgz/zip 因 zlib 压缩实现不同，字节数/SHA256 略有差异（见 `docs/v0.11.4-changes.md` §版本、测试与构建产物记录）；`v0.11.4-dev` 为预发布 tag，不更新 MGU Store `catalog`。

## 0.11.3 · 修复停车时 HUD 消失、车道/ETA 识别与标定、长距离拆分与重启诊断增强

> 预发布 tag `v0.11.3-dev`（`dev` 分支，GitHub prerelease，**不进入 MGU Store catalog**；最近正式发布仍为 `v0.10.7`）。本版基于 2027-01-01 实车调试包（`carwith-debug-20270101-075232` / `...-063309` / `...-025233`）暴露的问题：停车/低速导航源静默时 HUD 消失、车道 rim/边框与 ETA 分割/时间戳健壮性、长距离拆分为空与 key 抖动、`status.txt` 运行态格式固化诊断、以及偶发整机黑屏重启无法定因；实施 navd 三态保持、车道/ETA 识别与标定增强、长距离拆分与图标归档、重启诊断 A+B+C。默认 ROI 数值、默认机动映射（`codes` 仍空）、非导航行为、`eta.json` v1 契约与底部 ETA v6 视觉均不变；变更详情见 `docs/v0.11.3-changes.md`，重启排查见 `docs/reboot-diagnostics.md`。

- **导航源静默保持（navd 周期 tick + held 三态 + transport clear，`payload/navd/nav_state.py`、`payload/navd/navd.py`、`payload/transport/transportd.py`、`units/carwith-navd.service`）**：`NavTracker(hold_moving_ms=20000, hold_stopped_ms=60000, stop_speed_kmh=5)`；`nav.json` 三态 fresh / held / cleared，`stale_ms<age<=limit` 时 `held=true` 保留 maneuver/distance/roadName/junctionImage（新鲜车速 ≤5 km/h 取 60 s，否则 20 s），超限 `_clear_fields(stale=True)`；新增状态字段 `held/holdMode/holdUntil/sourceAgeMs`，事件仅在进入 held/过期/fresh 恢复时产生一次；新帧、`actionCode=3`、`module2=0`、`session_ended/clear` 立即清空。`navd.py` 新增 `--tick-ms 500`、`--vehicle /run/carwith/vehicle.json`、`--hold-moving-ms`、`--hold-stopped-ms`、`--stop-speed-kmh`、`--no-vehicle`、`--icon-archive`/`--no-icon-archive`，后台 tick 线程按 vehicle 新鲜车速判定 moving/stopped（`updatedAt` 龄 >3000 ms 视为非新鲜 → moving），held 期间约每 1 s 写心跳；`carwith-navd.service` ExecStart 追加 `--vehicle /run/carwith/vehicle.json --tick-ms 500`。`transportd.py` 新增 `NavdClient.clear(reason, timestamp_ms)`，`_read_worker` 会话结束/断开时调用 `nav_client.clear("session_ended", clock())`。
- **HUD / 视觉 / 底部 ETA 消费者接受 held（`hud_nav.js`、`cluster_eta.js`、`carwith_vision.py`）**：active+maneuver(action 1/2) 且 `held=true && holdUntil>now && 0<=age<=hardMax` → valid（held 不推进 stage、不重置 2 次确认）；held 期间继续抓帧做车道/ETA，hold 到期或超过 hardMax 即停止抓帧；`navHardMaxAgeMs` 默认 120000（clamp 30000..600000）；`hud.json.nav` 增 `held/holdMode/holdUntil/holdRemainingMs/sourceAgeMs`、`maneuverPlan.held`；`cluster-eta.json.eta` 增 `navHeld/navHoldMode/navHoldRemainingMs`；`vision.json` 增 `navHeld/holdMode/holdRemainingMs`。
- **视觉时间戳与车道新鲜度（`carwith_vision.py`、`hud_nav.js`）**：抓帧 `capturedAt=clock()`，处理完 `processedAt`/`procMs`，lane/eta 文档与 `frame` 均带 `capturedAt/processedAt/procMs`，`timestamp=capturedAt`；`vision.json` 增 `lastProcMs/avgProcMs/captureIntervalMs/navHeld/holdMode/holdRemainingMs/badStreak/autoCalib`、`lane.lastProcMs`；HUD `lanesMaxAgeMs` 默认 **8000**（clamp 2000..15000），年龄基准 `frame.capturedAt ?? timestamp`，源端 `lanes.stale` 仅作诊断 `sourceStale` 不再作硬门槛；`lanesFile` 增 `capturedAt/processedAt/ageMs/sourceStale`。
- **车道识别增强（`vision_lanes.py`、`vision_rois.py`）**：`rimMode="strip"` 默认（长横线行先剔除后继续，剩余前景行不足或 `rim_rows/fg_rows > rimExtremeFrac(0.85)` 才以 `rim_dominated` 拒绝；`rimMode="reject"` 保留旧式直接拒绝；`quality` 增 `rimRows/fgRows/rimRemoved/rimExtreme`）；`dualBg` 默认 true（边框环 top2 覆盖 ≥0.80 且主/次色 luma 差 >20 时 flood fill 同时接受两色背景）；seam 裁剪（`pct_rect_to_px(..., seam_x=None)` 兼容旧签名，ROI 支持 `pane:"left"|"right"`，`clipToSeam` 默认 true，S3 候选 `x2 > seam_x-8` 时裁剪并记录 `attempts[].clipped/pane/seamX/roiPxFinal`，`lanes.json` 增 `seamX`）；直连 bytes 索引 luma/flood fill 性能优化。
- **ETA OCR 增强（`eta_ocr.py`、`vision_rois.py`）**：`eta.segmentMode` 默认 `"components"`（保留 `"projection"` 回退）：8 连通域 → 高度/重叠过滤 → 间距聚合（`charGapMergePx` 默认 0，clamp 0..2）→ 超宽候选按垂直投影谷（`valleyRatio` 默认 0.15）二次切分；失败也跑完全部行并输出全量字形诊断 `diagnostics.glyphMatches:[{char,best,second,x0,x1}]`（≤32）；新诊断 `keptComponents/groups/gaps/procMs/segmentMode/charGapMergePx/valleyRatio/multiThreshold/altThreshold/lastSuccessAt`；`eta.multiThreshold` 默认 false（开启后失败用 `bg+0.5*(fg-bg)` 重跑并写 `altThreshold`）；`textAreas` 支持 `layout`/`pane`、`exclude` 支持 `pane`（非法项进 `configErrors`）；按行带/组别限制候选字符集、1:1 中心匹配早停、变换映射与模板向量缓存；合成 1920×720 单 tick lane+ETA 中位 ~218–219 ms（lane ~76 ms、ETA ~143 ms，预算 1200 ms）。
- **自动标定与调试包材料（`carwith_vision.py`、`vision_calib.py`、`ui_service.py`、`debug_page.html`）**：`vision-config.json` 新增 `calib:{autoDump:true,outDir:"/var/opt/carwith/calib",minIntervalMs:300000,maxEntries:6,maxTotalBytes:12582912,includeFullThumb:true,includeFullHd:false,includeMasks:true}`（校验 clamp）；导航 active（含 held）且 lane/eta 连续 2 次非 `nav_inactive/disabled` 拒绝且未同时成功、距上次 dump ≥ `minIntervalMs` 时写 `<outDir>/<UTC时间>-<layout>-<reason>/`（`calib.json` version 2，不含路名；PNG 掩膜/可选全分辨率/缩略；本地轮转 ≤6 个且 ≤12 MiB）；新增 `/api/calib`（只读列表：name/mtimeMs/size/files）、`/api/calib/<entry>/<file>`（仅 `calib.json` 与 `*.png`，≤2MB，禁 `..`/符号链接，`Cache-Control: no-store`）；`/api/debug` 增 `calib` 摘要；`/api/bundle` 默认**不含** calib，`?calib=1` 打包最新 dump、`?calib=<entry>` 指定 dump，成员放 `calib/` 且 README 顶部加隐私警告；`debug_page.html` 新增“标定材料（隐私）”区块；vision 配置热重载（每 tick 检测 `--config` 的 `(mtime_ns,size)`，变化即重读，非法项忽略并保留旧有效值，`vision.json.configErrors` 反映）。
- **长距离拆分、L0 预告与 key 稳定化（`hud_stage.js`、`hud_render.js`、`hud_nav.js`）**：`DEFAULT_TUNING` 增 `splitUnknown:true`、`unknownApproachText:"前往"`（≤4 字）、`speedCacheMs`（默认 3000，clamp 0..10000）；无映射或 kind=`unknown` 且 `splitUnknown && modifierCode!=null && actionCode∈{1,2}` 允许拆分（`unknown_split`，`splitSource`/`stageReason` 诊断），approach 时 `displayKind="straight"`、`goalHint={kind:"unknown",l0:true,text:"前往"}`、`hintText="随后 前往 …"`，切 action 后主图标走 L0、文案“前方路口”；`maneuverKey` 稳定化（不再含 roadName；`segmentTotalMeters==0` 保留旧 total；空/`无名道路` 不覆盖已接受路名；新具体路名需连续 2 样本才接受；新 maneuver 以原始样本为准）；`hud_render.js` approach 总是按 straight 配方绘制、未知副图标在 `goalHint.kind==='unknown'` 且 `state.navIcon` 可用时用 L0 原图（contain+halo）、无 navIcon 时省略副图标而保留文案；`goalHintSigOf/hintSigOf` 纳入 `l0` 标记；诊断增 `rawSegmentTotal/rawRoadName/splitSource/splitUnknown/unknownSplit`。
- **`status.txt` 运行态诊断与 `statusFormat` v2 opt-in（`hud_yield.js`、`hud_nav.js`）**：解析 `slot 0xNNN status N: <hex> class C map M`；strict 默认仍**不触发**，写 `slotScenes`（≤32）与 `guidanceCandidates`；新增 `hud-tuning.json.statusFormat:"strict"|"v2"`（默认 strict）：v2 下 status `2→active/shown, 1→idle, 0→off`，冒号后裸 hex 作 scene/content，guidance 需 slot 0x3xx + scene∈GUIDANCE_CODES + map 1..3 + status 2，popup 同理（0x321/0x322），`0x01000400`/target panel 原规则不变；`hud.json.status` 增 `slotScenes/guidanceCandidates/statusFormat`。真实行验证：075232 `slot 0x330 status 2: 0x1000210 class 0 map 1` 在 v2 触发、strict 仅候选；063309 `slot 0x330 status 0: 0x1000210 class 0 map 0` 与 `0x323 status 2: 0x1000400` 均不触发。
- **navd 图标归档（`navd.py`）**：写 `nav-icon.png|jpg` 同时按 `(modifierCode, sha1)` 归档到 `/var/opt/carwith/nav-icons/<modifier>-<hash8>.<ext>`，`index.json {version:1, entries:[{modifier,action,bytes,sha1,ext,file,firstSeenAt,lastSeenAt}]}`（不含路名）；≤64 文件且 ≤4 MB、按 `lastSeenAt` LRU 清理；同 hash 不重写但更新 `lastSeenAt`；失败不影响主流程；`--no-icon-archive` 可关；不写 `hud-maneuver-map.json`、不自动生成 modifier 映射。
- **重启诊断增强 A+B+C（新增 `payload/diag/boot_state.py`、`payload/diag/system_diag.py`；`netd.py`、`collect_diag.py`、`ui_service.py`）**：
  - **A 持久化上一 boot 最后状态**：`/var/opt/carwith/diagnostics/bootstate/{current.json,kernel-tail.txt}`（原子写；bootId 变化时归档到 `/var/opt/carwith/diagnostics/boots/<oldBootId>/`，保留最近 3 个/≤1 MiB）；`netd` 新默认 `--diag-interval 300`、`--diag-delay 60`、`--heartbeat-interval 60`（独立心跳线程，启动时先写一次并归档上一 boot），自动诊断包改 `collect_bundle(quiet=True, light=True)`。
  - **B 诊断包重启证据**：`system.json` 新增 `previousBootWarnings/previousBootErrors`（结构化）、`previousBootKernelTail`（优先 bootstate 归档 ≤16 KiB，否则 `journalctl -b -1 -k`）、`previousBootCritical`（`-b -1 -g` 失败回退本地过滤）、`previousBootLastState/previousBootId/previousBootGapSeconds/currentBootState/bootstate` 归档摘要、`bootId/bootTimeEpoch/procStatBtime/journalStorage`、`pstore`（≤128 KiB，二进制标 `kind:"binary"`）、`watchdog`、`thermal`、`power`、`vmstatOom`、`journalCurrentTail`、`journalCurrentCritical`、`last`、`whoBoot`；`kernelWarnings` 过滤 IPSec 噪声并附 `kernelWarningsFiltered/kernelWarningsNoise`；`SHOW_PROPERTIES` 追加 `ExecMainStartTimestampMonotonic/ActiveEnterTimestampMonotonic/Restart`；`collect_diag` 新增重启相关命令与 `bootstate.json`/`previous-boot-state.json`/`previous-boot-kernel-tail.txt`。
  - **C 降低开销**：自动诊断 60→300 s 且首轮延迟 60 s、独立 60 s 心跳；light 模式跳过 `captures/`、`media-cover.bin`、`nav-icon.*`、config/图像类文件与重型命令（记 `meta.json.skipped (light)`）；`journal-carwith/mediasource` 显式 `-n 400`、`__SINCE__` 回退上限 `-n 600`；`eta-templates.summary.json` 摘要按 `(mtime_ns,size)` 缓存 sha256；`/api/bundle` 保持完整模式与 `?calib` 行为不变。
- **不改**：默认 `lane_rois.json`/`eta_rois.json`/`hud_maneuver_map.json`（`codes` 仍空）、非导航行为、`cluster_media.js`/`cluster_render_client.js`/`vehicle_bridge.js`/`jpeg_decoder.js`/`install.js`/`build-release.py`/`run-checks.py`、底部 ETA v6 视觉（`docs/hud-v0.11.1-cluster-eta.png` 不变）。
- **测试/文档**：`tests/node/hud-stage.test.js`、`hud-render.test.js`、`hud-yield.test.js`、`hud-service.test.js`、`cluster-eta.test.js`；`tests/python/test_nav_state.py`、`test_navd.py`、`test_transport.py`、`test_vision_lanes.py`、`test_eta_ocr.py`、`test_eta_contract.py`、`test_vision_service.py`、`test_vision_calib.py`、`test_ui_service.py`、`test_diag.py`、`test_netd_core.py`、`test_receiver_build.py`（版本/产物断言 `0.11.3`）；新增 `tests/python/test_boot_state.py`、`tests/python/test_vision_perf.py`；新增 `docs/v0.11.3-changes.md`、`docs/reboot-diagnostics.md`；更新 `README.md`、`docs/progress.md`、`docs/project-plan.md`、`docs/hud-implementation-notes.md`、`packages/receiver-tool/README.md`、`packages/projection-app/README.md`；`python tools/run-checks.py` 全绿（Python 245 tests / Node 15 tests / JSON 22 / JS 40）。
- **已知限制/待实车**：仍**仅导航态**；待实车项——真实帧 `vision-config.json` 标定（rim/dualBg/pane/seam/ETA 分割参数与阈值，可用自动 calib dump 回报）与 `hud-maneuver-map.json` 映射（用归档图标 + 手机屏对照人工确认）、`0x10030` 静默期间 20 s（行驶）/60 s（停车）保持体感与 5 km/h 停车判定阈值、`statusFormat` 切换 v2 前先回传 `hud.json.status.slotScenes/guidanceCandidates`、重启证据（bootstate/pstore/上次 boot）需在下次实际重启后回传诊断包；既有 `v0.11.0`/`v0.11.1`/`v0.11.2` 待实车项见 `docs/v0.11.0-vehicle-verify.md` 与 `docs/v0.11.2-changes.md`。
- **构建产物（Release 资产）**：`carwith-receiver@0.11.3.tgz`（9,035,175 字节，SHA256 `31c80fe8f87cf84a1930d9dd9a4581fb958c8e95763b496ffcffa44f6045f2af`）、`carwith_projection@0.11.3.tgz`（49,609 字节，SHA256 `01a4ec1cd282af8077d96f548d227c35b554760072964a0fd4881a99e9c265d9`）、测试 U 盘包 `carwith-mgu-usb-0.11.3.zip`（10,260,486 字节，SHA256 `0f0669dd143b9420b84b844160bc29e659b1dee54c3f55e64e41df25ee695a75`，含 `cluster-render@0.11.4.tgz`）；本地 Windows 构建的 tgz/zip 因 zlib 压缩实现不同，字节数/SHA256 略有差异（见 `docs/v0.11.3-changes.md` §版本、测试与构建产物记录）；`v0.11.3-dev` 为预发布 tag，不更新 MGU Store `catalog`。

## 0.11.2 · 修复 HUD stock_guidance 误让出、补齐车道/ETA 诊断与标定工具、完善实车调试包

> 预发布 tag `v0.11.2-dev`（`dev` 分支，GitHub prerelease，**不进入 MGU Store catalog**；最近正式发布仍为 `v0.10.7`）。本版基于 2027-01-01 实车调试包（`carwith-debug-20270101-025233.tgz`）根因修复 P0 + P1 问题，HUD 图标/车道/底部 ETA 的能力、开关、默认 ROI/机动映射、`eta.json` v1 契约与 v6 视觉均不变；根因证据见 `docs/debug-20270101-rootcause.md`，变更详情见 `docs/v0.11.2-changes.md`。

- **HUD `status.txt` 误判 `stock_guidance` 永久隐藏（P0，`payload/cluster/hud_yield.js`）**：旧实现全文任意 hex token 命中 `0x01000200/201/210/211` 即让出，`panelFallback` 也被静态配置行 `panel_fallback_scene_id=0x01000400` 误伤（实车 `hud.json` 中 `mode=hidden/yieldReason=stock_guidance`，而导航 `actionCode=2 modifierCode=11` 正常）。改为**逐行结构化解析**（默认 `strict`）：guidance 需同一行 `slot 0x3xx + content∈GUIDANCE_CODES + map∈{1,2,3} + state∈{1,2,shown,mapped,active}`（明确排除 `parked/idle/free/hidden/0/3/4`）；popup 需 `slot 0x3xx + active state + alert/content 0x321/0x322`；panelFallback 需同一行 `target panel` + 运行态 `fallback`/`0x01000400` 并排除 `panel_fallback_scene|id|code` 类键名；JSON 状态按字段扫描；无法识别文本 fail-open（`parseMode="unrecognized"`）并把原文记入 `mentions`；返回值新增 `parseMode/matches/mentions/reason`。`hud-tuning.json` 新增 `statusParse:"strict"|"legacy"`（`legacy` 恢复旧全文件 token 扫描），`parseStatus(text, modeOrOpts)` 第二参数可传 `'strict'|'legacy'` 或 `{statusParse}`。让出优先级不变。
- **HUD 诊断补齐（`hud.json`）**：追加 `status:{path,present,bytes,mtimeMs,available,parseMode,guidance,popup,panelFallback,matches,mentions,statusUnavailableMs}`、`ready`、`targets`、`hudSize`、`fontLoaded`、`stageEvaluated`、`iconL0:{usable,sig,mtimeMs,navTs,bytes,decodedW,decodedH}`；既有字段/行为不变。
- **车道诊断与边框健壮性（P1，`payload/vision/vision_lanes.py`）**：失败路径保留真实指标，`quality` 不再被清零；`lanes.json` 追加 `attempts`（每个候选 ROI 一条：`roiName/roiPx/reject/stage/ok/bgClass/bgLuma/perimeterMatch/borderTop2Coverage/borderUniformity/fgRatio/detail`）、`rejectStage`（`geometry|bg|perimeter|rim|flood|geom|classify`）、`detail`、`bgClass`、`bgLuma`、`perimeterMatch`。边框采样改**内缩环**（`borderInset` 默认 4、环厚 2px）并统计主色/次色双簇：`perimeterPass = perimeterMatch ≥ perimeterMin（默认 0.58）或 borderTop2Coverage ≥ 0.80`（`perimeterTol` 默认 60）；成功时 `perimeterPass=true`，`quality` 追加 `borderTop2Coverage/borderUniformity`。`vision-config.json` 支持 `lane.perimeterMin/perimeterTol/borderInset` 覆盖（非法忽略并记 `configErrors`），默认 `lane_rois.json` 未改。
- **ETA 诊断与噪声过滤（P1，`payload/vision/eta_ocr.py`）**：`eta.json` 所有文档追加 `detail` 与 `diagnostics:{stage,detail,lineCount,lines:[{y0,y1,glyphs,chars,avgScore}],roiPx,bg,thr,bright,maskPixels,componentsKept,glyphMatches:[{char,best,second}],templatesLoaded,templatesSource,nccMin,filterNoise,excludedPx,droppedComponents,droppedBands}`（成功也附简版，v1 既有字段不变，`cluster_eta.js` 未改）；`snapshot()` 保留并追加 `templatesSource/lastDiag/configErrors`。默认开启噪声清理（`eta.filterNoise=false` 可关）：丢弃贴 ROI 边框（≤2px）的细小/细长连通域（如拖拽条）与高度 < 期望行高 30% 的 row band。`vision-config.json` 扩展 `eta.exclude:[{x,y,w,h}]`（全帧百分比，二值化前清零 mask/alpha 且不计入阈值/边框统计）、`eta.textAreas:[{x,y,w,h}]`（替代 F-full/F-split 文本裁剪区，full 用第一个、split 多个时用最后一个，`roi.name="textArea"`）、`eta.filterNoise?:bool`、`eta.nccMin?:0.5..0.99`（默认 0.78）；非法项记 `configErrors`。`vision_rois.py` 统一校验 `rois/lane/eta` 并给出 `configErrors/effective`；`vision.json` 追加 `eta:{templatesLoaded,templatesError,templatesSource,lastDetail,lastDiag}`、`lane:{lastDetail,roiPx}`、`configErrors`、`layoutSeam`、`calib:{lastRunAt,files}`。
- **标定工具**：新增 `payload/vision/vision_calib.py`（纯标准库；`--frame <raw>` 按字节数判定尺寸/格式或 `--grab` 实车抓帧，`--out DIR` 默认 `/var/opt/carwith/calib`，可选 `--no-full/--config/--lane-rois/--eta-rois/--templates`），输出每个 lane 候选 ROI 的 `lane-<roiName>.png`、`eta-F-full.png`/`eta-F-split.png`、可选 `full-<ts>.png`（≤960×540）与 `calib.json`（`frame/configErrors/effective/lane:{attempts,processResult}/eta:{F-full,F-split}/files`），只本地写盘、不联网、不入诊断包；`carwith_vision.py` 新增 `--calib-dir DIR`（别名 `--calib-once DIR`），下一次成功捕获后写入该目录一次并自动关闭。
- **诊断包与服务清单补齐（`payload/diag/collect_diag.py`、`payload/ui/ui_service.py`）**：两处服务清单补齐 `carwith-ui/hud/vision/cluster-eta` 共 10 个 `carwith-*` unit；`DEFAULT_COMMANDS` 新增 `systemctl-status`（10 服务）、`systemctl-show-hud/vision/cluster-eta`、`systemctl-is-enabled`（新 3 服务）、`systemctl-list-unit-files`、`journal-hud/vision/cluster-eta/ui`（`-b 0 -n 400`）、`ls-mgu-hud`、`ls-cluster-render`，`journal-carwith` 增加新 3 服务；采集 `status.txt`（≤64 KiB）、`vision-config.json`、`hud-tuning.json`、`hud-maneuver-map.json`、`/dev/shm/mgu-hud/*.json`（≤1 KiB）、`eta-templates.summary.json`（present/bytes/sha256/version/width/height/charsCount/templatesCount/docHash + 运行态 loaded/source/error/detail 摘要，**不含模板数据**）；`calib/`、原始帧、完整 OCR 模板不入包。`ui_service.py` 的 `logs.txt` 改为按服务独立采集（每服务 `-b 0 -n ≤300`，不再共享 300 行池）；`make_bundle()` commands 从 `DEFAULT_COMMANDS` 选取 16 条并加入 `status.txt`/`vision-config.json`/`hud-tuning.json`/`hud-maneuver-map.json`（存在才加）；`system.json.units` 给出 10 服务 `systemctl show` 摘要；`status.json.services` 给出 `/run/carwith` 各服务状态文件 `present/updatedAt/ageMs/bytes`。
- **配置并发与 UI 超时**：`DisplaySettings`（`set/_save/load/snapshot/write_runtime/set_xview_y`）加 `threading.RLock`（`_save_locked` 无重入）避免并发读-改-写丢更新；`display-set` 成功日志 `display-set ok key=<key> on=<true|false>`；app `display-set` 超时 5000→8000 ms（`DISPLAY_SET_TIMEOUT_MS=8000`，其它普通命令仍 5000，wifi/debug 保持 10000）。
- **不改**：默认 ROI（`lane_rois.json`/`eta_rois.json`）、`hud_maneuver_map.json`（`codes` 仍空）、`navd` stale/`nav_active` 语义、`cluster_media.js`/`cluster_render_client.js`/`vehicle_bridge.js`/`jpeg_decoder.js`/`install.js`/`build-release.py`/`run-checks.py`、`cluster_eta.js`；ETA v6 视觉与 `docs/hud-v0.11.1-cluster-eta.png` 不变；非导航仍不实现。
- **测试/文档**：`tests/node/hud-yield.test.js`、`tests/node/hud-service.test.js`、`tests/python/test_vision_lanes.py`、`test_eta_ocr.py`、`test_eta_contract.py`、`test_vision_service.py`、新增 `test_vision_calib.py`、`test_diag.py`、`test_ui_service.py`、`test_receiver_build.py`（版本/产物断言 `0.11.2`）；新增 `docs/v0.11.2-changes.md`，更新 `docs/debug-20270101-rootcause.md`（保留）、`docs/v0.11.1-changes.md §11` 指向、`docs/hud-implementation-notes.md`、`docs/v0.11.0-vehicle-verify.md`、`README.md`、`docs/progress.md`、`docs/project-plan.md`、`packages/receiver-tool/README.md`、`packages/projection-app/README.md`；`python tools/run-checks.py` 通过（Python 184 tests / Node 15 tests / JSON 22 / JS 40）。
- **已知限制/待实车**：仍**仅导航态**；待实车项保留——真实帧 `vision-config.json` 标定（`vision_calib.py --grab` + `calib.json`）、`status.txt` 运行态两态固化（`hud.json.status.matches/mentions`）、`modifierCode=11` 等经 `hud-maneuver-map.json` 标定、`0x10030` 断更（47 s/46 s）继续观察（不改 `navd`）；`cluster_eta.js`/C1 槽位/双客户端共存等既有待实车项见 `docs/v0.11.0-vehicle-verify.md`。
- **构建产物（Release 资产）**：`carwith-receiver@0.11.2.tgz`（8,995,846 字节，SHA256 `909d447c6e6d4907b35bb18c96bf558181f6d5bc72a4b4d559fc6ef5addfe3cf`）、`carwith_projection@0.11.2.tgz`（49,608 字节，SHA256 `75e882c77bc5f7ced2a7a8be62d728df67ec57eebe4514deea02bd57d4ab1e01`）、测试 U 盘包 `carwith-mgu-usb-0.11.2.zip`（10,220,901 字节，SHA256 `2d1704d15ae8803a63c922d49e08c10b6966f13e1fe5026e8ccf630e7792e6ee`，含 `cluster-render@0.11.4.tgz`）；本地 Windows 构建的 tgz/zip 因 zlib 压缩实现不同，字节数/SHA256 略有差异（见 `docs/v0.11.2-changes.md` §6）；`v0.11.2-dev` 为预发布 tag，不更新 MGU Store `catalog`。

## 0.11.1 · 底部 ETA 视觉对齐顶部 xView（v6 样式）

> 预发布 tag `v0.11.1-dev`（`dev` 分支，GitHub prerelease，**不进入 MGU Store catalog**；最近正式发布仍为 `v0.10.7`）。本版是在 `v0.11.0-dev`（导航态 HUD 图标 / 中控视觉车道 / 仪表盘底部 ETA）基础上的底部 ETA 视觉修订，其余能力/开关/契约与 `0.11.0` 相同。

- **范围**：只改 `packages/receiver-tool/payload/cluster/cluster_eta.js` 的绘制、令牌、组合回退、`renderedKey` 与诊断字段；**不改**层/槽位几何（`target panel` z=22、`(470, etaClusterY, 400, 40)`、`etaClusterY` 600..690 默认 668）、120 ms 轮询、eligibility/ready 重灌/隐藏条件、`etaText` 格式、`/run/carwith/eta.json` v1 契约、OCR/模板/ROI、`payload/vision/*`、7 个 display 键、systemd unit 与 `install.js`。版本号 `0.11.1`（`component.json`、`packages/projection-app/package.json`）。
- **样式令牌（对齐顶部 xView）**：`STYLE_REV='xview-v1'`、`KEY_VERSION=2`；三组 `[时钟] {t} 分钟 │ [道路] {d} km │ [旗帜] {HH:MM}`；主读数 28px 粗体 `#F2F6FB`、单位 16px `#8EA6BF`（`km` 无前导空格）、图标 30 单位设计框（时钟/道路/旗帜，圆头，银灰 `#CBD8E6` + 橙 `#FF9A4A` + 时钟中心白点 `#F2F6FB`，无描边）、文字 1px 八向 `#02060C@94%` 描边（数值与单位同；顶部 xView 用 `drawPlainText` 无描边，此为**有意差异**，底部 ETA 叠在原厂状态行带需保证深浅底可读）、组间渐隐竖线 `RGB(210,224,240)` 逐行正弦峰 α70/255 y=9..31、`ICON_BOX=30/ICON_GAP=8/VALUE_GAP=5/SEP_GAP=14/SEP_W=1`（分隔块 29）、`CY=20`/`BASELINE=31`、`x0=round((400-total)/2)` 水平居中、透明无底卡无边框。
- **宽度回退（按真实 `textWidth`，不缩 28/16 字号）**：A（时间+里程+到达）`387.78` ≤400 → 否则 B（时间+里程）`246.11` → 否则 C（仅时间 `[时钟] {t} 分钟`）`107.67`；**修正旧 C 档仍带旗帜槽的错配**；`999/999`→B `269.44`、`9999/9999`→B `302.11`、`9999999/9999999`→B `400.11`>400→C `189.33`；估算基准 A=`436.78`>400 自然落 B=`278.78`（`~13 分钟 │ ~8.6 km`），极小值估算 1/1 三组仍 A=`394.78`。
- **估算态**：`display.etaShowEstimate===true && eta.estimate===true` 时各显示数值加 `~` 前缀，文字、图标（stroke·accent·hub）与分隔竖线全部改用 `C_UNIT #8EA6BF`（无橙像素），仍走宽度回退；本期 OCR 恒输出 `estimate=false`，估算样式仅单测/离线 fixture 覆盖。
- **`renderedKey` / 诊断**：`renderedKey = [2, combo, texts, est?1:0, est?'~':'', 31, 'xview-v1'].join('|') + '|y=' + y`（例 `2|A|13分钟8.6km15:06|0||31|xview-v1|y=668`、估算 B `2|B|~13分钟~8.6km|1|~|31|xview-v1|y=668`）；`/run/carwith/cluster-eta.json` 现有字段不变，追加 `style:'xview-v1'`、`combo`（A/B/C）、`width`（本次整行宽度；隐藏态若可算亦写入，不可算 `combo:""`、`width:null`）。`cluster_eta.js` 不再包含旧 `·` 分隔、26px 主读数、24px 橙到达时刻、20px 图标与“旗帜最左”布局。
- **设计稿/预览/夹具**：新增 `docs/hud-design-v6-cluster-eta.svg` / `.png`（取代 `docs/hud-design-v4-cluster-eta.svg` §样式，v4 文件只读保留）、`docs/hud-design-v6-eta-preview.png`（1600 宽评审板，由 `tools/eta_style_preview.js` 生成，评审用不改生产代码）、`docs/hud-v0.11.0-cluster-eta-preview.png`（400×40 v6 组合 A 预览）；`docs/hud-v0.11.0-cluster-eta.png` 重新 dump 并按版本改名为 `docs/hud-v0.11.1-cluster-eta.png`（与 preview 字节一致，6871 字节）；新增可选 fixture `tests/fixtures/hud/eta-wide.json`（`9999/9999` 回退 B）、`eta-estimate.json`（估算 B）。
- **测试/文档**：`tests/node/cluster-eta.test.js` 更新为 v6 断言（`2|A|…|xview-v1` key、`clock/road/flag` 图标、28/16px 文本与 `km` 无前导空格、A/B/C 回退与压力值、估算 B 全 `C_UNIT`/橙 0、极小值估算仍 A、SEP 峰值 α≤70、诊断 `style/combo/width`、层像素统计）；`tests/python/test_receiver_build.py` 版本/产物断言更新为 `0.11.1`；新增 `docs/v0.11.1-changes.md`，同步更新 `README.md`、`docs/progress.md`、`docs/project-plan.md`、`docs/hud-implementation-notes.md`、`docs/hud-design-plan-v3.md §5.10`、`docs/v0.11.0-changes.md`、`docs/v0.11.0-vehicle-verify.md`；`python tools/run-checks.py` 通过（164 Python + 15 Node 测试，用例数不变）。
- **已知限制/待实车**：与 `0.11.0` 相同（仅导航态、HUD/视觉/OCR/C1 槽位/panel 双客户端/本车字体模板等均待 `docs/v0.11.0-vehicle-verify.md` 实车确认）；本轮为纯视觉改版，新增重点待确认项为 v6 与顶部 xView 同风格观感、1px 描边在深浅底上的可读性以及真实数字宽度下的 A/B/C 回退。
- **构建产物（Release 资产）**：`carwith-receiver@0.11.1.tgz`（8,977,077 字节，SHA256 `2cf0160a8644ecf0ebac8dcc5dcdd7c2424012e164ca62b19cf4a98271f34556`）、`carwith_projection@0.11.1.tgz`（49,587 字节，SHA256 `bf3878b50587be58eeef8f0ea0de1e17ec43d6ad941a54345ccb19d6e691243c`）、测试 U 盘包 `carwith-mgu-usb-0.11.1.zip`（10,202,228 字节，SHA256 `08e8e466c7c8d1a4d46467a30bf7cb76c29e984820b02da953e4af42012bd224`，含 `cluster-render@0.11.4.tgz`）；本地 Windows 构建的 tgz/zip 因 zlib 压缩实现不同，字节数/SHA256 略有差异（见 `docs/v0.11.1-changes.md` §10）；`v0.11.1-dev` 为预发布 tag，不更新 MGU Store `catalog`。

## 0.11.0 · 导航态 HUD 导航图标、中控视觉车道与仪表盘底部 ETA

> 预发布 tag `v0.11.0-dev`（`dev` 分支，GitHub prerelease，**不进入 MGU Store catalog**；正式发布前请以实车验证清单为准）。

- **范围**：仅实现**导航态**（非导航一律隐藏、不抓帧）；HUD / 底部 ETA 默认关闭，升级不改变原厂显示。新增 3 个服务：`carwith-hud.service`（`target hud`，120 ms 轮询、2 次确认、claim、`/run/carwith/hud.json` v2，无 ETA 字段）、`carwith-vision.service`（Python 标准库，`winston-grabber` 共享抓帧 1 次/2 s，车道 + ETA OCR，`lanes.json`/`vision.json`）、`carwith-cluster-eta.service`（`target panel` z=22，`(470,etaClusterY,400,40)` C1 槽位，`cluster-eta.json`）；`component.json` 新增 3 个 unit。
- **HUD 图标与布局**：v5 简洁图标 19 个 kind（17 金值卡 + `fork_left`/`ramp_left` 镜像），4 令牌配色，48/84/96/128 px 尺寸档，`unknown` 支持 L0（`nav-icon.png|jpg` 新鲜 ≥64×64）/L1 `?` 兜底；全高 F-C（主 96 + 副 48 去橙单色 + `随后 {动作} {距离}`）、半屏 S-B（header + 主 84 + 5 格车道）、L2/L3 降级；阶段机 `T=18 s, MIN=300 m, MAX=800 m, 回退 500 m, 滞回 50 m, 2 样本/dwell 150 ms`；让出优先级 `disabled → 隔离/尺寸 → nav 未确认 → other_app_claim/stock_guidance/stock_popup/panel_fallback/status_unavailable → target 暂态 → SHOW`。
- **车道视觉**：仅 S1（全屏导航）/ S3（非全屏导航）展示；ROI `laneFullCard`/`laneFullCardFallback`/`laneSplitTopCenter`/`laneSplitTopWide`；底图深/亮/彩色卡分类，相对亮度高亮；`info="LABEL"`（`未划线`）文字格合法不拒整条；接受条件 `version=2, active, displayable, !stale, state∈{S1,S3}, navActive, rejectReason="", displayReason="nav_lane", age≤3000ms`；失败/低置信/开关关闭切 L2 隐藏；`lanes.json` 的 `mapContext=null`、`profile="nav-only"`；抓帧失败退避 3/10/30/60 s。
- **底部 ETA**：26 字符模板（`0-9 . : <` + 13 汉字，16×24 由 Noto 字体图集离线生成，`tools/eta_templates_build.py --check` 校验 hash），F-full / F-split 两版式 ROI，**5 重校验**（present/format/range/continuity/cross）全通过才 active；`etaText` = `{t}分钟 · {d}公里 · {HH:MM}到达`；失败字段全 null 且整层隐藏（不画 `--`）；`etaShowEstimate` 估算样式仅单测覆盖（OCR 恒 `estimate=false`）；导航结束立即隐藏；`tools/eta_templates_calib.py` 可生成本车字模覆盖 `/var/opt/carwith/eta-templates.json`。
- **底部 ETA 视觉（v0.11.0 原貌）**：`v0.11.0-dev` 发布时底部 ETA 为 v4 旧样式（26px 主读数 + `·` 分隔 + 24px 橙到达时刻 + 20px 图标 + 旗帜最左）；v6 对齐 xView 改版在后续预发布 `v0.11.1-dev` 交付，完整说明见下方 `## 0.11.1` 段与 `docs/v0.11.1-changes.md`。
- **配置与 UI**：`netd/config.py`、`payload/config-default.json`、`ui_service.py`、OAP 显示页同步 7 个新 display 键：`hud=false`、`hudProfile="auto"`、`hudShowLanes=true`、`hudGoalHint=true`、`etaOnCluster=false`、`etaShowEstimate=false`、`etaClusterY=668`（600..690）；`etaY` 仍被丢弃不复用；UI 仅新增 5 个布尔开关（HUD 导航 / HUD 车道 / 目标预告 / 底部 ETA / ETA 估算），`hudProfile`/`etaClusterY` 走配置文件；可选本地覆盖 `hud-maneuver-map.json`（`modifierCode→kind`，默认 `codes` 空）、`hud-tuning.json`、`vision-config.json`、`eta-templates.json`。
- **诊断**：调试 Web `/api/debug` 与 `/api/bundle` 新增 `hud.json`/`lanes.json`/`eta.json`/`vision.json`/`cluster-eta.json`（不含原始抓帧与 OCR 模板）；`collect_diag.py` 诊断包同步新增并更新 README 说明；未修改 `cluster_media.js`、`cluster_render_client.js`、`payload/navd/*`、`vehicle_bridge.js`、`install.js`、`tools/build-release.py`、`tools/run-checks.py`。
- **测试/文档**：新增 Node `hud-icons`/`hud-layout`/`hud-stage`/`hud-yield`/`hud-render`/`hud-service`/`cluster-eta` 与 Python `test_vision_lanes`/`test_vision_service`/`test_eta_ocr`/`test_eta_contract` 及 7 个 `tests/fixtures/hud/*.json`；更新 `app-ui-model`/`app-ui-runtime`/`test_app_ui_build`/`test_netd_core`/`test_ui_service`/`test_diag`/`test_receiver_build`（版本 `0.11.0`）；新增 `docs/v0.11.0-changes.md`、`docs/v0.11.0-vehicle-verify.md`、`docs/hud-implementation-notes.md`、设计稿规划（`hud-design-plan.md`、`hud-design-plan-v3.md`、`hud-design-*.svg`）与离线预览 PNG/设计稿 PNG；`python tools/run-checks.py` 通过（164 Python + 15 Node 测试）。
- **已知限制/待实车**：仅导航态（非导航 L-lane / 半屏 L-laneh / `reserved.oemSpeedCluster` 未实现）；HUD 通道/安全盒/半屏、`status.txt` 格式、claim 权限、视觉 ROI 与抓帧权限、C1 槽位遮挡、panel 双客户端共存、本车字体 OCR 匹配度均待实车确认（见 `docs/v0.11.0-vehicle-verify.md`）；新 7 个 display 键旧版 netd 会拒绝，升级/回退必须整套组件统一版本。
- **构建产物（Release 资产）**：`carwith-receiver@0.11.0.tgz`（8,974,454 字节，SHA256 `b5fa232e82b102e90d776bbdc5c5baf8216241c22840d470e2b36a434ff8f7f0`）、`carwith_projection@0.11.0.tgz`（49,583 字节，SHA256 `1b393a1614cdda31b27dccaef72884761c74168667daae3610bad650e921cc05`）、测试 U 盘包 `carwith-mgu-usb-0.11.0.zip`（10,199,688 字节，SHA256 `6968482964f75b952ebcdda9b1177dfd2fc7eb80a85d684b9b10f0346e2523cc`，含 `cluster-render@0.11.4.tgz`）；本地 Windows 构建的 tgz/zip 因 zlib 压缩实现不同，字节数/SHA256 略有差异（见 `docs/v0.11.0-changes.md` §9）。

## 0.10.7 · 首次开机无声修复：唯一蓝牙行放行、识别 CarLife 原生路由、诊断补强

- **首次开机无声根因**：实车日志显示 HMI 菜单行 `蓝牙音频`、BT 设备 `friendlyName=5555`、会话名 `xiaomi23116pn5bc` 互不匹配，且 Wi-Fi CarWith 会话的 BT 设备无 `CARLIFE`/`50` 角色，导致 `uniqueCarlife()`/`target()` 永远拒绝、`desiredEntryId=""`，v0.10.6 的 verify/reselect/yielded/flowing 全部未触发；同时该车可听路径是 CarLife 原生路由（手动切源触发 `music_status(channel,1)` 后 `announced→route=4`，`audioForwarded` 才开始增长），并非选蓝牙行。
- **自动切源**：`target()` 在单 BT 行 + 单已连接 BT 设备 + 无其他投屏 + `uniqueRowFallback!==false` 时即使名称不匹配、无 CARLIFE 角色也放行（`nameMatch`/CARLIFE 仅附加确认）；非 manual `select()` 要求 `focusReports>=1 || nativeMusic` 才切源；`targetReason()` 对通用标签（`蓝牙音频`/`bluetooth audio`）标注 `label=generic`；`uniqueRowFallback:false` 恢复严格名称匹配。
- **原生路由接管**：`mediasource.js` 计算 `forwardedGrowing`（改用 `audioForwarded` 近 5s 增长，记录 `lastForwarded/lastForwardedAt`）与 `session.bridgeActive = musicAnnounced && routeState===4 && forwardedGrowing`；`verify()` 检测到 `bridgeActive` 即置 `sourceDone=true` 并记录一次 `native CarLife route active; stop reselecting`，不再判抢源/用户手动；`attempt()` 在 `bridgeActive && targetReason==='btRows=0'` 时暂停重试（只记录一次 `btRows=0 while CarLife route active; pausing source retries`），条件失效自动恢复。
- **announce/快照**：`nativeMusic` 改用 `bridge.musicAnnounced===true`（不再要求 route=4）；`selectedEntryId` 在 `target()` 前记录；快照新增 `menuSummary`（最多 24 条）、`devicesSummary`（最多 8 条）、`bridgeActive/routeState`、音频/桥接字段与 `previousSessions`（最近 4 个已结束会话，写入 `mediasource.json`）。
- **诊断**：`ui_service.py::make_bundle()` 复用 `collect_diag.py` 命令定义新增 `commands/journal-mediasource.txt`（`-b 0 --since <会话前120s>`，缺 `startedAt` 用 `-800s`）、`systemctl-mediasource.txt`、`systemctl-show-mediasource.txt`（`-p ActiveState,...`），并加入 `knob.json`、`media-config.json`、脱敏 `config.json`、`trace.log` 尾部（64 KiB）；`default_logs_provider` 优先 `--since` 并过滤旧日期 `carwith-ui.log`；`collect_diag.py` 同步新增 `media-config.json`/`knob.json` 与命令参数。
- **Bridge 诊断字段**：`factory-bridge.c` 状态 JSON 新增 `musicOemRouteState`（始终输出 OEM 源状态，安全返回 -1）、`musicRouteOwned`、`pendingMusicActive`、`pendingMusicFormat`、`musicSourceAvailable`；`stop_wireless_music()` 记录停止前后 OEM 源状态；重新生成 `payload/display/factory-bridge.so`（导出符号一致，GLIBC 需求 ≤2.17）。
- **测试/文档**：更新/新增 Node `media-source` 与 Python `test_ui_service`/`test_diag`/`test_receiver_build` 断言；新增 `docs/v0.10.7-changes.md`；版本号更新为 `0.10.7`。
- **U盘离线包**：`carwith-mgu-usb-0.10.7.zip`（10,124,860 字节，SHA256 `5dc3353f7e1fefa852bd766aab6823e5d4cf3a781b84cf7de4be95785b193267`），包含 `carwith-receiver@0.10.7.tgz`、`carwith_projection@0.10.7.tgz`、`cluster-render@0.11.4.tgz`。

## 0.10.6 · 删除顶部 ETA、xView 固定顶部并支持旋钮调节、修复连接后无声

- **删除顶部 ETA 区（A）**：移除 `cluster_media.js` 的 ETA 绘制/数据/轮询与 `layer.eta`，`ui_service.py` 删除 `eta-y`，`netd/config.py` 删除 `etaY` 并在 `_normalize_legacy_display()` 中丢弃旧键（否则老配置会因未知键导致 `carwith-netd` 启动失败）；`config-default.json` 同步。`--nav` 仅为兼容老 unit 保留，`units/carwith-cluster.service` 不再传 `--nav`，`navd`/`nav.json` 不动。
- **xView 固定仪表顶部（B）**：范围统一为 8–120、默认 22（cluster/ui/netd/ui_model 四处一致）；越界旧值（如 `xviewY:600`）回落 22，不钳到 120；`layer.top` 直接使用 `display.xviewY`，`applyDisplay()` 与 120ms 轮询同步 y；`netd` 对非法 `xviewY` 直接丢弃用默认。
- **iDrive 旋钮调整（C）**：`vehicle_manifest.json` 订阅 `FrontCCU.statusRotaryEncoderState`，`vehicle_bridge.js` 按 cockpit_menu 的 16 位计数解码并写入 `/run/carwith/knob.json`（`seq/at/op/delta/dir/pressed/available/events[16]`，`KNOB_INVERT` 可翻转，空包只更新基准，失败写 `available:false`）。`ui_service.py` 新增 `xview-adjust {on}`：进入 10s 会话/600ms 按压保护，100ms 守护线程按 seq 消费旋转（±8、8–120、10Hz 落盘），按压或超时退出并 flush，`status.display` 增加 `adjusting/adjustLimit`。OAP 显示页 `xView 垂直位置` 改为旋钮模式开关、`xView 精确输入` 走系统键盘；调整期间状态轮询降到 300ms，离开页面自动关闭。
- **音频修复（D）**：`carlife_media_source.js` 新增源校验状态机：每 3s 校验 `menu.selectedEntryId`，桥接/投屏抢源时按 `[3000,8000,20000]` 退避重选（每会话最多 3 次），用户手动换源则永久让步；`nativeMusic` 上升沿记录 `announceAt` 并在 1200ms 内不选源；`mediasource.js` 用 `bridge.audioPackets` 近 5s 增长计算 `flowing`，不流动时只更新快照；目标匹配放宽到 `entry.name → friendlyName → session.name → ≥6 字符 token`，唯一设备带 CARLIFE(50) 角色时允许无名称匹配；删除 btPeer 死代码与 `originalSource` 自锁，`manual()` 不再预置 `sourceDone`，`focusReports<2` 放宽为 `<1`；新增 `/run/carwith/mediasource.json` 快照与 `/var/opt/carwith/media-config.json` 运行时开关。
- **测试/文档**：更新 cluster-service/cluster-media/app-ui-model/app-ui-runtime/media-source、`test_ui_service`、`test_netd_core`（含 `{"display":{"etaY":22,"xviewY":600}}` → 22 迁移断言）、`test_app_ui_build`、`test_receiver_build`、`test_diag`；新增 `docs/v0.10.6-changes.md`；版本号更新为 `0.10.6`。旋钮字段与音频重选阈值需实车确认。

## 0.10.5 · 修复 navd 图标字节崩溃、增加协议调试数据、确认车道/ETA 视觉数据来源

- **修复 `navd` 崩溃与 `nav.json` 停止更新**：`0x10030` 携带 PNG/JPEG `turnIconData` 字节，旧代码把 bytes 放入 `state["junctionImage"]` 导致 `json.dumps` 抛 `TypeError: Object of type bytes is not JSON serializable`，每次导航更新都失败。现 `junctionImage` 只保存 JSON 安全的 `{mime, bytes}` 元数据，原始图标写入 `/run/carwith/nav-icon.png|jpg`（停止/过期/切换时清理），`navd` 增加 bytes 兜底；`cluster_media.js` 增加 `nav.json` 时间戳 7 秒新鲜度兜底，避免旧文件让布局卡在导航状态。
- **协议调试增强**：`transportd` 新增 `/run/carwith/protocol.json`，按服务汇总计数、长度范围、最近一次 JSON 安全 protobuf 字段摘要（字段名/wire/varint/文本/二进制长度/MIME/hex 预览/嵌套）及 `0x10026`/`0x10030` 语义字段；保留最近 32 条非噪声控制帧样本；媒体 0x10035/0x10036 仅计数省略大包；新增 `GET /api/protocol`、`/api/debug` 的 `files.protocol`、调试 Web “协议调试 JSON”按钮；调试数据包与诊断包新增 `protocol.json` 和 `nav-icon.*`。
- **车道选择数据确认**：Cockpit+ 的 CarWith 全屏导航车道选择并非来自 CarLife `0x10030`，而是通过 `/usr/bin/winston-grabber -s center -n 1` 抓取中控画面后用 `vision_core` 提取车道 cutout 与结构化 `lanes`（高亮/方向枚举/位置）；CarLife 0x10030 只有 action、nextTurn、路段总长、到下一动作距离、路名、转向图标字节。
- **ETA 视频识别评估**：CarWith 0x10030 无全程 ETA，保留“下一动作距离 + 车速估算 + 失败清理”；如后续需要真实全程 ETA，可复用中控抓帧路径做低频离线 OCR/数字模板识别，需按真实 CarWith 全屏导航标定 ROI 与置信度回退（尚未实现）。
- 测试：新增 `test_protocol_debug.py`，更新 `test_nav_state.py`、`test_navd.py`、`test_ui_service.py`、`test_diag.py`、`test_transport_manual.py`、`cluster-service.test.js`；89 Python + 8 Node。
- 文档：新增 `docs/v0.10.5-changes.md`；开发预发布 tag `v0.10.5-dev`。
- U盘离线包：`carwith-mgu-usb-0.10.5.zip`（10,114,308 字节，SHA256 `8758b67e0be76c692d5a032b7e5d4d50ce3dad5aaa086a3b12a34d2931ae8bc2`），包含 `carwith-receiver@0.10.5.tgz`、`carwith_projection@0.10.5.tgz`、`cluster-render@0.11.4.tgz`。

## 0.10.4 · 字体可读性、顶部 ETA 回退与导航布局、媒体大括号背景、重启诊断

- **字体可读性**：v0.10.3 的 GBK 字体图集误用 Noto Sans SC 变量字体默认 Thin (100) 实例，实车文字变细；生成脚本改为默认 Medium (500) 并记录 `weight`，重新生成 21,914 字形图集；xView 主读数/单位 28/14→32/16px，ETA 主读数/单位 22/14→26/16px。
- **顶部 ETA 不显示根因与修复**：调试包 `nav.json` 的全程剩余字段均为 null；CarWith `0x10030` 实际只有当前路段 `totalDistance=4` 与 `remainDistance=5`，无全程时间/ETA。`nav_state.py` 正确解析字段 4/5，字段 6 兼容图标 bytes 与旧协议 time；`action=3` 清理导航；`formatEtaData()` 优先全程字段，缺失时用下一路口距离 + 实车车速估算 ETA/剩余分钟。
- **导航状态驱动布局**：非导航时 xView 在顶部 `(720,22)` 且不显示 ETA；导航中 xView 回到底部 `(720,xviewY)`，顶部 `(720,etaY)` 显示 ETA；保留统一 `扩展区` 开关与两个垂直位置微调。
- **媒体背景**：移除全屏模糊，改为清晰封面按原厂中央大括号/透镜轮廓裁切，四周 46px 羽化并压暗，叠加暖/冷微光。
- **偶发车机重启诊断**：两个调试包显示服务 PID 与会话在 04:09:23–04:11:25 之间更换，但现有 300 行服务日志无 OOM/看门狗/崩溃记录，无法定因；调试包与诊断包新增 `system.json`（上电/上次启动 warning、内核告警、failed units、uptime/meminfo）以便下次定位。
- **测试/文档**：`python tools/run-checks.py` 通过（85 Python + 8 Node）；新增 `docs/v0.10.4-changes.md`，更新 README/设计 SVG/预览图与版本号 `0.10.4`；Release workflow 对 `v*-dev` tag 自动 prerelease 且跳过 Store catalog 更新。
- **U盘离线包**：`carwith-mgu-usb-0.10.4.zip`（10,111,272 字节，SHA256 `dc5b50d987a1dfe1b2a0022812c39422c744eb9da5891691f936ff095fd03349`），包含 `carwith-receiver@0.10.4.tgz`、`carwith_projection@0.10.4.tgz`、`cluster-render@0.11.4.tgz`。

## 0.10.3 · 应用启动优化、GBK 字体、统一扩展区、底部 xView、顶部导航 ETA

- **应用启动与界面优化**：启动时并行加载入口与主页面资源、`rhmi.flush()` 等待上限 1500ms；并发 `openEntryState` 重试合并为单循环（150/300/500/800/1200/1600ms）；只渲染主页面与当前可见页面，子页打开时才渲染，减少启动卡顿与 HMI 写入。
- **字体图集扩展**：字符集由 GB2312 扩展为完整 GBK（21,914 字形），并补充常用粤语 Ext-A 字符与符号，修复繁体/粤语/常见生僻字显示为 `?` 的问题；图集 gzip 约 7.4MB。
- **封面阴影**：5 层叠加黑色阴影改为两层柔和低不透明度冷色阴影，根据背景平均亮度自动调节强度（亮背景降低约 58%），浅色封面背景不再发黑。
- **显示设置统一扩展区**：应用“显示设置”将 `顶部 xView` 与 `BC 功能卡` 合并为统一开关 `扩展区`，直接控制 `panel` target；关闭扩展区时同步隐藏顶部 xView、ETA 与 BC 卡片，释放 `panel 0x203`，约 3 秒后恢复原厂 `0x200` BC 卡片。配置为 `display: { media, panel, xviewY, etaY }`，旧 `display.top`/`display.bc` 自动兼容。
- **底部中央 xView（方案 B）**：改为 `<细线海拔图标> 45 m | <细线指南针> 南 184°` 极简单行样式，28px 主读数、14px 蓝灰单位、渐隐细分隔线、Comfort 橙指针；默认 `480×78 @ 720,600`，新增应用控制项 `xView 垂直位置`（默认 600，可调 520–642）。
- **顶部导航 ETA**：新增 `<细线旗帜> 12.4 km  <细线时钟> 14:35  80 min` 顺层，主读数 22px、单位/剩余时长 14px 蓝灰、无竖线；数据来自 `nav.json` 的 `remainingDistanceMeters`/`remainingTimeSeconds`/`etaEpochSeconds`，导航未激活或缺少数据时整层隐藏；默认 `480×78 @ 720,22`，新增应用控制项 `ETA 垂直位置`（默认 22，可调 8–120）。
- **测试/文档**：`test_netd_core.py`、`test_ui_service.py`、`test_app_ui_build.py`、`test_receiver_build.py` 与应用/cluster Node 测试同步更新；`python tools/run-checks.py` 通过（85 Python + 8 Node）；新增 `docs/v0.10.3-changes.md`；版本号更新为 `0.10.3`。
- **U盘离线包**：`carwith-mgu-usb-0.10.3.zip`（8,929,203 字节，SHA256 `b4e2b15fdabf42ed43bc0afb1c67c7370980237d9294a6467bb3108c7378ab1c`），包含 `carwith-receiver@0.10.3.tgz`、`carwith_projection@0.10.3.tgz`、`cluster-render@0.11.4.tgz`。

## 0.10.2 · 修复 CarWith/CarLife 无法连接（配置校验拒绝 `display`）

- **根因**：调试包 `carwith-debug-20261229-060632.tgz` 显示 `carwith-netd`、`carwith-transport` 启动时持续报 `unknown config key: display` 并退出，systemd 重试进入 `Start request repeated too quickly`，连接链路完全未启动（上行 Wi-Fi 已在线）。`v0.10.0` 应用“显示设置”页会把 `display` 段写入 `/var/opt/carwith/config.json`，但 Python 配置校验 `payload/netd/config.py` 的 `DEFAULT_CONFIG` 无 `display` 字段，`_merge()` 严格拒绝未知 key；用户只要点过任意显示开关（含关闭再打开）即触发，`v0.10.1` 升级迁移保留该字段，因此重启后同样失败。此前怀疑的 `mode auto/direct → phone_hotspot`、`direct.enabled=false` 迁移不是本次原因。
- **修复**：`netd/config.py` 的 `DEFAULT_CONFIG` 新增 `display: {media: true, top: true, bc: true}`，`validate_config()` 校验 `display` 为对象且 `media/top/bc` 为布尔值（未知子键仍拒绝）；`payload/config-default.json` 同步默认值。已有 `config.json` 无需手动删字段，升级修复版即可恢复连接。
- **测试/文档**：新增 `test_netd_core.py` 显示配置接受/拒绝用例；`test_receiver_build.py` 迁移用例增加保留 `display` 的配置可通过 `validate_config()` 的回归断言；新增 `docs/v0.10.2-fixes.md`；`python tools/run-checks.py` 通过（84 Python + 8 Node）；版本号更新为 `0.10.2`。
- **U盘离线包**：`carwith-mgu-usb-0.10.2.zip`（4,083,907 字节，SHA256 `8f364efee5f5e210ff2e86954a3dc1710eb3b7ba4bc17037c19465c5af5d0224`），包含 `carwith-receiver@0.10.2.tgz`、`carwith_projection@0.10.2.tgz`、`cluster-render@0.11.4.tgz`。

## 0.10.1 · 修复切歌时封面/背景滞后一首歌

- **根因**：调试包 `carwith-debug-20261228-141136.tgz` 显示 CarLife 切歌时 `0x10035` 元数据记录可能仍带上一首封面，新封面随后通过额外的 `0x10035` 歌词行记录携带；`MediaTracker.observe()` 原先对歌词行记录只更新歌词并直接返回，忽略其中的封面字段，导致封面一直滞后到下一首歌才更新。
- **修复**：`transport/media_state.py` 的 `0x10035` 歌词行分支同时调用 `_apply_cover(info)`，封面 sha 变化时立即更新状态并附带 `coverBytes` 下发；歌词行无新封面/重复歌词不重复下发也不清空封面；歌词不变但封面变化仍触发 media 事件。新增 `test_media_state.py` 回归测试。
- **升级迁移旧配置/关闭间接手机热点唤醒**：`install.js activate` 在更新时把旧 `/var/opt/carwith/config.json` 的 `mode: auto/direct` 迁移为 `phone_hotspot`，并设置 `direct.enabled=false`、`hotspot.requireDirect=false`，保留其它自定义字段且幂等；默认配置 `config-default.json`/`netd/config.py` 同步改为 `direct.enabled=false`。避免旧版直连定时唤醒原厂蓝牙/出厂 CarLife+ 导致手机 CarWith 自动开热点。
- **文档/测试**：新增 `docs/v0.10.1-fixes.md`；`python tools/run-checks.py` 通过（83 Python + 8 Node）；版本号更新为 `0.10.1`。
- **U盘离线包**：`carwith-mgu-usb-0.10.1.zip`（4,083,804 字节，SHA256 `55ec55d9bb78322dc7dc51b7fd3d6fb3ada684721e2f2a2f51997e5c91772d8c`），包含 `carwith-receiver@0.10.1.tgz`、`carwith_projection@0.10.1.tgz`、`cluster-render@0.11.4.tgz`。

## 0.10.0 · 实车连接/音频修复、顶部 xView 图标、中央媒体与 BC 优化、应用显示开关

- **连接问题**：
  - `carwith-ui` 新增 `HotspotRecovery`：手机热点离线且 Wi-Fi 已开启、存在保存网络时，自动每 8 秒重扫、发现已保存网络后每 12 秒重连（不重复输密码）；用户手动关闭 Wi-Fi 时不打扰。应用 Wi-Fi 命令超时提高到 10 秒，修复 `wifi-enable failed: ui socket timeout`。
  - **连接后无声**：调试包显示 `carwith-mediasource` 在首次 `Bluetooth media source not ready` 后未再成功，且 `bridge.musicRouteState=4/announced` 曾短暂出现导致 `nativeMusic` 粘滞。现 `nativeMusic/paused` 不再锁存，本车 route=4 仍可能无实际 PCM，故桥接路由报告不再阻止蓝牙媒体源自动选择；重试窗口延长到 30 分钟，支持 CarWith 手机名作为菜单名匹配后备，并记录目标不满足原因；仅在菜单确认选中后置 `sourceDone`。
- **顶部卡片（xView）**：删除日期，改为 `[海拔图标] 10m  南184° [指南针图标]`；删除“海拔”文字，统一 36px 字号与同尺寸简约矢量图标（山峰+上升箭头、圆环刻度+随航向旋转指针），自动缩放居中；仅海拔/航向变化时重绘。
- **中央媒体区**：
  - 封面/背景修正：媒体缓存键加入 `media-cover.bin` 状态，封面令牌包含 sha256/文件状态/标题/歌手，切歌清空旧背景；解码失败先重试且不沿用旧封面；`media_state.py` 增加同曲补封面与换歌清封面回归测试。
  - 均衡条跟随播放：进度 2.2 秒无变化或暂停状态时冻结，播放时跳动；均衡条层高 40→56px、柱高加高并上移到标题/歌手/专辑下方分隔线附近（y=232）。
  - 歌词居中，超宽自动均衡拆成两行并带省略号收敛；删除歌词下方横线。
  - 进度条改为 6px 玻璃底轨 + 逐像素连续平滑渐变亮芯 + 柔和泛光（无圆点、无锯齿分段），时间字体 12px→16px。
  - 歌名/歌手/专辑行距加大（基线 120/172/206，分隔线 226）；背景上下羽化 20px→64px、左右 52px；封面移除所有描边/高光弧，仅保留多层阴影。
- **BC 卡片**：三页字号整体放大；BC1 上方俯视车辆/胎压图放大到 112×224、轮胎条同步加大，下方标签与数值间距收紧并压缩底部高度（分隔线 y=250）；`蓄电池` 电压/电量上下垂直两行，数值白色粗体、`V`/`%` 独立小号灰蓝单位（参照其他温度数值样式），两行中心与水温/机油/变速箱数值中心水平对齐；BC2 `行程里程` 与 `总里程` 位置互换；`vehicle_bridge.js` 默认刷新 500ms→200ms、`cluster_media.js` 轮询 250ms→120ms；G-force 仪表半径 60→78、圆心调整到 (196,122) 并外移纵/横向 G 数值，`Max G` 胶囊移至仪表上方并留间距；删除底部页点并调整内容位置；涡轮压力按 `displayBoostPressure × 0.01 bar` 修正（raw 110 → 1.10 bar）。
- **OAP 应用**：新增第 5 页“显示设置”，独立开关中央媒体区/顶部 xView/BC 功能卡；设置写入 `config.json.display` 并镜像 `/run/carwith/display.json`，`carwith-cluster.service` 增加 `--display-settings` 参数即时隐藏/恢复对应原厂区域。`carwith-ui` 传输快照补 `connected/bridge`、`online` 兼容 wifi.link；应用初始化/入口打开即刷新状态（不再依赖 visible 事件），修复界面停在“未连接”；隐藏页面不再更新二维码，消除 `INVALID_MODELID` 日志；Wi-Fi/调试命令超时提升到 10s（大于 `carwith-ui` 8s 转发超时）；全部页面隐藏时释放二维码资源与临时文件。
- **测试/文档/设计图**：更新 Node/Python 测试并新增显示开关、热点恢复、封面绑定等用例；新增 `docs/v0.10.0-fixes.md`，同步 README/进度/计划/版本号 `0.10.0`；同步生成实际渲染设计图 `docs/top-bar-xview-design.png`、`docs/media-v0.10-design.png`、`docs/bc-v0.10-cards-design.png` 与整体预览 `docs/cluster-v0.10-preview.png`；`python tools/run-checks.py` 通过（82 Python + 8 Node）。
- **U盘离线包**：`carwith-mgu-usb-0.10.0.zip`（4,083,100 字节，SHA256 `fa77e26c4a22594324757daea2d578d747e7918a8ecbddcf5f2d51d3a29dc741`），包含 `carwith-receiver@0.10.0.tgz`、`carwith_projection@0.10.0.tgz`、`cluster-render@0.11.4.tgz`。

## 0.9.4 · 顶部去分隔点、指南针改为文字方向与度数（如 西北 293°）

- **顶部日期与海拔之间不再使用点连接**：`renderTopCard` 去掉 `·` 分隔点，三段信息仅用空格分隔并整体居中：`12月28日 周一  海拔 45 m  西北 293°`；日期、海拔、方向统一 26px 白色同字体（30px 时三段总宽约 488px 超出 480px，26px 约 423px 留白均衡）。
- **指南针改为文字方向 + 度数**：新增 `compassLabel`，按 45° 八方位输出 `北/东北/东/东南/南/西南/西/西北` 与整数度数（如 293° → `西北 293°`），无数据 `方向 --`。
- **航向数据来源**：`vehicle_bridge.js` 新增 `decodeGpsHeading` 解析 `GPSData.GPSPositionExtendedCAN.statusHeadingGPSCAN`（`360 - raw × 1.40625` 取整，255 无效），后备 `Positioning.currentLocation.heading`；`vehicle.json` 新增 `headingDeg/headingSource/headingAt`；GPS 航向 10 秒内优先；顶部仅在日期/海拔/航向整数变化时重绘。
- **取消图标方案**：v0.9.3 的 `docs/compass-icon-design.png` 图标方案被文字方案取代并移除，新增实际顶部效果预览 `docs/top-bar-compass.png` 与 [`docs/v0.9.4-fixes.md`](docs/v0.9.4-fixes.md)。
- 测试：更新 `cluster-media.test.js`（`compassLabel` 边界、海拔/航向变化重绘）、`cluster-service.test.js`（航向变化刷新顶部图层且同值不重复重绘）、`vehicle-bridge.test.js`/`vehicle-service.test.js`（GPS 航向解码/后备/优先级/端到端输出）；`python tools/run-checks.py` 通过（78 Python + 8 Node）。
- U盘离线包：`carwith-mgu-usb-0.9.4.zip`（4,077,005 字节，SHA256 `b75439fd507eb4431cc68e6019b9caaf3879167d2d0b80ca7d9d6c040a314a75`），已从 GitHub Release 下载校验并确认包含 `carwith-receiver@0.9.4.tgz`、`carwith_projection@0.9.4.tgz`、`cluster-render@0.11.4.tgz`。

## 0.9.3 · 中央媒体实现方案 C（极简玻璃无圆点）、顶部海拔与日期同字体、指南针图标设计

- **中央媒体按方案 C 实现**：封面改为深色半透明底座 + 多层柔和投影 + 1px 极细白色玻璃描边 + 内侧深色缝线 + 左上椭圆高光弧；进度条改为 4px 超细深色玻璃胶囊底轨 + 纯白→浅冰灰蓝渐变填充，删除亮青渐变、脉冲光环与圆点滑块；时间标签改为 12px 弱化浅灰并上移贴近进度条。
- **顶部海拔字体与日期一致**：`renderTopCard` 中日期/分隔点/海拔统一 30px 字号，海拔颜色改为与日期相同的白色 `[242,246,251,255]`（分隔点略暗），居中显示 `12月28日 周一 · 海拔 45 m`。
- **顶部指南针指示图标设计图（先确认，未实现）**：新增 `docs/compass-icon-design.png`，在日期+海拔后追加 26px 简约指南针图标，提供方案 A 极简圆环指针（推荐）、方案 B 极简菱形指针、方案 C 毛玻璃圆形指南针；图标暂未改代码，确认后再实现到 `renderTopCard`。
- 文档：新增 `docs/v0.9.3-fixes.md`，同步更新 `README.md`、`docs/progress.md`、`docs/project-plan.md` 与版本号 `0.9.3`。
- 测试：更新 `tests/node/cluster-media.test.js`（方案 C 进度叠加层无脉冲/无圆点光晕、进度变化、确定性；顶部海拔样式）；`python tools/run-checks.py` 通过（78 Python + 8 Node）。
- U盘离线包：`carwith-mgu-usb-0.9.3.zip`（4,076,180 字节，SHA256 `07d2895578b710db498651a8b72b944907ea1932e8c0b16a602f1a5b883113a4`），已从 GitHub Release 下载校验。

## 0.9.2 · 自动蓝牙音频重试、顶部日期后显示海拔、中央媒体 Apple 风格极简玻璃设计图

- **热点自动连接后没有声音（自动切换蓝牙音频失败）**：实车日志 `carwith-mediasource` 的 `get:menu()` 在 1400 ms 超时后不再重试（`bridgeUpdates` 不变时不会再次 `observe`），导致自动切换未执行。现延长 `menu`/`deviceList` 读取超时至 3500 ms、`selectMenuEntry` 至 3000 ms、代理可用性等待至 8000 ms；`mediasource.js` 每 800 ms 调用 `media.retry()`，在 45 秒窗口内按 1800 ms 退避重试，直到选中蓝牙音频/原生 CarLife 音乐路由接管；未确认选中前不置 `sourceDone`，并记录失败或等待原因日志；新增超时后重试成功的单元测试。
- **顶部日期后增加海拔显示（xView / GPS 高度）**：`vehicle_bridge.js` 订阅 `de.bmw.infotainment.GPSData.GPSPositionExtendedCAN.statusHeightGPSCAN`（`raw - 32768` 米，`65535` 无效），并以后备 `de.bmw.infotainment.navigation.positioning.Positioning.currentLocation.height.rawLengthMeter`（`Main_Instance`）；`vehicle.json` 新增 `altitudeM`、`altitudeSource`、`altitudeAt`；`vehicle_manifest.json` 增加对应接口；`renderTopCard` 在日期后显示 `· 海拔 45 m`（缺失显示 `海拔 --`），仅在日期/海拔变化时重绘顶部图层；移除无封面占位音符字符。
- **中央媒体 Apple 风格极简玻璃质感设计图（待确认后实现）**：新增 `docs/media-apple-glass-design.png`，基于实车媒体画面（「面具 · 许廷铿」）给出当前对照与三种方案：A 极简玻璃（窄玻璃描边 + 左上高光弧；6px 深色玻璃胶囊 + 冰白渐变 + 小毛玻璃圆点，推荐）、B 通透玻璃板（8px 磨砂玻璃底板；10px 玻璃轨道）、C 克制无圆点（1px 极细玻璃边；4px 超细进度条无圆点）；同时预览顶部日期+海拔样式。进度条与封面绘制代码暂未修改，确认方案后再实现。
- 文档：新增 `docs/v0.9.2-fixes.md`，同步更新 `README.md`、`docs/progress.md`、`docs/project-plan.md` 与版本号 `0.9.2`。
- 测试：`python tools/run-checks.py` 通过（78 Python + 8 Node；包含音频重试、海拔解码/渲染/服务测试）。
- U盘离线包：`carwith-mgu-usb-0.9.2.zip`（4,075,795 字节，SHA256 `71c1379d412760efcb32b652e1cbb696fd6b1669baf25fa6e0df6896637f03ee`），已从 GitHub Release 下载校验并确认包含 `carwith-receiver@0.9.2.tgz`、`carwith_projection@0.9.2.tgz`、`cluster-render@0.11.4.tgz`。

## 0.9.1 · 实车调试包修复：应用界面/蓄电池/变速箱温度、移除天气与在线歌词、单行歌词、去掉音符

- **CarWith Bridge 应用界面仍打不开（根因）**：`application.xml` 把 `text` 类型组件写成了 `<component type="text">`，而 ID7 HMI 组件类型只有 `title`/`button`/`label`；`uiDescription.json` 对应类型却是 `label`，两者不一致导致 HMI 无法打开入口状态。`build.py` 现在把 `text`/`picture` 统一生成为 `type="label"`，并重新生成 `src/wireless.xml`；测试断言 `application.xml` 不再出现 `type="text"`/`type="picture"`。
- **应用诊断日志**：`projection-app` 把启动/异常日志追加写入自身 OAP 数据目录 `oap_<uid>/data/carwith-ui.log`（>128KB 轮转）；`carwith-ui` 的 `/api/logs` 与 `carwith-debug-*.tgz` 自动合并最近应用日志并附带 `carwith-ui.log`，即使应用界面仍打不开也能从调试页直接看到应用启动报错。
- **蓄电池电压、变速箱温度无法获取（根因）**：调试包 `vehicle.json.udsError` 为 `getSomeip is not a function`，`tasu_diag.createTasu` 期望 `hooks.someip` 是函数，但 `vehicle_bridge.js` 传入了 someip 模块对象。`createTasu` 现在同时接受模块对象或返回模块的函数；修复后 DME `F442`（12V 电压）、DME 燃油流量（瞬时油耗）与 EGS `6000/DA12`（变速箱油温）的只读 TASU/UDS 轮询可正常初始化。
- **单位解码适配实车字段**：调试包 `unitsRaw` 显示 P18 实际使用 `unitOfMeasurementSpeedometerDigital`（`KILOMETER`/`MILE`）、`unitOfMeasurementMileage`、`unitOfMeasurementConsumption`（`L_S_100KM`）、`statusUnitOfMeasurementConsumptionBC`（`VERBRAUCH_IN_L_S_100KM`/`...MPG_US`）、`unitOfMeasurementPowerSportMode`（`KW`/`PS`/`HP`）、`unitOfMeasurementTorqueSportMode`（`NM`/`LB_FT`）；`units.js` 补齐这些字段与字符串枚举解析，保留原有 °C/°F、bar/psi/kPa、km/mi、L/100km / MPG US / MPG UK / km/L 换算。
- **删除天气显示**：顶部面板只显示日期（居中），不再绘制天气图标/天气文字，`carwith-cluster` 不再调用 `weather_fetch.py` 抓取天气；删除 `weather_fetch.py` 及其测试；`carwith-cluster.service` 去掉 `--weather`，调试页面/数据包不再汇总 `weather.json`；修复实车天气抓取反复 SSL 证书失败日志。
- **歌词不要联网，单行显示**：删除 `lyrics_fetch.py`、在线 LRC 拉取逻辑与相关设置（`--lyrics`/`--no-lyrics-fetch`/`--no-weather-fetch`/`--weather-config` 不再使用）；`renderMediaBase` 只在当前行高亮显示 CarLife 最新推送的一句歌词（下移居中对齐），不再显示第二行/上一句/下一句，无歌词时显示“暂无歌词”；删除 `tests/python/test_lyrics_fetch.py` 及 `nextLyricFrom` 测试。
- **中央媒体界面音乐符号**：删除封面右侧两个静态漂浮音符 `♪`/`♫`。
- **封面边框高级感设计图（待确认后实现）**：新增 `docs/cover-frame-design.png`，基于实车封面给出四组对比：当前平涂描边、方案 A 磨砂玻璃细边、方案 B 金属倒角（石墨→银灰渐变）、方案 C 双层悬浮玻璃；图形边框暂未改代码，确认方案后再实现。
- 测试：更新 `test_app_ui_build.py`（label 类型）、`test_receiver_build.py`（0.9.1、天气/歌词脚本已移除）、`test_ui_service.py`（调试汇总/数据包不再含天气）、`cluster-media.test.js`（单行歌词、无天气日期卡片、无音符）、`units.test.js`（P18 实际单位字符串）、`vehicle-bridge.test.js`（TASU 模块对象）；删除 `test_weather_fetch.py`/`test_lyrics_fetch.py`；`python tools/run-checks.py` 通过（78 Python + 8 Node）。
- U盘离线包：`carwith-mgu-usb-0.9.1.zip`（4,074,060 字节，SHA256 `cf9c51c051b1ef67e9b9e51bb887ddfe73a2bc34f66bda27774ef4122fdec8db`），已从 GitHub Release 下载校验并确认包含 `carwith-receiver@0.9.1.tgz`、`carwith_projection@0.9.1.tgz`、`cluster-render@0.11.4.tgz`。

## 0.9.0 · 多功能 BC 三页重构：车辆状态 / 油耗里程 / 性能数据 + 单位跟随车机设置

- **三页 BC 卡片**：方向盘左侧 BC 按键短按按 `BC1 → BC2 → BC3 → BC1` 循环切换（3 个页点），仍然取消自动切页；三页全部静态、无动态光效，仅数据/页面变化时重绘。
- **BC1 车辆状态**：使用 cockpit（idrive7-cockpit-plus）的 `car_schematic.js` 预烘焙俯视车辆图形，胎压/胎温文本块与对应前/后轴轮胎条垂直对齐；底部四列为 `蓄电池`（`12.4V / 77%`，电压与电量同字号同为白色，斜杠分隔）、`水温`、`机油`、`变速箱`（仅温度值，无“正常”小字）。新增 `CDS.statusEngineTemperature.temperatureEngineDrive` 水温实时输出；12V 电压来自 TASU/UDS，电量来自 `CDS.statusBattery2`，变速箱油温来自 EGS UDS/BasicDataSet。
- **BC2 油耗里程**：改为 2×2 布局——`总里程`（`KombiIF.statusRangeTankStatus.mileageKilometre`）、`行程里程`（`KombiIF.statusBordcomputerTravelData.wayPassed`）、`瞬时油耗`（DME 燃油流量 + 车速，UDS/TASU）、`行程平均油耗`（`KombiIF.statusBordcomputerAverage`），带进度条；删除小字副标题。
- **BC3 性能数据**：圆形 G-force 仪表（使用 `CDS2.statusLongitudinalAccelerationMassCenter` / `statusLateralAccelerationMassCenter` 换算为 g，带轨迹点和当前点）；左侧/右侧显示 `纵向 G`、`横向 G` 数值（无单位）；仪表下方胶囊显示 `Max G 0.62`（根据车机实时 G 计算的最近 60 秒滚动最大值 `maxG`，窗口 `gWindowMs=60000`）；底部三列为 `功率`、`扭矩`、`涡轮压力`（`FES.statusSwitchDriveDynamicSport2.displayBoostPressure`）。负功率/扭矩仍钳制为 0，`torqueRawNm` 保留带符号原值。
- **单位跟随车机设置**：新增 `payload/cluster/units.js`，解码 `Vehicle.statusNewCurrentUnitsStatusExt`、`EnvironmentalInformation.UnitBN2020`、`KombiIF.statusBordcomputerAverage` 的单位字段并写入 `vehicle.json.units`；`cluster_media.js` 按单位换算并格式化全部数值：温度 `°C/°F`、压力 `bar/psi/kPa`（胎压与涡轮压力）、里程 `km/mi`、油耗 `L/100km / MPG (US) / MPG UK / km/L`、功率 `kW/PS/hp`、扭矩 `N·m/lb-ft`；未提供时默认公制，单位信号变化后自动重绘。G 值不带单位，蓄电池固定 `V`/`%`。
- **车辆数据扩展**：`vehicle.json` 新增 `odoKm`、`tripKm`、`coolantTempC`（已有字段持续输出）、`gLong`、`gLat`、`maxG`、`gWindowMs`、`boostBar`、`units`（解析后的显示单位）与 `unitsRaw`；SOME/IP manifest 新增 KombiIF 里程/行程字段与 CDS2 纵/横向加速度字段。
- **依赖/来源**：`payload/cluster/car_schematic.js` 原样复用 idrive7-cockpit-plus 的俯视车辆图（GPL-3.0-only），`units.js` 单位换算实现参考其 `units.js`；已更新 `THIRD_PARTY_NOTICES.md`。
- **设计与文档**：新增 `docs/bc-three-cards-design.png` 三页设计示意图与 `docs/v0.9.0-bc3cards.md` 实现说明；README 同步更新。
- **测试**：新增 `tests/node/units.test.js`（单位解码/换算），更新 `cluster-media.test.js`（BC1/BC2/BC3 静态、Max G、负值钳制、单位切换）、`cluster-service.test.js`（三页切换）、`vehicle-bridge.test.js`（G-force 解码、60 秒 Max G 窗口、单位解析）；`python tools/run-checks.py` 通过（86 Python + 8 Node）。
- **U盘离线包**：`carwith-mgu-usb-0.9.0.zip`。
- **已知限制**：G-force 与 Max G 依赖 `CDS2` 加速度字段在该车型/固件可用，Max G 窗口默认最近 60 秒；车机若未提供某些单位字段（如功率/扭矩）则保持 `kW`/`N·m`；仍需实车验证 BC1/2/3 数据完整性与单位切换显示。

## 0.8.3 · 实车日志修复：应用生命周期、调试入站防火墙、UDS 车辆数据、静态 BC2、背景与下一句歌词

- **CarWith Bridge 界面打不开（根因）**：`app.js` 之前自己定义了 `initializeApp()`，但 oap-sdk 24.10 不会调用它；正确的生命周期是在构造时监听 `this.on('initialized', ...)`，在回调里建立 RHMI、调用入口 `entry.init()`、`mapEntryState(entryUuid, mainState)`、`entry.setAvailability('ENABLED')`，再在 `registerActive()` 后调用 `this.initialized()`，最后打开入口 state（对 HMI 的 `INVALID_UUID` 以 800ms 间隔重试 6 次）。入口页在 `entryPointExecute` 提前到达时仍用 `_pendingOpen` 延迟打开；隐藏所有页面后上报 inactive；入口 `bookmarkable` 改为 true、入口名改为 `CARWITH_PROJECTION_ENTRY`、`oapAppSettings` 提高内存阈值到 128MB/cpuLimit 30、package.json 声明 `oap-sdk 24.10.2`。
- **调试地址 `:8787` 无法访问（根因）**：日志显示调试 API 已监听 `10.228.13.249:8787`、`inet mgu_uplink input` 规则也标记 active，但内核仍打印 `Blocking unknown connection: IN=wlan0 ... DPT=8787`。原因是主机自身的 `ip filter input`（firewalldz）是另一条 base chain，会丢弃它未接受的入站包；只在 `inet mgu_uplink` 放行不够。`NftFirewall` 现在同时在 `inet mgu_uplink input` 和 `ip filter input` 顶部各维护一条 `carwith-debug` accept 规则（按接口/IP/端口），两条链被重建时都会自动补回，关闭/端口变化时一起清理；无 `ip filter input` 链的设备仍可用。
- **12V 电压/变速箱油温/瞬时油耗 `--`**：新增只读 UDS/TASU 客户端 `payload/cluster/tasu_diag.js`（经 `com.harman.infotainment.systemfunctions.tasu.tasu.InternalTasu` 的 `sendTasuRequest`/`sendTasuResponse`，服务 0x22 读 DID、0x01 读 OBD PID，串行/静默退避；参考 idrive7-cockpit-plus 的只读诊断实现）：
  - 12V 电压：DME `F442`（×0.001 V），后备 SME `F442`、OBD PID `42`；
  - 瞬时油耗：DME 燃油流量 DID `5656`（×0.00429153 L/h），后备 OBD PID `5E`、DID `4521`；与车速换算为 L/100km（静止 <5km/h 不显示 L/100km）；
  - 变速箱油温：EGS DID `6000`（-40）后备 `DA12`（-48），保留原有 BasicDataSet SOME/IP 后备；
  - `vehicle.json` 新增 `uds`、`udsError`、`fuelLh`、`udsFuel`、`torqueRawNm` 等诊断字段；SOME/IP 直接 schema 生成器增加 `InternalTasu` 接口配置。
- **功率/扭矩负数**：确认 `actualValueTorqueCrankshaft × 0.5 - 1023.5` 是带符号曲轴扭矩（滑行/发动机制动/熄火时为负），功率公式 `Nm × rpm × 2π / 60 / 1000` 正确；BC 卡只显示驱动输出，故功率和扭矩均钳制为非负（0 起），原始带符号值保存在 `vehicle.json.torqueRawNm` 供诊断。
- **BC 第 2 页动态光效**：`renderBC2` 改为完全静态（固定柔和底色、无呼吸/脉冲/扫光/端点闪动），`cluster_media` 动画定时器不再重绘 BC 页；BC 页只在数据变化或 BC 按键切页时重绘。
- **媒体虚化背景扩大**：`renderBackground` 的羽化遮罩从中部透镜改为几乎铺满整个 1088×480 媒体区域（横向留约 30–84px 软边，纵向 20px 软边），并略降低压暗比例，让封面虚化更完整填充。
- **歌词第二行显示下一句**：CarLife 只推当前句，无法从协议得到下一句；新增 `payload/cluster/lyrics_fetch.py`（以 UID 61010 通过手机热点访问网易云音乐公开搜索/歌词接口，按歌名/歌手/时长选曲并解析 LRC），`cluster_media` 在切歌时异步拉取并缓存到 `/run/carwith/lyrics-lrc.json`，用当前歌词文本与时间匹配 LRC：当前句是 LRC 长句前缀时显示剩余后缀（如“此际伴着我”→“追忆的心痛”），否则显示 LRC 下一句；无网络/无匹配时不显示上一句（第二行为空）。
- **天气重试**：启动早期手机热点尚未上线时天气抓取失败，原逻辑等 30 分钟才重试；现在失败后 60 秒重试，热点上线后顶部天气可恢复。
- 测试：新增 `test_lyrics_fetch.py`、TASU/LRC 解析、双链 nft 防火墙、BC2 静态、下一句歌词、扭矩钳制、燃油/车速换算与 app `initialized` 生命周期假 SDK 测试；U盘离线包 `carwith-mgu-usb-0.8.3.zip`。
- 已知限制：需实车验证 app 图标/入口能否打开、`ip filter input` 放行后 `:8787` 是否可访问、TASU UDS 在该车 DME/EGS 是否应答、在线歌词接口是否可经手机热点访问；UDS 只用只读 0x22/0x01 服务。

## 0.8.2 · 确保应用可打开与调试数据随手可得

- **应用打不开修复**：`app.js` 记录 HMI 在 `entryPointExecute` 提前到达（entry UUID 未解析或 RHMI 尚未就绪）时的待打开请求，`initializeApp` 完成后自动打开入口页；避免首次启动/重装后应用显示空白或不弹出。
- **进一步减负**：仅入口状态在启动时发送初始资源，子页首次打开再 `updateResources`；二维码控件初始状态与原生图片控件一致（首次渲染即隐藏，调试开启时才显示）。v0.8.1 的底图缓存、进度小图层、移除封面光环等继续生效。
- **调试 Web 默认自动开启**：`carwith-ui.service` 启动后自动尝试在手机热点 IP 上开启只读调试接口/Web 页面（默认端口 `8787`）；热点尚未连上时保持等待，热点上线后自动监听；用户在应用“手机调试”页关闭开关后不再自动开启（直到服务/车机重启）；可用 `--no-auto-debug` 关闭自动启动。即使 CarWith Bridge 界面暂时无法打开，也可直接用手机热点内电脑访问 `http://<车机热点IP>:8787/` 查看状态/日志并下载 `carwith-debug-*.tgz`。
- **调试状态落盘**：`carwith-ui` 每秒将调试接口状态写入 `/run/carwith/debug-api.json`（开关、监听、端口、URL、入站规则状态、错误），诊断包与调试数据包新增 `debug-api.json`、`someip/generator.json`；`/var/opt/carwith/diagnostics/carwith-diag-latest.tgz` 仍每 60 秒自动生成。
- **U盘包依赖完整**：`cluster-render@0.11.4.tgz` 原样保存于 `vendor/idrive-apps/` 作为构建后备（SHA-256 校验，来源仍为 `robertnisipeanu/idrive-apps` Release），避免 CI 下载上游 Release 遇 403 时离线包遗漏 `mgu-repo/idrive-apps/` 依赖；`build-release.py` 增加重试。
- U盘离线包：`carwith-mgu-usb-0.8.2.zip`。

## 0.8.1 · 实车问题修复：性能、安装流程、天气/车辆数据、歌词与媒体视觉

- **性能与卡顿**：中央媒体底图只在封面/歌曲/歌词变化时重绘，背景（含中心压暗）按封面缓存；进度填充/时间/圆点移入 502×44 小图层，播放进度不再触发 1088×480 整帧重绘；移除封面光环图层；BC 第 1 页仅在数据或按键切页时重绘；大幅减少上传与 JS 像素循环。
- **应用无法打开/防崩溃**：应用启动只加载入口状态资源，子页首次打开再调用 `updateResources`；RHMI 初始化异常时记录日志并仍调用 `initialized()`，避免 OAP 管理器因异常反复重启应用。
- **安装流程**：`install.js activate` 不再自动重启 `carlife.service`，只写入 drop-in 并返回 `reboot` 提示；`component.json` 的 `restart` 设为空，Receiver 新服务与显示适配层在用户手动重启车机后生效，不再打断 Store 后续的 Bridge 更新。
- **依赖说明**：`cluster-render@0.11.4` 仍来自 `robertnisipeanu/idrive-apps` 的 Release asset（U盘 `mgu-repo/idrive-apps/`，`mgu-copy.json` 指向该来源），不是本仓库自行打包；README 增加说明。Receiver 与 Bridge 因 MGU 权限模型（OAP 应用不能安装 root 服务/显示适配层）无法真正合并为一个 OAP 应用，继续由 Bridge 的 `requires` 自动安装 Receiver，但安装不再自动重启。
- **天气数据 `--`**：`carwith-cluster` 以 UID `61010`（已加入 `mgu-uplink` 允许列表）执行 `weather_fetch.py --stdout` 抓取天气，再由 root 服务原子写入 `/run/carwith/weather.json`；修复天气进程以 root 运行被 `mgu-uplink` 出站限制丢弃的问题。
- **BC 数据/按键 `--` 与无法切页**：`someip_gen.js` 增加直接读取 `/etc/oap/someip/someip-interfaces.json` 的 schema 转换后备（固件 AppManagement 生成器不可用时仍能生成 TPMS/CDS/CDS2/Vehicle2/FES/KombiIF/Light 等接口配置并写 `generator.json` 标记 `direct-schema`）；`vehicle_bridge.js` 自动尝试多个 `someip.node` 路径并记录 `watchErrors`；保留 `Light` bit `0x40` 与 `KombiIF` 后备 BC 按键解码。
- **歌词延迟一行**：CarLife 在每句开始时推送歌词，界面改为高亮最新一行（正在唱），第二行显示上一句（淡色），不再把上一句当当前句。
- **媒体封面与进度条**：去掉封面光环与封面右下角音乐图标徽标；进度条改为深色底轨 + 明亮渐变填充，填充/圆点/时间随进度更新。
- 新增/更新测试：天气 stdout 快照、直接 schema 生成、缓存底图与深色底轨/明亮填充、歌词顺序、BC 按键切页、无自动切页、安装不再重启；U盘离线包 `carwith-mgu-usb-0.8.1.zip`。
- 已知限制：上述修复仍需实车验证，尤其是 UID 61010 天气抓取、`someip.node` schema 后备、Light/KombiIF BC 按键、二维码/Web 页面与安装提示流程。

## 0.8.0 · 调试 Web 页面/二维码与 BC 按键切页

- 手机调试接口新增简洁中文 Web 页面（`http://<车机热点IP>:<端口>/`）：手机或同热点电脑打开后可查看实时连接状态、每 2 秒刷新的调试数据 JSON、最近日志，并可一键下载调试数据包（`.tgz`，包含状态快照、`transport`/`nav`/`media`/`weather`/`vehicle` 文件、媒体封面和最近日志）。
- CarWith Bridge 应用“手机调试”页新增二维码图片：调试接口开启后自动显示调试页面 URL 的二维码，手机关闭 CarWith 后扫码即可访问；关闭接口/热点断开时二维码隐藏并清理临时图片；新增 Nayuki qrcodegen（MIT）用于离线生成二维码。
- 多功能 BC 卡片取消 12 秒自动切页；改为接入方向盘左侧 BC 按键：`vehicle_bridge.js` 订阅 `de.bmw.body.Light` 的 `IndicatorSteeringColumn`/`IndicatorSteeringColumnComplete`（`operationColumnStalks` bit `0x40`，短按释放 ≤1200ms 计一次点击），并以 `KombiIF.statusKombiSelection` 作为后备；`vehicle.json` 新增 `bcClicks`/`lastBcAt`/`lastBcSource`，点击后立即写入状态，`cluster_media.js` 按 `bcClicks` 增量在 BC 第 1/2 页间切换（长按不切页，跨通道 650ms 去重）。
- BC 第 1 页仅在数据变化时重绘，第 2 页显示期间仍保持约 4fps 动效；无自动轮播。
- 新增/更新自动化测试：调试 Web 页面与数据包、二维码生成/资源句柄、BC 按键解码与去重、BC 按键切页与无自动切页；更新 README、应用界面设计说明与 U盘离线包：`carwith-mgu-usb-0.8.0.zip`。
- 已知限制：调试 Web 页面/二维码扫码访问与 BC 按键实车信号（`Light`/`KombiIF` 字段、按键时序）需实车验证；调试接口首版仍无访问 Token，仅在调试时开启。

## 0.7.0 · MGU 应用界面、Wi-Fi 设置、手动连接与手机调试 API

- 重写 `carwith_projection`（CarWith Bridge）应用界面：基于 ID7 RHMI 原生控件的四页中文界面（CarWith 连接 / Wi-Fi 设置 / 忘记已保存网络 / 手机调试），无自绘、无动画、无图片资源；仅页面可见时每 1 秒轮询状态，页面隐藏即停止。
- 主页支持手动连接、取消连接、断开 CarWith；手动断开后暂停自动连接，重新点击连接或重启后恢复；`transportd` 新增 `/run/carwith/transport.sock` 手动控制接口与 `manualHold`/`manualSearching`/`lastAction` 状态字段。
- Wi-Fi 设置支持 Wi-Fi 开关、允许 5 GHz、扫描网络、连接已保存/开放网络、加密网络使用 ID7 系统输入键盘输入密码；新增“忘记已保存网络”子页，可移除保存配置并显示结果。
- 新增 `carwith-ui.service`（root 辅助服务，`/run/carwith-ui.sock`）：向应用提供白名单控制与聚合状态，转发 Wi-Fi 请求到 `mgu-uplink` 的 `/run/mgu-uplink/ctl.sock`，并管理手动连接与调试接口。
- 新增只读手机调试 HTTP API：默认关闭、仅绑定车机当前手机热点 IP、重启后自动关闭；默认端口 `8787`，可在界面修改（`1024–65535`）；端口被占用时接口不启用并提示更换端口；同一手机热点下的电脑可直接访问，无需 adb。
  - `GET /api/status`：服务、连接与热点状态；
  - `GET /api/debug`：`status`/`transport`/`nav`/`media`/`weather`/`vehicle` 等只读汇总；
  - `GET /api/logs?lines=100`：最近 `carwith-*` 服务日志（上限 300 行）。
- 诊断收集加入 `carwith-ui` 服务状态与日志；新增应用 UI 状态模型、运行时模拟、UI 服务/调试 API、手动连接状态机与应用界面构造测试。
- 新增 `docs/v0.7.0-app-ui.md` 与确认后的 `docs/app-ui-design.md`；U盘离线包：`carwith-mgu-usb-0.7.0.zip`。
- 调试接口监听期间在 `inet mgu_uplink` 的 input 链幂等维护一条 `carwith-debug` 入站放行规则（仅当前热点接口/IP/调试端口）；mgu-uplink 重建 nft 表后自动补回，关闭/断开/停止时删除，不放行其它端口。
- 已知限制：应用界面、Wi-Fi 控制、`mgu-uplink` 转发、nft 入站规则、系统输入键盘、SOME/IP 与调试 API 需实车验证；调试 API 首版无访问 Token，仅在需要时开启；不恢复 WLAN Direct。

## 0.6.0 · 沉浸式媒体展示、日期/天气与多功能 BC 卡片

- 重做仪表盘中央媒体展示：歌曲封面放大模糊作为背景，沿两侧大括号轮廓和上下边缘羽化；封面侧置、标题/歌手/专辑在右、两行歌词（第一行当前、第二行下一句）、底部进度条；新增动态均衡条、封面脉冲光环/旋转虚线环、进度圆点等小图层动效。
- 新增顶部独立日期/天气区域（`panel` target，480×78 @ world 720,22）：无底图、无边框、无竖线，单行显示天气图标 + 日期 + 天气；天气由 `weather_fetch.py` 通过 Open-Meteo 获取并缓存到 `/run/carwith/weather.json`（默认上海坐标，可用 `/var/opt/carwith/weather.json` 配置，30 分钟刷新）。
- 右侧原厂 `0x200` BC 卡片替换为多功能 BC 卡片（`panel` target，392×338 @ world 1268,186，全透明、无边框、无标题行）：
  - 第 1 页：俯视车辆 + 四轮胎压/胎温 + 12V/机油/变速箱油温；
  - 第 2 页：瞬时油耗、平均油耗（左列相邻）、功率、扭矩，带进度条扫光、端点脉冲、标签竖条脉冲和背景光晕呼吸；每 12 秒自动切换（`--bc-cycle-sec` 可调）。
- 新增 `carwith-vehicle.service` / `vehicle_bridge.js`：通过 `/usr/lib/someip.node` 读取原厂 SOME/IP 车辆信号（TPMS、CDS、CDS2、FES、KombiIF、BasicDataSet 等）并写入 `/run/carwith/vehicle.json`；首次启动用 `someip_gen.js` 和车机自带生成器生成接口配置；不可用时 BC 数据项显示 `--`。
- 字体图集重新生成为 36px（原 22px），提升大字号清晰度；媒体背景与动态效果分层，避免整帧高频上传。
- 新增天气抓取、车辆数据桥、SOME/IP 生成器和 BC 两页渲染的自动化测试。
- 新增 `docs/v0.6.0-cluster-overlay.md` 风险、回滚与实车验证说明；U盘离线包：`carwith-mgu-usb-0.6.0.zip`。

## 0.5.0 · 仪表盘中央媒体卡片与需求方向调整

- 需求方向调整：暂停 WLAN Direct 开发调试，默认网络模式改为 `phone_hotspot`（手机热点上行）；不再把 CarLife 视频流直接投到仪表盘/HUD，改为 MGU 端采集数据并重绘。
- 新增 `MediaTracker`：解析 CarWith `0x10035` 媒体信息（封面/歌名/歌手/专辑/时长）和 `0x10036` 播放进度；兼容 CarLife+ 8.8.5 额外 `0x10035` 歌词行（`<专辑>-<歌手>` / `<歌名>-<歌手>` 拼接）与 8.9.1+ `0x10036` field 2 歌词。
- `carwith-transport` 将媒体状态写入 `/run/carwith/media.json` 和 `/run/carwith/media-cover.bin`，诊断包包含媒体状态与封面。
- 新增 `carwith-cluster.service`：通过 `cluster-render` 在仪表盘中央 `map` target（1088x480）绘制媒体卡片：音乐封面、歌名/歌手/专辑、两行歌词和播放进度条；媒体不活跃时隐藏图层。
- 接收器新增 `cluster-render >= 0.11.4` 依赖；内置 Noto Sans CJK 字体图集（OFL 1.1）及许可说明。
- 新增 `docs/v0.5.0-cluster-media.md`；U盘离线包：`carwith-mgu-usb-0.5.0.zip`。

## 0.4.1 · 断连自动清理与看门狗修复

- 修复手机实际断连（Wi-Fi 丢失/无 TCP FIN）后会话不结束、车机仍显示连接 CarWith 的问题。
- `CarLifeSession` 增加首帧/视频看门狗：连接后 12 秒内没有视频首帧，或视频流开始后 12 秒内没有新视频帧，即结束会话、关闭显示桥接并发送 stop 命令清理原厂 CarLife 状态。
- `transport.json` 新会话开始时清除旧 `lastError`；看门狗错误码为 `FIRST_VIDEO_TIMEOUT` / `VIDEO_TIMEOUT`。
- 新增首帧超时和视频流停止超时测试，验证桥接 `stop` 被调用。
- U盘离线包：`carwith-mgu-usb-0.4.1.zip`（`mgu-repo/carwith-mgu/`）；只点击 CarWith Bridge 自动更新 CarWith Receiver。

## 0.4.0 · WLAN Direct / P2P 实验性直连与依赖安装体验

- 新增实验性 WLAN Direct / P2P 直连（`carwith-transport` 蓝牙协商 + wpa_supplicant P2P / 原厂 `wlan_bridge`，复用显示/音频/导航 worker）。
- 新增 `direct.phone`、`direct.requireFactoryBridge`、`direct.frequency` 配置；`auto` 模式未发现手机热点广播时尝试直连，发现热点广播会取消直连协商。
- `transport.json` 新增 `source`、`transport`、`direct` 状态；诊断包新增 `p2p-status` 等 WLAN Direct 诊断项。
- `CarWith Bridge` 声明 `requires.carwith-receiver`，只点击 `CarWith Bridge` 时自动安装/更新 `CarWith Receiver` 及 `mgu-python`/`mgu-deploy` 依赖。
- 风险与回滚：`docs/v0.4.0-wlan-direct.md`；WLAN Direct 仍需实车验证，手机热点上行模式保持可用。

### U盘离线包

- `carwith-mgu-usb-0.4.0.zip`：解压到 U盘根目录得到 `mgu-repo/carwith-mgu/`；在 MGU Store 的 USB 来源中只点击 CarWith Bridge，会自动安装/更新 CarWith Receiver。

## 0.3.1 · 自动蓝牙媒体源与音频修复

- 新增 `carwith-mediasource.service`，通过原厂 `HmiMediaState`、`DevicePresentation`、`MediaPlayer` SOME/IP 接口自动选择已连接手机的蓝牙媒体源。
- 解决 CarWith 音乐 PCM 已传输但原车没有声音、需手动切换蓝牙音频的问题；实车已验证自动切换后出声。
- `transport.json` 增加显示桥接状态、`phoneName`、`bluetoothAddress` 和 `bridgeUpdates`，便于诊断音频/媒体路由。
- 诊断包加入 `carwith-mediasource` 日志、显示桥接 trace 和 bridge 状态。
- 确认实车高德导航 `0x10030` / `0x10026` 导航数据并转发到原厂 CarLife guidance。

## 0.3.0 · OEM CarLife 显示/音频桥接

- 新增 OEM CarLife 显示桥接适配层 `factory-bridge.so`、`prepare.py` 和固件指纹校验。
- `install.js` 激活时写入 `99-carwith-display.conf` drop-in、重启 `carlife.service`，卸载/回滚时恢复原状态。
- transport worker 在降权前连接原生桥接，转发视频、音频、触控、按键和投影信息。
- 首次实车验证中控显示正常；发现并修正抓包和导航消息语义：`0x10035` 为媒体/歌词，`0x10036` 为播放进度。
- 风险说明见 `docs/v0.3.0-display-adapter.md`。

## 0.2.1 · raw 发现与诊断修复

- 发现方式改为 AF_PACKET raw socket，解决 `mgu-uplink` 入站过滤导致 UDP 7999 发现不到手机的问题。
- 修复诊断收集器对在车机上不支持的 `ip route table 110`、`busctl tree` 命令的调用。
- 诊断包加入 `rawDiscoveryPackets` / `carlifeDiscoveryPackets` 指标。

## 0.2.0 · 自动发现、CarLife transport 与最小应用

- 新增 `carwith-transport.service`：发现手机、建立 7 个 CarLife TCP 通道、协议握手、视频/音频/控制消息接收。
- transport worker 在创建手机 TCP 连接前降权到 UID `61010`。
- 控制帧抓包和 `navd` 接收候选导航帧。
- 新增最小 OAP 应用 `carwith_projection` 和 `carwith-navd.service`。
- GitHub Actions 增加 tag 自动发布版本 Release 和 `catalog` Release。

## 0.1.2 · 修复 MGU Store 校验

- 修复 `component.json` 的 `check` 字段格式为 `["install.js","check"]`，通过 MGU Store/mgu-deploy 校验。

## 0.1.1 · 内置诊断收集

- 新增每 60 秒自动收集和手动诊断包导出，包含服务日志、网络、防火墙、配置和抓包。
- 修正 `netd` 状态文件写入与 journal 日志输出。

## 0.1.0 · 项目初始化与工具骨架

- 建立独立项目 `carwith-mgu`、GPL-3.0-only 许可、CI 和文档。
- 实现 CarLife 帧/Protobuf 基础库、抓包代理、回放、解码、脱敏工具。
- 实现 `netd` 配置、状态机、会话 nft 规则、发现快照和本地控制核心。
- 实现接收器工具打包骨架和最小 OAP 应用骨架。
