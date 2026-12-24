"""The array code of the core gives what the plain definitions give.

Each check spells the rule out one cell at a time and compares it with the
array version on many random worlds: conflict hashes, square sums, bonded
components and organism identities, and what a species' cells see.
"""
import random
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cellgame.server.organisms import DIRECTIONS, Organisms, bonded_components  # noqa: E402
from cellgame.server.perception import gather_observation  # noqa: E402
from cellgame.server.wildlife import box_sum  # noqa: E402
from cellgame.server.world import WorldState  # noqa: E402
from cellgame.server.world_rules import WorldRuleEngine, WorldView, view_for  # noqa: E402
from cellgame.shared.arbiter import _det_hash  # noqa: E402
from cellgame.shared.manifest import build_manifest  # noqa: E402
from cellgame.shared.observation import expand_observation, intentions_to_v2, to_legacy_batch  # noqa: E402
from cellgame.species.runtime import to_intentions  # noqa: E402
from cellgame.species.units import make_entities  # noqa: E402

MASK = 0xFFFFFFFFFFFFFFFF


def plain_hash(*values: int) -> int:
    h = 0x9E3779B97F4A7C15
    for v in values:
        h ^= v + 0x9E3779B97F4A7C15 + ((h << 6) & MASK) + (h >> 2)
        h &= MASK
        h ^= h >> 33
        h = (h * 0xFF51AFD7ED558CCD) & MASK
        h ^= h >> 33
    return h


def test_conflict_hash() -> None:
    rows = np.random.default_rng(1).integers(0, 512, (200, 4))
    for tick in (0, 7, 123456):
        got = _det_hash(tick, *rows.T).tolist()
        assert got == [plain_hash(tick, *map(int, row)) for row in rows]


def test_box_sum() -> None:
    rng = np.random.default_rng(2)
    for h, w, radius in ((16, 16, 1), (16, 23, 2), (40, 17, 8), (9, 12, 7), (5, 5, 8)):
        for mask in (rng.random((h, w)) < 0.3, np.ones((h, w), dtype=bool)):
            wanted = [[mask[max(0, y - radius):y + radius + 1, max(0, x - radius):x + radius + 1].sum()
                       for x in range(w)] for y in range(h)]
            assert np.array_equal(box_sum(mask, radius), wanted), (h, w, radius)


def walk(world: WorldState) -> list[list[tuple[int, int]]]:
    """Bonded components found by walking from cell to cell, in map order."""
    a, seen, found = world.arrays, set(), []
    for y, x in zip(*map(np.ndarray.tolist, np.nonzero(a.owner))):
        if (x, y) in seen:
            continue
        seen.add((x, y))
        todo, body = [(x, y)], []
        while todo:
            cx, cy = todo.pop()
            body.append((cx, cy))
            for bit, (dx, dy) in enumerate(DIRECTIONS):
                other = (cx + dx, cy + dy)
                if a.bonds[cy, cx] & (1 << bit) and other not in seen:
                    seen.add(other)
                    todo.append(other)
        found.append(body)
    return found


def stir(world: WorldState, rng: random.Random, steps: int) -> None:
    """Random births, deaths, bonds and broken bonds."""
    a, n = world.arrays, world.w
    for _ in range(steps):
        x, y, roll = rng.randrange(n), rng.randrange(n), rng.random()
        if not a.owner[y, x]:
            a.owner[y, x] = a.species[y, x] = rng.choice((1, 1, 2))
            a.energy[y, x] = rng.randrange(1, 60)
            a.cell_id[y, x] = world._new_cell_id()
            a.organism[y, x] = 0
            a.blocks[y, x] = 0
        elif roll < 0.25:
            world._clear_bonds(x, y)
            world._clear_cell(x, y)
        else:
            dx, dy = rng.choice(DIRECTIONS)
            if 0 <= x + dx < n and 0 <= y + dy < n and a.owner[y + dy, x + dx] == a.owner[y, x]:
                world._set_bond(x, y, x + dx, y + dy, rng.random() < 0.8)


def expected_ids(world: WorldState, bodies: list, organisms: Organisms) -> list:
    """The ID each body must get, or None for a new one (the rules in organisms.py)."""
    a = world.arrays
    counts = [{} for _ in bodies]
    for index, body in enumerate(bodies):
        for x, y in body:
            old = int(a.organism[y, x])
            if old:
                counts[index][old] = counts[index].get(old, 0) + 1
    home = {}
    for index, body in enumerate(bodies):
        for oid, count in counts[index].items():
            home.setdefault(oid, []).append((count, len(body), -index))
    ids = []
    for index, (x, y) in enumerate(body[0] for body in bodies):
        kept = [oid for oid in counts[index] if -max(home[oid])[2] == index
                and organisms.records[oid]["owner"] == a.owner[y, x]]
        ids.append(min(kept, key=lambda oid: (-counts[index][oid], oid)) if kept else None)
    return ids


