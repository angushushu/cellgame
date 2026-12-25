# 参与 Cell Tide · Contributing

Cell Tide 是 GPL-3.0-or-later 授权的开源游戏，欢迎任何形式的参与。
Cell Tide is open source under GPL-3.0-or-later; contributions of every size are welcome.
Issues and pull requests may be written in Chinese or English.

## 可以做什么 · Ways to help

- **报告问题 · Report bugs**：在 GitHub Issues 写下怎么复现、期望什么、实际发生了什么，附上版本号（`python -m celltide --version`）和系统。
- **分享物种和世界 · Share species and worlds**：物种程序见 [docs/automaton_zh.md](docs/automaton_zh.md)，世界规则见 [docs/world_rules_zh.md](docs/world_rules_zh.md)。在 Issues 或 Discussions 里分享你的物种、宏和服务器设置。
- **改代码 · Code**：修 bug、加方块和野生动物、翻译界面、改进文档。较大的改动请先开 Issue 讨论方向。

## 开发 · Development

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

macOS/Linux 用 `venv/bin/python`。测试都是可以直接运行的脚本 · Tests are plain scripts:

```powershell
.\venv\Scripts\python.exe tests\orders_test.py
node tests\flow_model_test.js
```

每次推送和合并请求都会在 Ubuntu 和 Windows 上自动运行全部测试（`.github/workflows/tests.yml`）。
Every push and pull request runs the whole suite on Ubuntu and Windows.

## 约定 · Conventions

- 新功能和修复附带测试；改了界面就在浏览器里实际看一眼。Add a test with each feature or fix.
- Python 函数写类型注解；单个文件尽量不超过 800 行。
- 提交信息用 conventional commits：`feat: …`、`fix: …`、`docs: …`。
- 不提交密钥、`venv/`、本机的 `server.properties` / `client.properties` 改动。

## 许可 · License

提交贡献即表示你同意以 [GPL-3.0-or-later](LICENSE) 授权你的贡献。
By contributing you agree to license your contribution under GPL-3.0-or-later.
