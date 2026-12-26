# Projection App（WP5 待实现）

计划中的 OAP 应用 ID：`carwith_projection`。

第一阶段界面规划：

1. 连接页：模式选择、手机列表、连接/取消/断开、错误提示；
2. 导航调试页：显示 `NavState` 的候选字段（动作、距离、路名、车道、剩余距离、ETA）；
3. 调试设置页：抓包开关、日志位置、清理会话。

应用不直接实现 P2P、蓝牙、防火墙或 CarLife 协议；它通过 `/run/carwith/netd.sock` 和 `/run/carwith/nav.sock` 与接收器通信。

中控视频显示后端按实施方案 M0-T3 选型后再决定由独立应用 surface 还是独立 OEM CarLife 适配层承载。
