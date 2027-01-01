# 重启诊断增强（A+B+C，v0.11.3-dev 生效）

针对用户反馈的偶发**整机黑屏重启**（2027-01-01 已解包调试包 `carwith-debug-20270101-075232` /
`...-063309` / `...-025233`：两次非手动 boot，另两次为正常手动启动）实施的诊断增强。
本次随 `v0.11.3-dev` 预发布（版本号 `0.11.3`），不改禁止文件（`cluster_media.js`、`cluster_render_client.js`、
`vehicle_bridge.js`、`jpeg_decoder.js`、`install.js`、`tools/build-release.py`、`tools/run-checks.py`）。
所有新采集均为 best-effort：命令/文件不存在或失败时写 `available:false` 与 `error`，不抛异常。

## 1. 当前结论：为什么看不到上一 boot

2027-01-01 调试包（`075232`）的 `system.json` 证据：

- `boots`（`journalctl --list-boots`）只有 `0 2f201345b30f430cb9cf27db62000077 Fri 2023-08-18 ... — Fri 2027-01-01 07:52:35`，
  仅**当前 boot**；`journalctl -b -1` 无数据（旧 `previousBootWarnings` 字段直接缺失）。
  实车 journal 运行在内存/轮转状态（`/run/log/journal`，volatile），重启后只保留当前 boot。
- `kernelWarnings`（`journalctl -k -p warning -n 80`）80 行几乎全部是
  `Blocking unknown connection - no IPSec: IN= OUT=vlan144 ...` 噪声，真正内核告警被挤出窗口。
- 没有 `pstore`、watchdog、thermal、power、`last -x`、`bootId`/`bootTimeEpoch` 等重启证据；
  `units` 只有 `ExecMainStartTimestamp` 文本时间，且 `ExecMainStartTimestamp` 显示的是 RTC 时间
  （实车 RTC 为 2023-08-18，与 journal 的 2027 时间不一致），无法可靠计算跨 reboot 时间差。
- 两次非手动 boot **重启原因无法判定**（无上一 boot 日志、无 pstore、无 OOM/thermal/watchdog 现场）。

因此需要：**A. 在上一 boot 运行期间就把最后状态与内核尾持久化到磁盘**（重启后可直接读）；
**B. 诊断包补充 journal/ pstore / watchdog / thermal / power / last 等重启证据**；
**C. 降低每分钟采集开销并让自检心跳保持 60 s 粒度**。

## 2. A：持久化“上一 boot 最后状态”（`payload/diag/boot_state.py`）

标准库纯 Python 模块（可单测），路径约定：

| 路径 | 内容 |
|---|---|
| `/var/opt/carwith/diagnostics/bootstate/current.json` | 当前 boot 心跳快照（原子写：tmp + fsync + rename） |
| `/var/opt/carwith/diagnostics/bootstate/kernel-tail.txt` | 当前 boot 内核尾（≤128 KiB，仅内容变化/缺失时写） |
| `/var/opt/carwith/diagnostics/boots/<oldBootId>/state.json` | 上一 boot 最后一份 `current.json` 归档 |
| `/var/opt/carwith/diagnostics/boots/<oldBootId>/kernel-tail.txt` | 上一 boot 最后内核尾归档 |

- 目录权限 `0750`（bootstate/boots/归档目录），文件 `0640`；归档保留最近 **3** 个，总大小上限 **1 MiB**，
  超出删除最旧（按 mtime；bootId 名做 safe 转换防路径穿越）。
- `snapshot()` 字段（`version:1`）：
  `{version, bootId, bootTimeEpoch, capturedAt(epoch ms), uptimeSeconds, loadavg:{one,five,fifteen},
  mem:{memFreeKb,memAvailableKb,swapFreeKb,swapTotalKb}, oomKill, thermalMaxC}`。
  `bootTimeEpoch = now_sec - uptime`（**由 /proc/uptime 单调时间推算，不用 RTC 直接相减**，
  RTC 跳变不会制造负值/巨大偏差）。
