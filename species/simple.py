"""Small per-cell adapter. Each method returns an intention, not an effect."""
import numpy as np

from cellgame.shared import observation as obs_format
from cellgame.shared.models import Action
from cellgame.shared.protocol import integer_rows
from cellgame.species.sight import AROUND, Neighbor, Percept, Sight  # noqa: F401 (part of the API)

# Per-cell memory for worlds that provide stable cell IDs. Lives as long as the
# local rule process; entries are dropped when their cell is no longer observed.
_MEMORY = {}
_MEMORY_RUN = [None]


def use_world_run(run):
    """Cell IDs restart with each server run; forget memory from an older run."""
    if _MEMORY_RUN[0] != run:
        _MEMORY.clear()
        _MEMORY_RUN[0] = run


def prune_memory(live_ids):
    for cid in set(_MEMORY) - set(live_ids):
        del _MEMORY[cid]


RESULT_NAMES = ("ok", "invalid", "no_energy", "duplicate", "disabled", "blocked",
                "contested", "interrupted", "role")
ROLE_NAMES = {obs_format.BOUNDARY: "boundary", obs_format.INTERIOR: "interior"}


class Cell:
    """One of the player's own cells: what it knows and what it can do.

    ``sight`` and ``index`` say where this cell's percepts are; legacy worlds
    have none and offer only the 3x3 window in ``neighbors`` and ``env``."""

    def __init__(self, row, neighbors, env, constraints, tick=None, cell_id=None, sight=None, index=0,
                 role=None, last_result=None, entity_id=None, world_run=""):
        self.x, self.y, self.cell_type, self.state, self.energy = map(int, row)
        self.id = cell_id
        self.entity_id = entity_id
        self.world_run = world_run
        self.role = role                # "boundary" / "interior" in blanket worlds, else None
        self.last_result = last_result  # outcome of this cell's previous action, e.g. "blocked"
        self._sight, self._index = sight, index
        self._offsets = None
        self._seen = {}
        self._percepts = None
        self._surrounding = None
        self.food_here = float(env[1])
        self.bonds = int(env[11]) if len(env) > 11 else 0
        self.neighbors = neighbors
        self.env = env
        self.constraints = constraints
        self.tick = tick
        self._entity_positions = {(self.x, self.y)}

    def percepts(self):
        """Perceived in-bounds tiles (observation v2); [] in legacy worlds."""
        if self._sight is None:
            return []
        if self._percepts is None:
            self._percepts = [p for p in self._sight.percepts(self._index) if p.in_bounds]
        return list(self._percepts)

    def sense(self, dx, dy):
        """The Percept at an offset, or None if that tile was not perceived."""
        if self._sight is None:
            return None
        if (dx, dy) not in self._seen:
            if self._offsets is None:
                self._offsets = self._sight.offsets(self._index)
            row = self._offsets.get((dx, dy))
            self._seen[dx, dy] = None if row is None else self._sight.percept(row)
        return self._seen[dx, dy]

    @property
    def material_here(self):
        percept = self.sense(0, 0)
        return percept.material if percept is not None else None

    @property
    def biome_here(self):
        percept = self.sense(0, 0)
        return percept.biome if percept is not None else None

    @property
    def memory(self):
        """A dict that persists for this cell across ticks (needs cell IDs)."""
        if self.id is None:
            raise RuntimeError("cell.memory 需要提供 cell_id 的世界（非 legacy 感知）")
        return _MEMORY.setdefault(self.id, {})

    def surrounding(self):
        """The eight Neighbors; a new list each time, computed once per tick."""
        if self._surrounding is None:
            self._surrounding = self._look_around()
        return list(self._surrounding)

    def _look_around(self):
        near, env = np.asarray(self.neighbors).tolist(), np.asarray(self.env).tolist()
        width, height = self.constraints["world_w"], self.constraints["world_h"]
        sight, bonds, fed = self._sight, self.bonds, len(env) >= 11
        if sight is None:
            rows, material, biome, block = [0] * 9, (None,), (None,), (None,)
        else:
            rows = sight.window(self._index)
            material, biome, block = map(sight.column, ("material", "biome", "block"))
        result = []
        for dx, dy, slot, bit in AROUND:
            inside = 0 <= self.x + dx < width and 0 <= self.y + dy < height
            own, species, kind, state, energy = near[slot * 5:slot * 5 + 5]
            row = rows[slot]
            known = row >= 0
            result.append(tuple.__new__(Neighbor, (  # in the order of Neighbor's fields
                dx, dy, inside, bool(own), species, kind, state, energy, env[2 + slot] if fed and inside else 0.0,
                bool(bonds & bit), material[row] if known else None, biome[row] if known else None, known,
                block[row] if known else None)))
        return result

    @property
    def boundary_directions(self):
        """Directions leading outside this bonded component (including the world edge)."""
        return [(dx, dy) for dx, dy, _, _ in AROUND if (self.x + dx, self.y + dy) not in self._entity_positions]

    @property
    def is_boundary(self):
        return bool(self.boundary_directions)

    def empty_neighbors(self):
        """Offsets of the tiles known to hold no cell."""
        if self._sight is None:
            return [(n.dx, n.dy) for n in self.surrounding() if n.is_empty]
        return list(self._sight.around(self._index, "vacant"))

    def _birth_spaces(self):
        """Offsets where, as far as this cell knows, neither a cell nor a block is in the way."""
        return self.empty_neighbors() if self._sight is None else list(self._sight.around(self._index, "clear"))

    def _strangers(self):
        """The Neighbors that hold another player's cell."""
        if self._sight is not None and not self._sight.around(self._index, "strangers"):
            return []   # by far the most common answer, and it needs no Neighbor objects
        return [n for n in self.surrounding() if n.species and not n.is_mine]

    def _food_around(self):
        """Food on the 3x3 tiles in row-major order; empty when the world does not say."""
        return np.asarray(self.env).tolist()[2:11] if len(self.env) >= 11 else []

    def eat(self):
        return [self.x, self.y, self.x, self.y, Action.EAT, 0, 0]

    def reproduce(self, direction, bond=False):
        dx, dy = direction
        return [self.x, self.y, self.x + dx, self.y + dy, Action.REPRODUCE, 0, int(bond)]

    def bond(self, direction):
        dx, dy = direction
        return [self.x, self.y, self.x + dx, self.y + dy, Action.BOND, 0, 0]

    def unbond(self, direction):
        dx, dy = direction
        return [self.x, self.y, self.x + dx, self.y + dy, Action.UNBOND, 0, 0]

    def transfer(self, direction, amount):
        if type(amount) is not int or not 1 <= amount <= 100:
            raise ValueError("传递能量须为 1–100 的整数")
        dx, dy = direction
        return [self.x, self.y, self.x + dx, self.y + dy, Action.TRANSFER, 0, amount]

    def move(self, direction):
        dx, dy = direction
        return [self.x, self.y, self.x + dx, self.y + dy, Action.MOVE, 0, 0]

    def move_group(self, direction):
        dx, dy = direction
        return [self.x, self.y, self.x + dx, self.y + dy, Action.MOVE_GROUP, 0, 0]

    def attack(self, direction):
        dx, dy = direction
        return [self.x, self.y, self.x + dx, self.y + dy, Action.ATTACK, 0, 0]

    def change_type(self, cell_type):
        if type(cell_type) is not int or not 0 <= cell_type <= 32767:
            raise ValueError("细胞类型需为 0–32767 的整数")
        return [self.x, self.y, self.x, self.y, Action.CHANGE, 0, cell_type]

    def set_state(self, state):
        if type(state) is not int or not 0 <= state <= 2147483647:
            raise ValueError("细胞状态需为 0–2147483647 的整数")
        return [self.x, self.y, self.x, self.y, Action.SET_STATE, 0, state]

    def extend_sense(self, radius):
        """Pay energy now to perceive this radius in the next observation
        (worlds that enable the sense action)."""
        if type(radius) is not int or not 1 <= radius <= 8:
            raise ValueError("感知半径需为 1–8 的整数")
        return [self.x, self.y, self.x, self.y, Action.SENSE, 0, radius]

    def wait(self):
        return None


def run_cells(rule, cells, neighborhood, env, constraints, tick=None, observation=None):
    actions = []
    from cellgame.species.units import make_entities
    for entity in make_entities(cells, neighborhood, env, constraints, tick, observation):
        for cell in entity.cells:
            action = rule(cell)
            if action is not None:
                actions.append(action)
    return integer_rows(actions, 7, constraints["world_w"] * constraints["world_h"])
