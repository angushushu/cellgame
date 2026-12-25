"""The active-inference example species: beliefs, expected free energy, learning by counting."""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import threading
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from rl_species_test import PLAYER, HerePool, advance, bare_world, observe, rule_arguments
from celltide.client.local_service import call_service, controller_message
from celltide.client.rule_loader import load_rule
from celltide.examples.active_inference import service, train
from celltide.examples.active_inference.model import (
    ACTIONS, CONTEXTS, HABITATS, MODEL_FILE, STATES, Counts, Model, Preferences, contexts_of, habitat_of, load, save,
    states_of, total)
from celltide.examples.active_inference.species import AIFSpecies
from celltide.examples.rl_species.options import Choice
from celltide.examples.rl_species.scene import scene_from_observation
from celltide.shared.models import Action
from celltide.shared.observation import expand_observation, to_legacy_batch

RULES_FILE = ROOT / "examples" / "active_inference" / "rules.py"
MODEL = load(MODEL_FILE)


def species(**options) -> AIFSpecies:
    return AIFSpecies(MODEL, seed=0, **options)


def step(brain: AIFSpecies, world):
    return brain.decide(scene_from_observation(observe(world)))


def beliefs(brain: AIFSpecies) -> dict[int, list[float]]:
    return {entity["id"]: list(entity["belief"].values()) for entity in brain.describe()["entities"]}


def test_the_model_is_a_set_of_probabilities() -> None:
    total = MODEL.follow.sum(axis=(3, 4)) + MODEL.death
    assert np.allclose(total, 1, atol=1e-4) and (MODEL.follow > 0).all() and (MODEL.death >= 0).all()
    assert MODEL.value.shape == (STATES * CONTEXTS, HABITATS, ACTIONS) and np.isfinite(MODEL.value).all()


def test_memory_and_company_tell_equal_looking_situations_apart() -> None:
    world, brain = bare_world(), species()
    world.arrays.env_food[4, 4] = world.arrays.env_food[18, 18] = 3
    world.place_cell(PLAYER, 4, 4, energy=8)
    world.place_cell(PLAYER, 18, 18, energy=8)
    for x, y in ((17, 17), (18, 17), (19, 17), (17, 18), (19, 18)):
        world.place_cell(PLAYER, x, y, energy=8)
    decision = step(brain, world)
    scene = scene_from_observation(observe(world))
    alone, crowded = (int(np.flatnonzero((scene.x == at) & (scene.y == at))[0]) for at in (4, 18))
    assert decision.context[alone] != decision.context[crowded]
    memory = brain.memory
    fed = type(memory)(**{**memory.__dict__, "traces": memory.traces + 1})
    assert (contexts_of(scene, memory) != contexts_of(scene, fed)).all(), "a recent meal is remembered"
    assert contexts_of(scene, memory).max() < CONTEXTS


def test_offspring_count_for_what_awaits_them() -> None:
    world, brain = bare_world(), species()
    world.arrays.env_food[:] = 3
    world.place_cell(PLAYER, 10, 10, energy=30)
    decisions = []
    for choice in (Choice.BUD, Choice.WAIT, Choice.WAIT):
        decisions.append(brain.decide(scene_from_observation(observe(world)), forced=choice))
        advance(world, decisions[-1].rows)
    truths = [habitat_of(world.arrays.env_food, d.x, d.y) for d in decisions]
    counts, mother = Counts.of_game(decisions, truths), decisions[0]
    row = (mother.state[0] * CONTEXTS + mother.context[0], truths[0][0], Choice.BUD)
    without, with_child = (Model.from_counts(counts, Preferences(offspring=weight)).value[row] for weight in (0.0, 1.0))
    assert with_child > without
    fertile = replace(counts, children=replace(counts.children, number=counts.children.number * 1000))
    assert np.abs(Model.from_counts(fertile).value).max() < 1e5, "a few lucky births must not promise endless offspring"


def test_each_entity_believes_what_it_saw_itself() -> None:
    world, brain = bare_world(), species()
    world.place_cell(PLAYER, 4, 4, energy=30)
    world.place_cell(PLAYER, 18, 18, energy=30)
    world.arrays.env_food[14:23, 14:23] = 12
    for _ in range(5):
        step(brain, world)
        world.tick += 1                       # nothing is carried out: both keep looking at the same place
    poor, rich = (np.array(belief) for _, belief in sorted(beliefs(brain).items()))
    assert np.isclose(poor.sum(), 1, atol=0.01) and np.isclose(rich.sum(), 1, atol=0.01)
    assert rich[-1] > 0.5 > poor[-1] and poor[0] > rich[0], (poor, rich)


def test_beliefs_are_inherited_and_die_with_the_entity() -> None:
    world, brain = bare_world(), species()
    world.arrays.env_food[6:15, 6:15] = 12
    world.place_cell(PLAYER, 10, 10, energy=40)
    for _ in range(4):
        step(brain, world)
        world.tick += 1
    brain.decide(scene_from_observation(observe(world)), forced=Choice.BUD)
    parent, = beliefs(brain).items()
    rows = brain.decide(scene_from_observation(observe(world)), forced=Choice.BUD).rows
    advance(world, rows)
    step(brain, world)
    after = beliefs(brain)
    child, = set(after) - {parent[0]}
    assert np.allclose(after[child], parent[1], atol=0.01), "a newborn starts from its parent's belief"
    step(brain, bare_world())
    assert beliefs(brain) == {}
    world.place_cell(PLAYER, 2, 2, energy=9)
    brain.decide(scene_from_observation(observe(world, "run-b")))
    assert len(beliefs(brain)) == (world.arrays.owner == PLAYER).sum()


