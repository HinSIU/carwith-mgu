# CarWith MGU Bridge — 第一阶段实施方案（历史）

> **状态：历史文档。** 本文记录第一阶段（MVP）的实施与验收方案；其中 WLAN Direct 优先、第二阶段全屏地图/转向卡片等设想已被取代。
> 当前生效的项目计划见 [project-plan.md](project-plan.md)：v0.6.0 后产品主线为 **仪表盘展示（中央屏 + BC 多功能卡）** 和 **HUD 展示（导航相关数据，具体内容/布局待定）**。

- 版本：0.1
- 日期：2026-12-26
- 目标车型：2023 BMW G32 630GT，MGU / iDrive 7，带 HUD
- 固件基线：`P18_23w44.2-1-3`
- 手机基线：小米 CarWith `4.0.25-20261125`，CarLife+ 组件 `8.8.5`
- 文档范围：新项目第一阶段（MVP）的详细实施、验收与测试方案

---

## 1. 第一阶段目标

### 1.1 一句话目标

> 建立一个**独立的新项目**，在不修改原 `mgu-carlife-plus` 项目、不覆盖原厂文件的前提下，完成 CarWith 无线连接、中控投屏与音频输出，并抓取和解析高德导航数据，输出统一的 `NavState`，为第二阶段的仪表盘/HUD 渲染做准备。

### 1.2 第一阶段用户可见效果

1. MGU Store 可安装新的接收器工具和独立应用入口；
2. 手机打开 CarWith 后，可通过 WLAN 连接到车机接收器；
3. 车机中控显示 CarWith 画面，音频通过原车音响输出；
4. 基本触控、返回、音量等输入可用；
5. 手机高德开始导航后，接收器能够采集 CarWith 导航消息并输出解析后的 `NavState`；
6. 断开连接后无残留进程、IP 地址、P2P group、DHCP 进程或 nft 规则；
7. 仪表盘和 HUD 在第一阶段保持原车显示，不做渲染接管。

### 1.3 第一阶段不包含

- 仪表盘转向卡片、ETA、车道引导；
- HUD 转向箭头、路名、车道显示；
- 仪表盘全屏地图、小地图、路口放大图；
- Cockpit+ 风格完整仪表皮肤、车辆传感器、胎压、油温、媒体卡片；
- `cluster-render` 接入和图层冲突处理；
- 完整道路驾驶场景优化。

这些内容放到第二阶段和第三阶段，但第一阶段的数据结构和模块边界必须为其预留接口。

---

## 2. 总体架构

### 2.1 运行单元

```text
                         ┌─────────────────────────────┐
手机 CarWith + 高德 ─────┤ 蓝牙 RFCOMM / WLAN / TCP     │
                         └──────────────┬──────────────┘
                                        │
                      ┌─────────────────▼─────────────────┐
                      │ carwith-netd（root，systemd）      │
                      │ - 蓝牙协商                        │
                      │ - wpa_supplicant P2P D-Bus        │
                      │ - DHCP / 接口 / IP                │
                      │ - 发现快照                        │
                      │ - nft 会话租约                    │
                      └─────────────────┬─────────────────┘
                                        │ /run/carwith/netd.sock
                      ┌─────────────────▼─────────────────┐
                      │ carwith-transport（专用 UID 61010）│
                      │ - CarLife TCP / 握手 / 分包        │
                      │ - 视频 / 音频 / 控制消息            │
                      │ - 导航原始消息提取                 │
                      │ - 调试抓包                         │
                      └───────┬─────────────────┬─────────┘
                              │                 │
              ┌───────────────▼──────┐   ┌──────▼──────────────┐
              │ 中控显示/音频后端     │   │ carwith-navd        │
              │ 技术选型见 M0-T3      │   │ NavState 归一化      │
              │ - OEM CarLife 适配层  │   │ 超时/清理/日志      │
              │   或独立投屏后端      │   └──────┬──────────────┘
              └───────────────┬──────┘          │
                              │                 │ /run/carwith/nav.sock
                              │          ┌──────▼──────────────┐
                              └─────────►│ carwith 应用/调试页  │
                                         │ 连接管理 + NavState  │
                                         └─────────────────────┘
```

