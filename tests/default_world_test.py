"""The default world: its size and economy, who may override them, and that
every place that starts a default world agrees on them."""
import sys
from argparse import Namespace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from balance_benchmark import play, split_variance
from cellgame.server.main import manifest_for, preset_defaults, world_parameters_for
from cellgame.server.settings import SERVER_OPTIONS, TITLE, resolve_server_settings
from cellgame.server.sim_process import create_world
from cellgame.shared.properties import parse_properties, render_properties
from cellgame.shared.world_parameters import DEFAULTS


def resolved(text: str) -> tuple[int, dict]:
    """(map side, world parameters) of a server started with this server.properties."""
    unset = Namespace(**{option.dest: None for option in SERVER_OPTIONS})
    settings = resolve_server_settings(unset, parse_properties(text, SERVER_OPTIONS), ROOT)
    return manifest_for(settings)["world"]["width"], world_parameters_for(settings)


def test_the_default_world():
    size, parameters = resolved("")
    assert size == 128 and parameters == {**DEFAULTS, "move_cost": 1}
    # A generated settings file leaves the economy empty, so it plays the same world.
    generated = render_properties(SERVER_OPTIONS, TITLE)
    assert "\nmove-cost=\n" in generated and resolved(generated) == (size, parameters)


def test_hosts_override_it():
    size, parameters = resolved("world-size=256\nmove-cost=2")
    assert size == 256 and parameters == DEFAULTS


def test_other_worlds_keep_their_own_balance():
    for preset, size in (("lush", 256), ("challenging", 256), ("go", 256), ("deep-dive", 128)):
        assert resolved(f"world-preset={preset}") == (size, DEFAULTS), preset


def test_the_observatory_is_told_each_preset():
    for preset, values in preset_defaults().items():
        assert (values["world_size"], values["world_parameters"]) == resolved(f"world-preset={preset}"), preset


def test_a_world_without_explicit_parameters_uses_its_rule_file():
    rules = str(ROOT / "server" / "default_world_rules.py")
    world, _ = create_world({"world_rules_path": rules, "world_w": 32, "world_h": 32})
    assert world.constraints["move_cost"] == 1
    world, _ = create_world({"world_rules_path": rules, "world_w": 32, "world_h": 32,
                             "world_parameters": {"move_cost": 5}})
    assert world.constraints["move_cost"] == 5


def test_benchmark_plays_the_default_world():
    game = play(("balanced", "guardian"), seed=1, ticks=60)
    assert len(game["cells"]) == 6 and all(count > 0 for count in game["final"])
    assert play(("balanced", "guardian"), seed=1, ticks=60)["cells"] == game["cells"], "games are reproducible"


def test_benchmark_separates_design_from_place():
    def couple(there, back):
        return {"late": list(there)}, {"late": list(back)}
    # The first species wins from both places; then: whoever starts first wins.
    assert split_variance([[couple((99, 9), (9, 99))] * 3])["design"] > 0.99
    assert split_variance([[couple((99, 9), (99, 9))] * 3])["place"] > 0.99
    # Wins on one seed and loses on the next: nothing the design can take credit for.
    assert split_variance([[couple((99, 9), (9, 99)), couple((9, 99), (99, 9))]])["matchup"] > 0.99


def main():
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("DEFAULT WORLD TEST PASSED")


if __name__ == "__main__":
    main()
