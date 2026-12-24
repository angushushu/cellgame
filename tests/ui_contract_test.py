"""Static UI checks: scripts parse, controls exist, the code editor sits in a hidden tab."""
import re
import json
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from shared import RENDERER_SCRIPTS


class Inspector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.details_depth = 0
        self.editor_in_details = False
        self.open_tags = []
        self.editor_in_hidden_tab = False
        self.theme_toggles = 0
        self.default_open_details = False
        self.label_targets = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "details":
            self.details_depth += 1
            self.default_open_details |= "open" in attrs
        if tag not in ("input", "img", "br", "meta", "link", "path", "circle"):
            self.open_tags.append((tag, attrs))
        if "data-theme-toggle" in attrs:
            self.theme_toggles += 1
        if "id" in attrs:
            self.ids.append(attrs["id"])
            if attrs["id"] == "editor":
                self.editor_in_details = self.details_depth > 0
                self.editor_in_hidden_tab = any(a.get("role") == "tabpanel" and "hidden" in a for _, a in self.open_tags)
        if tag == "label" and "for" in attrs:
            self.label_targets.append(attrs["for"])

    def handle_endtag(self, tag):
        if tag == "details":
            self.details_depth -= 1
        for k in range(len(self.open_tags) - 1, -1, -1):
            if self.open_tags[k][0] == tag:
                del self.open_tags[k:]
                break


def check(path, client=False):
    html = path.read_text(encoding="utf-8")
    assert '<link rel="stylesheet" href="/ui.css">' in html, f"{path} must use the shared design system"
    assert '<script src="/theme.js"></script>' in html.split("</head>", 1)[0], f"{path} must load the theme in <head>"
    page = Inspector()
    page.feed(html)
    assert len(page.ids) == len(set(page.ids)), f"duplicate IDs in {path}"
    for target in page.label_targets:
        assert target in page.ids, f"missing label target {target}"
    script = html.split("<script>", 1)[1].split("</script>", 1)[0]
    for target in re.findall(r"\$\('([^']+)'\)", script):
        assert target in page.ids, f"missing JavaScript target {target}"
    subprocess.run(["node", "--check"], input=script, text=True, encoding="utf-8", check=True)
    assert page.theme_toggles == 1, f"{path} needs one theme toggle"
    if client:
        assert "{effectsEnabled:true}" in script, "client animations must start enabled"
        assert page.editor_in_hidden_tab, "the code editor starts in the hidden IDE tab"
        assert 'role="tablist"' in html and "function showDesignTab(" in script
        assert 'id="behaviorPanel"' in html and 'id="generatedCode"' in html
        assert {"presets", "speciesOutline", "speciesSettings", "speciesDialog", "flowDialog", "macroCodeDialog"} <= set(page.ids)
        assert '<script src="/species-editor.js">' in html and "new CellSpeciesEditor.SpeciesEditor(" in script
        assert "firstSteps" in page.ids and '<script src="/first-steps.js">' in html
        assert "serviceUrl" in page.ids and "previewBtn" in page.ids
    else:
        function = re.search(r"function buildLaunchCommand\(\)\{[^\n]+\}", script)
        helpers = re.search(r"const WORLD_PRESETS=[^\n]+\n", script)
        play = re.search(r"function playSettings\(\)\{[^\n]+\}", script)
        assert function and helpers and play
        values = {
            "worldGoRules": {"value": "off"}, "worldSeed": {"value": "12"}, "worldPort": {"value": "8766"},
            "worldHttpPort": {"value": "8082"}, "worldSpeed": {"value": "fast"}, "worldSize": {"value": "384"},
            "worldSpawnMode": {"value": "near"}, "worldSpawnDistance": {"value": "30"}, "worldSpawnRadius": {"value": "24"},
            "worldSpawnX": {"value": ""}, "worldSpawnY": {"value": ""}, "worldScoreboard": {"value": "off"},
            "worldGameMode": {"value": "manual"}, "worldNatives": {"value": ""},
            "worldBondedEatBonus": {"value": "2"},
            "worldPreset": {"value": "lush"}, "setupMessage": {}, "launchCommand": {},
            "copyCommand": {}, "launchHelp": {}, "worldRulePath": {"value": ""},
            "worldMoveCost": {"value": "2"}, "worldPushCost": {"value": "0"}, "worldBlockAttackCost": {"value": "3"}, "worldAttackCost": {"value": "3"},
            "worldReproduceCost": {"value": "8"}, "worldReproduceMinEnergy": {"value": "10"},
            "worldChildEnergy": {"value": "5"}, "worldEatGain": {"value": "5"},
            "worldAttackRewardPercent": {"value": "50"}, "worldChangeCost": {"value": "1"},
            "worldArmorDefenseBonus": {"value": "3"}, "worldArmorMoveSurcharge": {"value": "1"},
        }
        js = ("const nodes=" + json.dumps(values) + "; const $=id=>nodes[id]; "
              + helpers.group(0) + play.group(0) + ";" + function.group(0) + "; buildLaunchCommand(); "
              + "if (!nodes.launchCommand.textContent.includes('cellgame server --world-preset lush --game-speed fast --world-size 384 --seed 12 --port 8766 --http-port 8082 --game-mode manual --spawn-mode near --spawn-distance 30 --scoreboard off')) throw Error('bad command: '+nodes.launchCommand.textContent);"
              + "nodes.worldGameMode.value='creative'; buildLaunchCommand(); if (!nodes.launchCommand.hidden) throw Error('unknown game mode accepted'); nodes.worldGameMode.value='manual';"
              + "if (!nodes.launchCommand.textContent.includes('--bonded-eat-bonus 2')) throw Error('missing bonded bonus');"
              + "nodes.worldSpawnMode.value='point'; nodes.worldSpawnX.value='20'; buildLaunchCommand();"
              + "if (!nodes.launchCommand.textContent.includes('--spawn-mode point --spawn-radius 24 --spawn-x 20 --scoreboard off')) throw Error('bad point spawn: '+nodes.launchCommand.textContent);"
              + "nodes.worldSpawnX.value='600'; buildLaunchCommand();"
              + "if (!nodes.launchCommand.hidden) throw Error('spawn point outside the map accepted');"
              + "nodes.worldSpawnMode.value='near'; nodes.worldSpawnX.value='';"
              + "if (!nodes.launchCommand.textContent.includes('--move-cost 2') || !nodes.launchCommand.textContent.includes('--eat-gain 5') || !nodes.launchCommand.textContent.includes('--push-cost 0') || !nodes.launchCommand.textContent.includes('--block-attack-cost 3')) throw Error('missing economic options');"
              + "nodes.worldNatives.value='off'; nodes.worldSeed.value=''; buildLaunchCommand();"
              + "if (!nodes.launchCommand.textContent.includes('--game-mode manual --natives off --spawn-mode near') || nodes.launchCommand.textContent.includes('--seed')) throw Error('bad natives or empty seed: '+nodes.launchCommand.textContent);"
              + "nodes.worldHttpPort.value='8766'; buildLaunchCommand();"
              + "if (!nodes.launchCommand.hidden) throw Error('invalid ports accepted');")
        subprocess.run(["node", "-e", js], text=True, encoding="utf-8", check=True)


