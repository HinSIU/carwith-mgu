# Receiver Tool

MGU 工具 ID：`carwith-receiver`，当前版本：`0.11.3`。

## 运行服务

| systemd unit | 作用 |
|---|---|
| `carwith-netd.service` | 配置/状态文件、控制 socket、周期诊断收集 |
| `carwith-navd.service` | 导航状态服务，提供 `/run/carwith/nav.sock` 与 `/run/carwith/nav.json` |
| `carwith-transport.service` | raw AF_PACKET 发现、WLAN Direct 协商调度（暂停）、降权 worker、CarLife 会话、媒体/歌词状态、抓包 |
| `carwith-mediasource.service` | 自动切换原车媒体源到已连接手机蓝牙音频；识别 CarLife 原生路由接管后停止重选 |
| `carwith-cluster.service` | 读取媒体状态并通过 `cluster-render` 绘制仪表盘中央媒体卡片 |
| `carlife.service`（原厂） | 通过独立 drop-in 加载显示/音频桥接适配层 |

## payload 结构

```text
payload/
├── common/carlife_protocol.py       # CarLife 帧格式、Protobuf 工具
├── netd/                            # 配置、状态机、防火墙、发现、控制核心
├── navd/                            # NavState 抽取、navd 服务
├── transport/                       # 发现、WLAN Direct 调度、CarLife 会话、媒体/歌词解析、显示桥接客户端
├── cluster/                         # 仪表盘媒体卡片、cluster-render 客户端、字体图集、封面解码
├── direct/                          # P18 蓝牙/wpa_supplicant 直连辅助脚本与 p2p 只读探针
├── display/                         # OEM CarLife 桥接适配层（factory-bridge.so、prepare.py、固件基线）
├── mediasource/                     # 自动蓝牙媒体源选择（Node）
├── diag/                            # 诊断包收集
└── config-default.json
```

## 运行约束

- 目标运行时：MGU 自带 `/usr/bin/node` 8.16.2（ES2017）与 `mgu-python` Python 3；
- Python 代码只使用标准库；
- `netd`、`navd`、`transport` 父进程、`mediasource` 和 OEM bridge 运行在 root/systemd 环境；
- 手机 TCP 连接由 `transport_worker.py` 在降权到 UID `61010` 后创建；
- 接收器 `component.json` 声明 `internet: true`、`uids: [61010]`，由 MGU Store 自动生成 `uids.d/carwith-receiver`。

## 中控显示/音频桥接

- `display/factory-bridge.so` 在 `carlife.service` 中加载，内部 socket 为 `/run/owner-carlife-wireless/bridge.sock`；
- `payload/display/prepare.py` 在 `carlife.service` 启动前准备运行目录；
- `install.js` 会校验原厂 `carlife`/`libCarLife.so`/`libCarLifeMedia.so` 指纹、写入 `/etc/systemd/system/carlife.service.d/99-carwith-display.conf`、重启 `carlife.service`；
- 卸载/停用时恢复 drop-in 并重启 `carlife.service`；
- `transport_worker.py` 在降权前连接桥接 socket，转发视频、音频、触控、按键和投影/导航信息；
- `factory-bridge.so` 状态 JSON 除原有音频/音乐字段外，v0.10.7 起诊断输出 `musicOemRouteState`（未 owned 时也输出真实 OEM 源状态）、`musicRouteOwned`、`pendingMusicActive`、`pendingMusicFormat`、`musicSourceAvailable`；`stop_wireless_music()` 记录停止前后的 OEM 源状态到 `/run/owner-carlife-wireless/trace.log`，路由行为不变；
- 高风险说明和回滚步骤见 `docs/v0.3.0-display-adapter.md`。

## 自动蓝牙媒体源

`payload/mediasource/mediasource.js` 读取 `/run/carwith/transport.json` 中的桥接音乐状态，通过原厂 SOME/IP 接口检查前排媒体菜单、设备列表；在满足单一蓝牙手机/单一音源且无其他投影占用时自动切换到蓝牙媒体源，并要求已有 `focusReports>=1 || nativeMusic`（`musicAnnounced`）才切换。v0.10.7 起：

