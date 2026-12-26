# Test Fixtures

用于离线回放/解析测试的 fixture 存放位置。

约束：

- 不提交真实完整行程、设备名、蓝牙地址或位置轨迹；
- 真实抓包先经过 `packages/lab-tools/sanitize.py`，并删除或裁剪无关 payload；
- 每个 fixture 附带简短 README，说明 CarWith/CarLife 版本、抓取场景和字段假设；
- 合成 fixture 与真机脱敏 fixture 分开命名，例如 `synthetic-*.ndjson`。
