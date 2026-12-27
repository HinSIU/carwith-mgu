# 第一阶段进度

更新时间：2026-12-27

当前发布版本：`v0.4.1`

| 工作包 | 状态 | 已完成 | 待完成 |
|---|---|---|---|
| WP0 项目初始化 | 完成 | 目录骨架、GPL-3.0-only 许可、README、CHANGELOG、CI、检查脚本、实施方案 | 持续维护文档 |
| WP1 实验工具与基线抓包 | 完成 | 帧/Protobuf 基础库、抓包代理、回放、导航解码、脱敏工具；真机媒体/导航抓包；确认 `0x10035` 媒体记录、`0x10036` 播放进度 | 更多 CarWith 版本/手机的兼容性抓包 |
| WP2 netd 与网络模式 | 进行中 | 配置、状态机、会话 nft 规则、发现解析、本地控制核心；手机热点上行模式已实车验证；WLAN Direct 配置、直连辅助脚本和诊断探针已接入 `carwith-transport` | WLAN Direct 实车验证（蓝牙协商 / P2P / DHCP / 清理）；`netd.sock` 手动控制直连；车机热点模式实车验证 |
| WP3 transport 与中控投屏 | 进行中（手机热点已实车验证，WLAN Direct 待实车验证） | raw AF_PACKET 自动发现、CarLife 7 通道握手、UID 61010 降权、视频/音频/触控/按键转发、原厂 CarLife 显示桥接；`v0.4.1` 增加首帧/视频流看门狗，断连 12 秒后自动结束会话并清理原厂 CarLife 状态；WLAN Direct 直连会话复用同一 worker | WLAN Direct 实车验收与故障修复 |
| WP3 音频路由 | 完成 | `carwith-mediasource.service` 自动切换到蓝牙媒体源；实车验证自动出声 | 多手机/多音源场景细化 |
| WP4 navd 与导航解析 | 进行中 | `NavState` 生命周期；实车确认 `0x10026` module 2 与 `0x10030` 转向/距离/路名数据；已送入原厂桥接 guidance | 完整字段枚举/车道/ETA 映射、独立仪表/HUD 渲染 |
| WP5 应用与 MGU Store 打包 | 进行中 | 接收器工具/最小 OAP 应用打包、GitHub Actions Release 与 catalog 自动发布、诊断收集；应用 `requires.carwith-receiver` 自动安装/更新依赖 | 应用连接控制页、导航调试页、设置页 |
| WP6 集成与实车验收 | 进行中 | 实车验证安装、手机热点连接、中控显示、自动蓝牙音频、导航数据采集 | 完整验收测试矩阵、WLAN Direct 实车验收、长时间道路测试 |

## 当前可运行检查

```sh
python tools/run-checks.py
```

## 当前限制

1. **WLAN Direct / P2P 仍为实验性**：`v0.4.0` 已在 `carwith-transport` 接入蓝牙协商、wpa_supplicant P2P / 原厂 `wlan_bridge` 和直连辅助脚本，但尚未完成实车验证；当前已实车验证的仍是手机热点上行模式。默认 `auto` 模式在没有手机热点广播时会尝试直连，可通过 `mode: "phone_hotspot"` 或 `direct.enabled: false` 关闭。
2. **独立仪表/HUD 渲染尚未实现**：已采集 `0x10030` 导航数据并转发到原厂 CarLife 桥接层，但使用 `cluster-render` 的 Cockpit+ 风格仪表卡片/HUD 矢量导航和全屏地图仍在后续。
3. **应用界面**：`carwith_projection` 目前是 Store 安装与状态占位页面，连接控制/调试界面待完善；`netd.sock` 的手动直连控制仍待接入。
4. **固件限制**：仅允许 `P18_23w44.2-1-3`，固件文件指纹不匹配时拒绝安装。
5. **发布规则**：每次新版本必须同步更新 `CHANGELOG.md` 和 GitHub Release 说明。