- 唯一 BT 行 + 唯一已连接 BT 设备时允许无名称匹配/无 CARLIFE 角色放行（`media-config.json` 的 `uniqueRowFallback:false` 可恢复严格名称匹配；`targetReason` 对 `蓝牙音频`/`bluetooth audio` 标注 `label=generic`）；
- `flowing` 改为 `audioForwarded` 近 5 秒窗口增长（`forwardedGrowing`），记录 `lastForwarded/lastForwardedAt`；
- `bridgeActive = musicAnnounced && musicRouteState===4 && forwardedGrowing`；`verify()` 检测到后置 `sourceDone=true` 并记录 `native CarLife route active; stop reselecting`，不再判抢源/用户手动；`attempt()` 在 `bridgeActive && targetReason==='btRows=0'` 时暂停重试（`btRows=0 while CarLife route active; pausing source retries`），条件失效自动恢复；
- 快照 `/run/carwith/mediasource.json` 记录 `menuSummary`（最多 24 条）、`devicesSummary`（最多 8 条）、`selectedEntryId`（`target()` 失败前也记录）、音频/桥接字段与 `previousSessions`（最近 4 个已结束会话）；
- 逻辑基于原项目 `carlife-media-source.js` 适配（GPL-3.0-only）；详见 `docs/v0.10.7-changes.md`。

## WLAN Direct / P2P（实验性）

- `transport/direct_handoff.py` 调度 `direct/p18_bluetooth.py`、`direct/carlife_wpa_dbus.py` 和 `direct/carlife_direct.py`；
- 默认 `direct.requireFactoryBridge: true` 使用原厂 P2P bridge（`wlan_bridge`）；`false` 时允许创建临时 P2P group 与单地址 `dnsmasq`；
- `auto` 模式在未发现手机热点广播时尝试直连，发现热点广播会取消直连协商；`phone_hotspot` / `car_hotspot` 模式不尝试直连；
- `transport.json` 的 `source` / `transport` / `direct` 字段记录直连状态；诊断包中的 `commands/p2p-status.txt` 为只读 P2P 探针；
- 风险与回滚见 `docs/v0.4.0-wlan-direct.md`。

## 仪表盘媒体卡片

- `transport/media_state.py` 解析 `0x10035` 媒体信息和 `0x10036` 进度/歌词；`carwith-transport` 写入 `/run/carwith/media.json` 与 `media-cover.bin`；
- `cluster/cluster_media.js` 通过 `cluster-render` 在 `map` target（1088x480）绘制封面/背景、歌名/歌手/专辑、居中可拆分两行单句歌词和光效进度条，并在 `panel` target 绘制固定在仪表顶部的极简 xView（默认 y=22，可配 xviewY 8–120）与 BC 三页卡片；顶部 ETA 已在 v0.10.6 删除；支持 `--display-settings /run/carwith/display.json` 控制 `media`、`panel`、`xviewY`（兼容旧 `top`/`bc` 字段，忽略旧 `etaY`）；
- `cluster/vehicle_bridge.js` 订阅 `FrontCCU.statusRotaryEncoderState` 并把 iDrive 旋钮事件写入 `/run/carwith/knob.json`（供 `carwith-ui` 的 `xview-adjust` 模式消费）；SOME/IP 不可用时只写 `available:false`，不影响车辆数据；
- `mediasource/` 在前端媒体源被桥接/投屏抢回时自动重选蓝牙音频，v0.10.7 改用 `bridge.audioForwarded` 近 5s 增长判断音频是否流动，并在 CarLife 原生路由接管的 `bridgeActive` 状态下停止重选/重试；状态写入 `/run/carwith/mediasource.json`（含 `previousSessions`），运行时开关为 `/var/opt/carwith/media-config.json`；
- 依赖 `cluster-render >= 0.11.4`；字体图集来自 Noto Sans CJK（OFL 1.1），客户端/JPEG 解码器来源见 `payload/cluster/` 许可文件；
- 风险与回滚见 `docs/v0.5.0-cluster-media.md`。

## 构建与测试

```sh
python tools/run-checks.py
python tools/build-release.py --out dist --tag v0.11.3-dev --repo HinSIU/carwith-mgu
```

当前测试覆盖协议帧、配置、状态机、nft 规则、发现解析、诊断收集、WLAN Direct 配置/辅助脚本/调度、媒体/歌词解析、仪表盘卡片渲染、`navd`、显示桥接记录、CarLife 会话转发、安装钩子/drop-in 还原以及媒体源选择。

## 已知限制

- 实车验证网络模式为手机热点上行；WLAN Direct 已暂停调试；
- 仪表盘媒体卡片首次实现，歌词是否出现取决于手机 CarWith/CarLife 推送，尚待实车验证；
- `netd.sock` 手动连接控制仍是基础核心；
- 车机热点模式保留代码路径但未作为主要验证模式；
- 仅允许固件 `P18_23w44.2-1-3`；
- 应用（`carwith_projection`）当前仅提供最小状态页。
