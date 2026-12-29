# CarWith MGU Bridge

BMW MGU / iDrive 7 的 CarWith / CarLife 无线接收、仪表盘扩展显示、车辆数据与手机调试项目，采用 **GPL-3.0-only**。不修改原厂固件或原厂二进制文件。

- 正式发布：**v0.10.2**（MGU Store catalog）
- 开发预发布：**v0.10.3-dev**（`dev` 分支，不进入 catalog）
- 开发版 Release：<https://github.com/HinSIU/carwith-mgu/releases/tag/v0.10.3-dev>
- MGU Store 目录：<https://github.com/HinSIU/carwith-mgu/releases/tag/catalog>
- 测试 U 盘包：`dist/carwith-mgu-usb-0.10.3.zip`（8,929,203 字节）

## 最新设计图

![CarWith 仪表盘与扩展区当前实现](docs/cluster-v0.10.3-preview.png)

展示内容为当前实际渲染实现：中央媒体区 + 顶部导航 ETA + 底部 xView + 右侧 BC 三页卡片。

## 核心功能

- **CarWith / CarLife 连接**：手机热点模式自动发现并连接手机，中控投屏与音频桥接；断连或视频停止 12 秒后自动清理会话。
- **中央媒体**：模糊封面背景、柔和阴影封面、歌名/歌手/专辑、两行居中歌词、播放进度光效条、均衡条；不联网。
- **扩展区（`panel` target）**：
  - **顶部导航 ETA**：`[旗帜] 12.4 km  [时钟] 14:35  80 min`
  - **底部 xView**：`[海拔图标] 45 m | [指南针] 南 184°`
  - **右侧 BC 三页卡片**：BC1 车辆状态、BC2 油耗里程、BC3 性能数据；方向盘 BC 键短按循环切页。
- **应用界面**：五页中文原生界面（CarWith 连接 / Wi-Fi 设置 / 忘记已保存网络 / 手机调试 / 显示设置），支持系统输入键盘与离线调试二维码。
- **显示与位置微调**：`中央媒体区`、`扩展区` 两个开关；`xView 垂直位置`（默认 600，520–642）、`ETA 垂直位置`（默认 22，8–120）。
- **手机调试**：只读调试 Web/API（默认 8787）、状态快照、日志、调试数据包/诊断包。
- **车辆数据**：SOME/IP 车辆信号 + 只读 TASU/UDS（蓄电池、燃油流量、变速箱油温），单位跟随车机设置自动换算。

## 显示区域对照

| 区域 | 渲染目标 / 位置 | 内容 |
|---|---|---|
| 中央媒体 | `map` / `0x100`，`1088×480 @ 416,120` | 封面背景、歌名歌手专辑、歌词、进度与均衡条 |
| 顶部 ETA | `panel` / `0x203`，默认 `480×78 @ 720,22` | 剩余里程、预计到达时间、剩余时长（`km`、`min` 小号蓝灰单位） |
| 底部 xView | `panel` / `0x203`，默认 `480×78 @ 720,600` | 海拔、方向度数、指南针与橙色指针 |
| 右侧 BC 卡 | `panel` / `0x203`，`392×338 @ 1268,186` | BC1/BC2/BC3 三页 |
| ETA 图层 | `panel` / `0x203`，随扩展区开关 | `nav.json` 无剩余里程/时间或导航未激活时自动隐藏 |

- 关闭 `中央媒体区` 释放 `map` target，恢复原厂中央地图。
- 关闭 `扩展区` 同时隐藏 ETA、xView 与 BC 卡片，释放 `panel 0x203`，约 3 秒后恢复原厂 `0x200` BC 卡片。
- 旧配置 `display.top` / `display.bc` 自动兼容为统一 `panel` 开关。
- 配置写入 `/var/opt/carwith/config.json` 的 `display`（`media` / `panel` / `xviewY` / `etaY`），镜像到 `/run/carwith/display.json`。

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
4. 音频自动切换由 `carwith-mediasource` 尝试选择蓝牙媒体源，手动选择仍可兜底。

### 手机调试

应用“手机调试”页可开启/关闭只读调试接口、修改端口并显示访问地址二维码（需与车机同一手机热点）：

```text
http://<车机热点IP>:8787/
```

- `/api/status`：服务/连接/热点状态
- `/api/debug`：状态、transport/nav/media/vehicle 等快照
- `/api/logs?lines=100`：最近服务日志与应用日志
- `/api/bundle`：下载 `carwith-debug-*.tgz` 调试数据包

`carwith-netd` 每 60 秒还会在 `/var/opt/carwith/diagnostics/` 生成诊断包；分享前请脱敏。

## 开发与发布

```sh
# 离线检查（85 Python + 8 Node）
python tools/run-checks.py

# 本地构建
python tools/build-release.py --out dist --tag v0.10.3 --repo HinSIU/carwith-mgu
```

- `dev` 推送自动运行 Checks；开发测试使用 `v*-dev` tag（预发布，不更新 Store catalog）。
- 测试通过后合并 `dev → main`，打正式 `v*.*.*` tag 并推送，触发 Release workflow：自动检查、构建、发布 GitHub Release、`catalog` 与 U 盘包。
- 每次发布同步更新 `CHANGELOG.md`、Release 说明、README 版本与 U 盘包记录。

## 已知限制

- HUD 独立渲染尚未实现；当前仅规划导航数据接入。
- WLAN Direct / P2P 直连暂停调试，默认使用手机热点模式。
- 应用界面仍需更多实车验证；调试接口默认自动开启且只读但不带 Token，注意网络环境。
- 顶部 ETA 依赖 `nav.json` 的剩余里程/剩余时间/ETA 字段，缺失时自动隐藏；实车导航协议可能暂不提供这些字段。
- BC 数值依赖车型/固件 SOME/IP 与 TASU/UDS 应答，缺失时显示 `--`；G-force、功率、扭矩等为只读参考数据。
- 字体图集覆盖 GBK 与常用符号，Emoji 及极生僻 Ext-B 字符仍可能回退为 `?`。
- 调试数据包/诊断包含路名、媒体、车辆与网络等隐私信息，分享前请自行脱敏。

## 文档与许可

- [CHANGELOG.md](CHANGELOG.md) · [docs/v0.10.3-changes.md](docs/v0.10.3-changes.md)
- [docs/project-plan.md](docs/project-plan.md) · [docs/progress.md](docs/progress.md)
- [docs/v0.10.2-fixes.md](docs/v0.10.2-fixes.md) · [docs/v0.10.0-fixes.md](docs/v0.10.0-fixes.md)
- [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)

项目整体采用 **GPL-3.0-only**，按“现状”提供，不附带任何明示或默示担保。安装会修改车机 systemd 服务和显示适配层 drop-in，存在系统修改、行车安全与保修风险；**驾驶过程中请勿操作、调试或查看调试页面**，确认原厂车速/挡位/警告灯等安全信息正常显示，如出现异常立即停止使用并卸载回滚。详细声明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 及上述文档。
