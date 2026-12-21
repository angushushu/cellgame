# CellGame Electron 客户端

## 制作试玩安装包

GitHub Actions 的 **Desktop test installers** 工作流在原生系统上构建 Windows x64 `.exe`、Apple 芯片 Mac `.dmg` 和 Intel Mac `.dmg`、Linux x86_64 `.AppImage`，并先检查内置 Python 后端能否启动和提供游戏页面。将工作流放到目标仓库默认分支后，可在 Actions 页面手动触发，从构建结果下载对应的 Artifacts。

玩家只需安装对应的客户端，不需要另装 Python 或 Node.js。试玩包未配置发行签名或 macOS 公证，系统可能拦截。联机时仍需提供游戏服务器地址。发行包把 `client.properties` 保存在操作系统的应用数据目录，而非安装目录。

## 从源码运行

这是源码运行版，需要 Node.js 22+、npm 和 Python 3.10+，不包含游戏服务器或 Python 运行时。

在仓库根目录准备 Python 环境（已有装好依赖的 `venv` 可以跳过）：

```bash
python3 -m venv venv
venv/bin/python -m pip install -r requirements.txt
```

Windows 使用 `python -m venv venv` 和 `.\venv\Scripts\python.exe -m pip install -r requirements.txt`。

然后在仓库根目录执行：

```bash
npm --prefix desktop ci
npm --prefix desktop start
```

桌面版优先使用仓库中的 `venv`，也可以通过环境变量 `CELLGAME_PYTHON` 指定 Python 可执行文件。它读取仓库根目录的 `client.properties`（服务器地址、昵称、规则），但界面端口由系统自动分配，仅监听本机。联机时需另行启动或连接游戏服务器，原来的浏览器启动方式不变。
