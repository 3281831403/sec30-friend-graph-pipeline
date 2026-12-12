"""Condition checks and hit assembly.

A condition carries an entity, a ladder floor, a starting timestamp and a
limit.  Nothing reaches assembly unless :func:`validate` accepts it; a
refused condition is answered before any meter, cache or index state is
touched, so rejected traffic cannot move the footer counters, the export
bytes or the request/hit tallies.

Assembly walks the entity posting, which :mod:`friendgraph.index` keeps
newest first (``(-at, id)`` order), applies the timestamp and ladder floors
while walking and stops as soon as the requested number of hits has been
collected.  Because the walk order is already the required answer order, the
floor is never applied after trimming (the old implementation truncated
first and then filtered, which could drop the true top rows).  One unit is
charged per record examined on a cache miss; cached answers cost no units.
Every answer handed to a caller is independent of the cache resident.
"""

from __future__ import annotations

from . import (
    ENTITY_KEY,
    FLOOR_KEY,
    LIMIT_MAX,
    POSITIONAL,
    RANK,
    Meter,
)
from .ingest import _ENTITY

_SPEC_KEYS = frozenset((ENTITY_KEY, FLOOR_KEY, "since", "limit"))


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def validate(spec):
    """Return ``(ok, reason)`` for a condition.

    Never raises on weird input: non-mapping values, unknown/missing keys,
    wrong types and out-of-range limits all yield ``(False, code)``.
    """
    if not isinstance(spec, dict):
        return False, "spec_not_mapping"
    if frozenset(spec) != _SPEC_KEYS:
        return False, "spec_fields"
    entity = spec[ENTITY_KEY]
    if not isinstance(entity, str) or not _ENTITY.match(entity):
        return False, "bad_entity"
    floor = spec[FLOOR_KEY]
    if not isinstance(floor, str) or floor not in RANK:
        return False, "bad_floor"
    since = spec["since"]
    if not _is_int(since):
        return False, "bad_since"
    limit = spec["limit"]
    if not _is_int(limit) or not 1 <= limit <= LIMIT_MAX:
        return False, "bad_limit"
    return True, ""


def _hit(record):
    return {name: record[name] for name in POSITIONAL}


def run(index, cache, spec, meter=None):
    """Assemble the hits for an already validated condition."""
    meter = meter if meter is not None else Meter()
    entity = spec[ENTITY_KEY]
    floor_rank = RANK[spec[FLOOR_KEY]]
    since = spec["since"]
    limit = spec["limit"]
    key = (entity, floor_rank, since, limit)

    hits = cache.get(key)
    if hits is None:
        records = index["records"]
        ranks = index["ranks"]
        hits = []
        for identifier in index["postings"].get(entity, ()):
            meter.charge(1)
            record = records[identifier]
            # Postings are ordered by (-at, id), so timestamps never increase;
            # once a row is before ``since`` every later row is too.
            if record["at"] < since:
                break
            if ranks[identifier] >= floor_rank:
                hits.append(_hit(record))
                if len(hits) >= limit:
                    break
        cache.put(key, hits)
    return hits