- 读取器：`boot_id()`（`/proc/sys/kernel/random/boot_id`）、`uptime_seconds()`（`/proc/uptime`）、
  `read_loadavg()`、`read_mem()`（MemFree/MemAvailable/SwapFree/SwapTotal kB）、
  `read_oom_kill()`（`/proc/vmstat` 的 `oom_kill`）、`read_thermal_max()`
  （`/sys/class/thermal/thermal_zone*/temp` 最大值，millidegree 自动转 °C，不存在 null）、
  `read_kernel_tail(max_lines=120)`（`journalctl -b 0 -k --no-pager -n 120 -o short-iso`，
  失败回退 `dmesg`，再失败 `""`）。
- `record_heartbeat(state_dir, now_ms, kernel_tail_provider=None, rotate=True)`：
  1. 读旧 `current.json`，若旧 `bootId` 非空且与当前 `boot_id()` 不同 → 归档到
     `boots/<oldBootId>/{state.json,kernel-tail.txt}`（重复归档不重写，返回既有内容；
     崩溃于归档后、写新 current 前的情况也能自愈）；随后轮转（3 个/1 MiB）。
  2. 写入新 `current.json` 与 `kernel-tail.txt`（新 boot 尚无 tail 时清空旧 tail，避免新旧错配）。
  3. 返回 `{bootChanged, previousBootId, previousBootLastState, previousBootKernelTail, archivedTo, error}`。
- `load_previous_boot(state_dir)` → `{available, error, bootId, state, kernelTail, gapSeconds, archivedAt}`；
  `gapSeconds = max(0, new_boot_bootTimeEpoch - prev.capturedAt/1000)`，
  新 `bootTimeEpoch` 优先取 `current.json`（同 bootId），否则 `now - uptime`；不可算为 `null`。
  `archives` 索引见 `boots_index()`。

### netd 调度（`payload/netd/netd.py`）

- 新默认值：`--diag-interval 300`（5 分钟，原 60）、`--diag-delay 60`（首轮延迟 60 s，避开开机高峰；0 关闭延迟；
  自动采集为 light 模式）、`--heartbeat-interval 60`（独立 bootstate 心跳线程，0 关闭）。
- 新增 `--state-dir`（默认 `/var/opt/carwith/diagnostics/bootstate`）与 `--boots-dir`（默认同级 `../boots`）。
- `start_heartbeat()`：启动时**同步**先写一次心跳（立刻判定 boot 变化并归档上一 boot），
  随后 daemon 线程每 60 s 写一次（含 `journalctl -b 0 -k -n 120 || dmesg` 内核尾；测试可注入 provider/clock）。
- `start_autocollect()`：首轮延迟 `--diag-delay`，之后每 `--diag-interval` 秒调用
  `collect_bundle(quiet=True, light=True)`；失败仅记录日志。
- `--no-diag-auto` 同时关闭心跳与自动诊断包。
- 调度逻辑纯函数 `diag_schedule()/heartbeat_schedule()` 与可注入 `wait/collect/record` 的循环便于单测
  （`netd.py` 在 Windows 上通过 `_UnixServerBase` 回退保持可导入；`serve()` 仍拒绝无 AF_UNIX 的主机）。

## 3. B：诊断包补充重启证据

### 3.1 `system.json`（`ui_service.boot_diagnostics()`，Web `/api/bundle`）

共用逻辑抽到 `payload/diag/system_diag.py`（标准库；`boot_diagnostics(state_dir, boots_dir, runner, root, now_ms)`
支持测试注入）。单命令超时 ≤3 s，输出截断 ≤64 KiB/字段；失败写 `available:false` + `error`。