### 2.2 进程与权限矩阵

| 进程 | 身份 | 职责 | 禁止事项 |
|---|---|---|---|
| `carwith-netd` | root | D-Bus、接口、P2P、DHCP、nft、蓝牙协商 | 不解析 CarLife 业务包；不长期持有手机 TCP |
| `carwith-transport` | 专用 UID `61010` | CarLife TCP、协议解析、媒体/导航分流 | 不修改网络接口、不写 nft、不读手机文件 |
| 显示后端 | 按 M0 选型确定 | 接收视频/音频/输入并由中控呈现 | 不直接访问手机网络 |
| `carwith-navd` | 专用 UID 或应用 UID | 导航字段映射、NavState 生命周期 | 不直接访问 P2P/蓝牙 |
| OAP 应用 | OAP 应用 UID | 设置、连接状态、调试面板、入口 | 不执行 root 操作 |

所有 Unix Socket 使用 `SO_PEERCRED` 校验调用者身份；配置和状态文件使用 root 所有权和 `0600/0640` 权限。

### 2.3 车机目录

```text
/run/carwith/
├── netd.sock                 # netd 控制/事件
├── nav.sock                  # NavState 事件
├── status.json               # 当前网络/会话状态
├── nav.json                  # 最近一次 NavState
├── discovery/
│   ├── phones-wlan0.json
│   ├── phones-wlan1.json
│   └── phones-wlan_bridge.json
└── capture/                  # 仅调试开启时存在

/var/opt/carwith/
├── config.json               # 用户模式选择、设备记忆
├── auto-connect.json         # 已确认手机的 interface + MAC
├── layout.json               # 第二阶段预留
└── captures/                 # 可选脱敏抓包
```

---

## 3. 关键设计决策

### D1：新项目使用独立 ID 和独立 UID

- 工具 ID：`carwith-receiver`
- 应用 ID：`carwith_projection`
- 传输 UID 候选：`61010`
- 不使用原项目的 `jackiez-*` ID 和 `61001` UID；
- 不使用共享 `nobody` / `65534`；
- `61010` 安装前需确认未被系统账号或其他服务占用，并避开 `mgu-updater` 动态池（`<= 60000`）；
- 接收器 `component.json` 声明：

```json
{
  "internet": true,
  "uids": [61010]
}
```

由 MGU Store 自动生成 `/var/opt/mgu-uplink/uids.d/carwith-receiver`，不手工写文件。

### D2：中控显示后端做技术选型门

第一阶段必须交付“中控能看到 CarWith 画面”，但不能在未验证前把全部实现绑定到某一种显示方案。先定义统一接口：

```text
DisplayBackend
  start({width, height, codec, title})
  pushVideo(frame, pts)
  pushAudio(service, pcm)
  pushInput(event)
  close()
```

M0 阶段做 2 天限时验证，比较两条路径：

- **路线 A：独立 OAP 应用渲染视频**
  - 优点：不依赖原厂 CarLife 进程；
  - 风险：需确认 MGU 应用平台是否提供可用的全屏视频 surface、帧率、音频和触控接口；
  - 若 30fps 级全屏视频 + 音频 + 输入无法稳定实现，则放弃该路线作为第一阶段主路径。

- **路线 B：独立实现的 OEM CarLife 显示/音频适配层**
  - 思路：新项目自研适配层，接入现有原厂 CarLife 的显示/音频平面，让原厂 HMI 继续负责中控显示和音频路由；
  - 约束：不修改原厂文件，使用可卸载的 drop-in/适配文件；安装前校验固件和原厂文件指纹；卸载完整恢复；
  - 不复用原项目 `factory-bridge` 代码，不把 `mgu-carlife-plus` 作为运行时依赖。

