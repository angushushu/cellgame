"""What a cell can choose from, and the numbers it bases the choice on.

The network picks one of ten choices. Where a choice goes (which neighbour to
attack, which way to walk) is worked out here, and choices that the rules or
the surroundings rule out are masked, so learning is about *when* to do what.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

import numpy as np

from celltide.shared.models import ARMOR_TYPE, FAUNA_TOUGHNESS, Action
from celltide.shared.observation import OTHER

from .memory import NO_ACTION, PLACES, TRACES, Memory
from .scene import BOND_BITS, CENTRE, OFFSETS, Scene, is_empty, is_mine

MAX_BODY = 6            # cells in one connected body
SHARE_GAP = 4           # give energy to a connected cell that has this much less
MAX_TRANSFER = 100
WOLF = 3
MEAT = np.array([0, 10, 25, 15])   # energy gained from a rabbit, deer or wolf (server/wildlife.py)
FIRST_HAZARD = 2        # materials from here on hurt: lava, spikes
BERRY = 1
BIOMES = 4


class Choice(IntEnum):
    WAIT = 0
    EAT = 1
    FORAGE = 2     # step onto the neighbouring tile with the most food
    RECALL = 3     # walk toward food the entity remembers
    EXPLORE = 4    # keep walking the way the entity was heading
    FLEE = 5       # step away from whoever could kill this cell
    BUD = 6        # give birth to a new, separate entity
    GROW = 7       # give birth to a cell that stays connected
    ATTACK = 8     # a weaker enemy or an animal
    SHARE = 9      # pass energy to a connected cell


CHOICES = tuple(Choice)
MOVES = (Choice.FORAGE, Choice.RECALL, Choice.EXPLORE, Choice.FLEE)
_ACTIONS = {Choice.EAT: Action.EAT, Choice.BUD: Action.REPRODUCE, Choice.GROW: Action.REPRODUCE,
            Choice.ATTACK: Action.ATTACK, Choice.SHARE: Action.TRANSFER}

CELL_FEATURES = (
    "energy", "energy to 10", "can breed", "food here", "some food here", "plenty here", "best food beside",
    "food around", "free tiles", "own around", "body around", "enemies around", "blocks around", "unknown around",
    "enemy advantage", "threatened", "prey beside", "animal beside", "wolf beside", "hazard here", "berries here",
    "temperature", "breeding season", "meadow", "forest", "desert", "tundra",
    "connected", "body size", "leads", "body on food", "body energy", "body minimum")
MEMORY_FEATURES = (
    *(f"trace {name}" for name in TRACES), "age", "newborn", "places known", "place distance", "place food",
    "has heading", "heading free", *(f"did {choice.name.lower()}" for choice in CHOICES))
FEATURE_NAMES = (*CELL_FEATURES, *MEMORY_FEATURES, *(f"may {choice.name.lower()}" for choice in CHOICES))


@dataclass(frozen=True)
class Options:
    allowed: np.ndarray     # (n, choices) bool
    direction: np.ndarray   # (n, choices) index into OFFSETS
    amount: np.ndarray      # (n,) energy that SHARE would pass on
    features: np.ndarray    # (n, len(FEATURE_NAMES)) float32


def _threats(scene: Scene) -> tuple[np.ndarray, np.ndarray]:
    """Windows of the neighbours that could kill this cell, and of every enemy's strength over it."""
    armor = scene.constraints.get("armor_defense_bonus", 3)
    defence = scene.energy + (scene.kind == ARMOR_TYPE) * armor
    enemy = scene.occupant == OTHER
    advantage = np.where(enemy, scene.their_energy - defence[:, None], 0)
    return (enemy & (advantage > 0)) | (scene.animal == WOLF), advantage


def threatened(scene: Scene) -> np.ndarray:
    return _threats(scene)[0].any(axis=1)


