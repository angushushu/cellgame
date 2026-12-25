"""The RL example species: per-entity memory, learning maths and the HTTP service."""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from celltide.client.executor import RuleExecutor
from celltide.client.local_service import call_service, controller_message
from celltide.client.rule_loader import load_rule
from celltide.examples.rl_species import arena, learning, service, train
from celltide.examples.rl_species.network import WEIGHTS_FILE, forward, load, random_weights
from celltide.examples.rl_species.options import CHOICES, FEATURE_NAMES, Choice
from celltide.examples.rl_species.scene import scene_from_message, scene_from_observation
from celltide.examples.rl_species.service import make_server
from celltide.examples.rl_species.species import RLSpecies
from celltide.server.kernel import resolve_tick
from celltide.server.perception import gather_observation
from celltide.server.world import WorldState
from celltide.shared.manifest import build_manifest
from celltide.shared.models import Action
from celltide.shared.observation import expand_observation, to_legacy_batch
from celltide.species.runtime import to_intentions

PLAYER = 1
RULES_FILE = ROOT / "examples" / "rl_species" / "rules.py"


def bare_world(size: int = 24) -> WorldState:
    """An empty meadow: no food, blocks, animals or hazards."""
    world = WorldState(size, size, seed=3)
    world.configure(build_manifest({"world": {"width": size, "height": size}}))
    world.arrays.env_food[:] = 0
    world.arrays.env_material[:] = 0
    world.arrays.env_biome[:] = 1
    return world


def observe(world: WorldState, run: str = "run-a") -> dict:
    return gather_observation(world, PLAYER, world.manifest, run)


def rule_arguments(world: WorldState) -> tuple:
    batch = to_legacy_batch(expand_observation(observe(world), world.manifest))
    return batch["cells"], batch["neighborhood"], batch["env"], batch["constraints"], batch["tick"]


def species(seed: int = 0) -> RLSpecies:
    return RLSpecies(random_weights(np.random.default_rng(seed)), seed=seed)


def advance(world: WorldState, rows: list[list[int]]) -> None:
    cells = np.array([[x, y] for y, x in zip(*np.nonzero(world.arrays.owner == PLAYER))])
    intents = to_intentions(np.array(rows, dtype=np.int64).reshape(-1, 7), cells, world.w, world.h)
    resolve_tick(world, {PLAYER: (intents, np.full(len(intents), PLAYER, dtype=np.int32))})
    world.tick += 1


def forced(brain: RLSpecies, world: WorldState, choice: Choice) -> list[list[int]]:
    """One tick in which every cell that may do so takes this choice."""
    return brain.decide(scene_from_observation(observe(world)), forced=choice).rows


def test_json_and_arrays_describe_the_same_scene() -> None:
    world = bare_world()
    world.place_cell(PLAYER, 5, 5, energy=12)
    world.place_cell(PLAYER, 0, 0, energy=7)
    world.arrays.env_food[5, 6] = 4
    observation = observe(world)
    batch = to_legacy_batch(expand_observation(observation, world.manifest))
    message = json.loads(json.dumps(controller_message(batch)))
    from_json, direct = scene_from_message(message), scene_from_observation(observation)
    for name in ("cell_id", "x", "y", "energy", "entity", "entity_ids", "leaders", "food", "occupant", "known", "kin"):
        assert np.array_equal(getattr(from_json, name), getattr(direct, name)), name
    corner = int(np.flatnonzero(direct.x == 0)[0])
    assert direct.known[corner].sum() == 4, "tiles beyond the edge are unknown, not empty"


def test_each_entity_keeps_its_own_memory() -> None:
    world, brain = bare_world(), species()
    world.place_cell(PLAYER, 4, 4, energy=20)
    world.place_cell(PLAYER, 18, 18, energy=20)
    world.arrays.env_food[4, 5] = 9
    advance(world, forced(brain, world, Choice.WAIT))
    forced(brain, world, Choice.WAIT)
    fed, hungry = brain.describe()["entities"]
    assert [place[:2] for place in fed["remembered_food"]] == [[5, 4]]
    assert hungry["remembered_food"] == [], "one entity must not see what another one remembers"
    assert fed["traces"]["plenty"] > hungry["traces"]["plenty"] == 0
    assert fed["age"] == hungry["age"] == 1


