# Cell Tide 发布说明

项目当前构建为一个 Python 分发包，包含服务器、客户端、内置规则与网页界面。`celltide` 是暂定的 PyPI 名称，首次上传前请在 PyPI 核实该名称是否可用、是否已有其他项目，以及你是否有发布权限。版本当前为 `0.3.0`。项目以 GPL-3.0-or-later 开源（见根目录 `LICENSE`）。玩家下载的主要渠道是 GitHub Releases，见下一节；PyPI 是给开发者的可选渠道。

## 发布到 GitHub Releases（给玩家下载）

玩家下载的是 `CellTide-<版本>.zip`：解压即用，Windows 双击 `Start-Game.bat`，macOS / Linux 运行 `./start-game.sh`。第一次运行会建 venv、装 numpy 和 websockets，并按当前默认值生成 `server.properties` 和 `client.properties`（发布包里不带这两个文件）。

1. 在本机构建并检查：`python tests/release_test.py`，再 `python tools/make_release.py`，zip 出现在 `dist-release/`。可以解压到别处试玩一次。
2. 更新 `celltide/__init__.py` 和 `pyproject.toml` 里的版本号，并在 `RELEASE_NOTES.md` 写好这一版的说明，提交并推送。
3. 打上和版本号一致的标签并推送：`git tag v0.3.0`，`git push origin v0.3.0`。也可以在 Actions 页面手动运行 `release` 工作流并填写标签，由它创建。标签带后缀（如 `v0.3.0-beta.1`）就是测试版，在 Releases 页面标为 Pre-release。
4. `release` 工作流会核对标签和版本号、运行发布测试，构建 zip、Windows / Mac / Linux 安装包和安卓 APK（APK 先在模拟器里启动一次），正式版另加 wheel 和源码包，再用 `RELEASE_NOTES.md` 建立 Release，并附上校验值 `SHA256SUMS.txt`。任何一个平台构建失败，就不会发布。发布后任何人都能在仓库的 Releases 页面下载。

`tests` 工作流在每次推送到 main 和每个合并请求上，在 Ubuntu 和 Windows 上运行全部测试。

## 构建与检查

在项目目录中：

```bash
python -m pip install --upgrade build twine
python -m build --outdir dist
python -m twine check dist/celltide-0.3.0-py3-none-any.whl dist/celltide-0.3.0.tar.gz
```

确认目录中仅有本次版本的文件，不要把旧版本的构建产物一并上传。构建包括 `.whl` 和 `.tar.gz`。可在已有 NumPy、websockets 的环境运行 `python tests/packaging_test.py dist/celltide-0.3.0-py3-none-any.whl`；测试会在临时环境中安装并启动真实服务端与客户端。

## 安装本地构建

```bash
python -m pip install dist/celltide-0.3.0-py3-none-any.whl
celltide-server --host 127.0.0.1
# 另开一个终端
celltide-client
```

如果系统提示找不到 `celltide-server`，使用 `python -m celltide server --host 127.0.0.1` 和 `python -m celltide client`。切勿在终端之间切换到不同的 Python 环境。

## 上传

1. 在 TestPyPI / PyPI 分别准备账户和令牌；两者的账户和令牌相互独立。初次可以先用 TestPyPI 验证。请在自己的终端使用交互式密码输入或凭据管理器，不要把令牌写进代码、命令历史或聊天记录。
2. 在项目目录运行 `python -m twine upload --repository testpypi dist/celltide-0.3.0-py3-none-any.whl dist/celltide-0.3.0.tar.gz`，用户名输入 `__token__`，密码提示时输入 TestPyPI 令牌。
3. 在新的 Python 环境验证 TestPyPI 中的包。为避免从测试源解析正式依赖，可先从正式 PyPI 安装 `numpy` 和 `websockets`，再运行 `python -m pip install --index-url https://test.pypi.org/simple/ --no-deps celltide==0.3.0`。
4. 验证通过、名称和发布内容确定后，运行 `python -m twine upload dist/celltide-0.3.0-py3-none-any.whl dist/celltide-0.3.0.tar.gz` 并输入 PyPI 令牌。正式 PyPI 发布的版本号不可重复上传；修改后应更新版本并重新构建。

如果将项目托管到支持的代码平台，也可以按 PyPI 官方说明配置 Trusted Publishing，以免在自动化环境中保存长期令牌。