**决策规则：** 先在真车上做路线 A 的最小验证；若无法在限时内证明稳定全屏视频和音频，则第一阶段采用路线 B。无论选哪条，`carwith-transport`、`carwith-netd` 和 `carwith-navd` 接口不变。

### D3：WLAN 优先直连，保留回退

连接模式：

1. `direct_p2p`：Wi-Fi Direct 优先；
2. `phone_hotspot`：车机通过 `mgu-uplink` 连接手机热点；
3. `car_hotspot`：车机热点 `wlan_bridge`，手机接入。

第一阶段的硬目标是打通 `direct_p2p` 端到端链路；同时保留 `phone_hotspot` / `car_hotspot` 作为已掌握基线，避免直连实验阻塞中控投屏和导航协议采集。

### D4：第一阶段只采集和解析导航，不渲染仪表/HUD

第一阶段输出统一 `NavState` 并通过日志/调试页验证。`NavState` 字段设计需兼容第二阶段 `cluster-render` 渲染，但第一阶段不接入 `cluster-render`。

### D5：运行时与构建

- MGU 上 Node.js 为 `8.16.2`，JS 代码只使用 ES2017 语法，不使用可选链、空值合并等；
- `netd`、抓包/回放工具使用 MGU 的 Python 3 环境（`mgu-python` 依赖）；
- 需要原生代码时使用 `zig cc -target x86_64-linux-gnu.2.24` 交叉编译；
- 所有交付包由新项目自己的 `tools/build-release.py` 生成，不修改原项目。

---

## 4. 模块详细设计

### 4.1 `carwith-receiver` 安装与生命周期

#### 文件与组件

```text
packages/receiver-tool/
├── component.json
├── install.js
├── payload/
│   ├── netd/
│   ├── transport/
│   ├── discovery/
│   ├── navd/
│   └── config-default.json
└── units/
    ├── carwith-netd.service
    ├── carwith-transport.service
    └── carwith-navd.service
```

#### 安装流程

1. 检查固件版本/关键原厂文件指纹，不符合基线时拒绝并输出诊断；
2. 检查 `mgu-python` 可用；存在 `mgu-uplink` 时记录其状态但不强制要求；
3. 写入 payload、配置模板、systemd unit；
4. 运行 `mgu-deploy` 自动同步 `uids.d/carwith-receiver`；
5. 启动 `carwith-netd`、`carwith-navd`，`carwith-transport` 按需启动或保持空闲；
6. 写入安装状态文件，支持回滚和卸载恢复。

#### 卸载流程

- 停止服务、断开 P2P、清理运行时 socket/快照；
- 清理可能残留的临时 nft 规则和 DHCP 进程；
- 删除新项目文件，保留/清理用户配置按约定处理；
- 恢复任何安装时创建的 drop-in；不删除原厂文件。

### 4.2 `carwith-netd`（网络守护进程）

#### 控制协议

Unix Socket `/run/carwith/netd.sock`，采用一行一个 JSON 对象：

请求：

```json
{"id": 1, "cmd": "status"}
{"id": 2, "cmd": "discover", "interfaces": ["wlan0", "wlan1", "wlan_bridge"]}
{"id": 3, "cmd": "connect", "mode": "direct", "mac": "aa:bb:cc:dd:ee:ff", "control": "wlan0"}
{"id": 4, "cmd": "cancel", "session": "..."}
{"id": 5, "cmd": "disconnect", "session": "..."}
```

事件：

```json
{"event": "state", "session": "...", "state": "BT_HANDSHAKE", "message": "..."}
{"event": "state", "session": "...", "state": "RUNNING", "local": "192.168.49.1", "peer": "192.168.49.2", "interface": "p2p-wlan0-0"}
{"event": "error", "session": "...", "code": "CARLIFE_P2P_GROUP_OR_IPV4_UNAVAILABLE"}
```

