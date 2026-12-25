"""Organism records and animation events on the compact map stream."""
from __future__ import annotations

import json
from typing import Any, NamedTuple

import numpy as np

from .compact_tools import GONE, STEPS, zeros
from .entropy import Model
from .protocol import ProtocolError

# -- organisms -----------------------------------------------------------------------
ORIGINS = ("founder", "birth", "split")
_KEYS = {"id", "owner", "parent", "origin", "birth_tick", "children", "merged_from"}
_COLUMNS = 5
_LIMIT = 1 << 31


def _is_number(value: Any) -> bool:
    return type(value) is int and 0 <= value < _LIMIT


def _is_plain(key: str, record: Any) -> bool:
    """Whether a record has exactly the shape that the short form can say."""
    return (isinstance(record, dict) and set(record) == _KEYS and _is_number(record["id"])
            and str(record["id"]) == key and record["origin"] in ORIGINS
            and (record["parent"] is None or (_is_number(record["parent"]) and record["parent"] > 0))
            and all(_is_number(record[field]) for field in ("owner", "birth_tick", "children"))
            and isinstance(record["merged_from"], list) and all(map(_is_number, record["merged_from"])))


def _same_origin(old: dict, new: dict) -> bool:
    return all(old[key] == new[key] for key in ("owner", "parent", "origin", "birth_tick"))


def _code_ids(io, ids) -> np.ndarray:
    count, = io.numbers(1, [len(ids)] if io.writing else None)
    if not 0 <= count < _LIMIT:
        raise ProtocolError("damaged compact message")
    gaps = np.diff(ids, prepend=-1) - 1 if io.writing else None
    return np.cumsum(io.integers(Model.integers(), zeros(count), gaps, signed=False) + 1) - 1


def _code_merged(io, ids: np.ndarray, merged) -> list[list[int]]:
    """For each organism, which others it absorbed."""
    model = Model.integers(2)
    sizes = io.integers(model, zeros(len(ids)), [len(row) for row in merged] if io.writing else None, signed=False)
    if sizes.sum() > _LIMIT:
        raise ProtocolError("damaged compact message")
    near = np.repeat(ids, sizes)
    other = near - [oid for row in merged for oid in row] if io.writing else None
    other = (near - io.integers(model, zeros(len(near)) + 1, other)).tolist()
    ends = np.cumsum(sizes).tolist()
    return [other[end - size:end] for end, size in zip(ends, sizes.tolist())]


def _code_new(io, records, guesses, tick: int) -> dict[str, dict]:
    ids = _code_ids(io, [record["id"] for record in records] if io.writing else None)
    owners, parents = (np.array([guess.get(oid, 0) for oid in ids.tolist()], dtype=np.int64) for guess in guesses)
    table = None
    if io.writing:
        table = np.array([[r["owner"], r["parent"] or 0, ORIGINS.index(r["origin"]), tick - r["birth_tick"],
                           r["children"]] for r in records], dtype=np.int64).reshape(-1, _COLUMNS)
        table = (table - np.stack([owners, parents, *[zeros(len(ids))] * 3], axis=1)).ravel()
    column = np.tile(np.arange(_COLUMNS), len(ids))
    table = io.integers(Model.integers(_COLUMNS), column, table).reshape(-1, _COLUMNS)
    merged = _code_merged(io, ids, [record["merged_from"] for record in records] if io.writing else None)
    if len(table) and not (0 <= table[:, 2].min() and table[:, 2].max() < len(ORIGINS)):
        raise ProtocolError("damaged compact message")
    return {str(oid): {"id": oid, "owner": owner + row[0], "parent": (parent + row[1]) or None,
                       "origin": ORIGINS[row[2]], "birth_tick": tick - row[3], "children": row[4], "merged_from": rest}
            for oid, owner, parent, row, rest in
            zip(ids.tolist(), owners.tolist(), parents.tolist(), table.tolist(), merged)}


