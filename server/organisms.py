"""Stable identities for connected components of actual cell bonds.

Birth without a parent bond creates a child organism; a bonded birth is growth.
On split the largest surviving fragment keeps the ID and others are split-derived
children. On merge the largest contribution keeps its ID; ties use the lowest ID.
"""
import numpy as np

MAX_RECORDS = 50000
DIRECTIONS = [(dx,dy) for dy in (-1,0,1) for dx in (-1,0,1) if (dx,dy)!=(0,0)]


def bonded_components(owner, bonds):
    """Connected components of same-owner cells under their explicit bonds.

    Returns (ys, xs, first): the occupied tiles in row-major order and, for each,
    the index of the first tile of its component. Merging whole edge lists with
    pointer jumping costs a few array passes however large the organisms are.
    """
    h, w = owner.shape
    ys, xs = np.nonzero(owner)
    first = np.arange(len(ys))
    tied = np.flatnonzero(bonds[ys, xs])
    if not len(tied):
        return ys, xs, first
    index = np.full((h, w), -1, dtype=np.int64)
    index[ys, xs] = first
    ty, tx = ys[tied], xs[tied]
    mask, mine = bonds[ty, tx], owner[ty, tx]
    ends = []
    for bit, (dx, dy) in enumerate(DIRECTIONS):
        has = (mask & (1 << bit)) != 0
        ny, nx = ty[has] + dy, tx[has] + dx
        inside = (nx >= 0) & (nx < w) & (ny >= 0) & (ny < h)
        ny, nx = ny[inside], nx[inside]
        same = owner[ny, nx] == mine[has][inside]
        ends.append((tied[has][inside][same], index[ny, nx][same]))
    u, v = (np.concatenate(side) for side in zip(*ends))
    while True:
        at_u, at_v = first[u], first[v]
        if np.array_equal(at_u, at_v):
            return ys, xs, first
        low = np.minimum(at_u, at_v)
        np.minimum.at(first, at_u, low)
        np.minimum.at(first, at_v, low)
        while not np.array_equal(first[first], first):
            first = first[first]


class Organisms:
    def __init__(self):
        self.next_id = 1
        self.records = {}
        self._living = ([], [], [])   # IDs, cells and energy of the living, in map order
        self._live = {}
        self._touched = set()      # IDs whose record changed since news() was last asked
        self._announced = set()    # IDs that news() has described as living
        self._settled = None       # the world as update() left it

    def create(self, owner, tick, parent=None, origin="founder"):
        oid = self.next_id
        if oid > 2147483647: raise OverflowError("organism IDs exhausted")
        self.next_id += 1
        self.records[oid] = {"id":oid, "owner":int(owner), "parent":int(parent) if parent else None,
                             "origin":origin, "birth_tick":int(tick), "children":0, "merged_from":[]}
        if parent in self.records:
            self.records[parent]["children"] += 1
            self._touched.add(parent)
        self._touched.add(oid)
        return oid

    @property
    def live(self):
        """str(ID) -> record, cells and energy of every living organism; built when asked for."""
        if self._live is None:
            self._live = {str(oid): {**self.records[oid], "cells": cells, "energy": energy}
                          for oid, cells, energy in zip(*self._living)}
        return self._live

    def news(self):
        """(records that are new or changed, keys that are gone) since the last call."""
        living = set(self._living[0])
        fresh = (living - self._announced) | (living & self._touched)
        updates = {str(oid): dict(self.records[oid]) for oid in self._living[0] if oid in fresh}
        gone = [str(oid) for oid in self._announced - living]
        self._announced = living
        self._touched.clear()
        return updates, gone

    def update(self, arrays, tick):
        """Give every connected component its ID."""
        facts = (arrays.owner, arrays.bonds, arrays.organism, arrays.energy)
        if self._settled is not None and all(map(np.array_equal, self._settled, facts)):
            return
        # Connectivity follows the eight explicit bonds, not merely adjacency.
        ys, xs, first = bonded_components(arrays.owner, arrays.bonds)
        arrays.organism[arrays.owner == 0] = 0
        starts = np.flatnonzero(first == np.arange(len(first)))   # one per component, in map order
        component = np.searchsorted(starts, first)
        sizes = np.bincount(component, minlength=len(starts))
        energy = np.bincount(component, weights=arrays.energy[ys, xs], minlength=len(starts))
        owners = arrays.owner[ys[starts], xs[starts]].tolist()
        claims = self._claims(component, arrays.organism[ys, xs], sizes)
        ids = []
        for index, (owner, kept) in enumerate(zip(owners, claims.sole)):
            # Nearly always the component is one whole organism that already has its ID.
            record = self.records.get(kept)
            if record is None or record["owner"] != owner:
                kept = self._identify(owner, claims.of(index), tick)
            ids.append(kept)
        arrays.organism[ys, xs] = np.asarray(ids, dtype=arrays.organism.dtype)[component]
        self._living, self._live = (ids, sizes.tolist(), energy.astype(np.int64).tolist()), None
        self._settled = tuple(fact.copy() for fact in facts)
        # Keep extinct ancestors referenced by living records, plus bounded recent history.
        if len(self.records) > MAX_RECORDS:
            required = set(ids)
            required.update(self.records[oid]["parent"] for oid in ids)
            for oid in list(self.records):
                if len(self.records) <= MAX_RECORDS:
                    break
                if oid not in required:
                    del self.records[oid]

    @staticmethod
    def _claims(component, old, sizes):
        """Which earlier IDs occur in which component, and where each one survives.

        Each old ID can survive in at most one component: the one with most of
        its cells, then the largest, then the first on the map."""
        known = np.flatnonzero(old)
        pairs, counts = np.unique((component[known].astype(np.int64) << 32) + old[known], return_counts=True)
        place, oid = pairs >> 32, pairs & 0xFFFFFFFF
        order = np.lexsort((place, -sizes[place], -counts, oid))
        winner = np.ones(len(order), dtype=bool)
        winner[1:] = oid[order][1:] != oid[order][:-1]
        survives = np.zeros(len(order), dtype=bool)
        survives[order[winner]] = True
        return Claims(place, oid, counts, survives, len(sizes))

    def _identify(self, owner, claims, tick):
        """The ID of a component that is new, split off, or made of several organisms."""
        eligible = [(count, oid) for oid, count, survives in claims
                    if survives and oid in self.records and self.records[oid]["owner"] == owner]
        if eligible:
            kept = min(eligible, key=lambda claim: (-claim[0], claim[1]))[1]
            merged = [oid for _, oid in eligible if oid != kept]
            record = self.records[kept]
            if merged:
                record["merged_from"] = (record["merged_from"] + merged)[-20:]
                self._touched.add(kept)
            return kept
        if claims:
            return self.create(owner, tick, parent=min(claims, key=lambda claim: (-claim[1], claim[0]))[0], origin="split")
        return self.create(owner, tick)


class Claims:
    """Earlier IDs found in each component, sorted by component and then ID."""

    def __init__(self, place, oid, counts, survives, components):
        self._bounds = np.searchsorted(place, np.arange(components + 1))
        self._rows = (oid, counts, survives)
        alone = np.diff(self._bounds) == 1
        sole = np.zeros(components, dtype=np.int64)
        row = self._bounds[:-1][alone]
        sole[alone] = np.where(survives[row], oid[row], 0)
        self.sole = sole.tolist()   # the one ID that survives here undivided, or 0

    def of(self, index):
        """(ID, cells, whether the ID survives here) for one component."""
        lo, hi = self._bounds[index:index + 2]
        return list(zip(*(column[lo:hi].tolist() for column in self._rows)))
