#!/usr/bin/env bash
# Cell Tide 服务端：在 Linux 服务器（如阿里云 ECS）上安装和管理。
#
#   ./server/server.sh up      开服：有 systemd 就同 install，没有就同 run
#   ./server/server.sh install [--port 8765] [--web-port 8080]
#                         装好 Python 依赖、放行端口、注册开机自启的服务并启动
#   ./server/server.sh port 25565 [--web-port 9000]
#                         换端口（写进 server.properties）并重启
#   ./server/server.sh status | logs | start | stop | restart
#   ./server/server.sh config    检查 server.properties，列出最终生效的设置
#   ./server/server.sh run       不装服务，直接在前台运行（Ctrl+C 停止）
#   ./server/server.sh uninstall 删除开机服务（文件和世界设置都保留）
#
# 设置都在游戏根目录（server 文件夹的上一级）的 server.properties 里，改完运行 restart。
# 云服务器还要在控制台的安全组里放行游戏端口（TCP）。
# pip 默认用阿里云镜像；要换就先设置 PIP_INDEX_URL。
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
VENV="$ROOT/venv"
PY="$VENV/bin/python"
PROPS="$ROOT/server.properties"
SELF=${CELLTIDE_COMMAND:-./server/server.sh}     # 提示里写用户实际运行的那个脚本
SERVICE=celltide
UNIT="/etc/systemd/system/$SERVICE.service"
OLD_SERVICE=cellgame     # 0.3.0 改名之前的服务名
OLD_UNIT="/etc/systemd/system/$OLD_SERVICE.service"
MIRROR=https://mirrors.aliyun.com/pypi/simple/
DEFAULT_PORT=8765
DEFAULT_WEB_PORT=8080

say() { printf '\033[1m[celltide]\033[0m %s\n' "$*"; }
die() { printf '\033[31m[celltide] %s\033[0m\n' "$*" >&2; exit 1; }

as_root() {
    if [ "$(id -u)" -eq 0 ]; then "$@"
    elif command -v sudo >/dev/null 2>&1; then sudo "$@"
    else die "需要 root 权限运行：$*"; fi
}

has_systemd() { command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; }

# ── Python ────────────────────────────────────────────────────────────────
# Debian 和 Ubuntu 把 ensurepip 拆进了 python3-venv；没有它，建出的虚拟环境没有 pip。
find_python() {
    local candidate
    for candidate in python3.13 python3.12 python3.11 python3.10 python3 python; do
        if command -v "$candidate" >/dev/null 2>&1 &&
            "$candidate" -c 'import sys, venv, ensurepip; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
            echo "$candidate"; return 0
        fi
    done
    return 1
}

install_python() {
    say "没有找到可用的 Python 3.10+（含 venv），正在安装……"
    if command -v apt-get >/dev/null 2>&1; then
        as_root apt-get update -qq
        as_root apt-get install -y -qq python3 python3-venv python3-pip
    elif command -v dnf >/dev/null 2>&1; then
        as_root dnf install -y python3.11 python3.11-pip || as_root dnf install -y python3 python3-pip
    elif command -v yum >/dev/null 2>&1; then
        as_root yum install -y python3.11 || as_root yum install -y python3
    else
        die "请先安装 Python 3.10 或更高版本（含 venv）"
    fi
}

prepare() {
    if [ ! -x "$PY" ]; then
        [ ! -d "$VENV/Scripts" ] || die "$VENV 是 Windows 的虚拟环境，不能在 Linux 上用；请换一份不带 venv 的游戏文件夹"
        local base
        base=$(find_python) || { install_python; base=$(find_python) || die "还是没有可用的 Python，请手动安装 Python 3.10 或更高版本（含 venv）"; }
        say "创建虚拟环境 $VENV（$("$base" --version)）"
        "$base" -m venv "$VENV" || die "创建虚拟环境失败"
    fi
    if ! "$PY" -c 'import numpy, websockets' >/dev/null 2>&1; then
        say "安装依赖（numpy、websockets），第一次可能要几分钟……"
        PIP_INDEX_URL="${PIP_INDEX_URL:-$MIRROR}" "$PY" -m pip install -q -r "$ROOT/requirements.txt" ||
            die "依赖安装失败；可以设置 PIP_INDEX_URL 换一个 pip 源再试"
    fi
}

