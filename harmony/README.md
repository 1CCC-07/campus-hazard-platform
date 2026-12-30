# 校园隐患随手拍 · HarmonyOS 客户端

本目录是 ArkTS / ArkUI 的 Stage 工程，含 `entry` 模块，适用于手机和平板。提供上报、任务、整改、验收、消息、草稿和助手等页面。管理后台请使用 Web 或桌面端。

## 导入和构建

1. 用匹配工程版本的 DevEco Studio 打开本目录，安装相应 HarmonyOS SDK 并同步工程。工程模型、编译与目标 SDK 为 `26.0.1`，兼容版本为 `5.0.0(12)`，见[工程构建配置](build-profile.json5)和[模块构建配置](entry/build-profile.json5)。
2. 选择 `default` 产品与 `entry` 模块，在 IDE 中构建 HAP。已配好 Hvigor 命令环境时也可在本目录运行 `hvigorw assembleHap`。仓库不包含构建缓存或预构建 HAP。
3. 按设备要求在本地 IDE 中自行完成调试和安装配置，不要提交个人配置。默认包名 `local.demo.campushazard` 仅用于本地演示。如改包名，请同步更新[应用清单](AppScope/app.json5)、[卡片跳转](entry/src/main/ets/system/widget/TaskBoardCard.ets)和[实况窗跳转](entry/src/main/ets/system/liveview/LiveViewBridge.ets)。

## 默认离线演示

[Config.ets](entry/src/main/ets/common/Config.ets) 默认启用 `USE_MOCK`，`BASE_ORIGIN` 留空。登录页选择上报人 `reporter01`、处置人 `agent06`、主管 `supervisor20`、复核员 `reviewer22` 或超管 `admin`，确认账号后点登录。Mock 无需密码、不生成会话令牌，仅用于展示虚构数据。

[MockSeed.ets](entry/src/main/ets/data/MockSeed.ets) 提供 11 个用户、10 栋楼和 8 个事件。进程重启后事件重置且需重新选择身份；图片为占位图，风险预警入口隐藏。离线演示不能替代真实鉴权或服务端权限验证。

## 连接自有后端

编辑 [Config.ets](entry/src/main/ets/common/Config.ets)，为 `BASE_ORIGIN` 填写设备可达的可信 HTTPS 服务源，只填协议、主机与可选端口，不加末尾斜杠或 `/api/v1`。再将 `USE_MOCK` 改为 `false`，重新构建并安装。未配置服务时请求不会发出。请求日志默认关闭。

联网模式下，演示按钮仅填入账号，需手动输入对应后端设置的密码。登录会话按服务源区分；本地草稿按用户编号保存。切换环境前请清理旧草稿或清除应用数据，不要将实际部署配置写入仓库。

维护时可参照[客户端回归检查表](spec/README.md)。