def _code_changed(io, known: dict[str, dict], records) -> dict[str, dict]:
    """Known organisms with more children, or that absorbed others."""
    ids = _code_ids(io, [record["id"] for record in records] if io.writing else None)
    try:
        old = [known[str(oid)] for oid in ids.tolist()]
    except KeyError as exc:
        raise ProtocolError("damaged compact message") from exc
    more = [new["children"] - was["children"] for new, was in zip(records, old)] if io.writing else None
    more = io.integers(Model.integers(), zeros(len(ids)), more).tolist()
    differs = [int(new["merged_from"] != was["merged_from"]) for new, was in zip(records, old)] if io.writing else None
    differs = np.flatnonzero(io.symbols(Model(1, 2), zeros(len(ids)), differs))
    merged = _code_merged(io, ids[differs], [records[i]["merged_from"] for i in differs] if io.writing else None)
    lists = dict(zip(differs.tolist(), merged))
    return {str(was["id"]): {**was, "children": was["children"] + add,
                             "merged_from": lists.get(i, was["merged_from"])}
            for i, (was, add) in enumerate(zip(old, more))}


def code_organisms(io, known: dict[str, dict], updates, removed, vanished: list[int],
                   guesses: tuple[dict[int, int], dict[int, int]], tick: int) -> tuple[dict, dict, list[str]]:
    """(all organisms afterwards, the updates, the keys removed).

    vanished: IDs that left the map this tick, in order. guesses: what the map
    says about new IDs, owners and parents.
    """
    odd, new, changed, usual = {}, None, None, None
    if io.writing:
        plain = {key: record for key, record in updates.items() if _is_plain(key, record)}
        changed = [r for key, r in plain.items() if key in known and _same_origin(known[key], r)]
        new = [r for key, r in plain.items() if key not in known]
        changed, new = (sorted(rows, key=lambda record: record["id"]) for rows in (changed, new))
        short = {str(record["id"]) for record in changed + new}
        odd = {key: record for key, record in updates.items() if key not in short}
        usual = sorted(removed) == sorted(map(str, vanished))
    found = {**_code_changed(io, known, changed), **_code_new(io, new, guesses, tick)}
    has_odd, = io.numbers(1, [int(bool(odd) or not usual)] if io.writing else None)
    gone = [str(oid) for oid in vanished]
    if has_odd:
        rest = _read_json(io.text(json.dumps([odd, list(removed)]) if io.writing else None))
        found, gone = {**found, **rest[0]}, rest[1]
    left = set(gone)
    after = {key: record for key, record in {**known, **found}.items() if key not in left}
    return after, found, gone


def _read_json(text: str) -> list:
    try:
        odd, removed = json.loads(text)
        if isinstance(odd, dict) and isinstance(removed, list) and all(isinstance(key, str) for key in removed):
            return [odd, removed]
    except (ValueError, TypeError):
        pass
    raise ProtocolError("damaged compact message")


# -- animation events ----------------------------------------------------------------
KINDS = ("move", "birth", "death", "eat", "attack", "share")
MOVE, BIRTH, DEATH, EAT, ATTACK, SHARE = range(len(KINDS))
_NAMES_TYPE = np.array([1, 0, 1, 0, 1, 0], dtype=np.int64)   # events that say the cell's type
_WIDTH = 7


class Doings(NamedTuple):
    """What each cell of the last tick did, as far as the map shows it."""
    at: np.ndarray             # its tile
    owner: np.ndarray
    cell_type: np.ndarray
    steps: np.ndarray          # where it went (compact_tools.STEPS)
    children: np.ndarray       # step to its newborn, 0 for none
    state: np.ndarray          # a small number that helps to guess its events


STATES = 4


def _event_table(events: list) -> np.ndarray:
    rows = [[KINDS.index(kind), *rest] for kind, *rest in events if kind in KINDS]
    return np.array(rows, dtype=np.int64).reshape(-1, _WIDTH)


