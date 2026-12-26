# Lab Tools

实验与协议诊断工具，不进入车机默认运行路径。

## 1. 抓包代理 `carlife_proxy.py`

在实验室中把接收器指向本机代理，再将连接转发到手机上的 CarWith 服务端：

```sh
python carlife_proxy.py --phone <phone-ip> --bind 0.0.0.0 --out captures/session.ndjson
```

- 监听 CarLife 的 7 个 TCP 通道端口；
- 原样转发字节，不修改握手；
- 将每个帧的元数据写入 NDJSON，并将 payload 写入 `.payloads` 目录；
- 默认使用抓包文件同目录下的 `<name>.payloads/`，可用 `--payloads-dir` 指定。

## 2. 导航候选解码 `decode_nav.py`

```sh
python decode_nav.py --capture captures/session.ndjson
python decode_nav.py --capture captures/session.ndjson --track
```

- 默认只输出 `0x10026/0x10030/0x10035/0x10036` 的 protobuf 树和候选字段；
- `--track` 按时间顺序模拟 `NavTracker`，输出 `nav` / `clear` 事件；
- `--all-services` 输出所有已捕获 service 的 protobuf 树。

当前字段映射为 `candidate-v0`，必须用真机抓包确认。

## 3. 回放服务 `carlife_replay.py`

作为手机端服务器回放抓包中的 `phone->car` 帧：

```sh
python carlife_replay.py --capture captures/session.ndjson --bind 127.0.0.1
```

通过 `--ports`/代码接口可在测试中重映射端口；CLI 默认使用真实 CarLife 端口。

## 4. 脱敏 `sanitize.py`

```sh
python sanitize.py captures/session.ndjson captures/session.sanitized.ndjson
```

仅处理 NDJSON 元数据中的 MAC、手机号、UUID 和敏感字段名；二进制 payload 仍需人工检查后再分享。

## 5. 注意事项

- 真实抓包可能包含位置、道路名、蓝牙地址和设备名；
- 不要把 `captures/` 目录或真实 payload 提交到 git；
- 代理仅在隔离实验环境使用，生产路径不依赖本工具。