`status.json` 至少包含：

```json
{
  "version": 1,
  "mode": "direct_p2p",
  "state": "RUNNING",
  "session": "…",
  "interface": "p2p-wlan0-0",
  "local": "192.168.49.1",
  "peer": "192.168.49.2",
  "peerMac": "aa:bb:cc:dd:ee:ff",
  "updatedAt": 1700000000000
}
```

#### 配置

`/var/opt/carwith/config.json`：

```json
{
  "version": 1,
  "mode": "auto",
  "direct": {
    "enabled": true,
    "controlInterface": "auto",
    "groupPrefix": "p2p"
  },
  "hotspot": {
    "requireDirect": false
  },
  "debug": {
    "capture": false,
    "logRawFrames": false
  }
}
```

#### 发现模块

- 使用 raw `AF_PACKET` + BPF 过滤器捕获 UDP 7999 的 `CarlifeHost` 广播；
- 或者使用 UDP 监听 + ARP 表补全来源信息；
- 支持接口白名单：`wlan0`、`wlan1`、`wlan_bridge`、`p2p-*`；
- 维护 8.5 秒存在时间窗口，最多 16 个设备；
- 快照写入 `discovery/phones-<iface>.json`，记录 `address`、`seenAt`、`mac`；
- 以专用 UID 写入/读取，目录权限 `0700`，禁止跟随符号链接；
- 设备身份使用 `interface + mac`，自动连接时按此匹配。

#### WLAN Direct 状态机

```text
IDLE
  → PRECHECK          检查固件/接口/wpa_supplicant D-Bus/手机配对
  → BT_HANDSHAKE      蓝牙 RFCOMM 协商，获得 P2P/WLAN 信息
  → P2P_GROUP_CREATE  创建临时 group（GO 优先）
  → DHCP_READY        分配地址并启动单地址 DHCP
  → PHONE_JOINED      ARP/邻居表确认手机加入
  → EGRESS_READY      仅对目标 peer/端口安装会话 nft 租约
  → TCP_PROBE         transport 探测 CarLife 端口
  → RUNNING
  → CLEANUP           group/DHCP/地址/nft 全部清理
```

关键规则：

- 优先选择未被 `mgu-uplink` / 车机热点占用的空闲接口；
- 临时 group 不持久化（`persistent=false`）；
- 子网选择 `192.168.49.0/24` 到 `192.168.58.0/24` 中无冲突的网段；
- DHCP 只发放一个地址，网关/DNS 可选；
- 蓝牙协商采用可解码的帧日志模式，先在 M0 抓包确认消息格式；
- 每个状态更新写入日志和 `status.json`，禁止静默失败。

#### 其他两种模式

- `phone_hotspot`：
  - 检测 `/run/mgu-uplink/status.json` 为 `online`；
  - 从接口和路由中确定可用 `wlan0/wlan1`；
  - 依赖 `uids.d/carwith-receiver` 允许专用 UID 出站；
  - 发现、TCP 连接与直连模式共用 transport。

- `car_hotspot`：
  - 接口固定为 `wlan_bridge`；
  - 通过 `carwith-egress-helper` 为目标 peer 创建带 `timeout 45s` 的 nft 规则；
  - 只允许 CarLife 端口和新连接状态；
  - 会话/取消/失败必须关闭 helper 并删除规则。

#### 防火墙规则模板

仅允许目标 peer、目标端口、专用 UID：

```nft
add set ip filter carwith_<session> { type ipv4_addr; flags timeout; }
add element ip filter carwith_<session> { <peer-ip> timeout 45s }
insert rule ip filter output oifname "<iface>" meta skuid 61010 \
  ip saddr <local-ip> ip daddr @carwith_<session> \
  tcp dport { 7240, 8240, 9240, 9241, 9242, 9340, 9440 } \
  ct state new accept comment "carwith_<session>"
```