def test_organisms() -> None:
    for seed in range(25):
        rng = random.Random(seed)
        world = WorldState(14, 14, seed=seed)
        organisms, known, told = world.organisms, set(), {}
        for tick in range(12):
            stir(world, rng, rng.randrange(1, 70))
            bodies = walk(world)
            ys, xs, first = bonded_components(world.arrays.owner, world.arrays.bonds)
            label = {(x, y): f for x, y, f in zip(xs.tolist(), ys.tolist(), first.tolist())}
            assert [sorted(body) for body in bodies] == [
                sorted(p for p in label if label[p] == f) for f in sorted(set(label.values()))]
            wanted = expected_ids(world, bodies, organisms)
            organisms.update(world.arrays, tick)
            for body, oid in zip(bodies, wanted):
                got = {int(world.arrays.organism[y, x]) for x, y in body}
                assert len(got) == 1
                assert got == {oid} if oid is not None else not got & known
                record = organisms.live[str(got.pop())]
                assert record["cells"] == len(body)
                assert record["energy"] == sum(int(world.arrays.energy[y, x]) for x, y in body)
            known |= {int(key) for key in organisms.live}
            # What is announced step by step adds up to the living organisms.
            updates, gone = organisms.news()
            told.update(updates)
            for key in gone:
                del told[key]
            assert told == {key: organisms.records[int(key)] for key in organisms.live}
            before = world.arrays.organism.copy()
            organisms.update(world.arrays, tick)      # nothing happened: nothing changes
            assert np.array_equal(before, world.arrays.organism) and organisms.news() == ({}, [])


def test_sight() -> None:
    """Shortcuts over the whole table agree with looking at one tile at a time."""
    for perception in ({"model": "radius", "radius": 1}, {"model": "radius", "radius": 3},
                       {"model": "blanket", "external_radius": 2}):
        manifest = build_manifest({"world": {"width": 16, "height": 16}, "perception": perception})
        for seed in range(6):
            world = WorldState(16, 16, seed=seed)
            world.configure(manifest)
            stir(world, random.Random(seed), 260)
            empty = world.arrays.owner == 0
            layer = np.random.default_rng(seed)
            world.arrays.blocks[:] = layer.integers(0, 4, (16, 16)) * (empty & (layer.random((16, 16)) < 0.4))
            world.refresh_entities()
            check_cells(world, expand_observation(gather_observation(world, 1, manifest), manifest))


def check_cells(world: WorldState, observation: dict) -> None:
    batch, a = to_legacy_batch(observation), world.arrays
    entities = make_entities(batch["cells"], batch["neighborhood"], batch["env"], batch["constraints"], 3, observation)
    cells = [cell for entity in entities for cell in entity.cells]
    assert {(c.x, c.y) for c in cells} == set(zip(*map(np.ndarray.tolist, np.nonzero(a.owner == 1)[::-1])))
    rows = []
    for cell in cells:
        percepts = {(p.dx, p.dy): p for p in cell.percepts()}
        assert all(cell.sense(*offset) == percept for offset, percept in percepts.items())
        for (dx, dy), p in percepts.items():
            x, y = cell.x + dx, cell.y + dy
            assert (p.occupant == p.EMPTY) == (a.owner[y, x] == 0) and p.species == a.species[y, x]
            assert p.block == (int(a.blocks[y, x]) if p.env_visible else None)
        for n in cell.surrounding():
            p = percepts.get((n.dx, n.dy))
            assert n.observed == (p is not None or not n.in_bounds) or cell.role == "interior"
            assert p is None or (n.species, n.energy, n.block) == (p.species, p.energy, p.block)
        around = cell.surrounding()
        assert cell.empty_neighbors() == [(n.dx, n.dy) for n in around if n.is_empty]
        assert cell._birth_spaces() == [(n.dx, n.dy) for n in around if n.is_empty and n.block in (None, 0)]
        assert cell._strangers() == [n for n in around if n.is_enemy]
        rows.append(cell.set_state(cell.id % 5))
    # Rows travel as cell IDs; rows from tiles without an own cell are dropped.
    owned = {(c.x, c.y): c.id for c in cells}
    stray = next([x, y, x, y, 6, 0, 1] for y in range(16) for x in range(16) if (x, y) not in owned)
    table = intentions_to_v2(to_intentions([stray, *rows], batch["cells"], 16, 16), observation)
    assert table.tolist() == [[c.id, 6, 0, 0, c.id % 5] for c in cells]
    assert not len(intentions_to_v2(to_intentions([stray], None, 16, 16), observation))


def test_world_view() -> None:
    world = WorldState(16, 16, seed=3)
    view = WorldView(world.arrays)
    part = view.get_region(2, 3, 5, 4, fields=("owner", "env_material"))
    assert sorted(part) == ["env_material", "owner"] and part["owner"].shape == (4, 5)
    assert set(part) < set(view.get_region(0, 0, 1, 1))
    try:
        view.get_region(0, 0, 1, 1, fields=("secret",))
    except ValueError:
        pass
    else:
        raise AssertionError("an unknown layer name must be reported")
    rules = WorldRuleEngine(str(ROOT / "server" / "default_world_rules.py"))
    assert view_for(rules, "filter_actions", world.arrays) is None      # not defined there: nothing to copy
    assert view_for(rules, "before_ecology", world.arrays)._a.owner is not world.arrays.owner
    assert view_for(object(), "anything", world.arrays) is not None     # a host's own rule object


if __name__ == "__main__":
    for name, check in list(globals().items()):
        if name.startswith("test_"):
            check()
    print("VECTOR CORE TEST PASSED")
