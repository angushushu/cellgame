"""Wild animals: herds and packs that belong to no player.

Three kinds live on the fauna layer (0 = none):
  1 rabbit  meadows; grazes, breeds fast, flees wolves and cells
  2 deer    forests and meadows; grazes, breeds slowly, a bigger meal
  3 wolf    forests and tundra; hunts rabbits and deer, bites lone cells

Animals take up their tile: cells cannot move or be born onto them and
blocks cannot be pushed onto them. A cell's ATTACK on an animal hunts it
when the attacker's energy beats the animal's toughness, and the hunter eats
the meat (see world.py). Each animal carries hidden energy: it grazes or
hunts to refill it, starves, grows old, and leaves a carcass as food. Frost
makes grazing animals burn extra energy, so winters thin the herds.
Everything uses the caller's seeded RNG.
"""
from dataclasses import dataclass, field

import numpy as np

from celltide.shared.models import ARMOR_TYPE, FAUNA_TOUGHNESS
from .ecosystem import FROST
from .terrain import FOREST, LAVA, MEADOW, TUNDRA

NONE, RABBIT, DEER, WOLF = 0, 1, 2, 3
KINDS = (RABBIT, DEER, WOLF)
KIND_NAMES = {RABBIT: "rabbit", DEER: "deer", WOLF: "wolf"}
HOME_BIOMES = {RABBIT: (MEADOW,), DEER: (FOREST, MEADOW), WOLF: (FOREST, TUNDRA)}

# Per-kind tables, indexed by kind (index 0 unused).
STOCKING = (0, .004, .002, .0008)       # share of home tiles stocked at world creation
POPULATION_CAP = (0, .0025, .0012, .0008)  # share of all tiles; no breeding above it
START_ENERGY = np.array([0, 12, 24, 30], dtype=np.int16)
MAX_ENERGY = np.array([0, 30, 60, 80], dtype=np.int16)
BITE = np.array([0, 1, 2, 0], dtype=np.float32)   # food grazed per step
BREED_ENERGY = np.array([0, 20, 44, 56], dtype=np.int16)
BREED_CHANCE = np.array([0, .12, .05, .05])
OLD_AGE_CHANCE = np.array([0, .004, .002, .002])
TOUGHNESS = np.array(FAUNA_TOUGHNESS, dtype=np.int16)  # hunter strength must beat this
MEAT = np.array([0, 10, 25, 15], dtype=np.int16)        # energy a hunting cell gains
WOLF_MEAL = np.array([0, 25, 45, 0], dtype=np.int16)    # energy a wolf gains from prey
CARCASS_FOOD = np.array([0, 2, 4, 3], dtype=np.float32)

FOOD_VALUE = 3          # energy per unit of food grazed
FULL_SHARE = .7         # grazers above this share of their max energy rest
UPKEEP = 1              # energy every animal burns per step
FROST_UPKEEP = 1        # extra energy grazers burn on frozen tiles
WOLF_BITE = 4           # energy a wolf takes from a lone cell
WOLF_HUNGRY = 40        # wolves below this energy bite cells
SCENT_RADIUS = 8        # wolves smell prey this far away
FEAR_RADIUS = 1         # grazers avoid tiles next to wolves
POUNCE_RADIUS = 2       # wolves reach prey this far away
FEAR_PENALTY = 20.0
FOOD_SCORE_CAP = 10.0   # grazers do not prefer a feast over a meal
IMMIGRATION_FLOOR = .25  # kinds below this share of their stocking level get migrants

STEPS = [(dx, dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1)]  # includes (0, 0) = stay
NEIGHBOURS = [step for step in STEPS if step != (0, 0)]


@dataclass
class WildlifeStep:
    """What one step did; bites are (x, y) of cells a wolf took energy from."""
    bites: list = field(default_factory=list)
    preyed: int = 0
    born: int = 0
    died: int = 0


def open_tiles(arrays) -> np.ndarray:
    """Tiles an animal may stand on: no cell, block, animal, lava or spikes."""
    return ((arrays.owner == 0) & (arrays.blocks == 0) & (arrays.fauna == 0)
            & (arrays.env_material < LAVA))


