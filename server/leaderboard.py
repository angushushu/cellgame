"""Scoreboard (server.properties scoreboard=cells|peak|kills|alive): live standings and records.

Each species (one connection, one player id) has a row: cells now, peak cells,
enemy cells defeated and ticks alive. An extinct species keeps its row, marked
extinct, until it reseeds or leaves. Records are kept by species name for the
whole server run, so they survive reseeding.

The objective is what the map's scoreboard ranks by and shows, like a
Minecraft sidebar objective; the full table always carries every column.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

MAX_ROWS = 50
RECORD_KEYS = ("peak", "kills", "alive_ticks")
OBJECTIVE_FIELDS = {"cells": "cells", "peak": "peak", "kills": "kills", "alive": "alive_ticks"}
OBJECTIVE_TITLES = {"cells": "细胞数", "peak": "峰值细胞", "kills": "击败", "alive": "存活刻数"}


def objective_title(objective: str) -> str:
    return OBJECTIVE_TITLES.get(objective, "计分板")


@dataclass(frozen=True)
class Standing:
    player_id: int
    cells: int = 0
    peak: int = 0
    kills: int = 0
    alive_ticks: int = 0
    extinct: bool = False

    def advance(self, cells: int, kills: int) -> "Standing":
        alive = cells > 0
        return replace(self, cells=cells, peak=max(self.peak, cells), kills=self.kills + kills,
                       alive_ticks=self.alive_ticks + (1 if alive else 0),
                       extinct=self.extinct or (not alive and self.peak > 0))


@dataclass(frozen=True)
class Record:
    name: str
    value: int


class Leaderboard:
    def __init__(self, enabled: bool = True, objective: str = "cells", title: str | None = None) -> None:
        if objective not in OBJECTIVE_FIELDS:
            raise ValueError(f"unknown scoreboard objective: {objective}")
        self.enabled = enabled
        self.objective = objective
        self.title = title or objective_title(objective)
        self.tick = 0
        self.standings: dict[int, Standing] = {}
        self.records: dict[str, Record] = {}

    def join(self, player_id: int) -> None:
        self.standings = {**self.standings, player_id: Standing(player_id)}

    def leave(self, player_id: int) -> None:
        self.standings = {pid: row for pid, row in self.standings.items() if pid != player_id}

    def update(self, tick: int, cells: dict[Any, int], kills: dict[Any, int], names: dict[int, str]) -> None:
        """One tick: cells per player id now, enemy cells each player defeated this tick."""
        cells = {int(pid): int(n) for pid, n in cells.items()}
        kills = {int(pid): int(n) for pid, n in kills.items()}
        self.tick = tick
        self.standings = {pid: row.advance(cells.get(pid, 0), kills.get(pid, 0))
                          for pid, row in self.standings.items()}
        records = dict(self.records)
        for pid, row in self.standings.items():
            name = names.get(pid)
            if name is None:
                continue
            for key in RECORD_KEYS:
                value = getattr(row, key)
                if value > 0 and (key not in records or value > records[key].value):
                    records[key] = Record(name, value)
        self.records = records

    def payload(self, profiles: dict[int, dict[str, Any]]) -> dict[str, Any]:
        """The 'leaderboard' message: rows ranked by the objective, and records.

        Ranking by cells puts living species first; the other objectives are
        totals an extinct species keeps, so they rank by the score alone."""
        field = OBJECTIVE_FIELDS[self.objective]
        if field == "cells":
            rows = sorted(self.standings.values(), key=lambda r: (r.extinct, -r.cells, -r.peak, r.player_id))
        else:
            rows = sorted(self.standings.values(), key=lambda r: (-getattr(r, field), r.extinct, r.player_id))
        entries = []
        for rank, row in enumerate(rows[:MAX_ROWS], start=1):
            profile = profiles.get(row.player_id, {})
            entries.append({"rank": rank, "player_id": row.player_id,
                            "name": profile.get("name", f"#{row.player_id}"), "color": profile.get("color"),
                            "cells": row.cells, "peak": row.peak, "kills": row.kills,
                            "alive_ticks": row.alive_ticks, "extinct": row.extinct})
        records = {key: ({"name": record.name, "value": record.value} if (record := self.records.get(key)) else None)
                   for key in RECORD_KEYS}
        return {"tick": self.tick, "objective": self.objective, "field": field, "title": self.title,
                "entries": entries, "records": records}
