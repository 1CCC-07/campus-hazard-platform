# 校园隐患随手拍 · Windows 桌面版

桌面端用 Tauri 2 内嵌仓库的 `web/`，不包含后端和数据库。每次启动必须显式提供服务根地址，不会自动探测或回退到其他服务。

## 构建

运行需要 Windows x64 和 Microsoft Edge WebView2 Runtime。编译还需要 Rust 稳定版（MSVC 工具链）、Visual Studio C++ Build Tools 和 Windows SDK。

在仓库根目录运行以下 PowerShell 命令。仓库未分发 Cargo 锁文件，首次编译会解析并获取依赖，在本地生成锁文件；若要离线编译，需要事先准备完整的依赖与索引缓存。

```powershell
cargo build --release --features tauri/custom-protocol --manifest-path desktop/src-tauri/Cargo.toml
if ($LASTEXITCODE -ne 0) { throw '桌面编译失败' }
```

若需要安装包，可在具备 Node.js 和 npm 的环境进入 `desktop/`，执行 `npm install` 和 `npm run build`，输出目录是 `src-tauri/target/release/bundle/`。修改前端、配置或 Rust 源码后必须重新构建。

## 启动

先按[项目说明](../README.md)启动自己的后端，再在仓库根目录运行：

```powershell
$origin = Read-Host '请输入可信后端的服务根地址'
& .\desktop\src-tauri\target\release\campus-hazard-desktop.exe "--backend=$origin"
```

- `--backend=` 只接受一个 HTTP(S) 服务源（协议、主机和可选端口）。不要加 `/api/v1`、凭据、查询参数或片段。直接双击程序不会连接任何服务。
- 跨设备联调请使用可信 HTTPS 服务，并允许桌面 WebView 的跨源请求。参数只对本次启动有效。桌面端在加载页面前设置 `window.CH_BACKEND`；按服务源隔离 WebView2 会话和草稿，请勿强制共用数据目录。
- 演示按钮只填入账号，密码由所连接后端的管理者设置。只使用虚构数据。

参数模块单测：`cargo test --manifest-path desktop/src-tauri/Cargo.toml --lib backend::tests`，不依赖运行中的后端。
