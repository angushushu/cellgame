<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/logo-dark.svg">
  <img src="docs/images/logo-light.svg" alt="Cell Tide" width="100">
</picture>

# Cell Tide

**Build a species. Shape its behavior. See what emerges.**

An experimental multiplayer world for programmable cellular life.

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Status](https://img.shields.io/badge/status-alpha-E6A23C?style=flat-square)
![License](https://img.shields.io/badge/license-GPL--3.0-2B6CB0?style=flat-square)
![World](https://img.shields.io/badge/simulation-2D-38A169?style=flat-square)

English · [简体中文](README_zh.md)

</div>

![Four species share one world: deserts, forest and snow on a floating continent](docs/images/world.webp)

**Every creature here runs on a program, and you write it.** Draw a flowchart, write a few lines of Python, or plug in a neural network. Your cells then eat, breed, join into bodies and fight for land with everyone else's, live, in one shared world.

<img src="docs/images/play.webp" alt="A species spreading through a forest until it meets its rivals" width="100%">

<sub>About twenty seconds of a real match: the pink species fills a forest and runs into its rivals.</sub>

## What you can do

### Design a species without code

Pick one of seven archetypes and change it: drag blocks, connect arrows, press apply. Your cells follow the new plan from their next decision.

![The flowchart editor: conditions and actions joined by arrows](docs/images/flowchart.webp)

### Take command in real time

Lasso cells with the right mouse button and give orders by key, as in a strategy game: move, attack, forage, expand, hold, retreat. Everything you leave alone keeps running its program. You can write your own orders too.

![The species lab: selected cells ordered to attack](docs/images/command.webp)

### Write it in Python

```python
def decide_cell(cell):
    if cell.food_here > 0:
        return cell.eat()
    empty = cell.empty_neighbors()
    if empty and cell.energy >= 13:
        return cell.reproduce(empty[0])
    return cell.wait()
```

Rules can control one cell, a connected body or all your bodies together. They run on your computer and are never uploaded; the server only receives the actions and checks each one.

### Let an AI play

Connect any model through a small local HTTP service, or start from the three that come with the game. They need only NumPy, and every creature keeps its own memory or beliefs.

| Species | How it decides | Cells won against the first one* |
| :--- | :--- | :--- |
| [Reinforcement learning](examples/rl_species/README_zh.md) | A small policy network trained by playing | — |
| [Active inference](examples/active_inference/README_zh.md) | Beliefs about its habitat and a counted world model | 24% ± 3 |
| [Deep active inference](examples/deep_active_inference/README_zh.md) | Two small networks: one for beliefs, one for expected free energy | 58% ± 4 |

<sub>* Average share of the two species' cells over 48 offline games in the default world. Can yours do better?</sub>

With a server running, this puts the strongest of them in the game:

```powershell
.\venv\Scripts\python.exe -m client.main --rules examples\deep_active_inference\rules.py --open-browser
```

### Host a world

Forests, deserts, snow, lava, seasons, and wild rabbits, deer and wolves that live their own lives. Choose the map size, speed, how far players can see and what the scoreboard ranks, or write the world's rules in Python. The observatory shows it all live.

![The world observatory: the whole map, scoreboard and world settings](docs/images/observatory.webp)

## Download and play

Cell Tide is free and open source. Download the [game as a zip](https://github.com/angushushu/celltide/archive/refs/heads/main.zip) and unpack it (or clone this repository). You need Python **3.10+**; the first start installs the rest.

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

The interface is in Chinese for now. There are also a [desktop client](desktop/README.md) and an [Android client](android/README.md) that connect to a server; there are no ready-made downloads yet, so you build them yourself.

## Documentation

| Explore | Guide |
| :--- | :--- |
| Species and local agents | [Species flowcharts](docs/SPECIES_FLOW_zh.md) · [Programming guide](docs/automaton_zh.md) · [HTTP agent example](examples/local_agent_service.py) · [Learned species](examples/deep_active_inference/README_zh.md) |
| Cell, Entity and Unity | [Multiscale interfaces](docs/MULTISCALE.md) |
| Hosting and gameplay | [Map size, speed, spawning, scoreboard, chat and connected forms](docs/GAMEPLAY_zh.md) · [Real-time command: lasso, flowchart macros and game modes](docs/COMMAND_zh.md) · [Speed](docs/PERFORMANCE_zh.md) |
| Worlds and perception | [World rules](docs/world_rules_zh.md) · [Perception](docs/WORLD_MANIFEST_zh.md) · [Blocks](docs/BLOCKS_zh.md) · [Wildlife and 2.5D view](docs/WILDLIFE_zh.md) · [UI design](docs/UI_zh.md) |
| Integrations | [Core standard](docs/CORE_STANDARD_zh.md) · [Core review](docs/CORE_REVIEW_zh.md) |
| More | [Full overview](docs/overview_en.md) · [Examples](examples/) · [Tests](tests/) |

Most detailed guides are currently in Chinese.

## Contributing and license

Bug reports, species, worlds and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Cell Tide is free software under the [GNU General Public License v3.0 or later](LICENSE): you may use, study, share and modify it, and versions you distribute must stay open under the same license.

> **Alpha:** The world is a 2D simulation; the maps draw it as a lit 3D landscape (the 2.5D view, WebGL 2) or as a flat 2D map. Unity is currently a local coordination view, not a persistent server-side group. The prototype has no authentication or encrypted transport; use trusted networks and run only trusted Python rules.

---
<div align="center"><sub>Small rules. Living systems. New possibilities.</sub></div>
