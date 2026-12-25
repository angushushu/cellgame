<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/logo-dark.svg">
  <img src="docs/images/logo-light.svg" alt="Cell Tide" width="100">
</picture>

# Cell Tide

**创造物种，定义行为，观察生命的涌现。**

一个可编程的多人细胞生命实验世界。

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Status](https://img.shields.io/badge/status-alpha-E6A23C?style=flat-square)
![License](https://img.shields.io/badge/license-GPL--3.0-2B6CB0?style=flat-square)
![World](https://img.shields.io/badge/simulation-2D-38A169?style=flat-square)

[English](README.md) · 简体中文

</div>

![四个物种共享一个世界：沙漠、森林和雪原组成的悬浮大陆](docs/images/world.webp)

**这里的每个生物都由程序驱动，而程序由你来写**。画一张流程图、写几行 Python，或者接入一个神经网络，你的细胞就会在同一个实时世界里觅食、繁殖、连成身体，和别人的物种争夺地盘。

<img src="docs/images/play.webp" alt="一个物种铺满森林，直到遇上对手" width="100%">

<sub>真实对局里的约二十秒：粉色物种铺满森林，迎面撞上对手。</sub>

## 你可以做什么

### 不写代码，设计一个物种

从七个原型里挑一个开始改：拖方块、连箭头、点应用，细胞从下一次决策起就按新方案行动。

![流程图编辑器：判断和动作用箭头相连](docs/images/flowchart.webp)

### 随时接管，实时指挥

像即时战略游戏一样，按住右键圈出细胞，按键下令：移动、进攻、觅食、扩张、守住、撤退。没有圈到的细胞继续按程序生活。命令也可以自己编。

![物种实验室：圈选的细胞正在执行进攻](docs/images/command.webp)

### 用 Python 写

```python
def decide_cell(cell):
    if cell.food_here > 0:
        return cell.eat()
    empty = cell.empty_neighbors()
    if empty and cell.energy >= 13:
        return cell.reproduce(empty[0])
    return cell.wait()
```

规则可以控制单个细胞、一个相连的身体，或你的所有个体。代码只在你的电脑上运行，不会上传；服务器只收到行动，并逐个检查是否合法。

### 让 AI 来玩

通过一个小小的本地 HTTP 服务，可以接入任何模型；也可以从自带的三个开始。它们只依赖 NumPy，每个个体都有自己的记忆或信念。

| 物种 | 怎么决策 | 对第一个物种的细胞份额* |
| :--- | :--- | :--- |
| [强化学习](examples/rl_species/README_zh.md) | 通过对局训练出的小型策略网络 | — |
| [主动推理](examples/active_inference/README_zh.md) | 对栖息地的信念，加上计数得到的世界模型 | 24% ± 3 |
| [深度主动推理](examples/deep_active_inference/README_zh.md) | 两个小网络：一个管信念，一个估计期望自由能 | 58% ± 4 |

<sub>* 默认世界里 48 局离线对局中，占双方细胞总数的平均份额。你的物种能做得更好吗？</sub>

服务端运行时，这条命令让其中最强的一个上场：

```powershell
.\venv\Scripts\python.exe -m client.main --rules examples\deep_active_inference\rules.py --open-browser
```

### 开一个自己的世界

森林、沙漠、雪原、岩浆和季节，还有自己过日子的野兔、鹿和狼。地图大小、速度、玩家能看多远、计分板比什么都由你定，也可以用 Python 写世界规则。观察台实时显示整个世界。

![世界观察台：全景地图、计分板和世界设置](docs/images/observatory.webp)

## 下载与开始

Cell Tide 是免费的开源游戏。下载[游戏压缩包](https://github.com/angushushu/celltide/archive/refs/heads/main.zip)并解压（也可以克隆本仓库）。需要 **Python 3.10 或更高版本**，其余依赖第一次启动时自动安装。

- **Windows**：双击 `Start-Game.bat`。
- **macOS / Linux**：在终端运行 `./start-game.sh`。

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

另有连接服务器用的[桌面客户端](desktop/README.md)和[安卓客户端](android/README.md)，目前没有现成的安装包，需要自己构建。

## 文档

| 内容 | 指南 |
| :--- | :--- |
| 物种与本地智能体 | [物种流程图](docs/SPECIES_FLOW_zh.md) · [物种编程指南](docs/automaton_zh.md) · [HTTP 智能体示例](examples/local_agent_service.py) · [会学习的物种](examples/deep_active_inference/README_zh.md) |
| Cell、Entity 与 Unity | [多尺度接口](docs/MULTISCALE.md) |
| 服主与玩法 | [地图、速度、出生、计分板、公屏与连接形态](docs/GAMEPLAY_zh.md) · [实时指挥：圈选、流程图宏、代码宏与游戏模式](docs/COMMAND_zh.md) · [性能与流量](docs/PERFORMANCE_zh.md) |
| 世界与感知 | [世界规则](docs/world_rules_zh.md) · [感知与世界清单](docs/WORLD_MANIFEST_zh.md) · [可移动方块](docs/BLOCKS_zh.md) · [野生动物与 2.5D 视角](docs/WILDLIFE_zh.md) · [界面设计](docs/UI_zh.md) |
| 核心与协议 | [核心标准](docs/CORE_STANDARD_zh.md) · [核心评估](docs/CORE_REVIEW_zh.md) |
| 更多 | [完整说明（英文）](docs/overview_en.md) · [示例](examples/) · [测试](tests/) |

## 参与和许可证

欢迎提交问题、分享物种和世界、发起合并请求，见 [CONTRIBUTING.md](CONTRIBUTING.md)。Cell Tide 是自由软件，以 [GNU 通用公共许可证 第 3 版或更新版本](LICENSE)发布：你可以使用、研究、分享和修改它；分发修改版时须同样以此许可证开源。

> **Alpha 阶段**：世界采用二维模拟，立体效果和 2.5D 视角是视觉呈现。Unity 目前是客户端本地协调视图，不是服务端持久群体。当前版本没有身份验证和传输加密，请在可信网络中使用，并只运行可信的 Python 规则。

---
<div align="center"><sub>简单规则，生命系统，无限可能。</sub></div>
