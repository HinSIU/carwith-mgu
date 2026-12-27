# 变更记录

本项目每次发布新版本都必须更新本文件和 GitHub Release 说明，写清改动内容、适用范围和已知限制。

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
