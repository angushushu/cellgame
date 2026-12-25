"""The deep active-inference species: amortised beliefs and a learned expected free energy."""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from rl_species_test import PLAYER, HerePool, advance, bare_world, observe, rule_arguments
from celltide.client.local_service import call_service, controller_message
from celltide.client.rule_loader import load_rule
from celltide.examples.active_inference.model import HABITATS
from celltide.examples.deep_active_inference import service, train
from celltide.examples.deep_active_inference.networks import (
    BELIEF_INPUTS, NETWORKS_FILE, belief_loss, fresh, load, log_belief, save)
from celltide.examples.deep_active_inference.species import DeepSpecies, wish
from celltide.examples.rl_species.learning import lineage_advantages
from celltide.examples.rl_species.options import Choice
from celltide.examples.rl_species.scene import scene_from_observation
from celltide.shared.observation import expand_observation, to_legacy_batch

RULES_FILE = ROOT / "examples" / "deep_active_inference" / "rules.py"
NETWORKS = load(NETWORKS_FILE)


def step(brain: DeepSpecies, world, forced=None):
    return brain.decide(scene_from_observation(observe(world)), forced=forced)


def beliefs(brain: DeepSpecies) -> dict[int, np.ndarray]:
    return {entity["id"]: np.array(list(entity["belief"].values())) for entity in brain.describe()["entities"]}


def test_belief_gradients_match_finite_differences() -> None:
    rng = np.random.default_rng(0)
    weights = {name: value.astype(np.float64) for name, value in fresh(rng).belief.items()}
    inputs, truth = rng.normal(size=(20, BELIEF_INPUTS)), rng.integers(0, HABITATS, 20)
    prior = rng.dirichlet(np.ones(HABITATS), 20)
    _, gradients = belief_loss(weights, inputs, prior, truth)
    for name, value in weights.items():
        at = tuple(rng.integers(0, side) for side in value.shape)
        ends = []
        for shift in (1e-5, -1e-5):
            moved = value.copy()
            moved[at] += shift
            ends.append(belief_loss({**weights, name: moved}, inputs, prior, truth)[0])
        assert np.isclose((ends[0] - ends[1]) / 2e-5, gradients[name][at], atol=1e-6), name


def test_each_entity_has_its_own_belief_and_offspring_inherit_it() -> None:
    world, brain = bare_world(), DeepSpecies(NETWORKS, seed=0)
    world.place_cell(PLAYER, 4, 4, energy=30)
    world.place_cell(PLAYER, 18, 18, energy=30)
    world.arrays.env_food[14:23, 14:23] = 12
    for _ in range(6):
        step(brain, world, Choice.WAIT)
        world.tick += 1
    poor, rich = (belief for _, belief in sorted(beliefs(brain).items()))
    assert np.isclose(poor.sum(), 1, atol=0.01) and rich[-1] > 0.5 > poor[-1], (poor, rich)
    advance(world, step(brain, world, Choice.BUD).rows)
    held = brain.held_belief(scene_from_observation(observe(world)))
    before = {tuple(np.round(belief, 2)) for belief in beliefs(brain).values()}
    assert len(held) == 4 and {tuple(np.round(belief, 2)) for belief in held} == before, "newborns start from the parent's belief"
    brain.decide(scene_from_observation(observe(world, "run-b")))
    assert brain.memory.world_run == "run-b"


def test_actions_follow_the_expected_free_energy() -> None:
    world, brain = bare_world(), DeepSpecies(NETWORKS, seed=0)
    world.arrays.env_food[10, 10] = 15
    world.place_cell(PLAYER, 10, 10, energy=2)
    decision = step(brain, world)
    free, allowed = decision.free_energy[0], decision.allowed[0]
    assert np.isinf(free[~allowed]).all() and free.argmin() == Choice.EAT
    chance = np.exp(-brain.precision * (free[allowed] - free.min()))
    chosen = int(np.flatnonzero(np.flatnonzero(allowed) == decision.chosen[0])[0])
    assert np.isclose(np.log(chance / chance.sum())[chosen], decision.log_probability[0], atol=1e-3)