# ── server.properties ─────────────────────────────────────────────────────
check_config() { (cd "$ROOT" && "$PY" -m server.main --config "$PROPS" --check-config); }

ensure_props() { [ -f "$PROPS" ] || check_config >/dev/null; }

setting() { sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*//p" "$PROPS" | tail -n 1 | tr -d '\r'; }

# 留空的端口用默认值，和游戏自己的规则一致。
game_port() { local port; port=$(setting server-port); echo "${port:-$DEFAULT_PORT}"; }
web_port() { local port; port=$(setting web-port); echo "${port:-$DEFAULT_WEB_PORT}"; }

set_setting() {
    local key=$1 value=$2
    if grep -qE "^[[:space:]]*$key[[:space:]]*=" "$PROPS"; then
        sed -i.bak -E "s|^[[:space:]]*$key[[:space:]]*=.*|$key=$value|" "$PROPS" && rm -f "$PROPS.bak"
    else
        printf '%s=%s\n' "$key" "$value" >>"$PROPS"
    fi
}

valid_port() { [[ "$1" =~ ^[0-9]+$ ]] && [ "$1" -ge 1 ] && [ "$1" -le 65535 ] || die "端口须为 1–65535 的整数：$1"; }

# ── firewall and service ──────────────────────────────────────────────────
open_ports() {
    local port
    for port in "$@"; do
        if command -v ufw >/dev/null 2>&1 && as_root ufw status 2>/dev/null | grep -q "Status: active"; then
            as_root ufw allow "$port/tcp" >/dev/null && say "ufw 已放行 TCP $port"
        fi
        if command -v firewall-cmd >/dev/null 2>&1 && as_root firewall-cmd --state >/dev/null 2>&1; then
            as_root firewall-cmd --quiet --permanent --add-port="$port/tcp" && as_root firewall-cmd --quiet --reload &&
                say "firewalld 已放行 TCP $port"
        fi
    done
}

write_unit() {
    local user=${SUDO_USER:-$(id -un)}
    as_root tee "$UNIT" >/dev/null <<EOF
[Unit]
Description=Cell Tide server
After=network-online.target
Wants=network-online.target

[Service]
User=$user
WorkingDirectory=$ROOT
ExecStart="$PY" -m server.main --config "$PROPS"
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
    as_root systemctl daemon-reload
}

need_service() { has_systemd && [ -f "$UNIT" ] || die "还没有安装服务：先运行 $SELF install（或用 $SELF run 在前台运行）"; }

# 改名前装的服务会占着同一个端口。它可能指向另一份游戏，所以让服主自己决定。
refuse_old_service() {
    has_systemd && [ -f "$OLD_UNIT" ] || return 0
    die "这台机器上还有改名前的服务 $OLD_SERVICE，会和新服务抢端口。先停用它再重新安装：
  sudo systemctl disable --now $OLD_SERVICE && sudo rm $OLD_UNIT && sudo systemctl daemon-reload"
}

public_ip() {
    # 阿里云 ECS 的实例元数据（只在云服务器内部可访问），其他环境返回空
    local ip path
    for path in eipv4 public-ipv4; do
        ip=$(curl -s --max-time 2 "http://100.100.100.200/latest/meta-data/$path" 2>/dev/null || true)
        if [[ "$ip" =~ ^[0-9.]+$ ]]; then echo "$ip"; return 0; fi
    done
    return 0
}

# 服务原来在另一个文件夹里运行时，世界设置也还在那里。
explain_move() {
    local old=$1
    [ -n "$old" ] && [ "$old" != "$ROOT" ] || return 0
    say "服务原来在 $old 运行，现在改用 $ROOT 和这里的 server.properties。"
    [ ! -f "$old/server.properties" ] || echo "  想沿用原来的设置：cp \"$old/server.properties\" \"$PROPS\" && $SELF restart"
}

summary() {
    local port web ip
    port=$(game_port); web=$(web_port); ip=$(public_ip)
    ip=${ip:-你的服务器公网IP}
    say "开服完成。"
    echo "  玩家连接地址：ws://$ip:$port"
    echo "  观察台网页：  http://$ip:$web/"
    echo "  云服务器请在控制台的安全组里放行 TCP $port（观察台还需要 $web）。"
    echo "  常用：$SELF status | logs | restart | port <新端口>"
}

# ── commands ──────────────────────────────────────────────────────────────
cmd_install() {
    local port="" web=""
    while [ $# -gt 0 ]; do
        case "$1" in
            --port) port=${2:?--port 后面要写端口}; shift 2 ;;
            --web-port) web=${2:?--web-port 后面要写端口}; shift 2 ;;
            *) die "未知参数：$1" ;;
        esac
    done
    [ -z "$port" ] || valid_port "$port"
    [ -z "$web" ] || valid_port "$web"
    refuse_old_service
    prepare
    ensure_props
    [ -z "$port" ] || set_setting server-port "$port"
    [ -z "$web" ] || set_setting web-port "$web"
    [ "$(setting server-ip)" != "127.0.0.1" ] || say "注意：server-ip=127.0.0.1 只允许本机连接，开外网服请改成 0.0.0.0"
    check_config
    open_ports "$(game_port)" "$(web_port)"
    if has_systemd; then
        local old=""
        [ ! -f "$UNIT" ] || old=$(sed -n 's/^WorkingDirectory=//p' "$UNIT")
        write_unit
        as_root systemctl enable --quiet "$SERVICE"
        as_root systemctl restart "$SERVICE"
        sleep 2
        as_root systemctl is-active --quiet "$SERVICE" || { as_root journalctl -u "$SERVICE" -n 20 --no-pager; die "服务没有启动成功，见上面的日志"; }
        say "已注册开机自启服务 $SERVICE 并启动"
        summary
        explain_move "$old"
    else
        say "这台机器没有 systemd，无法注册服务。用 $SELF run 在前台运行（可配合 tmux 或 screen）。"
    fi
}