- 不写全局放行规则；
- 清理时按 comment 查找并删除 rule/set；
- 每次规则变更后检查返回码并记录日志；
- `uids.d` 和 `mgu-uplink` 负责手机热点接口的 UID 白名单，不重复造规则。

### 4.3 `carwith-transport`

#### 启动与身份

- 由 systemd 或 `netd` 在会话建立后启动；
- 初始以 root 连接本机受保护资源/创建必要 socket，完成 bridge 初始化后按需降权到 `61010`；
- 所有与手机的 TCP 连接在降权后创建；
- 只读写 `/run/carwith` 下授权文件，不修改网络接口。

#### TCP 与协议

- 端口集合：`7240, 8240, 9240, 9241, 9242, 9340, 9440`（按实际握手结果选路）；
- 握手、版本协商、CarWith 4.0.25 / 4.1 协议差异做成 `protocol_version` 适配器；
- 分包：固定头 + payload；对超长包、非法长度、乱序做防护；
- 命令服务先全部走统一 `CommandRouter`，未知 service ID 只记录不崩溃；
- 视频、音频、控制通道分别有有界队列；视频积压时丢旧帧，不能让控制通道卡死；
- 断线、手机切后台、蓝牙断开、Wi-Fi 漫游均触发会话结束和 cleanup。

#### 媒体与输入输出

```text
TransportSession
  ├─ onVideo(frame, pts)   → DisplayBackend.pushVideo
  ├─ onAudio(service, pcm)→ DisplayBackend.pushAudio
  ├─ onCommand(service, payload) → CommandRouter
  └─ onInput(event)        ← App/Backend 输入回调
```

第一阶段需要验证：

- 音乐音频通道；
- 导航语音通道；
- 视频帧率和分辨率；
- 基本触控坐标映射、返回、音量；
- 断开后音频通道释放，不残留静音/占用。

### 4.4 `carwith-navd` 与 CarWith 导航解析

#### 原始采集

- 在 `transport` 中提供调试开关：
  - `capture.enabled = true` 时记录原始控制消息到 `/var/opt/carwith/captures/`；
  - 文件格式：NDJSON 元数据 + 二进制 payload，按 service id 分层；
  - 默认关闭，抓包前提示可能包含位置/设备信息，提交到仓库前必须脱敏；
- 记录未知 service ID，方便 CarWith 升级后分析。

#### 重点探测服务

优先抓取并分析：

- `0x10030`
- `0x10035`
- `0x10036`
- `0x10026`
- 其他导航/路线/状态相关 service

已知消息头/字段只作为线索，不能作为最终字段定义；所有字段映射必须由真实 CarWith 抓包和回放验证。

#### 统一 `NavState`

```json
{
  "version": 1,
  "active": true,
  "source": "carwith-amap",
  "timestamp": 1700000000000,
  "maneuver": {
    "type": "turn",
    "modifier": "left",
    "roundaboutExit": 0,
    "exitNumber": ""
  },
  "distanceToManeuverMeters": 350,
  "remainingDistanceMeters": 12500,
  "remainingTimeSeconds": 1080,
  "etaEpochSeconds": 1700001080,
  "roadName": "中环路",
  "nextRoadName": "京藏高速",
  "exitName": "",
  "lanes": [
    { "directions": ["straight"], "active": true }
  ],
  "then": null,
  "speedLimit": 80,
  "junctionImage": null,
  "raw": {
    "service": 0
  }
}
```

生命周期：

- 收到导航激活消息 → `active=true`；
- 每次更新刷新 `timestamp`；
- 超过 6 秒无更新 → `stale=true`（第二阶段据此清空 HUD/仪表）；
- 收到导航结束消息或会话断开 → `active=false`，写入 `nav.json`；
- 非法/超大/无法解析的 payload 进入 `raw` 诊断，不覆盖有效的 `NavState`。

#### 输出接口

- 原子写入 `/run/carwith/nav.json`；
- 通过 `/run/carwith/nav.sock` 推送 NDJSON 事件：