def test_memory_follows_a_moving_entity_and_outlives_the_view() -> None:
    world, brain = bare_world(), species()
    world.place_cell(PLAYER, 10, 10, energy=30)
    world.arrays.env_food[9, 9] = 8
    before = observe(world)["cells"]["entity"][0]
    for _ in range(3):
        # Walk away to the right, by hand: the food leaves the 3x3 window.
        forced(brain, world, Choice.WAIT)
        cell = observe(world)["cells"][0]
        x, y = int(cell["x"]), int(cell["y"])
        advance(world, [[x, y, x + 1, y, Action.MOVE, 0, 0]])
    rows = forced(brain, world, Choice.RECALL)
    entity = brain.describe()["entities"][0]
    assert entity["id"] == before
    assert [place[:2] for place in entity["remembered_food"]] == [[9, 9]]
    assert rows[0][4] == Action.MOVE and rows[0][2] == 12, "recalling walks back toward the food"


def test_seen_again_food_that_is_gone_is_forgotten() -> None:
    world, brain = bare_world(), species()
    world.place_cell(PLAYER, 10, 10, energy=30)
    world.arrays.env_food[9, 9] = 8
    advance(world, forced(brain, world, Choice.WAIT))
    world.arrays.env_food[9, 9] = 0
    forced(brain, world, Choice.WAIT)
    assert brain.describe()["entities"][0]["remembered_food"] == []


def test_offspring_inherit_and_then_differ() -> None:
    world, brain = bare_world(), species()
    world.place_cell(PLAYER, 10, 10, energy=30)
    world.arrays.env_food[9, 9] = 8
    advance(world, forced(brain, world, Choice.WAIT))
    advance(world, forced(brain, world, Choice.BUD))
    decision = brain.decide(scene_from_observation(observe(world)), forced=Choice.WAIT)
    parent, child = brain.describe()["entities"]
    assert (parent["age"], child["age"]) == (2, 0)
    assert child["remembered_food"][0][:2] == [9, 9], "the child starts with what its parent knew"
    assert decision.origin.tolist() == [0, 0], "both cells descend from last tick's only cell"
    advance(world, forced(brain, world, Choice.EXPLORE))
    forced(brain, world, Choice.WAIT)
    parent, child = brain.describe()["entities"]
    assert parent["heading"] != child["heading"], "a newborn heads away from its parent"


def test_a_body_shares_one_memory_and_moves_as_one() -> None:
    world, brain = bare_world(), species()
    world.place_cell(PLAYER, 10, 10, energy=30)
    advance(world, forced(brain, world, Choice.GROW))
    rows = forced(brain, world, Choice.EXPLORE)
    entities = brain.describe()["entities"]
    assert len(entities) == 1 and entities[0]["cells"] == 2
    assert [row[4] for row in rows] == [Action.MOVE_GROUP], "one proposal moves the whole body"
    advance(world, rows)
    assert brain.describe()["entities"][0]["id"] == int(observe(world)["cells"]["entity"][0])


def test_both_halves_of_a_split_body_keep_what_it_knew() -> None:
    world, brain = bare_world(), species()
    world.place_cell(PLAYER, 10, 10, energy=30)
    world.arrays.env_food[9, 9] = 8
    advance(world, forced(brain, world, Choice.GROW))
    forced(brain, world, Choice.WAIT)
    first, second = observe(world)["cells"][["x", "y"]].tolist()
    advance(world, [[*first, *second, Action.UNBOND, 0, 0]])
    forced(brain, world, Choice.WAIT)
    halves = brain.describe()["entities"]
    assert len(halves) == 2 and all(half["remembered_food"][0][:2] == [9, 9] for half in halves)
    assert sorted(half["age"] for half in halves) == [0, 2]