def test_wishes_are_log_probabilities_compared_with_being_dead() -> None:
    poor, fine = wish(np.array([1, 30]), np.zeros(2), 1.0)
    assert 0 < poor < fine <= 1
    assert wish(np.array([30]), np.array([0.5]), 1.0) > fine > 0, "information is worth something"
    assert wish(np.array([30]), np.array([0.5]), 0.0) == fine


def test_what_was_earned_reaches_the_ancestors() -> None:
    values, origins = [np.zeros(1), np.zeros(2), np.zeros(2)], [np.array([-1]), np.array([0, 0]), np.array([0, 1])]
    earned = [np.zeros(1), np.array([1.0, 2.0]), np.array([4.0, 0.0])]
    first, second = lineage_advantages(values, origins, 0.5, 1.0, earned)
    assert np.allclose(second, [2.0, 0.0]) and np.allclose(first, [0.5 * 3 + 0.5 * 2.0])


def test_the_rule_file_and_the_service_play() -> None:
    world = bare_world()
    world.place_cell(PLAYER, 10, 10, energy=2)
    world.arrays.env_food[10, 10] = 15
    rule = load_rule(RULES_FILE.read_text(encoding="utf-8"))
    rows = rule(*rule_arguments(world), observation=expand_observation(observe(world), world.manifest))
    assert all(len(row) == 7 for row in rows)
    try:
        rule(*rule_arguments(world), observation=None)
    except ValueError as error:
        assert "编号" in str(error)
    else:
        raise AssertionError("played without knowing who is who")
    server = service.make_server(NETWORKS, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        batch = to_legacy_batch(expand_observation(observe(world), world.manifest))
        assert len(call_service(f"http://127.0.0.1:{server.server_address[1]}/decide", batch, 5)) <= 1
        assert json.dumps(server.species.describe())
        assert len(step(server.species, bare_world()).rows) == 0
    finally:
        server.shutdown()
        server.server_close()
    with patch.object(service.Server, "serve_forever", side_effect=KeyboardInterrupt) as serve:
        service.main(["--port", "0"])
    assert serve.called


def test_the_trainer_learns_saves_and_measures() -> None:
    quick = {"TRAINING_TICKS": (30,), "VALIDATION_SEEDS": range(200, 201), "TEST_SEEDS": range(900, 901)}
    with tempfile.TemporaryDirectory() as folder, patch.multiple(train, **quick):
        path, output = Path(folder) / "networks.npz", io.StringIO()
        common = ["--networks", str(path), "--ticks", "30"]
        with contextlib.redirect_stdout(output):
            for extra in ([], ["--plain"]):
                train.run(["learn", "--fresh", "--iterations", "1", "--games", "2", "--validate-every", "1", *extra, *common], HerePool)
            train.run(["measure", *common], HerePool)
        assert sum(" vs " in line for line in output.getvalue().splitlines()) == len(train.VARIANTS) * len(train.RIVALS)


def test_unusable_networks_are_refused() -> None:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "networks.npz"
        networks = fresh(np.random.default_rng(0))
        save(path, networks)
        assert np.allclose(np.exp(log_belief(load(path).belief, np.zeros((1, BELIEF_INPUTS)), np.full((1, 3), 1 / 3))).sum(), 1)
        for broken in ({"inputs": np.array(["other"])}, {"inputs": np.load(NETWORKS_FILE)["inputs"]}):
            np.savez(path, **broken)
            try:
                load(path)
            except ValueError as error:
                assert str(path) in str(error)
            else:
                raise AssertionError("loaded unusable networks")


def main() -> None:
    for name, test in list(globals().items()):
        if name.startswith("test_") and callable(test):
            test()
            print("ok", name)
    print("DEEP ACTIVE INFERENCE TEST PASSED")


if __name__ == "__main__":
    main()
