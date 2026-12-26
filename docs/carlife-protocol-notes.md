# CarLife / CarWith 协议笔记（用于互操作与实验）

本文件记录在目标 P18 基线环境中观察到的线协议事实，作为新项目自研实现的协议参考。所有字段语义以真机 CarWith 抓包为准；当前导航字段为候选映射。

## 1. TCP 通道与端口

CarLife 无线会话打开 7 个 TCP 通道：

| 索引 | 端口 | 名称 | 帧头 |
|---:|---:|---|---|
| 0 | 7240 | control | 8 字节：`u16 length, 2 字节保留, u32 service` |
| 1 | 8240 | video | 12 字节：`u32 length, u32 timestamp, u32 service` |
| 2 | 9240 | music | 12 字节：`u32 length, u32 timestamp, u32 service` |
| 3 | 9241 | navigation_audio | 12 字节：`u32 length, u32 timestamp, u32 service` |
| 4 | 9242 | speech_audio | 12 字节：`u32 length, u32 timestamp, u32 service` |
| 5 | 9340 | command | 8 字节：`u16 length, 2 字节保留, u32 service` |
| 6 | 9440 | aux | 12 字节：`u32 length, u32 timestamp, u32 service` |

所有多字节整数为大端序。payload 上限按 8 MiB 做防护。

## 2. 连接握手中的观察点

控制通道（端口 7240）上观察到以下 service：

- `0x10002`：协议版本校验；测试中 CarWith 会发送 `08 01`（field 1 = 1）。
- `0x10004`：手机信息；发送后主机回复 `0x18003`（设备信息）和 `0x18007`（视频参数，默认 1920×720@30）。
- `0x10008`：视频编码初始化；主机回复 `0x18009` 请求视频开始，并在支持投影信息时发送 `0x18045` 订阅。
- `0x1004b`：手机鉴权；主机回复 `0x1804c`。
- `0x10051`：PCM 能力查询；主机回复 `0x18052`。

设备信息 `0x18003` 的示例（暂不写成新项目必需常量）：

```text
field 1  = Linux
field 4  = BMW
field 5  = x86_64
field 10 = MGU
field 13 = Harman
field 14 = P18
field 24 = V3.34.0_ML
```

## 3. 媒体通道观察

- 视频：`0x20001` 负载为编码帧；视频心跳 `0x20002` 周期性发送。
- 音乐：`0x30001` 初始化格式（`rate/channels/bits` 的 protobuf 字段 1/2/3）；`0x30006` PCM 数据；`0x30002/0x30003/0x30004` 为状态/结束控制；`0x30007` 编码音频。
- 导航语音：`0x40001/0x40002/0x40003`。
- 语音通道：`0x50002/0x50003/0x50004/0x50006`。
- 触控：命令通道 `0x68001`，protobuf 字段 1=action、2=x、3=y。
- 按键：命令通道 `0x68008`，protobuf 字段 1=按键码（如 `0x1f/0x20` 媒体键）。

## 4. 导航候选服务

以下 service 被列为第一阶段重点抓包和解析对象，但语义仍标记为 `candidate-v0`：

- `0x10026`：投影模块状态。已观察到的嵌套结构：
  - field 1：内部项目数量；
  - field 2（可重复）：嵌套消息 `{ field 1: module_id, field 2: 0|1 }`；
  - 测试中 module 2 表示导航模块活动状态，module 3 表示音乐模块状态。
- `0x10030`：候选转向/导航记录。当前候选字段：
  - field 1：动作/类型码（varint）；
  - field 2：修饰/类型码（varint）；
  - field 3：道路名（UTF-8 字符串）；
  - field 4：未知常量/字段（varint）；
  - field 5：到下一动作距离（候选，单位米）；
  - field 7：可选 PNG/JPEG 图片（如路口放大图）。
- `0x10035`：媒体记录（封面/标题/歌手/专辑/歌词等），每条约 26 KB，不是导航主数据。
- `0x10036`：媒体播放进度（候选字段 1 为毫秒；实车抓包 120 秒内从 43180 递增到 164597），不是导航数据。
- `0x10030`：尚未在真实 CarWith 媒体会话中观察到；会话期间 `0x10026` 的 module 2（导航模块）始终为 0，需要真正进入 CarWith 导航显示流程后再确认。

## 5. 发现广播

- UDP 端口：`7999`
- 负载：ASCII `CarlifeHost`（11 字节）
- 目标：当前子网广播地址
- 过滤器要求：以太网 IPv4、无 IP 选项/分片、UDP 长度匹配、源地址在目标子网内且不是网络地址/广播地址、源 MAC 非组播/非全零。
- 快照版本 2 记录 `version`、`interface`、`devices[{address, seenAt, mac}]`。

## 6. 隐私与脱敏

真实抓包包含位置、道路名、设备名、蓝牙地址和可能的位置轨迹。提交到仓库或共享前必须：

1. 使用 `packages/lab-tools/sanitize.py` 脱敏元数据；
2. 不要提交包含原始位置/设备信息的 payload；
3. 只为协议字段验证保留最小化、不可识别真实行程的 fixture。
