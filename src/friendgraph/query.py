"""Condition validation and hit assembly.

A condition carries an entity (``node``), a ladder floor (``min_tie``), a
starting timestamp (``since``) and a ``limit``.  Validation is strict and
complete: the four documented keys must all be present with their exact
types and ranges, so an out-of-bounds or malformed condition is refused
*before* any ledger or cache state is touched.

Assembly walks the entity's posting list, which is already ordered newest
first (``at`` descending, ``id`` ascending).  Each examined posting costs one
abstract unit.  Rows failing the timestamp floor are behind us in the order,
so the walk stops at the first such record; the walk stops as soon as
``limit`` records pass the ladder floor as well.  Because the scan order is
the answer order, the first ``limit`` qualifying records are exactly the
reference sequence.
"""

from __future__ import annotations

import re

from . import ENTITY_KEY, FLOOR_KEY, LIMIT_MAX, POSITIONAL, RANK, Meter

_SINCE_KEY = "since"
_LIMIT_KEY = "limit"
_SPEC_KEYS = frozenset((ENTITY_KEY, FLOOR_KEY, _SINCE_KEY, _LIMIT_KEY))

_ENTITY_PATTERN = re.compile(r"[a-z][a-z0-9._-]{2,31}\Z")


def validate(spec):
    """Return ``(ok, reason)`` for a condition.

    ``reason`` is a stable short code when the condition is refused and an
    empty string when it is accepted.
    """
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if frozenset(spec) != _SPEC_KEYS:
        return False, "bad_shape"

    entity = spec[ENTITY_KEY]
    if not isinstance(entity, str) or not _ENTITY_PATTERN.match(entity):
        return False, "bad_node"

    floor = spec[FLOOR_KEY]
    if floor not in RANK:
        return False, "bad_tie"

    since = spec[_SINCE_KEY]
    if isinstance(since, bool) or not isinstance(since, int):
        return False, "bad_since"

    limit = spec[_LIMIT_KEY]
    if isinstance(limit, bool) or not isinstance(limit, int):
        return False, "bad_limit"
    if limit < 1 or limit > LIMIT_MAX:
        return False, "bad_limit"

    return True, ""


# Backwards-friendly alias for callers that name the predicate ``valid``.
valid = validate


def _hit(record):
    return {name: record[name] for name in POSITIONAL}


def run(index, cache, spec, meter=None):
    """Assemble the hits for an already validated condition."""
    meter = meter if meter is not None else Meter()
    entity = spec[ENTITY_KEY]
    floor_rank = RANK[spec[FLOOR_KEY]]
    since = spec[_SINCE_KEY]
    limit = spec[_LIMIT_KEY]

    # The cache key covers every dimension of the condition; never share an
    # answer between different floors, time floors or limits.
    key = (entity, spec[FLOOR_KEY], since, limit)
    cached = cache.get(key)
    if cached is not None:
        # Hand out independent dictionaries so caller mutation cannot reach
        # the cached tuple.
        return [dict(hit) for hit in cached]

    chosen = []
    for identifier in index["postings"].get(entity, ()):
        meter.charge(1)
        record = index["records"][identifier]
        if record["at"] < since:
            # Postings are newest-first; every later record is older.
            break
        if RANK[record["tie"]] < floor_rank:
            continue
        chosen.append(_hit(record))
        if len(chosen) >= limit:
            break

    cache.put(key, tuple(chosen))
    return [dict(hit) for hit in chosen]