def test_a_merged_body_keeps_the_memory_of_the_number_that_survives() -> None:
    world, brain = bare_world(), species()
    world.place_cell(PLAYER, 10, 10, energy=30)
    world.place_cell(PLAYER, 11, 10, energy=30)
    world.arrays.env_food[9, 9], world.arrays.env_food[9, 12] = 8, 8     # each entity sees only one of them
    advance(world, forced(brain, world, Choice.WAIT))
    knew = {entity["id"]: entity["remembered_food"] for entity in brain.describe()["entities"]}
    world.arrays.env_food[:] = 0
    advance(world, [[10, 10, 11, 10, Action.BOND, 0, 0]])
    advance(world, [[10, 10, 10, 11, Action.MOVE_GROUP, 0, 0]])
    advance(world, [[10, 11, 10, 12, Action.MOVE_GROUP, 0, 0]])           # the emptied tiles are out of view
    forced(brain, world, Choice.WAIT)
    merged = brain.describe()["entities"]
    assert len(merged) == 1 and merged[0]["cells"] == 2 and merged[0]["age"] == 4
    survivor = merged[0]["id"]
    assert merged[0]["remembered_food"] == knew[survivor], "the absorbed entity's memory ends with it"
    assert len(knew) == 2 and knew[survivor] != knew[next(number for number in knew if number != survivor)]


def test_the_dead_are_forgotten_and_a_new_world_starts_blank() -> None:
    world, brain = bare_world(), species()
    world.place_cell(PLAYER, 4, 4, energy=20)
    world.place_cell(PLAYER, 18, 18, energy=20)
    forced(brain, world, Choice.WAIT)
    advance(world, [[4, 4, 4, 4, Action.DIE, 0, 0]])
    forced(brain, world, Choice.WAIT)
    assert len(brain.describe()["entities"]) == 1
    assert brain.describe()["entities"][0]["age"] == 1
    brain.decide(scene_from_observation(observe(world, run="run-b")))
    assert brain.describe()["entities"][0]["age"] == 0, "entity numbers restart with the world"


def test_choices_respect_the_rules() -> None:
    world, brain = bare_world(), species()
    world.place_cell(PLAYER, 10, 10, energy=9)
    world.place_cell(2, 11, 10, energy=5)
    world.place_cell(2, 9, 10, energy=40)
    world.arrays.env_material[9, 9:12] = 2      # lava above
    world.arrays.blocks[11, 9:12] = 2           # stone below
    decision = brain.decide(scene_from_observation(observe(world)))
    allowed = dict(zip(CHOICES, decision.allowed[0].tolist()))
    assert not allowed[Choice.EAT] and not allowed[Choice.BUD] and not allowed[Choice.FORAGE]
    assert allowed[Choice.WAIT] and allowed[Choice.ATTACK]
    assert forced(brain, world, Choice.ATTACK) == [[10, 10, 11, 10, Action.ATTACK, 0, 0]], "the weak one, not the strong one"
    assert decision.features.shape == (1, len(FEATURE_NAMES)) and np.isfinite(decision.features).all()


def test_an_extinct_species_answers_with_nothing() -> None:
    decision = species().decide(scene_from_observation(observe(bare_world())))
    assert decision.rows == [] and decision.features.shape == (0, len(FEATURE_NAMES))


def test_advantages_flow_back_from_all_offspring() -> None:
    # One cell divides, then one of the two dies.
    gamma, lam = 0.9, 0.8
    values = [np.array([1.0]), np.array([2.0, 3.0]), np.array([4.0])]
    origins = [np.array([-1]), np.array([0, 0]), np.array([1])]
    alive = 1 - gamma
    last = [alive * 0 - 2.0, alive + gamma * 4.0 - 3.0]
    first = 2 * alive + gamma * (2.0 + 3.0) - 1.0 + gamma * lam * sum(last)
    got = learning.lineage_advantages(values, origins, gamma, lam)
    assert np.allclose(got[0], [first]) and np.allclose(got[1], last)
    assert len(got) == 2, "the last tick only supplies values"


