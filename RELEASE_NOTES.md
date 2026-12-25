# Cell Tide 0.3.1

这一版解决远程服务器流量大、刚进入就灭绝的问题，并让 Linux 服务器一条命令就能开服。

- **大地图的网络流量约为以前的百分之一**：512×512 的世界从每秒约 300 KB 降到约 2 KB，进入世界时的下载从约 1.2 MB 降到约 60 KB。规则和物种程序得到的数据不变（[做法和测量](https://github.com/angushushu/celltide/blob/main/docs/PERFORMANCE_zh.md#网络流量)）。
- **刚进入时不再因为网络慢而灭绝**：第一次交回决定之前最多等 30 秒，之后仍是连续 3 刻没有交回才判定掉线。
- **Linux 服务器一条命令开服**：`git clone` 后运行 `./start-server.sh`，它会装依赖、注册开机自启的服务并启动。

新旧版本可以互相连接。**服务器和客户端都更新后**流量才会减少；只更新服务器，也能解决刚进入就灭绝的问题。

## 下载哪一个

| 文件 | 适合 |
| :--- | :--- |
| `CellTide-….zip` | **一个人玩或开服务器**。完整游戏（服务器和客户端），需要 Python 3.10 或更高版本，第一次运行自动安装依赖。解压后 Windows 双击 `Start-Game.bat`，macOS / Linux 运行 `./start-game.sh`；Linux 服务器运行 `./start-server.sh` |
| `CellTide-…-win-x64.exe` | Windows 客户端 |
| `CellTide-…-mac-arm64.dmg`、`…-mac-x64.dmg` | Mac 客户端：Apple 芯片、Intel |
| `CellTide-…-linux-x86_64.AppImage` | Linux 客户端 |
| `CellTide-…-android-arm64.apk` | 安卓 7.0+ 手机客户端 |

桌面和安卓客户端不用装 Python，但**不带服务器**：要有人用 zip 开服务器，再在“连接与资料”里填它的地址，例如 `ws://192.168.1.20:8765`。

安装包都没有签名，系统可能拦截：Windows 选“更多信息 → 仍要运行”，Mac 在“系统设置 → 隐私与安全性”里允许打开，安卓要允许安装未知来源的应用。

## 0.3.0 的新内容

0.3.0 是第一个开源版本（GPL-3.0-or-later）。游戏原名 CellGame，从那一版起叫 **Cell Tide**。

- **实时指挥**：右键拖出任意形状的选区圈选细胞或个体，按快捷键下令；内置移动、进攻、觅食等宏。
- **地图里的公屏和计分板**：像 Minecraft 一样，回车聊天，右上角计分板，按住 Tab 看完整列表；服主用 `scoreboard=cells|peak|kills|alive|off` 选排名项，旧的 `leaderboard` 仍然有效；加入、离开和灭绝会在公屏播报。
- **物种流程图**：“流程图”标签取代“手动选择”：拖方块、连箭头设计物种行为，七个原型都是现成的流程图，旧的行为组合自动转换且行为完全不变。
- **流程图宏和代码宏**：同一个流程图编辑器给实时指挥编排命令；也可以直接用 Python 写宏，任何流程图都能“复制为代码”，生成的代码与流程图的决定完全相同。
- **游戏模式**：服务器可选混合、自动（只跑物种程序）、手动（只能实时指挥）。
- **默认世界重新调过**：地图 128×128、移动费 1，物种更早相遇，胜负更多取决于设计而不是出生点；想要以前的世界，设置 `world-size=256`、`move-cost=2`（[测试数据](https://github.com/angushushu/celltide/blob/main/docs/GAMEPLAY_zh.md#默认世界)）。
- **第一局**：镜头自动对准自己的细胞，默认 2.5D 视角，地图上有四步新手引导；一个人玩时会来一个“原住民”捕食者作对手（`natives=solo|off`）；每次启动都是新的世界，出生点的食物更均匀。
- **服务器设置**：地图大小、游戏速度、出生点与出生距离、排行榜开关；连接形态获得进食加成。
- **界面**：黑白极简像素风格，可切换浅色；野生动物和生态群落。
- **立体画面**：2.5D 视角改用显卡绘制：悬在云海上的大陆、连绵的地形、随风摆动的草、叶片分明的树、风吹出的沙纹、雪地和沙地上的足迹、阳光和影子、战争迷雾，果冻一样的细胞有细胞核、存粮和表情，有皮毛和骨架、会走会跑会低头吃草的动物，移动、繁殖、攻击和死亡都有动作；可以旋转镜头。没有 WebGL 2 的浏览器自动用简化画面（[说明](https://github.com/angushushu/celltide/blob/main/docs/WILDLIFE_zh.md#25d-视角)）。
- **桌面版和安卓试玩版**：同一套界面和立体画面，不用装 Python（[桌面版](https://github.com/angushushu/celltide/blob/main/desktop/README.md)、[安卓版](https://github.com/angushushu/celltide/blob/main/android/README.md)）。触屏上单指拖动，双指缩放和旋转，也能圈选下令。
- **画面更新更及时**：物种实验室随世界的每一刻更新，不再每 1.2 秒抽样一次。
- **更快**：默认大小的世界里，服务器每一刻的计算时间减少约四成，物种程序约快五倍，细胞越多差距越大；规则结果逐位不变（[测量](https://github.com/angushushu/celltide/blob/main/docs/PERFORMANCE_zh.md)）。
- **关得干净**：按 Ctrl+C 或结束服务端时，不再偶尔卡住并一直占着端口。
- **改名**：命令和 Python 包现在叫 `celltide`。旧的 `import cellgame…` 仍然可用，浏览器里存的宏和设置会自动搬过来。
- **一键启动**：Windows 的 `Start-Game.bat` 和 macOS / Linux 的 `start-game.sh`。

## 已知限制

- 实时指挥和游戏模式由客户端执行，服务器无法核实，适合朋友之间或可信网络。
- 没有身份验证和加密传输；只运行可信的 Python 物种程序。
- 界面和大部分文档目前是中文。
