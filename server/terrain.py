"""Seeded world generation: climate-driven biomes, materials and blocks.

Two smooth noise fields, temperature and humidity, decide the biome of every
tile, so neighbouring biomes follow a climate gradient: hot dry land becomes
desert, cold land becomes tundra, wet land grows forest and the rest is
meadow. Hazards and blocks follow the same geography: lava gathers in pools in
hot regions, berry bushes grow in clumps inside forests, and trees, dunes and
rock outcrops appear where their biome makes them likely.

Everything is a pure function of (width, height, seed). The mechanics are an
original 2D design; no third-party game data is used.
"""
from dataclasses import dataclass

import numpy as np

# Biome IDs (0 = unknown/unavailable in observations).
MEADOW, FOREST, DESERT, TUNDRA = 1, 2, 3, 4
# Terrain materials.
GROUND, BERRY, LAVA, SPIKES = 0, 1, 2, 3
# Movable blocks (0 = none).
WOOD, STONE, SAND = 1, 2, 3

# Indexed by biome ID; index 0 is unused.
INITIAL_FOOD_CHANCE = np.array([0.0, 0.09, 0.14, 0.035, 0.055])
TEMP_MIN, TEMP_RANGE = 4.0, 30.0       # climate 0..1 -> 4..34 degrees
TUNDRA_BELOW = 0.22                     # climate rank thresholds
DESERT_ABOVE, DESERT_DRIER_THAN = 0.62, 0.50
FOREST_WETTER_THAN = 0.65
LAVA_SHARE, SPIKE_SHARE = 0.006, 0.008  # fraction of all tiles
BERRY_SHARE_OF_FOREST = 0.10
# Block density per biome: rows = biome ID, columns = (wood, stone, sand).
BLOCK_DENSITY = np.array([
    [0.0, 0.0, 0.0],
    [0.010, 0.008, 0.004],   # meadow: lone trees and boulders
    [0.090, 0.006, 0.0],     # forest: groves
    [0.0, 0.008, 0.090],     # desert: dunes
    [0.006, 0.060, 0.0],     # tundra: rock outcrops
])


@dataclass(frozen=True)
class Terrain:
    biome: np.ndarray        # (h, w) uint8
    temperature: np.ndarray  # (h, w) float32, the climate's base temperature
    material: np.ndarray     # (h, w) uint8
    food: np.ndarray         # (h, w) float32


def value_noise(rng: np.random.Generator, h: int, w: int, spacing: int) -> np.ndarray:
    """Bilinearly interpolated random lattice with roughly `spacing` tiles per cell."""
    gy = np.linspace(0, h - 1, max(2, h // spacing + 2))
    gx = np.linspace(0, w - 1, max(2, w // spacing + 2))
    lattice = rng.random((len(gy), len(gx)))
    rows = np.array([np.interp(np.arange(w), gx, row) for row in lattice])
    return np.array([np.interp(np.arange(h), gy, rows[:, x]) for x in range(w)]).T


def fractal_noise(rng: np.random.Generator, h: int, w: int, spacings: tuple[int, ...]) -> np.ndarray:
    """Sum of octaves; the first spacing has the largest weight."""
    weights = [0.5 ** i for i in range(len(spacings))]
    total = sum(weight * value_noise(rng, h, w, s) for weight, s in zip(weights, spacings))
    return total / sum(weights)


def rank(field: np.ndarray) -> np.ndarray:
    """Map values to evenly spread ranks in [0, 1], keeping their order."""
    flat = field.ravel()
    ranks = np.empty(flat.size, dtype=np.float64)
    ranks[np.argsort(flat, kind="stable")] = np.arange(flat.size)
    return (ranks / max(1, flat.size - 1)).reshape(field.shape)


def classify_biomes(climate: np.ndarray, humidity: np.ndarray) -> np.ndarray:
    """Biome IDs from ranked temperature and humidity fields."""
    biome = np.full(climate.shape, MEADOW, dtype=np.uint8)
    biome[humidity >= FOREST_WETTER_THAN] = FOREST
    biome[(climate >= DESERT_ABOVE) & (humidity < DESERT_DRIER_THAN)] = DESERT
    biome[climate < TUNDRA_BELOW] = TUNDRA
    return biome


def _top_share(score: np.ndarray, share: float) -> np.ndarray:
    """Mask of the highest-scoring tiles, about `share` of the field."""
    return rank(score) >= 1.0 - share


def _materials(rng: np.random.Generator, climate: np.ndarray, biome: np.ndarray) -> np.ndarray:
    h, w = biome.shape
    # Pools: fine noise biased toward hot climate, so lava clusters in hot land.
    lava = _top_share(fractal_noise(rng, h, w, (8, 4)) + 0.6 * climate, LAVA_SHARE)
    berry_noise = rank(fractal_noise(rng, h, w, (6, 3)))
    spikes = rng.random((h, w)) < SPIKE_SHARE
    material = np.full((h, w), GROUND, dtype=np.uint8)
    material[(biome == FOREST) & (berry_noise >= 1.0 - BERRY_SHARE_OF_FOREST)] = BERRY
    material[spikes] = SPIKES
    material[lava] = LAVA
    return material


def generate_terrain(w: int, h: int, seed: int) -> Terrain:
    """Deterministic terrain for one world run."""
    rng = np.random.default_rng(seed)
    climate = rank(fractal_noise(rng, h, w, (64, 32, 16)))
    humidity = rank(fractal_noise(rng, h, w, (48, 24, 12)))
    biome = classify_biomes(climate, humidity)
    temperature = (TEMP_MIN + TEMP_RANGE * climate + rng.normal(0, 0.5, (h, w))).astype(np.float32)
    material = _materials(rng, climate, biome)
    food = np.zeros((h, w), dtype=np.float32)
    sprouts = rng.random((h, w)) < INITIAL_FOOD_CHANCE[biome]
    food[sprouts] = rng.uniform(5, 20, size=int(sprouts.sum())).astype(np.float32)
    food[material >= LAVA] = 0
    return Terrain(biome=biome, temperature=temperature, material=material, food=food)


def generate_blocks(biome: np.ndarray, allowed: np.ndarray, seed: int) -> np.ndarray:
    """Biome-shaped wood, stone and sand on the allowed tiles.

    Clumping noise concentrates each block type into groves, outcrops and
    dunes instead of an even sprinkle.
    """
    h, w = biome.shape
    rng = np.random.default_rng(seed + 83417)
    blocks = np.zeros((h, w), dtype=np.uint8)
    for column, block in enumerate((WOOD, STONE, SAND)):
        clump = 3.0 * rank(fractal_noise(rng, h, w, (6, 3))) ** 2  # mean 1 keeps the density
        chance = BLOCK_DENSITY[biome, column] * clump
        blocks[allowed & (blocks == 0) & (rng.random((h, w)) < chance)] = block
    return blocks