```json
{"event":"nav","state":{...}}
{"event":"clear","reason":"stale"}
```

第一阶段只要求调试页和日志能看见这些事件。

### 4.5 OAP 应用 `carwith_projection`

第一阶段界面保持精简：

1. **连接页**
   - 当前模式、连接状态、手机列表；
   - `自动 / WLAN Direct / 手机热点 / 车机热点` 选择；
   - 连接、取消、断开按钮；
   - 错误码与下一步提示。
2. **导航调试页**
   - 显示 `NavState`：动作、距离、路名、车道、剩余距离、ETA；
   - 不渲染到仪表/HUD，只用于验证解析正确。
3. **调试设置页**
   - 开启/关闭协议抓包；
   - 查看最近日志位置；
   - 重启/清理会话按钮（仅开发模式）。

应用不直接实现 P2P/蓝牙/防火墙逻辑，只调用 `netd` 和读取 `nav` 状态。

### 4.6 实验与回放工具

```text
packages/lab-tools/
├── carlife_proxy.py       # 手机↔接收器透明代理，按 service 分流抓包
├── carlife_replay.py      # 回放控制/视频/音频 fixture
├── decode_nav.py          # 通用 protobuf 字段探测 + NavState 候选映射
├── fake_wpa.py            # 模拟 wpa_supplicant D-Bus / 命令适配器
└── sanitize.py            # 去除 MAC、设备名、位置、账号等隐私字段
```

抓包/回放工具只用于实验室和开发模式，不进入默认运行路径。

---

## 5. 实施工作包（WBS）

### WP0：新项目初始化

- 创建 `carwith-mgu` 仓库、许可证、README、目录结构；
- 确定采用 GPL-3.0-only，保留 MPL-2.0 第三方客户端的版权说明（如后续使用）；
- 建立基础 CI：JS 语法检查、Python compileall、JSON 校验；
- 建立版本与构建脚本骨架。

**产出：** 可提交的空项目骨架和文档。
**预计：** 0.5 天。

### WP1：实验工具与基线抓包

- 完成 `carlife_proxy.py`、`decode_nav.py`、`carlife_replay.py` 最小版本；
- 在现有可工作的热点模式下抓取 CarWith 连接、视频、音频和控制消息；
- 启动高德导航，抓取并脱敏导航消息；
- 保存 fixture 与字段分析报告，确认第一阶段导航数据来源是否可用；
- 同步记录热点模式下的连接、断开、重连日志。

**退出条件：**
- 能在离线环境回放控制消息；
- 能识别至少一组导航消息 service 和候选字段；
- 能确认 CarWith 4.0.25 实际使用的协议版本与端口。

**预计：** 2–3 天。

### WP2：`netd` 与 WLAN Direct PoC

- 实现配置、状态机、Unix socket 控制协议；
- 实现发现捕获与快照；
- 实现 wpa_supplicant D-Bus 适配器、临时 P2P group、DHCP、地址清理；
- 实现蓝牙 RFCOMM 握手适配器（先抓包确认格式）；
- 实现会话 nft 规则和清理；
- 实现手机热点/车机热点回退模式探测。

**退出条件：**
- 模拟测试覆盖状态转换、超时、取消、失败清理；
- 真机至少完成一次 P2P group 建立与手机加入；
- 记录 WLAN Direct 全链路每一步的成功/失败证据。

**预计：** 4–6 天。

### WP3：transport 与中控显示/音频

- 实现 CarLife TCP 连接、握手、分包和协议适配；
- 实现 control/video/audio 分流和有界队列；
- 完成 M0-T3 显示后端技术选型；
- 实现所选 DisplayBackend 适配器；
- 打通中控画面、音乐、导航语音、基础输入；
- 处理断开、异常退出、音频释放。

**退出条件：**
- CarWith 中控出画且音频正常；
- 连续播放/投屏 10 分钟稳定；
- 断开后无残留进程/音频占用；
- 显示后端失败时返回明确错误，不拖垮 netd。