def _split_events(table: np.ndarray, cells: Doings, size: tuple[int, int]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(per cell and kind whether it has a usual event, that event's step, the other events)."""
    width, height = size
    count = len(cells.at)
    flags, steps = zeros(len(KINDS) * count), zeros(len(KINDS) * count)
    if not count or not len(table):
        return flags, steps, table
    kind, x, y, tx, ty, owner, cell_type = table.T
    row = np.minimum(np.searchsorted(cells.at, y * width + x), count - 1)
    away = (ty - y + 1) * 3 + tx - x + 1
    step = np.array([1, 2, 3, 4, 0, 5, 6, 7, 8])[np.clip(away, 0, 8)]
    usual = ((x >= 0) & (x < width) & (cells.at[row] == y * width + x) & (abs(tx - x) <= 1) & (abs(ty - y) <= 1)
             & (owner == cells.owner[row]) & (cell_type == cells.cell_type[row] * _NAMES_TYPE[kind]))
    slot = kind * count + row
    _, first = np.unique(np.where(usual, slot, -1 - np.arange(len(slot))), return_index=True)
    chosen = np.zeros(len(slot), dtype=bool)
    chosen[first] = True
    chosen &= usual
    flags[slot[chosen]], steps[slot[chosen]] = 1, step[chosen]
    return flags, steps, table[~chosen]


def code_events(io, events, cells: Doings, size: tuple[int, int]) -> tuple[list[list], np.ndarray]:
    """(the events, per kind and cell whether it has one). Their order becomes: by kind, then by tile."""
    flags = steps = rest = None
    if io.writing:
        flags, steps, rest = _split_events(_event_table(events), cells, size)
    count, kinds = len(cells.at), np.repeat(np.arange(len(KINDS)), len(cells.at))
    went = np.where(cells.steps == GONE, 2, np.minimum(cells.steps, 1))
    context = np.tile((went * 2 + (cells.children > 0)) * STATES + cells.state, len(KINDS)) + kinds * 6 * STATES
    flags = io.symbols(Model(len(KINDS) * 6 * STATES, 2), context, flags)
    slot = np.flatnonzero(flags)
    kind, row = kinds[slot], np.tile(np.arange(count), len(KINDS))[slot]
    hint = np.where(kind == BIRTH, cells.children[row], cells.steps[row])
    steps = io.symbols(Model(len(KINDS) * (GONE + 1), len(STEPS)), kind * (GONE + 1) + hint,
                       steps[slot] if io.writing else None)
    offset = np.array(STEPS)[steps]
    x, y = cells.at[row] % size[0], cells.at[row] // size[0]
    usual = np.stack([kind, x, y, x + offset[:, 0], y + offset[:, 1], cells.owner[row],
                      cells.cell_type[row] * _NAMES_TYPE[kind]], axis=1)
    table = np.concatenate([usual, _code_rows(io, rest)])
    named = [[KINDS[row[0]], *row[1:]] for row in table.tolist()]
    return named, flags.reshape(len(KINDS), count)


def _code_rows(io, rows) -> np.ndarray:
    """Events that do not start at a cell of the last tick, such as a new player's first cells."""
    count, = io.numbers(1, [len(rows)] if io.writing else None)
    if not 0 <= count < _LIMIT // _WIDTH:
        raise ProtocolError("damaged compact message")
    differences = np.diff(rows, axis=0, prepend=np.zeros((1, _WIDTH), dtype=np.int64)).ravel() if io.writing else None
    column = np.tile(np.arange(_WIDTH), count)
    found = np.cumsum(io.integers(Model.integers(_WIDTH), column, differences).reshape(-1, _WIDTH), axis=0)
    if count and not (0 <= found[:, 0].min() and found[:, 0].max() < len(KINDS)):
        raise ProtocolError("damaged compact message")
    return found
