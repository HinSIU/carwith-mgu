# CarWith MGU Bridge

独立的 BMW MGU / iDrive 7 CarWith 无线接收与导航投影项目。新项目不修改原 `mgu-carlife-plus` 项目，也不修改原厂 CarLife 文件。

- 第一阶段实施方案：[docs/phase1-implementation-plan.md](docs/phase1-implementation-plan.md)
- 当前进度：[docs/progress.md](docs/progress.md)
- 协议笔记：[docs/carlife-protocol-notes.md](docs/carlife-protocol-notes.md)

## 当前范围

第一阶段 MVP：独立接收器 + CarWith 无线连接 + 中控投屏/音频 + 高德导航数据采集为 `NavState`。

当前仓库处于第一阶段开发初期：

- 已完成项目骨架、协议帧/Protobuf 基础库、实验抓包/回放/导航解码工具；
- 已实现 `netd` 的配置、状态机、会话级 nft 规则、发现解析/快照和本地控制核心；
- 已实现 `navd` 最小服务、默认 `nav.sock`/`nav.json` 状态持久化；
- 已实现自动发现与最小 CarLife transport：raw AF_PACKET 发现手机、7 通道握手、控制帧抓包、导航候选帧转发给 `navd`；
- 已实现 OEM CarLife 显示桥接适配层：`display/factory-bridge.so`、`prepare.py`、`install.js` drop-in 管理（高风险阶段，见 `docs/v0.3.1-display-adapter.md`）；
- 已实现 `mediasource` 自动切换车机蓝牙媒体源，解决 CarWith 音乐已传输但原车音频路由未接通的问题；
- 已实现内置诊断收集：`netd` 每 60 秒生成诊断包，也可手动立即生成；
- 已实现接收器工具与最小 OAP 应用打包：`component.json`、`install.js`、systemd units、`tools/build-release.py`、`catalog.json` 和 GitHub Actions 自动发布；
- `transport`、真实 WLAN Direct/热点驱动、中控显示后端和导航投影渲染尚在后续工作包中。

## 目录结构

```text
packages/
├── receiver-tool/payload/
│   ├── common/              # CarLife 帧格式、Protobuf 工具
│   ├── netd/                # 网络守护进程逻辑（配置/状态机/防火墙/发现）
│   └── navd/                # NavState 候选解析与生命周期
├── lab-tools/               # 抓包代理、回放、导航解码、脱敏
└── projection-app/          # 应用骨架（WP5）
tests/
└── python/                  # 离线单元测试
docs/                        # 实施方案、协议笔记、进度
tools/                       # 本地检查脚本
```

## 本地检查

```sh
python tools/run-checks.py
```

或单独运行测试：

```sh
python -m unittest discover -s tests/python -p "test_*.py" -v
```

生成接收器工具包和 Store 目录：

```sh
python tools/build-release.py --out dist
```

产物：

```text
dist/
├── carwith_projection@0.3.1.tgz
├── carwith-receiver@0.3.1.tgz
├── catalog.json
└── receiver-fixture/       # 解包校验用的本地目录
```

推送 `v*.*.*` tag 时，`.github/workflows/release.yml` 会运行检查、构建并发布版本 Release 以及 `catalog` Release。

## 诊断数据导出

接收器 `carwith-netd` 会每 60 秒自动生成诊断包：

```text
/var/opt/carwith/diagnostics/carwith-diag-latest.tgz
```

需要立即导出时执行：

```sh
/var/opt/mgu-python/current/bin/python3 /var/opt/carwith-receiver/current/payload/diag/collect_diag.py
```

诊断包包含服务状态、网络/防火墙输出、journal 日志、`/run/carwith` 状态、UID 文件和配置，可能包含路名/设备地址等隐私信息，调试完成后请删除。

## 实验室工具

抓包代理（把车机接收器对手机的连接经由本机转发并记录）：

```sh
python packages/lab-tools/carlife_proxy.py \
  --phone 192.168.43.2 \
  --out captures/session.ndjson
```

解码导航候选字段：

```sh
python packages/lab-tools/decode_nav.py \
  --capture captures/session.ndjson --track
```

回放捕获的 `phone->car` 帧：

```sh
python packages/lab-tools/carlife_replay.py \
  --capture captures/session.ndjson --bind 127.0.0.1
```

抓包文件可能包含位置、设备名和蓝牙地址；对外分享前使用 `packages/lab-tools/sanitize.py` 脱敏，并且不要提交真实抓包到仓库。

## 待完成的关键验证

1. 真机 CarWith 4.0.25/4.1 抓包，确认 `0x10030/0x10035/0x10036/0x10026` 与高德导航字段的真实语义；
2. WLAN Direct 蓝牙/P2P/DHCP 真机链路；
3. 中控显示后端选型（独立 OAP 视频 surface 或独立 OEM CarLife 适配层）；
4. MGU Store 安装包和专用 UID `61010` 的部署验证；
5. 真车断开/重连/卸载后的资源清理验证。

## 许可证

本项目采用 GPL-3.0-only。参考项目与第三方说明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