def test_gradients_match_finite_differences() -> None:
    rng = np.random.default_rng(0)
    weights = {name: value.astype(np.float64) for name, value in random_weights(rng, hidden=5).items()}
    n = 40
    features = rng.normal(size=(n, len(FEATURE_NAMES)))
    allowed = rng.random((n, len(CHOICES))) < 0.7
    allowed[:, Choice.WAIT] = True
    logp, _ = forward(weights, features, allowed)
    chosen = np.array([rng.choice(np.flatnonzero(row)) for row in allowed])
    batch = learning.Batch(features, allowed, chosen, logp[np.arange(n), chosen] + rng.normal(size=n) * 0.3,
                           rng.normal(size=n), rng.normal(size=n))
    _, gradients = learning.loss_and_gradients(weights, batch)
    for name, value in weights.items():
        for index in [tuple(rng.integers(0, size) for size in value.shape) for _ in range(4)]:
            step = np.zeros_like(value)
            step[index] = 1e-6
            up, _ = learning.loss_and_gradients({**weights, name: value + step}, batch)
            down, _ = learning.loss_and_gradients({**weights, name: value - step}, batch)
            assert abs((up - down) / 2e-6 - gradients[name][index]) < 1e-5, (name, index)


def test_the_rule_file_remembers_between_ticks() -> None:
    world = bare_world()
    world.place_cell(PLAYER, 10, 10, energy=6)
    rule = load_rule(RULES_FILE.read_text(encoding="utf-8"))
    for _ in range(3):
        rule(*rule_arguments(world), observation=expand_observation(observe(world), world.manifest))
        world.tick += 1
    entity, = rule.rule_namespace["SPECIES"].describe()["entities"]
    assert entity["age"] == 2 and entity["last_action"] is not None
    try:
        rule(*rule_arguments(world), observation=None)
    except ValueError as error:
        assert "编号" in str(error)
    else:
        raise AssertionError("played without knowing who is who")


def test_the_rule_file_runs_in_the_clients_rule_process() -> None:
    world, executor = bare_world(), RuleExecutor()
    world.place_cell(PLAYER, 10, 10, energy=6)
    world.arrays.env_food[10, 10] = 9
    try:
        executor.load(RULES_FILE.read_text(encoding="utf-8"))
        batch = to_legacy_batch(expand_observation(observe(world), world.manifest))
        assert len(executor._call(batch)) <= 1
        nobody = to_legacy_batch(expand_observation(observe(bare_world()), world.manifest))
        assert len(executor._call(nobody)) == 0
    finally:
        executor.close()


def test_games_repeat_exactly_and_training_beats_chance() -> None:
    game = arena.Game((arena.RL, "hunter"), seed=202, ticks=120)
    trained, untrained = load(WEIGHTS_FILE), random_weights(np.random.default_rng(1))
    counts, history = arena.play(game, trained)
    again, _ = arena.play(game, trained)
    assert np.array_equal(counts, again) and len(history[1]) == 120 and list(history) == [1]
    chance, _ = arena.play(game, untrained)
    assert counts[-30:, 0].mean() > 2 * chance[-30:, 0].mean(), (counts[-1], chance[-1])


class HerePool:
    """Runs the jobs in this process."""

    @staticmethod
    def map(function, jobs, chunksize=1):
        return [function(job) for job in jobs]