def _run_sums(rows: np.ndarray, reach: int) -> np.ndarray:
    """Sum of the rows within ``reach`` of each row, by adding ever longer runs."""
    count, span = len(rows), 2 * reach + 1
    # Same memory order as the input, so that a transposed mask is also added along its rows.
    run = np.zeros((count + span - 1, *rows.shape[1:]), dtype=rows.dtype, order="C" if rows.flags.c_contiguous else "F")
    run[reach:reach + count] = rows
    total, start, length = np.zeros_like(rows), 0, 1
    while length <= span:
        if span & length:
            total += run[start:start + count]
            start += length
        run = run[:-length] + run[length:]   # runs twice as long
        length *= 2
    return total


def box_sum(mask: np.ndarray, radius: int) -> np.ndarray:
    """Count of True tiles within a (2r+1)^2 square around each tile.

    Whole rows of small integers are added at a time, which the processor does
    many at once; an integral image or SciPy's filters are several times slower."""
    widest = (2 * radius + 1) ** 2
    down = _run_sums(mask.astype(np.uint8 if widest < 256 else np.uint16), radius)
    return _run_sums(down.T, radius).T


def _home_mask(arrays, kind: int) -> np.ndarray:
    return np.isin(arrays.env_biome, HOME_BIOMES[kind])


def stocking_level(arrays, kind: int) -> int:
    return int(round(STOCKING[kind] * _home_mask(arrays, kind).sum()))


def _release(arrays, rng, kind: int, count: int) -> int:
    """Place up to count animals of one kind on free tiles of their home."""
    ys, xs = np.nonzero(_home_mask(arrays, kind) & open_tiles(arrays))
    count = min(count, len(ys))
    if count <= 0:
        return 0
    chosen = rng.choice(len(ys), count, replace=False)
    arrays.fauna[ys[chosen], xs[chosen]] = kind
    arrays.fauna_energy[ys[chosen], xs[chosen]] = START_ENERGY[kind]
    return count


def seed_wildlife(arrays, seed: int) -> int:
    """Stock every kind in its home biomes, reproducibly. Returns animals placed."""
    rng = np.random.default_rng(seed + 52711)
    return sum(_release(arrays, rng, kind, stocking_level(arrays, kind)) for kind in KINDS)


def immigrate(arrays, rng, attempts: int) -> int:
    """Let a few migrants in for kinds that have nearly died out."""
    placed = 0
    for kind in KINDS:
        target = stocking_level(arrays, kind)
        count = int((arrays.fauna == kind).sum())
        if count < IMMIGRATION_FLOOR * target:
            placed += _release(arrays, rng, kind, min(attempts, target - count))
    return placed


def population(arrays) -> dict:
    counts = np.bincount(arrays.fauna.ravel(), minlength=len(KINDS) + 1)
    return {KIND_NAMES[kind]: int(counts[kind]) for kind in KINDS}


def _graze(arrays) -> None:
    grazers = (arrays.fauna == RABBIT) | (arrays.fauna == DEER)
    kinds = arrays.fauna
    hungry = arrays.fauna_energy < FULL_SHARE * MAX_ENERGY[kinds]
    ys, xs = np.nonzero(grazers & hungry)
    kinds = arrays.fauna[ys, xs]
    bite = np.minimum(arrays.env_food[ys, xs], BITE[kinds])
    arrays.env_food[ys, xs] -= bite
    gained = arrays.fauna_energy[ys, xs] + np.floor(bite * FOOD_VALUE).astype(np.int16)
    arrays.fauna_energy[ys, xs] = np.minimum(gained, MAX_ENERGY[kinds])


def _inside(arrays, x: int, y: int) -> bool:
    return 0 <= x < arrays.w and 0 <= y < arrays.h


def _lone_cell(arrays, x: int, y: int) -> bool:
    """Wolves only dare bite cells that are unbonded and unarmoured."""
    return (arrays.owner[y, x] != 0 and arrays.bonds[y, x] == 0
            and arrays.cell_type[y, x] != ARMOR_TYPE and arrays.energy[y, x] > 0)


