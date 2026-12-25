<div align="center">

# 🧬 Cell Tide

**创造物种，定义行为，观察生命的涌现。**

一个可编程的多人细胞生命实验世界。

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Status](https://img.shields.io/badge/status-alpha-E6A23C?style=flat-square)
![License](https://img.shields.io/badge/license-GPL--3.0-2B6CB0?style=flat-square)
![World](https://img.shields.io/badge/simulation-2D-38A169?style=flat-square)

[English](README.md) · 简体中文

</div>

---

## 探索生命世界

创造你的物种，让它与其他玩家共享同一个世界。细胞可以觅食、繁殖、连接、合作与竞争。你可以用流程图拖拽设计行为、编写 Python 规则，或接入本地智能体；所有行动由服务端按照世界规则裁决。

- 🧩 **构建策略：**拖方块、连箭头画出行为流程图，或编写自己的行为代码。
- 🦠 **生长与协作：**将细胞连接成有机体，在不同尺度上协调行动。
- 🌍 **创造世界：**选择世界预设、感知模式，或自定义世界规则。
- 🔌 **自由扩展：**通过 Python 接口和协议开发智能体或其他界面。

## 下载与开始

Cell Tide 是免费的开源游戏。下载[游戏压缩包](https://github.com/angushushu/celltide/archive/refs/heads/main.zip)并解压（也可以克隆本仓库；各个版本以及桌面和安卓客户端在[发布页](https://github.com/angushushu/celltide/releases)）。需要 **Python 3.10 或更高版本**，其余依赖第一次启动时自动安装。

- **Windows：**双击 `Start-Game.bat`。
- **macOS / Linux：**在终端运行 `./start-game.sh`。

想一个人先玩，Windows 双击 `Start-Game.bat`，macOS / Linux 运行 `./start-game.sh`：它会启动服务端和客户端，并在浏览器里打开[物种实验室](http://localhost:8081/)。镜头会对准你的细胞，地图上的卡片带你走完第一局；开局不久会来一群“原住民”作对手。多人游戏时，服主运行 `Start-Server.bat` 或 `./start-game.sh server`（[世界观察台](http://localhost:8080/)），每位玩家运行 `Start-Client.bat` 或 `./start-game.sh client`。加入其他服务器时，在物种实验室右上角的“连接与资料”里输入其 WebSocket 地址。

**在 Linux 服务器上开服：**

```bash
git clone https://github.com/angushushu/celltide.git && cd celltide
./start-server.sh
```

它会装好依赖，注册开机自启的服务并启动，然后显示玩家要填的地址。`./start-server.sh status`、`logs`、`port 25565` 等用来管理，`./start-server.sh help` 列出全部命令。云服务器还要在控制台的安全组里放行游戏端口（默认 TCP 8765）。更新时运行 `git pull`，再运行一次 `./start-server.sh`。

<details>
<summary>手动启动</summary>

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt

# 在两个终端分别运行
.\venv\Scripts\python.exe -m server.main
.\venv\Scripts\python.exe -m client.main
```

macOS/Linux 使用 `venv/bin/python`。更多配置和启动方式见[完整说明](docs/overview_en.md)。

</details>

## 文档

| 内容 | 指南 |
| :--- | :--- |
| 物种与本地智能体 | [物种流程图](docs/SPECIES_FLOW_zh.md) · [物种编程指南](docs/automaton_zh.md) · [HTTP 智能体示例](examples/local_agent_service.py) |
| Cell、Entity 与 Unity | [多尺度接口](docs/MULTISCALE.md) |
| 服主与玩法 | [地图、速度、出生、计分板、公屏与连接形态](docs/GAMEPLAY_zh.md) · [实时指挥：圈选、流程图宏、代码宏与游戏模式](docs/COMMAND_zh.md) · [界面](docs/UI_zh.md) |
| 世界与感知 | [世界规则](docs/world_rules_zh.md) · [感知与世界清单](docs/WORLD_MANIFEST_zh.md) · [可移动方块](docs/BLOCKS_zh.md) · [野生动物与 2.5D 视角](docs/WILDLIFE_zh.md) · [界面设计](docs/UI_zh.md) |
| 核心与协议 | [核心标准](docs/CORE_STANDARD_zh.md) · [核心评估](docs/CORE_REVIEW_zh.md) |
| 更多 | [完整说明（英文）](docs/overview_en.md) · [示例](examples/) · [测试](tests/) |

## 参与和许可证

欢迎提交问题、分享物种和世界、发起合并请求，见 [CONTRIBUTING.md](CONTRIBUTING.md)。Cell Tide 是自由软件，以 [GNU 通用公共许可证 第 3 版或更新版本](LICENSE)发布：你可以使用、研究、分享和修改它；分发修改版时须同样以此许可证开源。

> **Alpha 阶段：**世界采用二维模拟，立体效果和 2.5D 视角是视觉呈现。Unity 目前是客户端本地协调视图，不是服务端持久群体。当前版本没有身份验证和传输加密，请在可信网络中使用，并只运行可信的 Python 规则。

---
<div align="center"><sub>简单规则，生命系统，无限可能。</sub></div>