def test_the_trainer_learns_saves_and_measures() -> None:
    quick = {"TRAINING_TICKS": (30,), "VALIDATION_SEEDS": range(200, 201), "TEST_SEEDS": range(900, 901)}
    with tempfile.TemporaryDirectory() as folder, patch.multiple(train, **quick):
        path = Path(folder) / "weights.npz"
        options = ["--weights", str(path), "--ticks", "30"]
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            train.run(["learn", "--fresh", "--iterations", "1", "--games", "2", "--validate-every", "1", *options], HerePool)
            assert set(load(path)) == set(random_weights(np.random.default_rng(0)))
            train.run(["measure", "--settings", "world-preset=deep-dive", *options], HerePool)
        lines = output.getvalue().splitlines()
        assert sum("validation share" in line for line in lines) >= 2
        assert sum(" vs " in line for line in lines) == 2 * len(train.RIVALS), "with and without memory"


def test_weights_for_other_inputs_are_refused() -> None:
    with tempfile.TemporaryDirectory() as folder:
        path, weights = Path(folder) / "weights.npz", random_weights(np.random.default_rng(0))
        for broken, features in ((weights, ("other",)), ({**weights, "value_prior": np.array([np.nan])}, FEATURE_NAMES)):
            np.savez(path, features=np.array(features), choices=np.array([choice.name for choice in CHOICES]), **broken)
            try:
                load(path)
            except ValueError as error:
                assert str(path) in str(error)
            else:
                raise AssertionError("loaded unusable weights")


def test_the_trained_weights_fit_this_code() -> None:
    weights = load(WEIGHTS_FILE)
    logp, value = forward(weights, np.zeros((2, len(FEATURE_NAMES)), dtype=np.float32), np.ones((2, len(CHOICES)), dtype=bool))
    assert np.allclose(np.exp(logp).sum(axis=1), 1, atol=1e-5) and value.shape == (2,)


def test_http_service() -> None:
    server = make_server(load(WEIGHTS_FILE), port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        world = bare_world()
        world.place_cell(PLAYER, 5, 5, energy=6)
        world.arrays.env_food[5, 5] = 9
        batch = to_legacy_batch(expand_observation(observe(world), world.manifest))
        actions = call_service(base + "/decide", batch, 2)      # the game client's own code
        assert len(actions) <= 1
        with urllib.request.urlopen(base + "/entities", timeout=2) as response:
            assert len(json.load(response)["entities"]) == 1
        without_identity = {key: value for key, value in controller_message(batch).items() if key != "observation"}
        for body, words in ((without_identity, "entity"), ({"version": 1}, "tick"), ([], "object")):
            request = urllib.request.Request(base + "/decide", data=json.dumps(body).encode(), method="POST")
            try:
                urllib.request.urlopen(request, timeout=2)
            except urllib.error.HTTPError as error:
                assert error.code == 400 and words in error.reason, (words, error.reason)
            else:
                raise AssertionError(f"accepted {body}")
        assert len(call_service(base + "/decide", batch, 2)) <= 1, "still answering after bad requests"
    finally:
        server.shutdown()
        server.server_close()


def test_malformed_requests_are_explained() -> None:
    world = bare_world()
    world.place_cell(PLAYER, 5, 5, energy=6)
    good = json.loads(json.dumps(controller_message(to_legacy_batch(expand_observation(observe(world), world.manifest)))))
    seen = good["observation"]
    outside = {**seen["cells"], "rows": [[*row[:1], 999, *row[2:]] for row in seen["cells"]["rows"]]}
    for changes, words in (
            ({"constraints": {}}, "world_w"), ({"observation": {**seen, "cells": {}}}, "malformed"),
            ({"observation": {**seen, "blocks": [0]}}, "layer"), ({"observation": {**seen, "cells": outside}}, "outside")):
        try:
            scene_from_message({**good, **changes})
        except ValueError as error:
            assert words in str(error), (words, error)
        else:
            raise AssertionError(f"accepted a request without a usable {words}")


def test_the_service_starts_and_stops_from_the_command_line() -> None:
    with patch.object(service.Server, "serve_forever", side_effect=KeyboardInterrupt) as serve:
        service.main(["--port", "0"])
    assert serve.called


def main() -> None:
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
    print("RL SPECIES TEST PASSED")


if __name__ == "__main__":
    main()