| 字段 | 说明 |
|---|---|
| `previousBootWarnings` | 结构化 `{available, error, lines}`：`journalctl -b -1 -p warning -n 120 --no-pager -o short-iso`（失败/空输出均写明） |
| `previousBootErrors` | 结构化：`journalctl -b -1 -p err -n 80 --no-pager -o short-iso` |
| `previousBootKernelTail` | `{available, error, lines, source}`：**优先 bootstate 归档 tail**（截断 ≤16 KiB，`source:"bootstate-archive"`）；无归档时回退 `journalctl -b -1 -k --no-pager -n 200`（`source:"journalctl"`），再失败 `source:"none"` + error |
| `previousBootCritical` | `{available, error, lines, mode, matched, ...}`：先 `journalctl -b -1 -g 'panic\|Oops\|watchdog\|thermal\|oom\|killed process\|Out of memory\|reboot\|Call Trace' -n 120 --no-pager`（`mode:"grep"`）；非 0 回退 `journalctl -b -1 -k -n 400` 本地正则过滤（`mode:"fallback"`，`grepError` 记录原因）；本地正则含 `BUG:` |
| `previousBootLastState` / `previousBootId` / `previousBootGapSeconds` / `currentBootState` / `bootstate` | bootstate 归档的上一 boot 状态（旧 `state.json` 内容）、上一 bootId、停机 gap、当前 `current.json`、归档索引（`stateDir/bootsDir/currentPresent/archives`） |
| `bootId` / `bootTimeEpoch` / `procStatBtime` | `/proc/sys/kernel/random/boot_id`；`now - uptime`；`/proc/stat` 的 `btime`（RTC 基准，用于与 RTC 时间对照） |
| `journalStorage` | `journalctl --disk-usage` + `/var/log/journal`、`/run/log/journal` 存在性 + `storage:"persistent"\|"volatile"\|"unknown"` |
| `pstore` | `/sys/fs/pstore` 条目 `{name,size,mtimeMs,kind,sha256,tail(≤16KiB 文本)}`，文本总 ≤128 KiB，二进制 `kind:"binary"`/空 tail；目录不存在 `available:false` |
| `watchdog` | `/sys/class/watchdog/watchdog*/{identity,state,timeout,nowayout,bootstatus}`（缺失字段 null） |
| `thermal` | `/sys/class/thermal/thermal_zone*/{type,temp}` 快照（≤16，`tempC`） |
| `power` | `/sys/class/power_supply/*/{type,voltage_now,capacity,status}`（≤8） |
| `vmstatOom` | `/proc/vmstat` 的 `oom_kill` |
| `journalCurrentTail` | 结构化：`journalctl -b 0 -k --no-pager -n 100 -o short-iso`（不过滤 `-p warning`） |
| `journalCurrentCritical` | 对当前 boot `-k -n 400` 本地过滤 `panic\|Oops\|watchdog\|thermal\|oom\|Out of memory\|killed process\|Call Trace\|BUG:`（`matched/sourceLines/mode:"filter"`），不会被 IPSec 噪声占满 |
| `kernelWarnings` / `kernelWarningsFiltered` / `kernelWarningsNoise` | 原 `kernelWarnings` 键保留为**过滤后**文本（移除 `Blocking unknown connection - no IPSec` 行，取原始 `-k -p warning -n 300` 过滤后最近 80 行）；`kernelWarningsFiltered` 为结构化 `{available,error,lines,rawLines,keptLines,filteredLines,ipsecBlocked}`；`kernelWarningsNoise:{ipsecBlocked:n}` |
| `last` / `whoBoot` | `last -x -n 20`（命令不存在/无 wtmp → `available:false`）；`who -b`（空输出写明） |
| `units` | `SHOW_PROPERTIES` 追加 `ExecMainStartTimestampMonotonic,ActiveEnterTimestampMonotonic,Restart`（`SubState` 原有）；`parse_systemctl_show` 新增 `execMainStartTimestampMonotonic/activeEnterTimestampMonotonic/restart` 并保留旧字段；`ExecMainStartTimestampMonotonic` 用于跨服务/跨重启对比 |
| 旧字段 | `currentBootErrors`、`boots`、`failedUnits`、`kernelVersion/loadavg/meminfo/uptimeSeconds` 保持 |