cmd_run() { prepare; cd "$ROOT"; exec "$PY" -m server.main --config "$PROPS" "$@"; }

cmd_up() {
    if has_systemd && { [ "$(id -u)" -eq 0 ] || command -v sudo >/dev/null 2>&1; }; then
        cmd_install "$@"
    else
        say "这台机器不能注册服务，直接在前台运行（Ctrl+C 停止）。"
        cmd_run "$@"
    fi
}

cmd_port() {
    local usage="用法：$SELF port <游戏端口> [--web-port <网页端口>]"
    local port=${1:-} web=""
    [ -n "$port" ] || die "$usage"
    valid_port "$port"
    shift
    if [ $# -gt 0 ]; then
        [ "$1" = "--web-port" ] && [ $# -eq 2 ] || die "$usage"
        web=$2
        valid_port "$web"
    fi
    prepare; ensure_props
    set_setting server-port "$port"
    [ -z "$web" ] || set_setting web-port "$web"
    check_config >/dev/null
    open_ports "$port" ${web:+"$web"}
    say "游戏端口已改为 $port${web:+，网页端口 $web}"
    if has_systemd && [ -f "$UNIT" ]; then as_root systemctl restart "$SERVICE"; summary; fi
}

cmd_uninstall() {
    has_systemd && [ -f "$UNIT" ] || { say "没有安装服务"; return; }
    as_root systemctl disable --now "$SERVICE" >/dev/null 2>&1 || true
    as_root rm -f "$UNIT"
    as_root systemctl daemon-reload
    say "已删除服务 $SERVICE；文件和 server.properties 都保留"
}

case "${1:-}" in
    up) shift; cmd_up "$@" ;;
    install) shift; cmd_install "$@" ;;
    port) shift; cmd_port "$@" ;;
    config) prepare; check_config ;;
    run) shift; cmd_run "$@" ;;
    start|stop|restart) need_service; as_root systemctl "$1" "$SERVICE"; { as_root systemctl --no-pager status "$SERVICE" || true; } | head -n 5 ;;
    status) need_service; as_root systemctl --no-pager status "$SERVICE" || true ;;
    logs) need_service; as_root journalctl -u "$SERVICE" -f -n 50 ;;
    uninstall) cmd_uninstall ;;
    ""|-h|--help|help) sed -n '2,16p' "$0" | sed -e 's/^# \{0,1\}//' -e "s|\./server/server\.sh|$SELF|" ;;
    *) die "未知命令：$1（运行 $SELF help 查看用法）" ;;
esac