def test_expected_free_energy_follows_the_preferences() -> None:
    world = bare_world()
    world.arrays.env_food[10, 10] = 15
    world.place_cell(PLAYER, 10, 10, energy=2)
    hungry = step(species(), world)
    assert hungry.free_energy[0].argmin() == Choice.EAT, "a starving cell expects to eat"
    assert np.isinf(hungry.free_energy[0][~hungry.allowed[0]]).all()
    plain = step(species(curiosity=0.0), world)
    gain = np.where(hungry.allowed[0], plain.free_energy[0], 0) - np.where(hungry.allowed[0], hungry.free_energy[0], 0)
    assert (gain >= -1e-5).all() and gain.max() > 0, "information only lowers it"


def test_no_information_without_uncertainty() -> None:
    brain, sure = species(), np.eye(HABITATS)[[1]]
    state = np.array([STATES // 2])
    unsure = np.full((1, HABITATS), 1 / HABITATS)
    assert (MODEL.information(state, unsure) >= 0).all()
    follow = np.zeros_like(MODEL.follow)       # a world whose habitat never changes and always shows
    for h in range(HABITATS):
        follow[:, h, :, h, h] = 1
    clear = replace(MODEL, follow=follow)
    assert clear.information(state, unsure).max() > 1.0 > 0.01 > clear.information(state, sure).max()
    assert brain.memory.world_run == ""


def test_counts_find_who_followed_whom() -> None:
    world, brain = bare_world(), species()
    world.arrays.env_food[:] = 3
    world.place_cell(PLAYER, 10, 10, energy=30)
    truths, decisions = [], []
    for choice in (Choice.BUD, Choice.WAIT, Choice.WAIT):
        decisions.append(brain.decide(scene_from_observation(observe(world)), forced=choice))
        truths.append(habitat_of(world.arrays.env_food, decisions[-1].x, decisions[-1].y))
        advance(world, decisions[-1].rows)
    counts = Counts.of_game(decisions, truths)
    assert counts.children.number.sum() == 1 and counts.death.sum() == 0
    assert counts.follow.number.sum() == len(decisions[0].state) + len(decisions[1].state)
    gone = Counts.of_game([decisions[1], step(species(), bare_world())], [truths[1], truths[1][:0]])
    assert gone.death.sum() == len(decisions[1].state)
    both = total([counts, gone])
    assert both.follow.number.sum() == counts.follow.number.sum() and both.seen.sum() == counts.seen.sum() + gone.seen.sum()


def test_states_and_habitats_are_in_range() -> None:
    world = bare_world()
    world.arrays.env_food[:] = np.random.default_rng(0).integers(0, 20, world.arrays.env_food.shape)
    for x, energy in enumerate((1, 4, 8, 12, 20, 60)):
        world.place_cell(PLAYER, 3 * x, 0, energy=energy)
    scene = scene_from_observation(observe(world))
    state = states_of(scene)
    assert len(np.unique(state)) == 6 and state.min() >= 0 and state.max() < STATES
    assert set(np.unique(habitat_of(world.arrays.env_food, scene.x, scene.y))) <= set(range(HABITATS))


def test_the_rule_file_plays_and_explains_missing_numbers() -> None:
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


def test_http_service() -> None:
    world = bare_world()
    world.place_cell(PLAYER, 10, 10, energy=2)
    world.arrays.env_food[10, 10] = 15
    server = service.make_server(MODEL, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        batch = to_legacy_batch(expand_observation(observe(world), world.manifest))
        assert len(call_service(f"http://127.0.0.1:{server.server_address[1]}/decide", batch, 5)) <= 1
        assert json.dumps(server.species.describe())
    finally:
        server.shutdown()
        server.server_close()
    with patch.object(service.Server, "serve_forever", side_effect=KeyboardInterrupt) as serve:
        service.main(["--port", "0"])
    assert serve.called


def test_the_trainer_counts_saves_and_measures() -> None:
    quick = {"VALIDATION_SEEDS": range(200, 201), "TEST_SEEDS": range(900, 901)}
    with tempfile.TemporaryDirectory() as folder, patch.multiple(train, **quick):
        path, output = Path(folder) / "model.npz", io.StringIO()
        with contextlib.redirect_stdout(output):
            train.run(["learn", "--iterations", "1", "--games", "2", "--model", str(path), "--ticks", "30"], HerePool)
            assert load(path).follow.shape == MODEL.follow.shape
            train.run(["measure", "--model", str(path), "--ticks", "30"], HerePool)
        assert sum(" vs " in line for line in output.getvalue().splitlines()) == len(train.VARIANTS) * len(train.RIVALS)


def test_an_unusable_model_file_is_refused() -> None:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "model.npz"
        save(path, Model.from_counts(total([])))
        assert load(path).follow.shape == (STATES, HABITATS, ACTIONS, STATES, HABITATS)
        np.savez(path, layout=np.array([1, 2, 3]))
        try:
            load(path)
        except ValueError as error:
            assert str(path) in str(error)
        else:
            raise AssertionError("loaded an unusable model")


def main() -> None:
    for name, test in list(globals().items()):
        if name.startswith("test_") and callable(test):
            test()
            print("ok", name)
    print("ACTIVE INFERENCE TEST PASSED")


if __name__ == "__main__":
    main()
