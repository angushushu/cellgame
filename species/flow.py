"""Building blocks for species drawn as flowcharts.

A species flowchart (see species/flow_design.py) is turned into ordinary
Python that calls these blocks, one cell at a time::

    def decide_cell(cell, b):
        if b.energy_below(cell, 20):
            return b.eat(cell) or b.wait(cell)
        return b.wait(cell)

    decide = species_program(decide_cell, SETTINGS)

A question returns True or False. An action returns the action row when it is
possible right now and None otherwise, so ``b.eat(cell) or next_step(cell, b)``
reads as "eat, or else go on". Each block does exactly what the matching part
of the old behaviour composer (species/composer.py) did, so a converted
species behaves the same. The server still judges every action.
"""
from __future__ import annotations

from functools import cached_property
from typing import Any, Callable

import numpy as np

from cellgame.shared.models import Action
from cellgame.species.composer import formation_birth, formation_bud
from cellgame.species.sight import AROUND
from cellgame.species.units import make_entities

SETTINGS_DEFAULT = {"formation": "free", "formation_shape": [], "budding": True,
                    "bond_newborn": False, "group_move": False, "collective": False}
ARMOR = 1


class _Facts:
    """What one cell sees this tick; each part is worked out when a block asks for it."""

    def __init__(self, cell: Any) -> None:
        self.cell = cell

    @cached_property
    def neighbors(self) -> list:
        return self.cell.surrounding()

    @cached_property
    def empties(self) -> list:
        return self.cell.empty_neighbors()

    @cached_property
    def birth_spaces(self) -> list:
        return self.cell._birth_spaces()

    @cached_property
    def food(self) -> list:
        return self.cell._food_around()

    @cached_property
    def enemies(self) -> list:
        return [(n.dx, n.dy, n.energy, n.cell_type) for n in self.cell._strangers()]


