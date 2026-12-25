# Cell Tide Android 试玩版

目标：Android 7.0+、ARM64 手机。APK 内置 Python 和依赖，连接现有 Cell Tide 服务器。横屏界面沿用桌面版和黑白图标，包括 2.5D 立体画面（单指拖动，双指缩放和旋转）；画质从中间一档开始，手机跟不上时自动降低。试玩版支持流程图规则，不支持自定义 Python、代码宏、本地模型和离线预演。

## 构建

GitHub Actions 的 **Installers** 工作流会构建 APK，并在模拟器里启动一次（`android/smoke.py`）。在本机构建：

准备 JDK 17 或 21、Gradle 8.10.2、Android SDK Platform 34 和 Python 3.12。必要时设置 `ANDROID_HOME` 和 `CELLTIDE_BUILD_PYTHON`（Python 3.12 的可执行文件路径）。在仓库根目录执行：

```sh
gradle -p android :app:assembleDebug
```

成功后，调试签名的测试包位于 `android/app/build/outputs/apk/debug/app-debug.apk`。安装后填入手机能访问的服务器地址，如 `ws://192.168.1.20:8765`；手机上的 `localhost` 并不是运行游戏服务器的电脑。优先使用服务器提供的 `wss://` 地址。
