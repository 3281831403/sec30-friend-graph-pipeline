"""Bounded store for assembled result lists.

The key of an entry is the whole condition ``(node, floor_rank, since,
limit)``: an entity plus limit alone would hand one condition another floor's
or another time window's answer.  When the store is full the least recently
used resident is evicted through an :class:`collections.OrderedDict`, so
admission is deterministic and the same visit sequence always leaves the same
residents; random victim choice would make replays harder to reason about.

A capacity of zero or less means nothing is retained, which disables caching
without a separate code path; every question is still answered correctly by
recomputation.  Stored lists are copied on the way in and on the way out, so
a caller that sorts, trims or mutates a returned list can never poison a later
answer and the cache never aliases a list the caller handed over.
"""

from __future__ import annotations

import copy
from collections import OrderedDict


class Cache:
    """A small key/value store with a bounded resident count."""

    def __init__(self, capacity=8):
        self.capacity = int(capacity)
        self._data = OrderedDict()
        self.hits = 0
        self.misses = 0

    def get(self, key):
        if key in self._data:
            self.hits += 1
            self._data.move_to_end(key)
            return copy.deepcopy(self._data[key])
        self.misses += 1
        return None

    def put(self, key, value):
        if self.capacity <= 0:
            return
        if key in self._data:
            self._data.move_to_end(key)
        self._data[key] = copy.deepcopy(value)
        while len(self._data) > self.capacity:
            self._data.popitem(last=False)

    def stats(self):
        return {
            "hits": self.hits,
            "misses": self.misses,
            "size": len(self._data),
        }

    def keys(self):
        """Resident keys in canonical sorted order (report ``keys`` column)."""
        return sorted(self._data)