def _best(score: np.ndarray, valid: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The valid direction with the highest score, and whether there is one."""
    return np.where(valid, score, -np.inf).argmax(axis=1), valid.any(axis=1)


def _turn(heading: np.ndarray) -> np.ndarray:
    """(n, 9) how well each direction continues a heading; 0 everywhere without one."""
    unit = OFFSETS / np.maximum(np.linalg.norm(OFFSETS, axis=1), 1)[:, None]
    return unit[heading] @ unit.T


@dataclass(frozen=True)
class _Situation:
    """What several choices and features depend on. Windows are (n, 9), the rest (n,)."""
    elsewhere: np.ndarray    # (9,) every tile but the cell's own
    clear: np.ndarray        # window: no cell, animal or hazard
    path: np.ndarray         # window: free, or part of the same body and so moving along
    free: np.ndarray         # window: clear and without a block
    same_body: np.ndarray    # window
    threat: np.ndarray       # window: could kill this cell
    advantage: np.ndarray    # window: an enemy's strength over this cell
    enemy: np.ndarray        # window: an enemy this cell can kill
    prey: np.ndarray         # window: an animal this cell can kill
    size: np.ndarray         # cells in this body
    leads: np.ndarray        # the body's oldest cell, which decides where it walks
    weakest: np.ndarray      # the lowest energy in this body
    breeds: np.ndarray
    heading: np.ndarray      # the entity's, from its memory
    place: np.ndarray        # (n, 4) the best remembered place out of view
    place_away: np.ndarray   # how far it is; 0: none


def _assess(scene: Scene, memory: Memory) -> _Situation:
    n, rules = len(scene.x), scene.constraints
    elsewhere = np.arange(9) != CENTRE
    clear = is_empty(scene) & (scene.animal == 0) & (scene.material < FIRST_HAZARD)
    free = clear & (scene.block == 0)
    same_body = is_mine(scene) & (scene.kin == scene.entity[:, None]) & elsewhere
    threat, advantage = _threats(scene)
    leads = np.zeros(n, dtype=bool)
    leads[scene.leaders] = True
    weakest = np.full(len(scene.entity_ids), np.iinfo(np.int64).max)
    np.minimum.at(weakest, scene.entity, scene.energy)
    breeds = (rules.get("reproduce_enabled", True)
              & (scene.energy >= max(rules.get("reproduce_min_energy", 10), rules.get("reproduce_cost", 8) + 1)))
    strength = scene.energy[:, None]
    armor = rules.get("armor_defense_bonus", 3)
    enemy = (scene.occupant == OTHER) & (scene.their_energy >= 0) \
        & (strength > scene.their_energy + (scene.their_kind == ARMOR_TYPE) * armor)
    prey = is_empty(scene) & (scene.animal > 0) & (strength > np.asarray(FAUNA_TOUGHNESS)[np.minimum(scene.animal, WOLF)])
    place, place_away = _remembered(scene, memory)
    return _Situation(elsewhere, clear, free | same_body, free, same_body, threat, advantage, enemy, prey,
                      scene.sizes[scene.entity], leads, weakest[scene.entity], breeds, memory.heading[scene.entity],
                      place, place_away)


def survey(scene: Scene, memory: Memory, rng: np.random.Generator) -> Options:
    """Everything the cells could do now, and how the network sees their situation."""
    n, rules, now = len(scene.x), scene.constraints, _assess(scene, memory)
    noise = rng.random((n, 9)) * 0.01                 # breaks ties without favouring a corner
    allowed = np.zeros((n, len(CHOICES)), dtype=bool)
    direction = np.full((n, len(CHOICES)), CENTRE, dtype=np.int64)

    def offer(choice: Choice, score: np.ndarray, valid: np.ndarray, condition: np.ndarray | bool = True) -> None:
        best, found = _best(score + noise, valid)
        allowed[:, choice], direction[:, choice] = found & condition, np.where(found, best, CENTRE)

    allowed[:, Choice.WAIT] = True
    allowed[:, Choice.EAT] = scene.food[:, CENTRE] > 0

    # Walking. The oldest cell decides for the whole body, and every member pays.
    can_walk = now.leads & (now.weakest > rules.get("move_cost", 2) + 1)
    offer(Choice.FORAGE, scene.food, now.path & (scene.food > 0) & now.elsewhere, can_walk)
    dx, dy = now.place[:, 0] - scene.x, now.place[:, 1] - scene.y
    after = np.hypot(dx[:, None] - OFFSETS[:, 0], dy[:, None] - OFFSETS[:, 1])
    offer(Choice.RECALL, -after, now.path & (after < np.hypot(dx, dy)[:, None]), can_walk & (now.place_away > 0))
    pushable = now.clear & (scene.block != 0)
    offer(Choice.EXPLORE, _turn(now.heading) - 3 * pushable, (now.path | pushable) & now.elsewhere, can_walk)
    offer(Choice.FLEE, -(now.threat @ (OFFSETS @ OFFSETS.T)), now.free, can_walk & now.threat.any(axis=1))

    offer(Choice.BUD, scene.food, now.free, now.breeds)
    offer(Choice.GROW, scene.food, now.free, now.breeds & (now.size < MAX_BODY))
    gain = np.where(now.prey, MEAT[np.minimum(scene.animal, WOLF)],
                    scene.their_energy * rules.get("attack_reward_percent", 50) / 100)
    offer(Choice.ATTACK, gain, now.enemy | now.prey, scene.energy > rules.get("attack_cost", 3))
    poorer = now.same_body & ((scene.bonds[:, None] & BOND_BITS) != 0) \
        & (scene.their_energy + SHARE_GAP <= scene.energy[:, None])
    offer(Choice.SHARE, -scene.their_energy.astype(np.float64), poorer)
    receiver = np.take_along_axis(scene.their_energy, direction[:, [Choice.SHARE]], axis=1)[:, 0]
    amount = np.clip((scene.energy - receiver) // 2, 1, MAX_TRANSFER)

    columns = (*_cell_columns(scene, now), *_memory_columns(scene, memory, now), *allowed.T)
    features = np.stack([np.asarray(column, dtype=np.float32) for column in columns], axis=1)
    return Options(allowed, direction, amount, features)


def _cell_columns(scene: Scene, now: _Situation) -> list[np.ndarray]:
    """One column per name in CELL_FEATURES."""
    season = scene.constraints.get("reproduce_enabled", True)
    food, beside = scene.food[:, CENTRE], np.where(now.path & now.elsewhere, scene.food, 0)
    others = is_mine(scene) & ~now.same_body & now.elsewhere
    advantage = np.where(scene.occupant == OTHER, now.advantage, -np.inf).max(axis=1, initial=-np.inf)
    body_food, body_energy = (scene.per_entity(column)[scene.entity] / now.size for column in (food > 0, scene.energy))
    return [
        np.minimum(scene.energy, 40) / 20, np.minimum(scene.energy, 10) / 10, now.breeds,
        np.minimum(food, 20) / 10, food > 0, food >= 5, np.minimum(beside.max(axis=1, initial=0), 20) / 10,
        np.minimum(scene.food.sum(axis=1), 40) / 20, now.free.sum(axis=1) / 8,
        others.sum(axis=1) / 8, now.same_body.sum(axis=1) / 8,
        (scene.occupant >= OTHER).sum(axis=1) / 8, (scene.block != 0).sum(axis=1) / 8, (~scene.known).sum(axis=1) / 8,
        np.where(np.isfinite(advantage), np.clip(advantage, -20, 20) / 10, 0), now.threat.any(axis=1),
        now.enemy.any(axis=1), now.prey.any(axis=1), (scene.animal == WOLF).any(axis=1),
        scene.material[:, CENTRE] >= FIRST_HAZARD, scene.material[:, CENTRE] == BERRY,
        (scene.temperature - 20) / 10, np.full(len(food), season),
        *(scene.biome == biome for biome in range(1, BIOMES + 1)),
        now.size > 1, np.log2(now.size) / 3, now.leads, body_food,
        np.minimum(body_energy, 40) / 20, np.minimum(now.weakest, 40) / 20]


def _memory_columns(scene: Scene, memory: Memory, now: _Situation) -> list[np.ndarray]:
    """One column per name in MEMORY_FEATURES, all from the cell's own entity."""
    age = scene.tick - memory.born[scene.entity]
    did = memory.last_action[scene.entity]
    ahead = np.take_along_axis(now.path, now.heading[:, None], axis=1)[:, 0] & (now.heading != CENTRE)
    return [
        *memory.traces[scene.entity].T, np.minimum(age, 100) / 100, did == NO_ACTION,
        (memory.places[scene.entity, :, 2] > 0).sum(axis=1) / PLACES, np.minimum(now.place_away, 20) / 10,
        np.minimum(now.place[:, 2], 20) / 10, now.heading != CENTRE, ahead, *(did == choice for choice in CHOICES)]


def _remembered(scene: Scene, memory: Memory) -> tuple[np.ndarray, np.ndarray]:
    """Per cell: the best place its entity remembers out of view, and how far it is (0: none)."""
    places = memory.places[scene.entity]
    away = np.maximum(np.abs(places[:, :, 0] - scene.x[:, None]), np.abs(places[:, :, 1] - scene.y[:, None]))
    usable = (places[:, :, 2] > 0) & (away > 1)
    slot = usable.argmax(axis=1)            # places are kept best first
    row = np.arange(len(places))
    found = usable.any(axis=1)
    return np.where(found[:, None], places[row, slot], 0), np.where(found, away[row, slot], 0)


def to_rows(scene: Scene, options: Options, chosen: np.ndarray) -> list[list[int]]:
    """The game's seven-column actions for these choices; waiting cells have none."""
    direction = options.direction[np.arange(len(chosen)), chosen]
    rows = []
    for i in np.flatnonzero(chosen != Choice.WAIT).tolist():
        choice = Choice(int(chosen[i]))
        x, y = int(scene.x[i]), int(scene.y[i])
        dx, dy = OFFSETS[direction[i]].tolist()
        if choice in MOVES:
            action = Action.MOVE_GROUP if scene.bonds[i] else Action.MOVE
        else:
            action = _ACTIONS[choice]
        param = int(options.amount[i]) if choice == Choice.SHARE else int(choice == Choice.GROW)
        rows.append([x, y, x + dx, y + dy, int(action), 0, param])
    return rows
