#!/usr/bin/env sh
# Cell Tide 开服脚本：把整个游戏 clone 到 Linux 服务器上，运行它就能开服。
#
#   git clone https://github.com/angushushu/celltide.git && cd celltide
#   ./start-server.sh
#
# 第一次会装好 Python 依赖、放行端口、注册开机自启的服务并启动；没有 systemd 的机器
# 则直接在前台运行。更新时先 git pull，再运行一次。其他命令见 ./start-server.sh help。
set -eu

ROOT=$(cd "$(dirname "$0")" && pwd)
command -v bash >/dev/null 2>&1 || { echo "[celltide] 需要 bash，请先安装它" >&2; exit 1; }
[ $# -gt 0 ] || set -- up
CELLTIDE_COMMAND=./start-server.sh exec bash "$ROOT/server/server.sh" "$@"
