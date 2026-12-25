"""The world map as the player page receives it.

GET /api/state answers in one of two forms. As JSON, every map layer is base64
text (tests and scripts read this). As a frame (?format=binary), the same state
is followed by the raw layers, which the page uses without decoding:

  uint32 little endian   length of the JSON part
  JSON, padded           the state; "layers" maps a name to [offset, dtype]
  raw layers             offsets count from the end of the JSON part, 4-byte aligned
"""
import base64
import json
import struct

import numpy as np

FOOD_SCALE = 12      # food layer: food amount times this, in one byte
WAIT_SECONDS = 1.2   # longest time a request waits for the next step of the world


def map_layers(world, seen) -> dict:
    """Copies of the map layers of a world, small types, row by row."""
    layers = {
        "owner": world.owner.astype("<i4"), "type": world.cell_type.astype("<i2"),
        "organism": world.organism.astype("<i4"), "bonds": world.bonds.copy(),
        "food": np.clip(world.env_food * FOOD_SCALE, 0, 255).astype(np.uint8),
        "energy": np.clip(world.energy, 0, 255).astype(np.uint8),
        "biome": world.env_biome.copy(), "material": world.env_material.copy(),
        "blocks": world.blocks.copy(), "fauna": world.fauna.copy(),
    }
    if seen is not None:
        layers["seen"] = seen.copy()
    return layers


def as_text(layers) -> dict:
    """The layers as <name>_b64 fields; a missing layer is None."""
    names = ("owner", "type", "organism", "bonds", "food", "energy", "biome", "material", "blocks", "fauna", "seen")
    return {f"{name}_b64": base64.b64encode(layers[name].tobytes()).decode("ascii") if name in layers else None
            for name in names}


def pack_frame(state: dict, layers: dict) -> bytes:
    """One binary frame of a state and its map layers."""
    places, parts, size = {}, [], 0
    for name, layer in layers.items():
        data = layer.tobytes()
        places[name] = [size, layer.dtype.name]
        padding = -len(data) % 4
        parts.append(data + b" " * padding)
        size += len(data) + padding
    header = json.dumps({**state, "layers": places}).encode("utf-8")
    header += b" " * (-len(header) % 4)
    return b"".join([struct.pack("<I", len(header)), header, *parts])