### 3.2 诊断包（`collect_diag.py`）

- `DEFAULT_COMMANDS` 新增（`commands/<name>.txt`，best-effort，命令缺失时 `[exit -1] command not available`）：
  `journal-previous-boot-errors`、`journal-previous-boot-kernel`、`journal-previous-boot-critical`、
  `journal-current-kernel-tail`、`journal-current-kernel-critical`、`journal-storage`、`pstore-list`、
  `watchdog-status`、`thermal-zones`、`power-supply`、`last-boots`。
- 新增根级文件：`bootstate.json`（当前状态 + 上一 bootId/gap + 归档索引）、
  `previous-boot-state.json`（上一 boot `state.json` 内容，含 `available/error/bootId/gapSeconds/state`）、
  `previous-boot-kernel-tail.txt`（上一 boot 内核尾 ≤16 KiB）。
- `journal-carwith`、`journal-mediasource` 显式 `-n 400`；`__SINCE__` 回退上限 `-n 600`（原 3000）。
- `eta-templates.summary.json` 的文件摘要（sha256/计数）按 `(mtime_ns,size)` 模块级缓存，未变化不重复读盘/哈希；
  `runtime` 段每次仍实时读取 `vision.json`。

## 4. C：降低采集开销

- `carwith-netd`：自动诊断包默认 **300 s**（原 60 s，降为 1/5）+ 首轮 **60 s 延迟**；自动模式 `light=True`：
  - 跳过 `captures/`、`media-cover.bin`、`nav-icon.png|jpg`、`config.json`/`media-config.json`/`auto-connect.json`/
    `layout.json`/`display-state.json`/`vision-config.json`/`hud-tuning.json`/`hud-maneuver-map.json`；
  - 跳过重型命令：`systemctl-status`（10 服务）、`busctl list`×2、`p2p-status`（probe 子进程）、
    `nft` 两条、`journal-carwith`；
  - 仍保留 `bootstate.json`/`previous-boot-*`、当前/上一 boot 证据命令、状态 JSON、轻量日志。
  被跳过项写入 `meta.json.skipped`（带 `(light)` 标记）。
- 心跳独立 60 s 线程，保持 bootstate 细粒度，不因 diag 周期 300 s 变粗；内核尾随心跳更新（120 行，开销小）。
- `/api/bundle`（手动）保持完整模式与 `?calib` 行为不变；`collect_bundle(light=False)` 与 CLI `--light` 可用。
- 实测体积：新 `system.json` 字段平时约 **+20–60 KiB**（归档 tail ≤16 KiB + 若干 ≤10 KiB journal 字段 +
  pstore 上限 32 KiB + 其余小字段）；极端（上一 boot journal 可用且 warning/err/kernel 满 64 KiB 截断 +
  pstore 128 KiB 满）最多约 **+250 KiB**；自动轻量包因跳过重命令/captures 体积通常**下降**。

## 5. 如何判定重启原因（拿到重启后调试包时）

1. `system.json.bootId` 与上次是否变化？`previousBootId` 非空 = netd 在上一 boot 写过心跳并成功归档。
2. `previousBootGapSeconds`：上一 boot 最后心跳 `capturedAt` 到新 boot `bootTimeEpoch` 的间隔；
   `<= ~120 s` 表示“最后心跳后不久即重启”（异常断电/看门狗/panic 可能性高），
   数分钟~数小时则可能为手动关机后再启动。`null` 表示时间基准不可算（勿用 `capturedAt` 与 `procStatBtime`
   直接相减判断，实车 RTC 可能与 journal 相差数年）。
3. `pstore`：`dmesg-ramoops*` / `console-ramoops*` 含 panic/Oops/Watchdog/thermal 文本即直接证据
   （`tail` 可能被截断，`sha256`/`size` 用于比对完整文件）。
4. `watchdog.devices[].bootstatus` 非 0 / `state`：hardware/software watchdog 复位标志；
   `thermal.zones[].tempC` 高值（>90–100°C）提示过热保护；`previousBootLastState.thermalMaxC` 为重启前采样。
