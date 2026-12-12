"""Bounded store for assembled result lists.

The store is keyed by the full condition key the caller builds, so two
conditions that differ in floor, timestamp or limit never share an answer.
Residents are kept in least-recently-used order; when a new key arrives at
capacity the least recently used resident is dropped.  A capacity of zero
means "do not retain anything" (every lookup is a miss), which the hot-zone
matrix exercises.

Values are stored as immutable tuples of hit dictionaries; :meth:`get` hands
back the stored object and :mod:`friendgraph.query` copies it before returning
it to a caller, so mutating a delivered list or hit can never poison a cached
answer.
"""

from __future__ import annotations

from collections import OrderedDict


class Cache:
    """A small key/value store with a bounded resident count."""

    def __init__(self, capacity=8):
        self.capacity = max(0, int(capacity))
        self._data = OrderedDict()
        self.hits = 0
        self.misses = 0

    def get(self, key):
        if key in self._data:
            self.hits += 1
            self._data.move_to_end(key)
            return self._data[key]
        self.misses += 1
        return None

    def put(self, key, value):
        if self.capacity <= 0:
            return
        if key in self._data:
            self._data.move_to_end(key)
            self._data[key] = value
            return
        while len(self._data) >= self.capacity:
            self._data.popitem(last=False)
        self._data[key] = value

    def stats(self):
        return {
            "hits": self.hits,
            "misses": self.misses,
            "size": len(self._data),
        }

    def keys(self):
        # The summary footer reports JSON-native, stable key labels.
        return sorted(repr(key) for key in self._data)

    def raw_keys(self):
        """Return the resident keys in LRU order (used by tests/inspection)."""
        return list(self._data)