def _hunt(arrays, rng, report: WildlifeStep) -> None:
    """Each wolf pounces on one grazer nearby, or bites one lone neighbouring
    cell when hungry. A sated wolf leaves the herds alone."""
    ys, xs = np.nonzero(arrays.fauna == WOLF)
    reach = [(dx, dy) for dy in range(-POUNCE_RADIUS, POUNCE_RADIUS + 1)
             for dx in range(-POUNCE_RADIUS, POUNCE_RADIUS + 1) if (dx, dy) != (0, 0)]
    for i in rng.permutation(len(ys)):
        x, y = int(xs[i]), int(ys[i])
        if arrays.fauna[y, x] != WOLF or arrays.fauna_energy[y, x] >= FULL_SHARE * MAX_ENERGY[WOLF]:
            continue
        directions = [NEIGHBOURS[k] for k in rng.permutation(len(NEIGHBOURS))]
        prey = [(x + dx, y + dy) for dx, dy in (reach[k] for k in rng.permutation(len(reach)))
                if _inside(arrays, x + dx, y + dy) and arrays.fauna[y + dy, x + dx] in (RABBIT, DEER)]
        if prey:
            px, py = prey[0]
            meal = int(WOLF_MEAL[arrays.fauna[py, px]])
            arrays.fauna[py, px] = NONE
            arrays.fauna_energy[py, px] = 0
            arrays.fauna_energy[y, x] = min(int(MAX_ENERGY[WOLF]), int(arrays.fauna_energy[y, x]) + meal)
            report.preyed += 1
            continue
        if arrays.fauna_energy[y, x] >= WOLF_HUNGRY:
            continue
        victims = [(x + dx, y + dy) for dx, dy in directions if _inside(arrays, x + dx, y + dy)
                   and _lone_cell(arrays, x + dx, y + dy)]
        if victims:
            vx, vy = victims[0]
            taken = min(WOLF_BITE, int(arrays.energy[vy, vx]))
            arrays.energy[vy, vx] -= taken
            arrays.fauna_energy[y, x] = min(int(MAX_ENERGY[WOLF]), int(arrays.fauna_energy[y, x]) + taken)
            report.bites.append((vx, vy))


def _scores(arrays, rng, kinds, ty, tx) -> np.ndarray:
    """Desirability of each (animal, step) target; higher is better."""
    n = len(kinds)
    grazer = (kinds == RABBIT) | (kinds == DEER)
    wolves = arrays.fauna == WOLF
    fear = box_sum(wolves, FEAR_RADIUS)[ty, tx] > 0
    # Rabbits also shy away from cells; deer only fear wolves.
    near_cells = box_sum(arrays.owner != 0, 1)[ty, tx] > 0
    afraid = fear | (near_cells & (kinds == RABBIT)[:, None])
    grazing = np.minimum(arrays.env_food[ty, tx], FOOD_SCORE_CAP) - FEAR_PENALTY * afraid
    if not wolves.any():
        return grazing + 3.0 * rng.random((n, len(STEPS)))
    prey = box_sum((arrays.fauna == RABBIT) | (arrays.fauna == DEER), SCENT_RADIUS)[ty, tx].astype(np.int32)
    hungry = (arrays.fauna_energy[ty[:, 4], tx[:, 4]] < WOLF_HUNGRY)[:, None]
    lone = box_sum((arrays.owner != 0) & (arrays.bonds == 0), SCENT_RADIUS)[ty, tx].astype(np.int32)
    hunting = prey + 0.5 * lone * hungry
    noise = rng.random((n, len(STEPS))) * np.where(grazer, 3.0, 1.5)[:, None]
    return np.where(grazer[:, None], grazing, hunting) + noise


