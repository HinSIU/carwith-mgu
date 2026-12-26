# Receiver Tool（payload 开发中）

计划中的 MGU 工具 ID：`carwith-receiver`，当前版本 `0.3.1`。

## 当前已实现的 Python 组件

```text
payload/
├── common/carlife_protocol.py   # 帧格式、protobuf 工具
├── netd/
│   ├── config.py                # /var/opt/carwith/config.json 校验与原子写入
│   ├── state_machine.py         # 会话状态机
│   ├── firewall.py              # 限定 peer/端口/UID 的 nft 租约
│   ├── discovery.py             # CarlifeHost 广播解析与快照
│   ├── core.py                  # 控制命令与会话核心
│   └── netd.py                  # 本地 NDJSON Unix socket 入口
└── navd/nav_state.py            # 候选 NavState 解析与生命周期
```

## 运行约束

- 目标运行时：MGU 自带 `/usr/bin/node` 8.16.2（ES2017）与 mgu-python Python 3；
- 当前 Python 代码只用标准库，不依赖第三方包；
- `netd`、`navd` 需要 root 权限；`transport` 后续将降权到专用 UID `61010`；
- 已提供 `carwith-netd.service` 与 `carwith-navd.service`。

## 打包骨架

已实现：

- `component.json`：`carwith-receiver`、`mguHmi: ["ID7"]`、`internet: true`、`uids: [61010]`；
- `install.js`：payload 校验、平台/Python 检查、默认配置初始化（保留已有配置）；
- `units/carwith-netd.service`：启动 `/var/opt/mgu-python/current/bin/python3 .../payload/netd/netd.py`；
- `units/carwith-navd.service`：启动 `/var/opt/mgu-python/current/bin/python3 .../payload/navd/navd.py`；
- `units/carwith-transport.service`：启动发现与 CarLife transport 监督进程，worker 降权到 UID 61010；
- `units/carwith-mediasource.service`：自动选择已连接手机的蓝牙媒体源；
- `tools/build-release.py`：生成 `carwith-receiver@0.3.1.tgz`、`carwith_projection@0.3.1.tgz`、`catalog.json` 和 `receiver-fixture/`；
- 安装钩子与产物结构由 `tests/python/test_receiver_build.py`、`tests/python/test_navd.py` 覆盖。

`transport` 已包含发现、握手和协议捕获的最小实现；中控显示后端和音频路由尚未加入该工具包。

## 关键设计

- `FirewallGuard` 仅对指定接口、目标 peer、目标端口、UID `61010` 和 45 秒会话租约放行；
- `DiscoveryTable` 严格执行 8.5 秒存在窗口、最多 16 个设备、接口白名单和 MAC/地址校验；
- `NavTracker` 的字段语义当前为 `candidate-v0`，需要真机 CarWith/高德抓包确认后再冻结；
- `NullDriver` 是 WP2 的占位实现，真实 WLAN Direct/热点驱动在 `netd/drivers/` 中加入并注入 `DaemonCore`。
