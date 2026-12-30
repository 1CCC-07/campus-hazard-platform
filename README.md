# 校园隐患随手拍

消防通道被纸箱堵住了。谁来清理？有没有清干净？在「校园隐患随手拍」里，上报人、处置人和验收人可以沿着**同一个工单编号**，从现场照片查到整改结果。

[快速启动](#快速启动) · [第一张工单](#第一张工单) · [三端配置](#三端配置) · [系统架构](docs/ARCHITECTURE.md) · [接口文档](docs/API.md) · [演示文稿](docs/demo/校园隐患随手拍-项目演示.pdf)

![网页演示：总览看板、虚拟校园地图和模拟传感器回放](docs/preview/demo.gif)

| [总览看板](docs/preview/overview.png) | [虚拟校园地图](docs/preview/map.png) | [模拟传感器](docs/preview/sensors.png) |
| --- | --- | --- |
| 查看处理进度、逾期情况与部门负载 | 逐级放大，从区域统计定位到楼栋 | 回放读数变化，试算预警与告警阈值 |

> [!IMPORTANT]
> 本项目用于本机教学演示。校园布局为虚构示意图，传感器不连接真实设备。演示账号共用初始化口令，上传文件可直接访问。请只使用模拟资料，不要将服务暴露在公网或共享网络。详见[数据与安全边界](SECURITY.md)。

## 快速启动

推荐 Python 3.12。下载并解压源码，进入仓库根目录，按操作系统选择一组命令。FastAPI 同时提供网页和接口，SQLite 自动建库；体验网页无需安装 Node.js、桌面客户端或配置外部模型。

**Windows · PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\.venv\Scripts\python.exe tools/run_local.py
```

**macOS / Linux**

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
.venv/bin/python tools/run_local.py
```

1. 按提示设置 **12–100 个字符**的本机专用口令，首尾不要留空白。也可预先设置环境变量 `CAMPUS_DEMO_PASSWORD`。只有首次建库时用它初始化账号，之后修改变量不会重置已有口令。
2. 打开终端显示的本机服务地址。选 `admin23`，手动输入口令，就能看到总览。初始库包含 18 个演示账号、10 栋业务楼宇、7 条样例工单和 10 个模拟传感器。
3. 同一服务的 `/docs` 提供本地接口索引。按 `Ctrl+C` 停服。再次运行只需执行对应的最后一条命令。

<details>
<summary>可选：使用 Docker Compose 启动</summary>

使用支持长格式端口映射的 Compose v2。在本机设置 `CAMPUS_LOOPBACK`（宿主机回环地址）、`CAMPUS_CONTAINER_HOST`（容器内监听地址，需允许容器网络转发）和 `CAMPUS_DEMO_PASSWORD`（演示口令）。不要提交变量值或共享容器配置输出。两种启动方式使用同一端口，请勿同时运行。

```sh
docker compose up --build
```

</details>

## 第一张工单

| [整改前：出口被纸箱堵住](docs/demo/01-现场示意.jpg) | [整改后：通道恢复畅通](docs/demo/02-整改示意.jpg) |
| --- | --- |
| ![整改前示意图](docs/demo/01-现场示意.jpg) | ![整改后示意图](docs/demo/02-整改示意.jpg) |

1. **上报**：用 `reporter01` 选择「1教学楼」，填写「消防通道堆放纸箱，影响疏散」，上传左图并记下工单编号。
2. **核对派单**：切换到 `admin23`，在「事件列表」按编号查看责任部门和实际处置人。待派单可手动分派；如已合并，请按回执查看主单。
3. **整改**：用实际获派账号接单，填写清理说明，上传右图并提交。此时工单应为「待验收」，还未归档。
4. **验收**：由未上报该单的管理员对照前后照片，通过后归档。切回 `reporter01`，在「我的上报」查看结果。

| 角色 | 演示账号 |
| --- | --- |
| 上报人、处置人 | `reporter01`、`agent06` 至 `agent10` |
| 主管、复核员、管理员 | `supervisor20`、`reviewer22`、`admin23` |
| 超级管理员 | `admin` |

切换账号前请先退出。需要同时展示多个身份时，请用不同的浏览器配置文件，普通标签页可能共用登录状态。完整角色表和常见问题见[使用指南](docs/USAGE.md)。

## 三端配置

| 客户端 | 技术栈 | 运行方式 |
| --- | --- | --- |
| [网页](web/README.md) | 原生 HTML、CSS、JavaScript | 后端同源托管，无构建步骤。管理看板、地图与传感器从这里体验。 |
| [Windows 桌面](desktop/README.md) | Rust、Tauri 2、WebView2 | 自行构建，启动时通过 `--backend` 指定自己的服务。桌面程序复用网页，不包含后端。 |
| [HarmonyOS](harmony/README.md) | ArkTS、ArkUI | 默认使用设备内的模拟数据，不与后端同步。联网时需配置服务源、关闭 Mock 并重新构建。 |

## 设计要点

- **工单**：8 种状态，支持相似上报合并、退回补充、接单前撤回、验收驳回和历次整改对比。多人合并事件受保护，管理人员不能验收或退回自己的上报。
- **研判与派单**：未配置模型时使用本地规则。模型可辅助研判，部门和时限由[规则表](backend/app/rules.py)确定。助手只在用户确认且服务端校验通过后执行支持的操作。
- **虚拟地图**：[生成器](web/tools/build_campus_map.py)绘制了一个由河道分隔的双岸校园，共 56 个示意点，其中 10 栋楼宇关联工单。区域、小片区和单栋三个层级展示同一批事件，不重复计数。
- **模拟传感器**：「演示设置」只在当前页面回放，不写入数据库；列表中的模拟操作会记录读数。阈值修改与点位管理分别授权。
- **数据**：Python 默认写入 `backend/data/`，Compose 默认写入 `data/`，两者不共享。重置演示前应先停服并将对应目录移出仓库备份。浏览器草稿和会话需另行清理。

## 源码和资料

| 入口 | 内容 |
| --- | --- |
| [后端](backend/app/) · [自动化测试](backend/tests/) | FastAPI 路由、业务服务、数据库初始化与测试用例 |
| [使用](docs/USAGE.md) · [架构](docs/ARCHITECTURE.md) · [API](docs/API.md) | 使用步骤、模块边界和接口契约 |
| [需求与设计](docs/design/) | 需求规格、系统设计、数据库设计与实体关系说明 |
| [演示材料](docs/demo/) · [讲解与问答](docs/talk/) · [网页预览](docs/preview/) | 演示文稿与可编辑文字版、示意图、讲解提纲、技术说明和截图 |
| [传感器演示](docs/传感器演示.md) · [模拟数据](docs/传感器演示数据.csv) | 本机演示场景和参考读数 |

## 测试与离线自检

在仓库根目录执行。下方的 `python` 指已安装后端依赖的解释器；若未激活虚拟环境，请替换为快速启动中对应的解释器路径。

```sh
python -m pytest backend/tests -q
python -B tools/defense-local/build.py --output .tmp/offline
python -B .tmp/offline/launch.py --check
```

测试使用临时数据库。自检会在随机回环端口验证后端、样例照片和同源网页，不启动桌面端；请指定尚不存在的输出目录。需要 Windows 离线演示时，用 `--exe` 向构建脚本提供自行编译的客户端，再按[离线说明](tools/defense-local/使用说明.txt)操作。