**预计：** 5–8 天（取决于显示后端选型结果）。

### WP4：`navd` 与导航解析

- 实现原始控制消息捕获开关和脱敏保存；
- 编写字段映射与 `NavState` 转换；
- 实现会话/导航状态生命周期和超时清理；
- 实现 `nav.json` 与 `nav.sock` 输出；
- 对真实高德导航路由进行验证：开始、转向变化、重算路线、退出、断开。

**退出条件：**
- 导航调试页可实时显示动作、距离、路名、车道、剩余距离、ETA；
- 导航退出/断线后 `NavState` 正确清空；
- 对真实 fixture 有离线回放测试。

**预计：** 3–4 天。

### WP5：应用与 MGU Store 打包

- 实现独立 OAP 应用连接页、导航调试页、设置页；
- 编写 `component.json`、应用清单、安装/激活/检查/卸载脚本；
- 配置 `internet: true`、`uids: [61010]`；
- 生成 catalog、离线 USB 包和本地测试包；
- 验证重复安装、升级、卸载、回滚、权限和残留清理。

**退出条件：**
- MGU Store 可安装/卸载/更新；
- 自动生成 `uids.d/carwith-receiver`；
- 应用页面能完成连接控制和导航调试查看。

**预计：** 2–3 天。

### WP6：集成、实车验收与文档

- 编写单元测试/协议回放测试/模拟集成测试；
- 在车机上进行三种网络模式测试与异常恢复测试；
- 记录 WLAN Direct 实车结果与已知限制；
- 完成 `docs/`：架构、网络模式、协议字段、NavState、安装、测试、故障排查；
- 输出第一阶段演示记录和下一阶段接口冻结版本。

**预计：** 3–4 天。

### 总工期建议

- 单人开发预计 3–4 周；
- WP1 和 WP2/WP3 的显示后端验证可部分并行；
- 若 WLAN Direct 在手机/驱动层出现不可绕过限制，立即保留热点回退，继续 WP3–WP6，不把整个第一阶段阻塞在直连调试上。

---

## 6. 测试计划

### 6.1 单元测试

- `netd` 状态机：合法转换、超时、取消、错误清理；
- 蓝牙/P2P/DHCP/接口适配器：mock 命令输出，验证不会调用错误命令；
- nft 规则生成与清理：只允许目标 peer/端口，按 comment 精确删除；
- 发现快照：TTL、子网校验、非法包过滤、MAC 身份匹配；
- CarLife 帧解析：截断包、超长包、未知 service、乱序/重复；
- `NavState` 转换：有效导航、部分字段缺失、超长文本、非法数值、stale、clear；
- JSON 协议和配置读写；
- 安装/卸载/回滚逻辑。

### 6.2 离线回放测试

- 用真实抓包 fixture 回放完整连接过程；
- 回放高德导航从开始到结束的控制消息；
- 验证断线、重连、导航中途重算；
- 不需要真实手机即可在 CI/本机运行。

### 6.3 真车集成测试矩阵

| 场景 | 验收结果 |
|---|---|
| WLAN Direct 首次连接 | 建立 group、手机入网、CarWith 出画 |
| WLAN Direct 取消/超时 | 无残留 group、IP、dnsmasq、nft |
| 手机热点回退 | `mgu-uplink` 在线时可连接出画 |
| 车机热点回退 | `wlan_bridge` 动态租约可连接出画 |
| 音乐播放 | 原车音响正常出声、无静音占用 |
| 高德导航开始 | `NavState.active=true`，动作/距离/路名更新 |
| 导航重算路线 | 动作和距离更新，不卡在旧值 |
| 退出高德导航 | `NavState.active=false` 或超时清除 |
| 手机断开 Wi-Fi/蓝牙 | 会话结束，中控提示，资源释放 |
| 车机休眠/唤醒后重连 | 服务恢复，无旧状态/旧规则 |
| 连续运行 10 分钟 | 画面/音频/状态无崩溃、无内存持续增长 |
| 重复安装/升级/卸载 | 文件和运行状态清理完整，可恢复 |