class Blocks:
    """The questions and actions of one tick, for every cell of the species."""

    def __init__(self, entities: list, settings: dict, constraints: dict, tick: int) -> None:
        self.entities, self.settings, self.constraints, self.tick = entities, settings, constraints, tick
        self._facts: dict = {}
        self._plans: dict = {}
        self.cue = self._food_cue() if settings.get("collective", False) else None

    def facts(self, cell: Any) -> _Facts:
        key = (cell.x, cell.y)
        if key not in self._facts:
            self._facts[key] = _Facts(cell)
        return self._facts[key]

    def _food_cue(self) -> tuple | None:
        """A simple shared cue: every member sees the direction of the strongest local food signal."""
        seen = [(food[slot], dx, dy) for entity in self.entities for cell in entity.cells
                if any(food := cell._food_around()) for dx, dy, slot, _ in AROUND if food[slot] > 0]
        if not seen:
            return None
        _, dx, dy = max(seen)
        return (dx, dy)

    def birth_threshold(self, wanted: int) -> int:
        """A species' own threshold, never below what the world requires."""
        k = self.constraints
        return max(wanted, k.get("reproduce_min_energy", 10), k.get("reproduce_cost", 8))

    def _plan(self, threshold: int) -> dict:
        """Formation growth for this tick: parent position -> (direction, bonded)."""
        if threshold in self._plans:
            return self._plans[threshold]
        growth: dict = {}
        formation = self.settings.get("formation", "free")
        shape = self.settings["formation_shape"] if formation == "custom" else formation
        for entity in self.entities:
            births = formation_birth(entity, shape, threshold)
            for parent, direction in births:
                growth[parent] = (direction, True)
            if births:
                continue
            if self.settings.get("budding", True):
                bud = formation_bud(entity, threshold)
                if bud:
                    growth[bud[0]] = (bud[1], False)
        self._plans[threshold] = growth
        return growth

    def _beatable(self, cell: Any) -> list:
        bonus = self.constraints.get("armor_defense_bonus", 3)
        return [e for e in self.facts(cell).enemies if cell.energy > e[2] + (bonus if e[3] == ARMOR else 0)]

    def _hungry_partners(self, cell: Any, below: int | None) -> list:
        if not cell.bonds:
            return []
        return [n for n in self.facts(cell).neighbors if n.is_bonded and n.is_mine
                and (below is None or n.energy < below)
                and cell.energy > max(below or 0, n.energy + 1)]

    # ── questions ────────────────────────────────────────────────────────────
    def food_here(self, cell: Any) -> bool:
        return cell.food_here > 0

    def food_near(self, cell: Any) -> bool:
        food = self.facts(cell).food
        return any(food[slot] > 0 for _, _, slot, _ in AROUND) if food else False

    def energy_below(self, cell: Any, value: int) -> bool:
        return cell.energy < value

    def energy_at_least(self, cell: Any, value: int) -> bool:
        return cell.energy >= value

    def enemy_near(self, cell: Any) -> bool:
        return bool(self.facts(cell).enemies)

    def weaker_enemy_near(self, cell: Any) -> bool:
        return bool(self._beatable(cell))

    def bonded(self, cell: Any) -> bool:
        return bool(cell.bonds)

    def armored(self, cell: Any) -> bool:
        return cell.cell_type == ARMOR

    def partner_hungry(self, cell: Any, value: int) -> bool:
        return bool(self._hungry_partners(cell, value))

    def can_reproduce(self, cell: Any, value: int) -> bool:
        return (cell.energy >= self.birth_threshold(value) and bool(self.facts(cell).birth_spaces)
                and bool(self.constraints.get("reproduce_enabled", True)))

    # ── actions: a row when possible now, otherwise None ─────────────────────
    def eat(self, cell: Any) -> list | None:
        return cell.eat() if cell.food_here > 0 else None

    def reproduce(self, cell: Any, value: int) -> list | None:
        if not self.can_reproduce(cell, value):
            return None
        spaces = self.facts(cell).birth_spaces
        if self.settings.get("formation", "free") != "free":
            direction, bonded = self._plan(self.birth_threshold(value)).get((cell.x, cell.y), (None, True))
            return cell.reproduce(direction, bond=bonded) if direction is not None and direction in spaces else None
        choice = spaces[(self.tick + cell.x * 7 + cell.y * 13) % len(spaces)]
        return cell.reproduce(choice, bond=self.settings.get("bond_newborn", False))

    def attack(self, cell: Any) -> list | None:
        targets = self._beatable(cell) if cell.energy >= 3 else []
        if not targets:
            return None
        bonus = self.constraints.get("armor_defense_bonus", 3)
        dx, dy, _, _ = min(targets, key=lambda e: e[2] + (bonus if e[3] == ARMOR else 0))
        return [cell.x, cell.y, cell.x + dx, cell.y + dy, Action.ATTACK, 0, 0]

    def defend(self, cell: Any) -> list | None:
        if self.facts(cell).enemies and cell.cell_type != ARMOR and cell.energy >= 2:
            return [cell.x, cell.y, cell.x, cell.y, Action.CHANGE, 0, 1]
        return None

    def break_block(self, cell: Any) -> list | None:
        f = self.facts(cell)
        if f.birth_spaces or cell.bonds or cell.energy <= self.constraints.get("block_attack_cost", 3):
            return None
        obstacle = next((n for n in f.neighbors if n.is_empty and n.block not in (None, 0)), None)
        return cell.attack((obstacle.dx, obstacle.dy)) if obstacle else None

    def _move(self, cell: Any, above: int, towards_food: bool) -> list | None:
        empties = self.facts(cell).empties
        if (cell.bonds and not self.settings.get("group_move", False)) or not empties or cell.energy <= above:
            return None
        move = cell.move_group if cell.bonds else cell.move
        if self.cue in empties:
            return move(self.cue)
        if towards_food:
            food = self.facts(cell).food
            if any(food):
                best = max(empties, key=lambda p: food[(p[1] + 1) * 3 + p[0] + 1])
                if food[(best[1] + 1) * 3 + best[0] + 1] > 0:
                    return move(best)
        return move(empties[(self.tick * 3 + cell.x * 5 + cell.y * 11) % len(empties)])

    def move_to_food(self, cell: Any, value: int) -> list | None:
        return self._move(cell, value, True)

    def wander(self, cell: Any, value: int) -> list | None:
        return self._move(cell, value, False)

    def share(self, cell: Any, value: int) -> list | None:
        partners = self._hungry_partners(cell, None)
        if not partners:
            return None
        target = min(partners, key=lambda n: n.energy)
        amount = min(value, (cell.energy - target.energy) // 2)
        return cell.transfer((target.dx, target.dy), amount) if amount else None

    def bond_neighbors(self, cell: Any) -> list | None:
        loose = next((n for n in self.facts(cell).neighbors if n.is_mine and not n.is_bonded), None)
        return cell.bond((loose.dx, loose.dy)) if loose else None

    def release_bonds(self, cell: Any) -> list | None:
        bonded = next((n for n in self.facts(cell).neighbors if n.is_bonded), None) if cell.bonds else None
        return cell.unbond((bonded.dx, bonded.dy)) if bonded else None

    def wait(self, cell: Any) -> list:
        return cell.wait()


def species_program(decide_cell: Callable, settings: dict | None = None) -> Callable:
    """A ``decide`` function that runs ``decide_cell(cell, blocks)`` for every cell."""
    chosen = {**SETTINGS_DEFAULT, **(settings or {})}

    def decide(cells, neighborhood, env, constraints, tick, observation=None):
        entities = make_entities(cells, neighborhood, env, constraints, tick, observation)
        blocks = Blocks(entities, chosen, constraints, tick)
        actions = [action for entity in entities for cell in entity.cells
                   if (action := decide_cell(cell, blocks)) is not None]
        return np.asarray(actions, dtype=np.int32).reshape(-1, 7)

    return decide
