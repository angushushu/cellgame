"""Living terrain: plants regrow and spread, trees reseed, climate shifts.

These steps run when a world rule's ``on_epoch`` asks for them (see
``apply_world_params``). They are vectorised NumPy passes over the whole map
and draw randomness only from the world's own generator, so a world run stays
reproducible from its seed.

Plants are the food layer. A planted tile grows logistically toward its
biome's carrying capacity; a bare tile sprouts only next to planted tiles, so
a patch grazed down to nothing recovers from its edges, slowly, and a desert
stays nearly bare. Growth stops in frost and in extreme heat, which ties the
world's temperature cycle to its food supply.
"""
import numpy as np

from .terrain import FOREST, LAVA, WOOD

# Indexed by biome ID (0 unused): meadow, forest, desert, tundra.
FERTILITY = np.array([0.0, 1.0, 1.2, 0.15, 0.5], dtype=np.float32)
FOOD_CAPACITY = np.array([0.0, 15.0, 20.0, 6.0, 10.0], dtype=np.float32)
SPROUT_FOOD = 1.0
SPREAD_SCALE = 0.6          # chance scale for a bare tile with 8 planted neighbours
# Die-back keeps cover at an equilibrium instead of carpeting the map:
# a small natural loss plus a larger one under frost or heat stress.
WITHER_CHANCE, STRESS_WITHER_CHANCE = 0.04, 0.3
WITHER_KEEP = 0.5           # a withering tile keeps this share of its food
# Growth vs temperature: zero below FROST, full in [WARM, HOT], zero above SCORCH.
FROST, WARM, HOT, SCORCH = 2.0, 12.0, 28.0, 38.0
# Tree reseeding.
TREE_CHANCE = np.array([0.0, 0.15, 1.0, 0.0, 0.1], dtype=np.float32)
# Natural wood cover per biome; reseeding slows to a stop as it is reached,
# so logged land regrows but forests never fill in completely.
TREE_COVER = np.array([0.0, 0.02, 0.12, 0.0, 0.015], dtype=np.float32)
TREE_NEIGHBOURS_MAX = 3     # crowded spots stay open: no solid walls of wood
FOREST_SEEDLING_CHANCE = 0.05  # a forest without trees can still regrow
CLIMATE_OFFSET_LIMIT = 40.0


def growth_factor(temperature: np.ndarray) -> np.ndarray:
    """0..1 growth multiplier for each tile's current temperature."""
    rise = np.clip((temperature - FROST) / (WARM - FROST), 0.0, 1.0)
    fall = np.clip((SCORCH - temperature) / (SCORCH - HOT), 0.0, 1.0)
    return np.minimum(rise, fall).astype(np.float32)


def neighbour_count(mask: np.ndarray) -> np.ndarray:
    """Number of True tiles among the eight neighbours of every tile."""
    h, w = mask.shape
    padded = np.pad(mask.astype(np.int16), 1)
    total = sum(padded[1 + dy:1 + dy + h, 1 + dx:1 + dx + w]
                for dy in (-1, 0, 1) for dx in (-1, 0, 1))
    return total - mask.astype(np.int16)


def grow_plants(arrays, rng: np.random.Generator, rate_percent: int) -> float:
    """Grow and spread plants once; returns the food added."""
    rate = max(0, min(100, int(rate_percent))) / 100.0
    if rate == 0:
        return 0.0
    food = arrays.env_food
    open_ground = (arrays.env_material < LAVA) & (arrays.blocks == 0)
    climate = growth_factor(arrays.env_temp)
    vigour = rate * FERTILITY[arrays.env_biome] * climate
    capacity = FOOD_CAPACITY[arrays.env_biome]
    before = float(food.sum())

    wither_chance = WITHER_CHANCE + STRESS_WITHER_CHANCE * (1.0 - climate)
    withering = (food > 0) & (rng.random(food.shape) < wither_chance)
    kept = food * WITHER_KEEP
    food[withering] = np.where(kept >= SPROUT_FOOD, kept, 0.0)[withering]

    growing = open_ground & (food > 0) & (food < capacity)
    level = np.maximum(food, SPROUT_FOOD)
    increase = vigour * level * (1.0 - food / np.maximum(capacity, 1e-6))
    food[growing] = np.minimum(capacity, food + increase)[growing]

    planted = food >= SPROUT_FOOD
    bare = open_ground & (food <= 0) & (capacity > 0)
    chance = SPREAD_SCALE * vigour * neighbour_count(planted) / 8.0
    sprouts = bare & (rng.random(food.shape) < chance)
    food[sprouts] = SPROUT_FOOD
    return float(food.sum()) - before


def _tree_room(arrays) -> np.ndarray:
    """Per biome ID, 1 when treeless down to 0 at its natural wood cover."""
    biomes = len(TREE_COVER)
    biome = np.minimum(arrays.env_biome, biomes - 1).ravel()
    tiles = np.bincount(biome, minlength=biomes)
    wood = np.bincount(biome, weights=(arrays.blocks.ravel() == WOOD), minlength=biomes)
    share = wood / np.maximum(tiles, 1)
    room = 1.0 - share / np.maximum(TREE_COVER, 1e-6)
    return np.where(TREE_COVER > 0, np.clip(room, 0.0, 1.0), 0.0).astype(np.float32)


def grow_trees(arrays, rng: np.random.Generator, attempts: int) -> int:
    """Try to plant saplings at random free tiles; returns the number planted.

    A sapling needs a nearby tree (1..TREE_NEIGHBOURS_MAX wood neighbours),
    except in forests, which occasionally seed themselves.
    """
    h, w = arrays.blocks.shape
    attempts = max(0, min(int(attempts), h * w))
    if attempts == 0:
        return 0
    ys = rng.integers(0, h, size=attempts)
    xs = rng.integers(0, w, size=attempts)
    rolls = rng.random(attempts)
    wood_nearby = neighbour_count(arrays.blocks == WOOD)[ys, xs]
    biome = arrays.env_biome[ys, xs]
    free = ((arrays.blocks[ys, xs] == 0) & (arrays.owner[ys, xs] == 0) & (arrays.fauna[ys, xs] == 0)
            & (arrays.env_material[ys, xs] < LAVA))
    near_tree = (wood_nearby >= 1) & (wood_nearby <= TREE_NEIGHBOURS_MAX)
    self_seeded = (biome == FOREST) & (wood_nearby == 0) & (rolls < FOREST_SEEDLING_CHANCE)
    climate = growth_factor(arrays.env_temp[ys, xs])
    has_room = rng.random(attempts) < _tree_room(arrays)[biome]
    takes_root = near_tree & (rolls < TREE_CHANCE[biome] * climate)
    planted = free & has_room & (takes_root | self_seeded)
    arrays.blocks[ys[planted], xs[planted]] = WOOD
    # The same tile can be drawn twice; count each new tree once.
    return int(np.unique(ys[planted] * w + xs[planted]).size)


def shift_climate(base_temp: np.ndarray, offset: float, delta: float) -> tuple[float, np.ndarray]:
    """Move the climate by `delta` degrees; geography is kept, only the result is clipped.

    Returns the new offset and the temperature field to use. Clipping the base
    field itself would erase the cold/hot pattern after a few seasons.
    """
    offset = float(np.clip(offset + delta, -CLIMATE_OFFSET_LIMIT, CLIMATE_OFFSET_LIMIT))
    return offset, np.clip(base_temp + offset, 0.0, 40.0).astype(np.float32)
