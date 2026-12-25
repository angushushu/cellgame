"""Client-side control units constructed from the server's owned-cell observations.

These are decision helpers, not authoritative server-side Unity membership.
A Unity here contains all of the current player's observed bonded components.
"""
import numpy as np
from celltide.shared.observation import EVENT_RESULT
from celltide.shared.protocol import integer_rows
from celltide.species.sight import AROUND, Sight
from celltide.species.simple import RESULT_NAMES, ROLE_NAMES, Cell, prune_memory, use_world_run


class Unit:
    @property
    def tick(self):
        return self.cells[0].tick if self.cells else None

    @property
    def cell_count(self):
        return len(self.cells)

    @property
    def energy(self):
        return sum(cell.energy for cell in self.cells)

    @property
    def boundary(self):
        return tuple(cell for cell in self.cells if cell.is_boundary)


class Entity(Unit):
    def __init__(self, cells):
        self.cells = tuple(cells)
        self.members = self.cells
        ids = {c.entity_id for c in self.cells}
        self.id = next(iter(ids)) if len(ids) == 1 else None
        self.world_run = self.cells[0].world_run if self.cells else ""
        positions = {(c.x, c.y) for c in self.cells}
        for cell in self.cells:
            cell._entity_positions = positions


class Unity(Unit):
    def __init__(self, members):
        self.id = None  # no server-authoritative Unity membership yet
        self.members = tuple(members)
        self.cells = tuple(cell for member in self.members
                           for cell in ((member,) if isinstance(member, Cell) else member.cells))
        positions = [(c.x, c.y) for c in self.cells]
        if len(positions) != len(set(positions)):
            raise ValueError("Unity members must not overlap")
        self._positions = set(positions)

    def boundary_directions(self, cell):
        positions = self._positions
        if (cell.x, cell.y) not in positions:
            raise ValueError("cell is not a Unity member")
        return [(dx, dy) for dx, dy, _, _ in AROUND if (cell.x + dx, cell.y + dy) not in positions]

    @property
    def boundary(self):
        return tuple(cell for cell in self.cells if self.boundary_directions(cell))


def _last_results(observation):
    """cell_id -> the outcome of that cell's previous action."""
    events = np.asarray(observation.get("events", ()))
    if not len(events):
        return {}
    known = events[(events["kind"] == EVENT_RESULT) & (events["code"] >= 0) & (events["code"] < len(RESULT_NAMES))]
    return {cid: RESULT_NAMES[code] for cid, code in zip(known["cell_id"].tolist(), known["code"].tolist())}


def _per_cell_views(observation, n):
    """Keyword arguments for each observed Cell (empty in legacy worlds)."""
    if observation is None:
        return [{}] * n
    run = observation.get("world_run", "")
    use_world_run(run)
    cells = observation["cells"]
    ids, entities = cells["cell_id"].tolist(), cells["entity"].tolist()
    roles = cells["role"].tolist() if "role" in cells.dtype.names else [0] * n
    results, sight = _last_results(observation), Sight(observation)
    prune_memory(ids)
    return [{"cell_id": ids[i], "sight": sight, "index": i, "entity_id": entities[i] or None, "world_run": run,
             "role": ROLE_NAMES.get(roles[i]), "last_result": results.get(ids[i])}
            for i in range(n)]


def make_entities(cells, neighborhood, env, constraints, tick, observation=None):
    """The player's cells grouped into bonded organisms, in row order of their first cell."""
    views = _per_cell_views(observation, len(cells))
    observed = [Cell(row, near, local, constraints, tick, **view)
                for row, near, local, view in zip(np.asarray(cells).tolist(), neighborhood, env, views)]
    by_pos = {(c.x, c.y): c for c in observed}
    unvisited = set(by_pos)
    entities = []
    for start in sorted(by_pos):
        if start not in unvisited:
            continue
        unvisited.remove(start)
        stack, component = [start], []
        while stack:
            cell = by_pos[stack.pop()]
            component.append(cell)
            if not cell.bonds:
                continue
            for dx, dy, _, bit in AROUND:
                other = (cell.x + dx, cell.y + dy)
                if cell.bonds & bit and other in unvisited:
                    unvisited.remove(other)
                    stack.append(other)
        entities.append(Entity(component))
    return entities


def _actions(result):
    if result is None:
        return []
    if isinstance(result, np.ndarray):
        result = result.tolist()
    if len(result) == 7 and all(np.isscalar(x) for x in result):
        return [result]
    return list(result)


def run_units(rule, scale, cells, neighborhood, env, constraints, tick, observation=None):
    entities = make_entities(cells, neighborhood, env, constraints, tick, observation)
    if scale == "entity":
        units = entities
    elif scale == "unity":
        units = [Unity(entities)] if entities else []
    else:
        raise ValueError("unknown unit scale")
    actions = []
    for unit in units:
        actions.extend(_actions(rule(unit)))
    return integer_rows(actions, 7, constraints["world_w"] * constraints["world_h"])