def _move(arrays, rng) -> None:
    """Every animal steps to its best free neighbour (or stays); ties to one tile
    are settled at random and the losers stay put."""
    ys, xs = np.nonzero(arrays.fauna)
    if not len(ys):
        return
    kinds = arrays.fauna[ys, xs]
    offsets = np.array(STEPS)
    tx = xs[:, None] + offsets[None, :, 0]
    ty = ys[:, None] + offsets[None, :, 1]
    inside = (tx >= 0) & (tx < arrays.w) & (ty >= 0) & (ty < arrays.h)
    tx, ty = np.clip(tx, 0, arrays.w - 1), np.clip(ty, 0, arrays.h - 1)
    allowed = inside & open_tiles(arrays)[ty, tx]
    allowed[:, 4] = True  # staying is always allowed
    scores = np.where(allowed, _scores(arrays, rng, kinds, ty, tx), -np.inf)
    choice = np.argmax(scores, axis=1)
    rows = np.arange(len(ys))
    nx, ny = tx[rows, choice], ty[rows, choice]
    moving = np.nonzero(choice != 4)[0]
    if not len(moving):
        return
    moving = moving[rng.permutation(len(moving))]
    _, first = np.unique(ny[moving] * arrays.w + nx[moving], return_index=True)
    winners = moving[first]
    energy = arrays.fauna_energy[ys[winners], xs[winners]].copy()
    arrays.fauna[ys[winners], xs[winners]] = NONE
    arrays.fauna_energy[ys[winners], xs[winners]] = 0
    arrays.fauna[ny[winners], nx[winners]] = kinds[winners]
    arrays.fauna_energy[ny[winners], nx[winners]] = energy


def _age(arrays, rng, report: WildlifeStep) -> None:
    """Upkeep, frost, starvation and old age; the dead become carcasses."""
    ys, xs = np.nonzero(arrays.fauna)
    kinds = arrays.fauna[ys, xs]
    grazer = (kinds == RABBIT) | (kinds == DEER)
    cold = grazer & (arrays.env_temp[ys, xs] < FROST)
    energy = arrays.fauna_energy[ys, xs] - UPKEEP - FROST_UPKEEP * cold
    arrays.fauna_energy[ys, xs] = energy
    dead = (energy <= 0) | (rng.random(len(ys)) < OLD_AGE_CHANCE[kinds])
    dy, dx = ys[dead], xs[dead]
    arrays.env_food[dy, dx] += CARCASS_FOOD[kinds[dead]]
    arrays.fauna[dy, dx] = NONE
    arrays.fauna_energy[dy, dx] = 0
    report.died += int(dead.sum())


def _breed(arrays, rng, report: WildlifeStep) -> None:
    """Well-fed animals bear one young on a free neighbour, up to the cap."""
    total = arrays.w * arrays.h
    for kind in KINDS:
        room = int(POPULATION_CAP[kind] * total) - int((arrays.fauna == kind).sum())
        if room <= 0:
            continue
        ys, xs = np.nonzero((arrays.fauna == kind) & (arrays.fauna_energy >= BREED_ENERGY[kind]))
        ready = np.nonzero(rng.random(len(ys)) < BREED_CHANCE[kind])[0]
        for i in ready[rng.permutation(len(ready))][:room]:
            x, y = int(xs[i]), int(ys[i])
            free = [(x + dx, y + dy) for dx, dy in NEIGHBOURS if _inside(arrays, x + dx, y + dy)
                    and open_tiles_at(arrays, x + dx, y + dy)]
            if not free:
                continue
            bx, by = free[int(rng.integers(len(free)))]
            half = int(arrays.fauna_energy[y, x]) // 2
            arrays.fauna_energy[y, x] -= half
            arrays.fauna[by, bx] = kind
            arrays.fauna_energy[by, bx] = half
            report.born += 1


def open_tiles_at(arrays, x: int, y: int) -> bool:
    return (arrays.owner[y, x] == 0 and arrays.blocks[y, x] == 0 and arrays.fauna[y, x] == 0
            and arrays.env_material[y, x] < LAVA)


def step_wildlife(arrays, rng) -> WildlifeStep:
    """One step of animal life: graze, hunt, move, age, breed."""
    report = WildlifeStep()
    if not arrays.fauna.any():
        return report
    _graze(arrays)
    _hunt(arrays, rng, report)
    _move(arrays, rng)
    _age(arrays, rng, report)
    _breed(arrays, rng, report)
    return report