5. `previousBootLastState.oomKill` 与 `vmstatOom`：OOM 计数增加提示内存耗尽杀进程（整机重启少见但可能）。
6. `previousBootCritical` / `previousBootKernelTail` / `previousBootWarnings` / `previousBootErrors`：
   上一 boot 内核 panic/Oops/watchdog/thermal/Call Trace（归档 tail 在 journal volatile 时仍可用）；
   当前 boot `journalCurrentCritical` 排除 IPSec 噪声后的关键行。
7. `last -x`（`last` 字段）：`reboot`/`crash`/`shutdown` 记录；无 wtmp 时 `available:false` 属正常。
8. `journalStorage.storage`：`volatile` 解释为何 `journalctl -b -1` 无数据；`persistent` 时上一 boot journal 可直接查。
9. `units[*]`：`nRestarts`、`restart`、`execMainStartTimestampMonotonic`、`activeEnterTimestampMonotonic`
   判断是否服务重启/被 systemd 拉起（restart 倒计时受 `RestartSec` 影响）。
10. `kernelWarningsNoise.ipsecBlocked` 说明被过滤的 IPSec 噪声行数；`journalCurrentTail` 为当前 boot 不过滤内核尾。

## 6. 实车采集步骤（重启后立即）

1. **重启后尽快**（越早越好，避免 journal/心跳覆盖）访问调试页下载 `/api/bundle`：
   `http://<车机热点IP>:8787/api/bundle`（完整模式，含 `system.json` 全部新字段）。
2. 若可 adb/shell，同时保存 bootstate 与归档目录：
   ```sh
   ls -la /var/opt/carwith/diagnostics/boots/
   cat /var/opt/carwith/diagnostics/bootstate/current.json
   cat /var/opt/carwith/diagnostics/boots/*/state.json
   cat /var/opt/carwith/diagnostics/boots/*/kernel-tail.txt
   ls -la /sys/fs/pstore/ 2>/dev/null
   journalctl --list-boots --no-pager
   journalctl --disk-usage
   journalctl -b -1 -k -n 200 --no-pager 2>&1 | head -n 50
   last -x -n 20 2>&1
   ```
3. 也可取 `/var/opt/carwith/diagnostics/carwith-diag-latest.tgz`（自动轻量包：含 `bootstate.json`、
   `previous-boot-state.json`、`previous-boot-kernel-tail.txt` 与上述 commands；不含 captures/config）。
4. 记录现象时间（RTC 时间与“离上次手动启动多久”）、是否黑屏/自动亮起、是否与高温/长时间行驶/特定应用相关。
5. 分享前脱敏（pstore/journal 可能含设备地址、路名等）。

## 7. 隐私

- `pstore` 文本（`dmesg-ramoops*`/`console-ramoops*`）可能包含**内核内存片段**（进程名、地址、网络包片段）；
  仅打包进本地调试包（`/api/bundle`、`carwith-diag-latest.tgz`），不纳入任何默认明文外传/自动上传。
- `previousBootLastState`/`bootstate`/`kernel-tail` 可能含载荷、IP/MAC 等；调试包整体按隐私处理并在调试后删除。
- 诊断包 README 已加入 pstore 与 bootstate 隐私提示。

## 8. 测试与验证

- 新增/更新测试：`tests/python/test_boot_state.py`、`test_diag.py`（light 模式/新命令/journal 上限/模板摘要缓存/
  bootstate 文件）、`test_ui_service.py`（`BootDiagnosticsEvidenceTests`）、`test_netd_core.py`（`DiagSchedulerTests`）。
- 验证命令：
  ```sh
  python -m unittest tests.python.test_boot_state tests.python.test_diag tests.python.test_ui_service tests.python.test_netd_core -v
  python tools/run-checks.py
  ```
- 结果见 [v0.11.3-changes.md](v0.11.3-changes.md) 与本次汇报。
