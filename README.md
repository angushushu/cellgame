<div align="center">

# 🧬 Cell Tide

**Build a species. Shape its behavior. See what emerges.**

An experimental multiplayer world for programmable cellular life.

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Status](https://img.shields.io/badge/status-alpha-E6A23C?style=flat-square)
![License](https://img.shields.io/badge/license-GPL--3.0-2B6CB0?style=flat-square)
![World](https://img.shields.io/badge/simulation-2D-38A169?style=flat-square)

English · [简体中文](README_zh.md)

</div>

---

## Explore

Create a species and watch it live alongside others in a shared world. Cells can forage, reproduce, connect, cooperate, and compete. Draw behaviors as drag-and-drop flowcharts, write Python rules, or connect a local agent. The server validates actions and applies the world’s rules.

- 🧩 **Build:** draw a behavior flowchart from blocks and arrows, or write your own strategies.
- 🦠 **Grow:** connect cells into organisms and coordinate them across scales.
- 🌍 **Experiment:** choose a world preset, perception mode, or custom rules.
- 🔌 **Extend:** build agents and interfaces with the Python API and protocol.

## Download and play

Cell Tide is free and open source. Download the [game as a zip](https://github.com/angushushu/celltide/archive/refs/heads/main.zip) and unpack it (or clone this repository; versioned builds, with desktop and Android clients, are on the [releases page](https://github.com/angushushu/celltide/releases)). You need Python **3.10+**; the first start installs the rest.

- **Windows:** double-click `Start-Game.bat`.
- **macOS / Linux:** run `./start-game.sh` in a terminal.

To play alone, double-click `Start-Game.bat` on Windows or run `./start-game.sh` on macOS/Linux: it starts the server and the client and opens the [species lab](http://localhost:8081/) in your browser. The camera starts on your cells, short cards on the map walk you through the first game, and a native hunting species soon arrives as an opponent. For multiplayer, the host runs `Start-Server.bat` or `./start-game.sh server` ([world observatory](http://localhost:8080/)) and every player runs `Start-Client.bat` or `./start-game.sh client`. To join another host, enter its WebSocket address under "连接与资料" in the species lab.

**Hosting on a Linux server:**

```bash
git clone https://github.com/angushushu/celltide.git && cd celltide
./start-server.sh
```

This installs what the server needs, registers it as a service that starts with the machine, and prints the address for players. Manage it with `./start-server.sh status`, `logs`, `port 25565` and so on (`./start-server.sh help` lists them all). On a cloud server, also open the game port (TCP 8765 by default) in the provider's firewall. To update, run `git pull` and then `./start-server.sh` again.

<details>
<summary>Manual setup</summary>

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt

# Run in separate terminals
.\venv\Scripts\python.exe -m server.main
.\venv\Scripts\python.exe -m client.main
```

On macOS/Linux, use `venv/bin/python`. See the [full overview](docs/overview_en.md) for configuration and other entry points.

</details>

## Documentation

| Explore | Guide |
| :--- | :--- |
| Species and local agents | [Species flowcharts](docs/SPECIES_FLOW_zh.md) · [Programming guide](docs/automaton_zh.md) · [HTTP agent example](examples/local_agent_service.py) |
| Cell, Entity and Unity | [Multiscale interfaces](docs/MULTISCALE.md) |
| Hosting and gameplay | [Map size, speed, spawning, scoreboard, chat and connected forms](docs/GAMEPLAY_zh.md) · [Real-time command: lasso, flowchart macros and game modes](docs/COMMAND_zh.md) · [Interface](docs/UI_zh.md) · [Speed](docs/PERFORMANCE_zh.md) |
| Worlds and perception | [World rules](docs/world_rules_zh.md) · [Perception](docs/WORLD_MANIFEST_zh.md) · [Blocks](docs/BLOCKS_zh.md) · [Wildlife and 2.5D view](docs/WILDLIFE_zh.md) · [UI design](docs/UI_zh.md) |
| Integrations | [Core standard](docs/CORE_STANDARD_zh.md) · [Core review](docs/CORE_REVIEW_zh.md) |
| More | [Full overview](docs/overview_en.md) · [Examples](examples/) · [Tests](tests/) |

Most detailed guides are currently in Chinese.

## Contributing and license

Bug reports, species, worlds and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Cell Tide is free software under the [GNU General Public License v3.0 or later](LICENSE): you may use, study, share and modify it, and versions you distribute must stay open under the same license.

> **Alpha:** The world is a 2D simulation; the maps draw it as a lit 3D landscape (the 2.5D view, WebGL 2) or as a flat 2D map. Unity is currently a local coordination view, not a persistent server-side group. The prototype has no authentication or encrypted transport; use trusted networks and run only trusted Python rules.

---
<div align="center"><sub>Small rules. Living systems. New possibilities.</sub></div>
