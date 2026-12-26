# 第一阶段进度

更新时间：2026-12-26

| 工作包 | 状态 | 已完成 | 待完成 |
|---|---|---|---|
| WP0 项目初始化 | 基本完成 | 目录骨架、LICENSE、README、CI、检查脚本、实施方案 | 仓库远程/发布配置、版本号约定 |
| WP1 实验工具与基线抓包 | 进行中 | 帧/Protobuf 基础库、代理抓包、回放、候选导航解码、脱敏工具和测试 | 真机 CarWith/高德抓包、真实 fixture、字段确认 |
| WP2 netd 与 WLAN Direct | 进行中 | 配置、状态机、会话 nft 规则、发现解析/快照、本地控制核心/socket 骨架 | 真实 wpa_supplicant/蓝牙/DHCP 驱动、手机热点/车机热点驱动、真机验证 |
| WP3 transport ????? | ??? | raw AF_PACKET ???CarLife 7 ????????? worker?????/???????? OEM ????????v0.3.1??????? | ????????/??????????? |
| WP4 navd 与导航解析 | 进行中 | 候选 `NavState`、`0x10026` 模块状态、`0x10030` 候选字段、stale/clear、最小 `navd` 服务与 `nav.sock`/`nav.json`；已修正 0x10035/0x10036 媒体语义 | 真实导航字段映射、导航结束/线路重算、需要中控显示后端进入导航流程 |
| WP5 应用与 MGU Store 打包 | 进行中 | 接收器工具 `component.json`、`install.js`、systemd units（netd/navd）、最小 OAP 应用 `carwith_projection`、内置诊断收集、`tools/build-release.py`、`catalog.json` 和 GitHub Actions 自动发布 | 真机安装/卸载测试、应用页面后续连接控制 |
| WP6 集成与实车验收 | 未开始 | — | 真车测试矩阵、验收报告、演示记录 |

## 当前可运行的离线检查

```sh
python tools/run-checks.py
```

## 已知阻塞与决策点

1. **中控显示后端**：需要在真车验证独立 OAP 应用视频 surface；失败则采用独立 OEM CarLife 适配层。
2. **WLAN Direct**：需要真车确认蓝牙协商、P2P group、DHCP、防火墙各阶段耗时和失败点。
3. **高德导航元数据**：需要真实 CarWith 抓包确认导航消息字段和活动状态；当前解析器为 `candidate-v0`。
4. **临时放通清理**：部署新项目前删除旧手工文件 `/var/opt/mgu-uplink/uids.d/jackiez-carlife-receiver`（内含 `65534`），由新项目 `uids.d/carwith-receiver` 自动生成 `61010`。