def main():
    check(ROOT / "client" / "console.html", True)
    check(ROOT / "server" / "spectator.html")
    guide = (ROOT / "client" / "guide.html").read_text(encoding="utf-8")
    assert '<link rel="stylesheet" href="/ui.css">' in guide and '<script src="/theme.js"></script>' in guide
    css = (ROOT / "shared" / "ui.css").read_text(encoding="utf-8")
    assert css.count("{") == css.count("}"), "unbalanced braces in ui.css"
    for name in (".topbar", ".panel", ".btn", ".tabs", ".theme-toggle", "[data-theme=light]", ".map-frame", ".map-hud", ".stats", ".organism-tooltip"):
        assert name in css, f"ui.css lacks {name}"
    for name in ("first_steps.js", "theme.js", *RENDERER_SCRIPTS.values()):
        subprocess.run(["node", "--check", str(ROOT / "shared" / name)], check=True)
    for page in ("client/console.html", "server/spectator.html"):
        html = (ROOT / page).read_text(encoding="utf-8")
        places = [html.index(f'<script src="{path}"></script>') for path in RENDERER_SCRIPTS]
        assert places == sorted(places), f"{page} loads the renderer in the wrong order"
    for name in ("world_view_test.js", "world_view_3d_test.js"):
        subprocess.run(["node", str(ROOT / "tests" / name)], check=True)
    print("UI CONTRACT TEST PASSED")


if __name__ == "__main__":
    main()