### 6.4 验收门禁

第一阶段完成必须同时满足：

- [ ] 新项目包可安装、卸载、重装；
- [ ] `uids.d/carwith-receiver` 自动生成且内容正确；
- [ ] 至少一种 WLAN 模式稳定出画、出声；
- [ ] WLAN Direct 有端到端实测记录或明确的阻塞层报告；
- [ ] 高德导航 `NavState` 可实时输出并能在调试页看到；
- [ ] 断开后无残留网络/防火墙/进程；
- [ ] 未修改原 `mgu-carlife-plus`、原厂二进制和 Cockpit+；
- [ ] 离线测试 + 真车验收记录归档。

---

## 7. 风险与应对

| 风险 | 影响 | 应对 |
|---|---|---|
| WLAN Direct 在 MGU/手机侧存在未明限制 | 目标 1 延期 | M0 分层抓证；保留热点回退，不阻塞其他工作包 |
| 独立 OAP 应用无法稳定渲染全屏视频 | 中控投屏无法按路线 A 实现 | M0-T3 限时验证；失败则采用独立 OEM CarLife 适配层 |
| CarWith 不下发高德转向元数据 | 第二阶段无法做矢量导航 | WP1 先验证；若确实无导航控制消息，第二阶段改走视频裁剪/OCR方案并重新评估 |
| CarWith 版本升级改变协议 | 连接或导航解析失效 | 版本适配器 + 原始字段抓包 + 未知 service 日志 + 回归 fixture |
| 防火墙/接口清理不彻底 | 影响车机网络或其他应用 | 会话 ID + timeout + systemd 清理 + 卸载兜底清理 |
| 专用 UID 冲突 | 导致放行错误或权限问题 | 安装前检查 UID；固定候选 `61010` 并纳入测试 |
| 中控/音频异常影响驾驶 | 安全风险 | 先停车测试；异常自动释放后端；不在第一阶段接管仪表/HUD |
| 许可证合规 | 发布风险 | 新项目 GPL-3.0-only；MPL 客户端单独保留声明；不复制原项目代码 |

---

## 8. 第一阶段交付物

1. 新仓库 `carwith-mgu` 及完整源码；
2. 可安装的 `carwith-receiver` 工具包；
3. 可安装的 `carwith_projection` 应用包；
4. 协议抓包/回放工具和脱敏 fixture；
5. `NavState` 规范与真实导航解析日志；
6. 单元测试、回放测试和真车验收报告；
7. 第一阶段演示记录：
   - 手机 CarWith 连接；
   - 中控投屏与音频；
   - 高德导航 `NavState` 实时输出；
   - 断开清理结果；
8. 第二阶段接口冻结说明：
   - `NavState` schema；
   - `nav.sock` 事件；
   - 显示后端抽象接口；
   - 预留 `cluster-render` 接入点。

---

## 9. 第二阶段衔接（已被新计划取代）

> v0.6.0 后项目计划已调整：后续产品主线只保留 **仪表盘展示（中央屏 + BC 多功能卡）** 和 **HUD 展示（导航相关数据，具体内容/布局待定）**，不再以全屏地图、CarWith 视频裁剪或仪表转向卡片为后续方向。详见 [project-plan.md](project-plan.md)。
>
> 下面是第一阶段时的原始设想，仅保留作为历史参考：
>
> 1. 引入 `cluster-render` 客户端；
> 2. 用 `NavState` 渲染仪表转向卡片、ETA、车道；
> 3. 用 `NavState` 渲染 HUD 矢量导航；
> 4. 实现与原厂导航、Maps on cluster、Cockpit+ 的冲突让出；
> 5. 以后再做 CarWith 视频裁剪、仪表小地图和全屏地图。
